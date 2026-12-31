#!/usr/bin/env python3
"""claude_status_hook.py - runs on the OWNER'S COMPUTER, not on the device.

Claude Code runs this script in two ways, and it tells the desk device about
each, so the device's Status app can show it:

  * As a hook, when Claude starts working, needs you, finishes, and so on:

        python3 ~/claude_status_hook.py <state>

    where <state> is one of: idle, working, needs_you, done, ended.

  * As the status line (the line at the bottom of Claude Code), which Claude
    Code runs after each reply with your plan's usage:

        python3 ~/claude_status_hook.py statusline

    It shows a short line such as "5h 23% | week 41%" and sends the 5-hour and
    weekly limits to the device. Claude Code only reports these for Pro, Max,
    and Ultra plans. To keep your own status line, put its command in
    ~/.desk_status.json as "statusline_command"; it then runs instead and its
    output is shown.

Setup:
  1. Copy this file to your home folder.
  2. Create ~/.desk_status.json:
         {"host": "tobi-desk.local", "port": 8765, "token": "<password>"}
     The password is in state/token.txt on the device (printed path when
     status_server.py starts). Use the device's IP address instead of the
     .local name if the name does not resolve on your network.
  3. Merge tools/claude-hooks-example.json into ~/.claude/settings.json.

This script must never get in Claude Code's way, so:
  * as a hook it prints nothing (hook output can be fed back to Claude),
  * it always exits 0,
  * it gives up after about a second,
  * if the device cannot be reached (for example you are away from home),
    it stays quiet for a minute before trying again, so it adds no delay, and
  * as the status line it sends only when the usage changes, or every few
    minutes, since Claude Code runs it after every reply.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

CONFIG = os.path.expanduser("~/.desk_status.json")
BACKOFF_FILE = os.path.join(tempfile.gettempdir(), "desk_status_backoff")
USAGE_SENT_FILE = os.path.join(tempfile.gettempdir(), "desk_status_usage_sent")
BACKOFF_SECONDS = 60
USAGE_RESEND_SECONDS = 300      # send unchanged usage again this often, so the device knows it is current
TIMEOUT = 1.0
LIMIT_WINDOWS = (("five_hour", "5h"), ("seven_day", "week"))


def load_config():
    """The device's address and password, or None if not set up."""
    try:
        with open(CONFIG, encoding="utf-8") as f:
            config = json.load(f)
        config["base"] = "http://%s:%d" % (config["host"], int(config.get("port", 8765)))
        config["token"] = str(config["token"])
        return config
    except Exception:
        return None


def backing_off():
    try:
        return time.time() - os.path.getmtime(BACKOFF_FILE) < BACKOFF_SECONDS
    except OSError:
        return False


def read_stdin():
    """Raw stdin text and its JSON (or {} if there is none)."""
    try:
        if sys.stdin.isatty():
            return "", {}
        # Read raw bytes and decode as UTF-8 ourselves. On Windows the
        # default text decoding can mangle non-ASCII paths, and piping
        # from PowerShell can prepend a byte-order mark (utf-8-sig
        # strips it).
        raw = sys.stdin.buffer.read().decode("utf-8-sig")
    except Exception:
        return "", {}
    try:
        payload = json.loads(raw)
    except Exception:
        payload = {}
    return raw, payload if isinstance(payload, dict) else {}


def post(config, path, data):
    """POST JSON to the device. On failure, back off for a while."""
    body = json.dumps(data).encode()
    result = {}

    def send():
        try:
            request = urllib.request.Request(
                config["base"] + path, data=body, method="POST",
                headers={"Content-Type": "application/json", "X-Desk-Token": config["token"]})
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                result["ok"] = response.status == 200
        except Exception:
            result["ok"] = False

    # A thread, so a slow name lookup cannot hold things up past TIMEOUT.
    worker = threading.Thread(target=send, daemon=True)
    worker.start()
    worker.join(TIMEOUT + 0.5)

    if not result.get("ok"):
        try:
            with open(BACKOFF_FILE, "w") as f:
                f.write(str(time.time()))
        except OSError:
            pass
    return bool(result.get("ok"))


def hook(state):
    config = load_config()
    if config is None or backing_off():
        return
    _, payload = read_stdin()
    cwd = str(payload.get("cwd") or "").rstrip("/\\")
    post(config, "/event", {
        "session": str(payload.get("session_id") or "unknown"),
        "project": os.path.basename(cwd.replace("\\", "/")),
        "state": state,
    })


def plan_limits(payload):
    """The 5-hour and weekly windows from Claude Code's status line input."""
    rate_limits = payload.get("rate_limits")
    limits = {}
    if not isinstance(rate_limits, dict):
        return limits
    for name, _ in LIMIT_WINDOWS:
        window = rate_limits.get(name)
        if isinstance(window, dict) and isinstance(window.get("used_percentage"), (int, float)) \
                and isinstance(window.get("resets_at"), (int, float)):
            limits[name] = {"used_percentage": float(window["used_percentage"]),
                            "resets_at": int(window["resets_at"])}
    return limits


def limits_line(limits):
    return " | ".join("%s %d%%" % (short, round(limits[name]["used_percentage"]))
                      for name, short in LIMIT_WINDOWS if name in limits)


def own_statusline(config, raw):
    """The output of the owner's own status line command, or None."""
    command = (config or {}).get("statusline_command")
    if not command:
        return None
    try:
        done = subprocess.run(command, shell=True, input=raw.encode("utf-8"),
                              capture_output=True, timeout=5)
        return done.stdout.decode("utf-8", "replace").rstrip("\r\n")
    except Exception:
        return None


def usage_changed(limits, now):
    """True if these limits differ from the last ones sent, or those are old."""
    key = {name: [round(w["used_percentage"]), w["resets_at"]] for name, w in limits.items()}
    try:
        with open(USAGE_SENT_FILE, encoding="utf-8") as f:
            last = json.load(f)
        if last.get("limits") == key and now - last.get("sent", 0) < USAGE_RESEND_SECONDS:
            return False
    except Exception:
        pass
    return True


def remember_sent(limits, now):
    key = {name: [round(w["used_percentage"]), w["resets_at"]] for name, w in limits.items()}
    try:
        with open(USAGE_SENT_FILE, "w", encoding="utf-8") as f:
            json.dump({"limits": key, "sent": now}, f)
    except OSError:
        pass


def statusline():
    config = load_config()
    raw, payload = read_stdin()
    limits = plan_limits(payload)
    line = own_statusline(config, raw)
    if line is None:
        line = limits_line(limits)
    try:
        sys.stdout.buffer.write(line.encode("utf-8"))
        sys.stdout.flush()
    except Exception:
        pass
    now = time.time()
    if config is None or not limits or backing_off() or not usage_changed(limits, now):
        return
    if post(config, "/usage", limits):
        remember_sent(limits, now)


def main():
    if len(sys.argv) < 2:
        return
    if sys.argv[1] == "statusline":
        statusline()
    else:
        hook(sys.argv[1])


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
