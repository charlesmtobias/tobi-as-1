#!/usr/bin/env python3
"""status_server.py - receives Claude Code activity and keeps the latest status.

Runs in the background on the device, separate from the apps, so a message
can arrive at any time (even while a game is open). It stores the latest
state of each Claude Code session in state/status.json, which apps read.
The Status app is the main reader.

Messages come from a small hook script on the owner's computer
(tools/claude_status_hook.py). Each is an HTTP POST to /event:

    {"session": "<id>", "project": "<folder name>", "state": "working"}

state is one of: idle, working, needs_you, done, ended ("ended" removes the
session). Sessions that go silent are dropped automatically (see
EXPIRY_SECONDS), so a closed window cannot leave a stale status behind. Every POST must carry the shared password in an X-Desk-Token
header. The password is generated on first start and saved in
state/token.txt (or set DESK_STATUS_TOKEN).

Plan usage comes from the same script, run as Claude Code's status line, as an
HTTP POST to /usage (also with the password):

    {"five_hour": {"used_percentage": 23.0, "resets_at": 1767225600},
     "seven_day": {"used_percentage": 41.5, "resets_at": 1767571200}}

Either window may be missing. The latest is kept in state/usage.json; apps read
it with read_usage(). Claude Code only reports these for Pro, Max, and Ultra plans.

Permission requests: when Claude Code asks permission to use a tool, the hook
script can ask the device instead, so the owner can allow or deny it with GREEN
or RED in the Claude app. All with the password:

    POST /permission            {"session", "project", "tool", "detail", "seconds"}
                                -> {"id": "..."}; open for `seconds` (at most 300)
    GET  /permission/<id>       -> {"answer": "allow" | "deny" | null | "gone"}
    POST /permission/<id>/cancel   the hook stopped waiting

The answer itself comes from the Claude app, as a POST to /permission/<id>/answer
with {"answer": "allow" | "deny"}. That is only accepted from this device itself
(127.0.0.1), so nothing else on the network can approve anything. A request is
also withdrawn as soon as its session moves on (it was answered on the computer).
Apps read the open requests with read_permissions() and answer with
answer_permission().

Connecting a computer (pairing): the Claude app shows a 6-digit code (held HOME
opens it), and the owner runs one command on the computer:

    curl -s http://<device>.local:8765/connect.py | python3 - <code>

    GET  /connect.py            tools/connect_computer.py, with this device's address
    GET  /claude_status_hook.py the hook script it installs
    POST /pair  {"code": "123456"}  -> {"token": ...} for the code on the screen

A code works once, for ten minutes, and five wrong codes lock pairing until a
new code is shown. These three need no password: they are how a computer gets it.
The Claude app drives pairing from the device itself (127.0.0.1 only):

    POST /pair/start            a new code -> {"code", "expires"}
    GET  /pair/status           {"code", "expires", "locked", "paired_at"}
    POST /pair/new-password     a new password: every connected computer stops

Apps use start_pairing_code(), pairing_info(), and disconnect_all_computers().

Other endpoints:
    GET /health   returns {"ok": true}, no password needed
    GET /status   returns all sessions and the usage as JSON, password needed

Run it:  python3 status_server.py
Port:    8765 (override with DESK_STATUS_PORT)
"""

import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.environ.get("DESK_STATE_DIR", os.path.join(ROOT, "state"))
STATE_FILE = os.path.join(STATE_DIR, "status.json")
TOKEN_FILE = os.path.join(STATE_DIR, "token.txt")
USAGE_FILE = os.path.join(STATE_DIR, "usage.json")
PERMISSION_FILE = os.path.join(STATE_DIR, "permissions.json")
MAX_PERMISSION_SECONDS = 300
LOCAL_ADDRESSES = ("127.0.0.1", "::1")     # only the device itself may answer, or pair
PAIR_SECONDS = 600                          # how long a pairing code works
PAIR_TRIES = 5                              # wrong codes before pairing locks
TOOLS_DIR = os.path.join(ROOT, "tools")

