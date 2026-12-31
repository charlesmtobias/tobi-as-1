"""Connecting a computer: the receiver's pairing, the script the computer runs
(tools/connect_computer.py), and the Claude app's Connect page."""

import http.client
import json
import os
import subprocess
import sys
import threading

import pygame
import pytest

import status_server as ss
from support import load_app, run_main


@pytest.fixture(autouse=True)
def fresh_pairing(monkeypatch):
    monkeypatch.setattr(ss, "_pairing", {"code": None, "expires": 0.0, "tries": 0, "paired_at": None})
    monkeypatch.setattr(ss, "TOKEN", "old-password")
    monkeypatch.delenv("DESK_STATUS_TOKEN", raising=False)


@pytest.fixture
def server(monkeypatch):
    httpd = ss.ThreadingHTTPServer(("127.0.0.1", 0), ss.Handler)
    monkeypatch.setattr(ss.Handler, "log_message", lambda *a: None)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setattr(ss, "PORT", httpd.server_address[1])
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def request(port, method, path, body=None, token=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"X-Desk-Token": token} if token else {}
    conn.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
    response = conn.getresponse()
    raw = response.read()
    conn.close()
    try:
        return response.status, json.loads(raw)
    except ValueError:
        return response.status, raw.decode()


# ---- the receiver -----------------------------------------------------------------------
def test_a_code_works_once_and_expires():
    code = ss.start_pairing(now=100)["code"]
    assert len(code) == 6 and code.isdigit()
    assert ss.pairing_status(now=101) == {"code": code, "expires": 100 + ss.PAIR_SECONDS, "locked": False,
                                          "paired_at": None}
    assert ss.pair(code, now=100 + ss.PAIR_SECONDS) is None              # too late
    code = ss.start_pairing(now=200)["code"]
    assert ss.pair(" %s " % code, now=201) == "old-password"
    assert ss.pair(code, now=202) is None                                  # once only
    assert ss.pairing_status(now=203)["paired_at"] == 201 and ss.pairing_status(now=203)["code"] is None


def test_wrong_codes_lock_pairing_until_a_new_code():
    code = ss.start_pairing(now=0)["code"]
    wrong = "%06d" % ((int(code) + 1) % 10 ** 6)
    for _ in range(ss.PAIR_TRIES):
        assert ss.pair(wrong, now=1) is None
    assert ss.pairing_status(now=1)["locked"] and ss.pair(code, now=1) is None
    code = ss.start_pairing(now=2)["code"]
    assert ss.pair(code, now=3) == "old-password"


def test_new_password_disconnects_everyone(monkeypatch):
    ss.start_pairing()
    assert ss.new_password() is True
    assert ss.TOKEN != "old-password" and len(ss.TOKEN) >= 16
    with open(ss.TOKEN_FILE) as f:
        assert f.read().strip() == ss.TOKEN
    assert ss.pairing_status()["code"] is None
    monkeypatch.setenv("DESK_STATUS_TOKEN", "fixed")
    assert ss.new_password() is False


def test_http_pairing(server, monkeypatch):
    status, script = request(server, "GET", "/connect.py")
    assert status == 200 and 'ADDRESS = "127.0.0.1:%d"' % server in script
    status, hook = request(server, "GET", "/claude_status_hook.py")
    assert status == 200 and "def permission()" in hook
    assert request(server, "POST", "/pair", {"code": "123456"})[0] == 403          # no code shown yet
    status, started = request(server, "POST", "/pair/start", {})
    code = started["code"]
    assert request(server, "GET", "/pair/status")[1]["code"] == code
    status, reply = request(server, "POST", "/pair", {"code": "000000" if code != "000000" else "111111"})
    assert status == 403 and "wrong or has expired" in reply["error"]
    assert request(server, "POST", "/pair", {"code": code}) == (200, {"ok": True, "token": "old-password"})
    request(server, "POST", "/pair/start", {})
    for _ in range(ss.PAIR_TRIES):
        request(server, "POST", "/pair", {"code": "x"})
    status, reply = request(server, "POST", "/pair", {"code": "x"})
    assert status == 429 and "Too many" in reply["error"]
    assert request(server, "POST", "/pair", None)[0] == 429                    # still locked
    request(server, "POST", "/pair/start", {})
    assert request(server, "POST", "/pair", None)[0] == 403                    # no code given
    assert request(server, "POST", "/pair/new-password", {})[0] == 200
    assert ss.TOKEN != "old-password"


