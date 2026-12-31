"""tools/claude_status_hook.py, the script that runs on the owner's computer."""

import importlib.util
import io
import json
import os
import subprocess
import sys
import threading

import pytest

import status_server as ss
from conftest import ROOT

SCRIPT = os.path.join(ROOT, "tools", "claude_status_hook.py")
RATE_LIMITS = {"five_hour": {"used_percentage": 23.4, "resets_at": 1_781_003_600},
               "seven_day": {"used_percentage": 41.6, "resets_at": 1_781_300_000}}


@pytest.fixture
def hook(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("claude_status_hook", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "CONFIG", str(tmp_path / "desk_status.json"))
    monkeypatch.setattr(module, "BACKOFF_FILE", str(tmp_path / "backoff"))
    monkeypatch.setattr(module, "USAGE_SENT_FILE", str(tmp_path / "sent"))
    (tmp_path / "desk_status.json").write_text(json.dumps({"host": "desk", "port": 9, "token": "pw"}))
    module.posted = []

    def post(config, path, data):
        module.posted.append((path, data))
        return True
    monkeypatch.setattr(module, "post", post)
    return module


class Stdin:
    def __init__(self, text):
        self.buffer = io.BytesIO(text.encode("utf-8"))

    def isatty(self):
        return False


def run_statusline(hook, monkeypatch, payload):
    out = io.BytesIO()

    class Stdout:
        buffer = out

        def flush(self):
            pass
    monkeypatch.setattr(sys, "stdin", Stdin(json.dumps(payload)))
    monkeypatch.setattr(sys, "stdout", Stdout())
    monkeypatch.setattr(sys, "argv", ["hook", "statusline"])
    hook.main()
    return out.getvalue().decode("utf-8")


def test_plan_limits_and_line(hook):
    limits = hook.plan_limits({"rate_limits": RATE_LIMITS})
    assert limits == {"five_hour": {"used_percentage": 23.4, "resets_at": 1_781_003_600},
                      "seven_day": {"used_percentage": 41.6, "resets_at": 1_781_300_000}}
    assert hook.limits_line(limits) == "5h 23% | week 42%"
    assert hook.limits_line({"seven_day": limits["seven_day"]}) == "week 42%"
    assert hook.limits_line({}) == ""
    for payload in ({}, {"rate_limits": None}, {"rate_limits": {"five_hour": {"used_percentage": 5}}},
                    {"rate_limits": {"five_hour": {"used_percentage": "5", "resets_at": 9}}}):
        assert hook.plan_limits(payload) == {}


def test_statusline_shows_and_sends_only_on_change(hook, monkeypatch):
    payload = {"rate_limits": RATE_LIMITS, "model": {"display_name": "Opus"}}
    assert run_statusline(hook, monkeypatch, payload) == "5h 23% | week 42%"
    assert hook.posted == [("/usage", hook.plan_limits(payload))]
    run_statusline(hook, monkeypatch, payload)                       # the same again: not sent
    assert len(hook.posted) == 1
    changed = json.loads(json.dumps(payload))
    changed["rate_limits"]["five_hour"]["used_percentage"] = 30
    run_statusline(hook, monkeypatch, changed)
    assert len(hook.posted) == 2
    with open(hook.USAGE_SENT_FILE) as f:                            # old news is sent again
        sent = json.load(f)
    sent["sent"] -= hook.USAGE_RESEND_SECONDS + 1
    with open(hook.USAGE_SENT_FILE, "w") as f:
        json.dump(sent, f)
    run_statusline(hook, monkeypatch, changed)
    assert len(hook.posted) == 3


def test_statusline_without_limits_or_device(hook, monkeypatch, tmp_path):
    assert run_statusline(hook, monkeypatch, {"model": {}}) == ""   # not a Pro / Max plan
    assert hook.posted == []
    (tmp_path / "backoff").write_text("x")                           # device unreachable lately
    assert run_statusline(hook, monkeypatch, {"rate_limits": RATE_LIMITS}) == "5h 23% | week 42%"
    assert hook.posted == []
    os.remove(tmp_path / "backoff")
    os.remove(hook.CONFIG)                                           # not set up: still shows the line
    assert run_statusline(hook, monkeypatch, {"rate_limits": RATE_LIMITS}) == "5h 23% | week 42%"
    assert hook.posted == []


def test_statusline_runs_the_owners_own_command(hook, monkeypatch, tmp_path):
    own = tmp_path / "mine.py"
    own.write_text("import sys, json; d = json.load(sys.stdin); print('mine:', d['model']['display_name'])\n")
    with open(hook.CONFIG, "w") as f:
        json.dump({"host": "desk", "token": "pw", "statusline_command": '"%s" "%s"' % (sys.executable, own)}, f)
    payload = {"rate_limits": RATE_LIMITS, "model": {"display_name": "Opus"}}
    assert run_statusline(hook, monkeypatch, payload) == "mine: Opus"
    assert hook.posted[0][0] == "/usage"                             # and the usage still goes out


def test_hook_mode_is_unchanged(hook, monkeypatch):
    monkeypatch.setattr(sys, "stdin", Stdin(json.dumps({"session_id": "s1", "cwd": "C:\\work\\proj\\"})))
    monkeypatch.setattr(sys, "argv", ["hook", "working"])
    hook.main()
    assert hook.posted == [("/event", {"session": "s1", "project": "proj", "state": "working"})]


def test_the_real_script_reaches_the_real_receiver(tmp_path, monkeypatch):
    """Run the script as Claude Code would, against a running receiver."""
    monkeypatch.setattr(ss, "TOKEN", "pw")
    httpd = ss.ThreadingHTTPServer(("127.0.0.1", 0), ss.Handler)
    monkeypatch.setattr(ss.Handler, "log_message", lambda *a: None)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        home = tmp_path / "home"
        home.mkdir()
        (home / ".desk_status.json").write_text(json.dumps(
            {"host": "127.0.0.1", "port": httpd.server_address[1], "token": "pw"}))
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), TMP=str(tmp_path), TEMP=str(tmp_path),
                   TMPDIR=str(tmp_path))
        payload = json.dumps({"rate_limits": RATE_LIMITS, "session_id": "s9", "cwd": "/x/desk"})
        out = subprocess.run([sys.executable, SCRIPT, "statusline"], input=payload.encode(), env=env,
                             capture_output=True, timeout=30)
        assert out.returncode == 0 and out.stdout.decode() == "5h 23% | week 42%"
        assert ss.read_usage()["limits"]["five_hour"]["used_percentage"] == 23.4
        out = subprocess.run([sys.executable, SCRIPT, "needs_you"], input=payload.encode(), env=env,
                             capture_output=True, timeout=30)
        assert out.returncode == 0 and out.stdout == b""             # hooks print nothing
        assert ss.read_sessions()["s9"]["state"] == "needs_you"
    finally:
        httpd.shutdown()
        httpd.server_close()