PORT = int(os.environ.get("DESK_STATUS_PORT", "8765"))
VALID_STATES = ("idle", "working", "needs_you", "done", "ended")
# A session that has been silent this long (no events at all) is assumed
# dead (a closed window, a crash) and is dropped. "working" sessions send an
# event after every tool call, so a long silence there means something broke.
EXPIRY_SECONDS = {
    "working": 45 * 60,
    "needs_you": 4 * 3600,
    "done": 3 * 3600,
    "idle": 1 * 3600,
}
DEFAULT_EXPIRY = 3 * 3600
LIMIT_WINDOWS = ("five_hour", "seven_day")     # the plan limits Claude Code reports
MAX_BODY = 4096                 # bytes

TOKEN = None
_lock = threading.Lock()


# --------------------------------------------------------------------------
# State (shared with the apps through a JSON file)
# --------------------------------------------------------------------------
def read_sessions():
    """Return {session_id: {...}}. Empty if nothing yet or unreadable."""
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            sessions = json.load(f).get("sessions", {})
        return sessions if isinstance(sessions, dict) else {}
    except (OSError, ValueError):
        return {}


def fresh(sessions, now=None):
    """Drop sessions that have been silent longer than their state allows."""
    now = time.time() if now is None else now
    return {
        sid: s for sid, s in sessions.items()
        if now - s.get("updated", 0)
        <= EXPIRY_SECONDS.get(s.get("state"), DEFAULT_EXPIRY)
    }


def read_active_sessions(now=None):
    """Like read_sessions(), minus expired ones. Use this for display, so a
    dead session disappears even if no new events arrive."""
    return fresh(read_sessions(), now)


def _write_sessions(sessions):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"sessions": sessions}, f)
    os.replace(tmp, STATE_FILE)         # atomic: readers never see half a file


def apply_event(session, project, state, now=None):
    """Record one event. 'since' is when the session entered its current
    state; 'updated' is when we last heard from it."""
    now = time.time() if now is None else now
    with _lock:
        sessions = read_sessions()
        if state == "ended":
            sessions.pop(session, None)
        else:
            current = sessions.get(session)
            if current and current.get("state") == state:
                current["updated"] = now
                if project:
                    current["project"] = project
            else:
                sessions[session] = {
                    "state": state,
                    "project": project or (current or {}).get("project", ""),
                    "since": now,
                    "updated": now,
                }
        sessions = fresh(sessions, now)
        _write_sessions(sessions)
    if state != "needs_you":
        withdraw_permissions(session, now=now)      # it moved on: answered on the computer


# --------------------------------------------------------------------------
# Plan usage (the 5-hour and weekly limits)
# --------------------------------------------------------------------------
def clean_limits(data):
    """The valid limit windows in a /usage message, or {} if there are none:
    {"five_hour": {"used_percentage": 0-100, "resets_at": epoch seconds}, ...}"""
    limits = {}
    if not isinstance(data, dict):
        return limits
    for name in LIMIT_WINDOWS:
        window = data.get(name)
        if not isinstance(window, dict):
            continue
        used, resets = window.get("used_percentage"), window.get("resets_at")
        if isinstance(used, bool) or not isinstance(used, (int, float)) or used != used:
            continue
        if isinstance(resets, bool) or not isinstance(resets, (int, float)) or not resets > 0:
            continue
        limits[name] = {"used_percentage": max(0.0, min(100.0, float(used))), "resets_at": int(resets)}
    return limits


def apply_usage(limits, now=None):
    """Keep the latest plan usage, with when it arrived."""
    now = time.time() if now is None else now
    with _lock:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = USAGE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"limits": limits, "updated": now}, f)
        os.replace(tmp, USAGE_FILE)