def test_only_the_device_starts_pairing(server, monkeypatch):
    monkeypatch.setattr(ss, "LOCAL_ADDRESSES", ())
    assert request(server, "POST", "/pair/start", {})[0] == 403
    assert request(server, "GET", "/pair/status")[0] == 403
    assert request(server, "POST", "/pair/new-password", {})[0] == 403
    assert ss.TOKEN == "old-password"


def test_app_helpers(server):
    started = ss.start_pairing_code()
    assert ss.pairing_info()["code"] == started["code"]
    assert ss.disconnect_all_computers() is True and ss.TOKEN != "old-password"


def test_app_helpers_without_a_receiver(monkeypatch):
    monkeypatch.setattr(ss, "PORT", 9)
    assert ss.start_pairing_code() is None and ss.pairing_info() is None
    assert ss.disconnect_all_computers() is False


def test_connect_script_address_falls_back_to_the_device_name(server, monkeypatch):
    conn = http.client.HTTPConnection("127.0.0.1", server, timeout=5)
    conn.putrequest("GET", "/connect.py", skip_host=True)
    conn.putheader("Host", "evil\"; import os")
    conn.endheaders()
    text = conn.getresponse().read().decode()
    assert '.local:%d"' % server in text and "evil" not in text


# ---- the script on the computer -----------------------------------------------------------
def run_connect(server, home, *args):
    status, script = request(server, "GET", "/connect.py")
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    done = subprocess.run([sys.executable, "-"] + list(args), input=script.encode(), env=env,
                          capture_output=True, timeout=60)
    return done.returncode, done.stdout.decode() + done.stderr.decode()


def test_connect_and_disconnect_a_computer(server, tmp_path):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    own = {"statusLine": {"type": "command", "command": "my-own-line"}, "model": "x",
           "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "notify-me"}]}],
                     "Notification": [{"hooks": [{"type": "command", "command": "python ~/claude_status_hook.py needs_you"}]}]}}
    (home / ".claude" / "settings.json").write_text(json.dumps(own))
    code = ss.start_pairing()["code"]
    returncode, out = run_connect(server, home, code)
    assert returncode == 0, out
    assert "Connected to the desk device at 127.0.0.1" in out
    config = json.loads((home / ".desk_status.json").read_text())
    assert config == {"host": "127.0.0.1", "port": server, "token": "old-password", "statusline_command": "my-own-line"}
    assert "def permission()" in (home / "claude_status_hook.py").read_text()
    settings = json.loads((home / ".claude" / "settings.json").read_text())
    assert settings["model"] == "x"
    assert "Notification" not in settings["hooks"]                       # an old hook of ours is replaced
    assert settings["hooks"]["Stop"][0] == own["hooks"]["Stop"][0]       # the owner's own hook stays
    assert settings["hooks"]["Stop"][1]["hooks"][0]["command"].endswith('claude_status_hook.py" done')
    permission = settings["hooks"]["PermissionRequest"][0]["hooks"][0]
    assert permission["command"].endswith(" permission") and permission["timeout"] == 120
    assert settings["statusLine"]["command"].endswith(" statusline")
    assert json.loads((home / ".claude" / "settings.json.bak-desk").read_text()) == own
    # Running it again (a new code) does not add a second set of hooks.
    returncode, out = run_connect(server, home, ss.start_pairing()["code"])
    settings = json.loads((home / ".claude" / "settings.json").read_text())
    assert returncode == 0 and len(settings["hooks"]["Stop"]) == 2 and len(settings["hooks"]["SessionEnd"]) == 1
    assert json.loads((home / ".desk_status.json").read_text())["statusline_command"] == "my-own-line"
    # --remove puts it back.
    returncode, out = run_connect(server, home, "--remove")
    settings = json.loads((home / ".claude" / "settings.json").read_text())
    assert returncode == 0 and "disconnected" in out
    assert settings["hooks"] == {"Stop": own["hooks"]["Stop"]}
    assert settings["statusLine"] == own["statusLine"]
    assert not (home / ".desk_status.json").exists() and not (home / "claude_status_hook.py").exists()


def test_connect_with_a_wrong_code_or_broken_settings(server, tmp_path):
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    code = ss.start_pairing()["code"]
    returncode, out = run_connect(server, home, "000000" if code != "000000" else "111111")
    assert returncode == 1 and "wrong or has expired" in out and not (home / ".desk_status.json").exists()
    (home / ".claude" / "settings.json").write_text("{ not json")
    returncode, out = run_connect(server, home, code)
    assert returncode == 1 and "not valid JSON" in out
    assert ss.pairing_status()["code"] == code                           # the code was not used up
    returncode, out = run_connect(server, home)
    assert returncode == 2 and "Usage" in out