def read_usage():
    """Return {"limits": {...}, "updated": time} or {} if nothing has arrived."""
    try:
        with open(USAGE_FILE, encoding="utf-8") as f:
            usage = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(usage, dict) or not isinstance(usage.get("limits"), dict):
        return {}
    return usage


# --------------------------------------------------------------------------
# Permission requests (allow or deny from the device)
# --------------------------------------------------------------------------
def _read_requests():
    try:
        with open(PERMISSION_FILE, encoding="utf-8") as f:
            requests = json.load(f).get("requests", {})
        return requests if isinstance(requests, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def _write_requests(requests, now):
    # Forget requests a minute after they closed, so the file stays small.
    requests = {rid: r for rid, r in requests.items() if now - r.get("expires", 0) < 60}
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = PERMISSION_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"requests": requests}, f)
    os.replace(tmp, PERMISSION_FILE)


def open_permission(session, project, tool, detail, seconds, now=None):
    """Record a new request from the hook. Returns its id."""
    now = time.time() if now is None else now
    seconds = max(1.0, min(float(seconds), MAX_PERMISSION_SECONDS))
    rid = secrets.token_hex(6)
    with _lock:
        requests = _read_requests()
        requests[rid] = {"session": session, "project": project, "tool": tool, "detail": detail,
                         "asked": now, "expires": now + seconds, "answer": None}
        _write_requests(requests, now)
    return rid


def permission_answer(rid, now=None):
    """What the hook gets when it asks: "allow", "deny", None (still open), or
    "gone" (withdrawn, timed out, or unknown). A given answer is handed over once."""
    now = time.time() if now is None else now
    with _lock:
        requests = _read_requests()
        request = requests.get(rid)
        if request is None or request.get("withdrawn"):
            return "gone"
        if request.get("answer"):
            answer = request["answer"]
            request["withdrawn"] = True             # handed over
            _write_requests(requests, now)
            return answer
        return None if now < request.get("expires", 0) else "gone"


def answer_request(rid, answer, now=None):
    """Record the owner's answer. False if the request is no longer open."""
    now = time.time() if now is None else now
    if answer not in ("allow", "deny"):
        return False
    with _lock:
        requests = _read_requests()
        request = requests.get(rid)
        if not request or request.get("answer") or request.get("withdrawn") or now >= request.get("expires", 0):
            return False
        request["answer"] = answer
        _write_requests(requests, now)
    return True


def withdraw_permissions(session=None, rid=None, now=None):
    """Close the open requests of a session (or one request by id)."""
    now = time.time() if now is None else now
    with _lock:
        requests = _read_requests()
        changed = False
        for key, request in requests.items():
            if (rid is not None and key == rid) or (session is not None and request.get("session") == session):
                if not request.get("withdrawn") and not request.get("answer"):
                    request["withdrawn"] = True
                    changed = True
        if changed:
            _write_requests(requests, now)


def read_permissions(now=None):
    """The requests waiting for the owner, oldest first: [{"id", "session",
    "project", "tool", "detail", "asked", "expires"}]."""
    now = time.time() if now is None else now
    waiting = [dict(r, id=rid) for rid, r in _read_requests().items()
               if not r.get("answer") and not r.get("withdrawn") and now < r.get("expires", 0)]
    return sorted(waiting, key=lambda r: r.get("asked", 0))


def answer_permission(rid, answer):
    """For apps: send the owner's answer to the receiver. True if it took."""
    request = urllib.request.Request(
        "http://127.0.0.1:%d/permission/%s/answer" % (PORT, rid), method="POST",
        data=json.dumps({"answer": answer}).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


# --------------------------------------------------------------------------
# Pairing: giving a computer the password, for the code on the device's screen
# --------------------------------------------------------------------------
_pairing = {"code": None, "expires": 0.0, "tries": 0, "paired_at": None}


def start_pairing(now=None):
    """A new code, replacing any earlier one. Returns {"code", "expires"}."""
    now = time.time() if now is None else now
    with _lock:
        _pairing.update(code="%06d" % secrets.randbelow(10 ** 6), expires=now + PAIR_SECONDS, tries=0)
        return {"code": _pairing["code"], "expires": _pairing["expires"]}


def pair(code, now=None):
    """The password for the right code, or None. A code works once; too many
    wrong ones lock pairing until a new code is started."""
    now = time.time() if now is None else now
    with _lock:
        if not _pairing["code"] or now >= _pairing["expires"] or _pairing["tries"] >= PAIR_TRIES:
            return None
        if not secrets.compare_digest(str(code).strip().encode(), _pairing["code"].encode()):
            _pairing["tries"] += 1
            return None
        _pairing.update(code=None, expires=0.0, paired_at=now)
        return TOKEN


def pairing_status(now=None):
    now = time.time() if now is None else now
    with _lock:
        live = bool(_pairing["code"]) and now < _pairing["expires"]
        return {"code": _pairing["code"] if live else None, "expires": _pairing["expires"] if live else 0,
                "locked": live and _pairing["tries"] >= PAIR_TRIES, "paired_at": _pairing["paired_at"]}


def new_password():
    """Replace the password, so no computer connected so far can send. False if
    it is fixed by DESK_STATUS_TOKEN."""
    global TOKEN
    if os.environ.get("DESK_STATUS_TOKEN"):
        return False
    token = secrets.token_urlsafe(16)
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = TOKEN_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(token + "\n")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, TOKEN_FILE)
    with _lock:
        TOKEN = token
        _pairing.update(code=None, expires=0.0, tries=0, paired_at=None)
    return True


def _local(method, path, data=None):
    """For apps: ask the receiver on this device. The reply's JSON, or None."""
    body = None if data is None else json.dumps(data).encode()
    request = urllib.request.Request("http://127.0.0.1:%d%s" % (PORT, path), method=method, data=body,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=2) as response:
            return json.loads(response.read() or b"{}")
    except Exception:
        return None


def start_pairing_code():
    """For apps: a new pairing code {"code", "expires"}, or None if the receiver
    is not running."""
    return _local("POST", "/pair/start", {})


def pairing_info():
    """For apps: {"code", "expires", "locked", "paired_at"}, or None."""
    return _local("GET", "/pair/status")


def disconnect_all_computers():
    """For apps: a new password. True if it took."""
    reply = _local("POST", "/pair/new-password", {})
    return bool(reply and reply.get("ok"))


def connect_script(address):
    """tools/connect_computer.py, set to reach this device at address."""
    with open(os.path.join(TOOLS_DIR, "connect_computer.py"), encoding="utf-8") as f:
        return f.read().replace("__DESK_ADDRESS__", address)