def test_connect_script_unit(tmp_path, monkeypatch):
    import importlib.util
    from conftest import ROOT
    spec = importlib.util.spec_from_file_location("connect", os.path.join(ROOT, "tools", "connect_computer.py"))
    connect = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(connect)
    assert connect.split_address("desk.local:8765") == ("desk.local", 8765)
    assert connect.split_address("[fe80::1]:9") == ("fe80::1", 9)
    assert connect.split_address("desk.local") == ("desk.local", 8765)
    assert connect.main(["x", "123456"]) == 1                             # served from the repo: no address
    with open(os.path.join(ROOT, "tools", "claude-hooks-example.json")) as f:
        example = json.load(f)["hooks"]
    assert sorted(example) == sorted(e for e, _, _ in connect.HOOKS)      # the same events as the example
    for event, argument, _ in connect.HOOKS:
        assert example[event][0]["hooks"][0]["command"].endswith(" " + argument)
    with open(os.path.join(ROOT, "tools", "connect_computer.py"), "rb") as f:
        f.read().decode("ascii")                                          # PowerShell pipes ASCII only


# ---- the Claude app's Connect page ----------------------------------------------------------
@pytest.fixture
def page(screen, monkeypatch):
    status = load_app("status")
    import connect_page
    info = {"code": "482913", "expires": 1000.0, "locked": False, "paired_at": None}
    calls = []
    monkeypatch.setattr(ss, "start_pairing_code", lambda: calls.append("start") or {"code": info["code"]})
    monkeypatch.setattr(ss, "pairing_info", lambda: dict(info))
    monkeypatch.setattr(ss, "disconnect_all_computers", lambda: calls.append("reset") or True)
    p = connect_page.ConnectPage(screen, status.make_fonts(screen.get_height()), "desk.local:8765")
    p.info_source, p.calls = info, calls
    return p


def test_connect_page(page):
    page.open(10)
    assert not page.closed and page.calls == ["start"] and not page.connected()
    page.draw(10)
    page.act("RIGHT", 11)
    page.act("GREEN", 11)                                 # Disconnect all computers: asks first
    assert page.confirm and page.calls == ["start"]
    page.act("UP", 11)                                    # nothing else while asking
    page.act("RED", 11)
    assert not page.confirm and not page.closed
    page.act("GREEN", 12)
    page.act("GREEN", 12)
    assert page.calls == ["start", "reset", "start"] and page.message[1] is True
    page.act("LEFT", 13)
    page.act("LEFT", 13)                                  # wraps to Done
    page.act("GREEN", 13)
    assert page.closed
    page.open(20)
    page.info_source["paired_at"] = 25.0
    page.update(26)
    assert page.connected()
    page.draw(26)
    page.info_source.update(paired_at=None, code=None)
    page.update(27)
    page.draw(27)                                         # expired
    page.info_source.update(code="111111", locked=True)
    page.update(28)
    page.draw(28)                                         # locked
    page.act("RED", 29)
    assert page.closed


def test_connect_page_touch_and_no_receiver(page, monkeypatch):
    page.open(0)
    page.draw(0)
    buttons = [r for r, (kind, i) in page.taps if kind == "button"]
    page.tap(buttons[1].center, 1)
    assert page.confirm
    page.draw(1)
    cancel = [r for r, (kind, v) in page.taps if v == "RED"][0]
    page.tap(cancel.center, 1)
    assert not page.confirm
    page.draw(1)
    page.tap((-9, -9), 1)
    page.tap(buttons[0].center, 2)
    assert page.calls == ["start", "start"]
    monkeypatch.setattr(ss, "disconnect_all_computers", lambda: False)
    page.disconnect_all(3)
    assert page.message[1] is False
    monkeypatch.setattr(ss, "start_pairing_code", lambda: None)
    page.open(4)
    assert page.info is None
    page.draw(4)                                          # "the receiver is not running"
    page.tap(buttons[2].center, 5)
    assert page.closed


def test_claude_app_opens_and_closes_the_page(monkeypatch):
    status = load_app("status")
    import connect_page
    opened = []
    monkeypatch.setattr(connect_page.ConnectPage, "open", lambda self, now: opened.append(now) or setattr(self, "closed", False))
    monkeypatch.setattr(connect_page.ConnectPage, "update", lambda self, now: None)
    monkeypatch.setattr(connect_page.ConnectPage, "draw", lambda self, now: None)
    script = [(["EDIT"], []), (["YELLOW"], []), (["RED"], []), ([], [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e, mod=0, unicode="e")]),
              ([], [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_BACKSPACE, mod=0, unicode="")]), ([], [])]
    made, _ = run_main(monkeypatch, status, script)
    assert len(opened) == 2