# --------------------------------------------------------------------------
# Password
# --------------------------------------------------------------------------
def load_token():
    token = os.environ.get("DESK_STATUS_TOKEN")
    if token:
        return token
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            token = f.read().strip()
        if token:
            return token
    except OSError:
        pass
    os.makedirs(STATE_DIR, exist_ok=True)
    token = secrets.token_urlsafe(16)
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(token + "\n")
    os.chmod(TOKEN_FILE, 0o600)
    return token


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "DeskStatus"

    def log_message(self, fmt, *args):
        sys.stderr.write("status: %s\n" % (fmt % args))

    def _send_text(self, text, kind="text/x-python; charset=utf-8"):
        payload = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _local_only(self):
        return self.client_address[0] in LOCAL_ADDRESSES

    def _send(self, code, body=None):
        payload = json.dumps(body if body is not None else {"ok": code < 400}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _authorized(self):
        supplied = self.headers.get("X-Desk-Token", "")
        return secrets.compare_digest(supplied.encode(), TOKEN.encode())

    def do_GET(self):
        if self.path == "/health":
            return self._send(200)
        if self.path == "/status":
            if not self._authorized():
                return self._send(401)
            return self._send(200, {"sessions": read_sessions(), "usage": read_usage()})
        if self.path == "/connect.py":
            # The address the computer used to reach us, so the script talks back
            # the same way (a .local name keeps working if the address changes).
            address = self.headers.get("Host", "")
            if not re.fullmatch(r"[A-Za-z0-9.\-]+(:\d+)?|\[[0-9A-Fa-f:]+\](:\d+)?", address):
                address = "%s.local:%d" % (socket.gethostname(), PORT)
            return self._send_text(connect_script(address))
        if self.path == "/claude_status_hook.py":
            with open(os.path.join(TOOLS_DIR, "claude_status_hook.py"), encoding="utf-8") as f:
                return self._send_text(f.read())
        if self.path == "/pair/status":
            return self._send(200, pairing_status()) if self._local_only() else self._send(403)
        match = re.fullmatch(r"/permission/([0-9a-f]{1,32})", self.path)
        if match:
            if not self._authorized():
                return self._send(401)
            return self._send(200, {"answer": permission_answer(match.group(1))})
        self._send(404)

    def _body(self):
        """The JSON body, or None if it is missing, too big, or not JSON."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if length <= 0 or length > MAX_BODY:
            return None
        try:
            return json.loads(self.rfile.read(length))
        except ValueError:
            return None

    def do_POST(self):
        # Read the body before any reply, even a refusal: closing a connection
        # with unread data can reset it before the sender sees the answer.
        data = self._body()
        if self.path == "/pair":
            code = data.get("code") if isinstance(data, dict) else None
            token = pair(code) if code else None
            if token:
                return self._send(200, {"ok": True, "token": token})
            locked = pairing_status()["locked"]
            return self._send(429 if locked else 403, {"ok": False, "error": (
                "Too many wrong codes. Show a new code on the device and try again." if locked else
                "That code is wrong or has expired. Check the code on the device's screen.")})
        if self.path in ("/pair/start", "/pair/new-password"):
            if not self._local_only():
                return self._send(403)
            if self.path == "/pair/start":
                return self._send(200, start_pairing())
            return self._send(200 if new_password() else 409)
        match = re.fullmatch(r"/permission/([0-9a-f]{1,32})/(answer|cancel)", self.path)
        if match and match.group(2) == "answer":
            if self.client_address[0] not in LOCAL_ADDRESSES:
                return self._send(403)
            answer = data.get("answer") if isinstance(data, dict) else None
            return self._send(200 if answer_request(match.group(1), answer) else 409)
        if not (match or self.path in ("/event", "/usage", "/permission")):
            return self._send(404)
        if not self._authorized():
            return self._send(401)
        if match:                                           # cancel
            withdraw_permissions(rid=match.group(1))
            return self._send(200)
        if data is None:
            return self._send(400)
        if self.path == "/permission":
            if not isinstance(data, dict):
                return self._send(400)
            try:
                seconds = float(data.get("seconds", 30))
            except (TypeError, ValueError):
                return self._send(400)
            rid = open_permission(str(data.get("session") or "unknown")[:100], str(data.get("project") or "")[:60],
                                  str(data.get("tool") or "")[:60], str(data.get("detail") or "")[:300], seconds)
            return self._send(200, {"id": rid})
        if self.path == "/usage":
            limits = clean_limits(data)
            if not limits:
                return self._send(400)
            apply_usage(limits)
            return self._send(200)
        if not isinstance(data, dict) or data.get("state") not in VALID_STATES:
            return self._send(400)
        session = str(data.get("session") or "unknown")[:100]
        project = str(data.get("project") or "")[:60]
        apply_event(session, project, data["state"])
        self._send(200)


def main():
    global TOKEN
    TOKEN = load_token()
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("Status receiver listening on port %d" % PORT)
    print("Password is saved in %s" % TOKEN_FILE)
    print("Quick check from another computer: curl http://<this-device>:%d/health" % PORT)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
