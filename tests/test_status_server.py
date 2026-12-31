import http.client
import json
import os
import threading

import pytest

import status_server as ss


def test_apply_event_records_and_keeps_since():
    ss.apply_event("s1", "proj", "working", now=100)
    assert ss.read_sessions() == {"s1": {"state": "working", "project": "proj", "since": 100, "updated": 100}}
    ss.apply_event("s1", "", "working", now=150)            # same state: only "updated" moves
    assert ss.read_sessions()["s1"] == {"state": "working", "project": "proj", "since": 100, "updated": 150}
    ss.apply_event("s1", "other", "working", now=160)
    assert ss.read_sessions()["s1"]["project"] == "other"
    ss.apply_event("s1", "", "done", now=200)               # new state: since resets, project kept
    assert ss.read_sessions()["s1"] == {"state": "done", "project": "other", "since": 200, "updated": 200}
    ss.apply_event("s1", "", "ended", now=210)
    assert ss.read_sessions() == {}


def test_apply_event_drops_expired_sessions():
    ss.apply_event("old", "a", "working", now=0)
    ss.apply_event("new", "b", "working", now=45 * 60 + 1)
    assert set(ss.read_sessions()) == {"new"}


@pytest.mark.parametrize("state,limit", sorted(ss.EXPIRY_SECONDS.items()) + [("weird", ss.DEFAULT_EXPIRY)])
def test_fresh_limits(state, limit):
    sessions = {"x": {"state": state, "updated": 1000}}
    assert ss.fresh(sessions, 1000 + limit) == sessions
    assert ss.fresh(sessions, 1000 + limit + 1) == {}


def test_read_active_sessions():
    ss.apply_event("a", "p", "done", now=0)
    assert set(ss.read_active_sessions(now=10)) == {"a"}
    assert ss.read_active_sessions(now=3 * 3600 + 1) == {}


def test_read_sessions_damaged_file():
    with open(ss.STATE_FILE, "w") as f:
        f.write("garbage")
    assert ss.read_sessions() == {}
    with open(ss.STATE_FILE, "w") as f:
        json.dump({"sessions": [1]}, f)
    assert ss.read_sessions() == {}


def test_load_token_env_file_and_generated(monkeypatch):
    monkeypatch.setenv("DESK_STATUS_TOKEN", "from-env")
    assert ss.load_token() == "from-env"
    monkeypatch.delenv("DESK_STATUS_TOKEN")
    token = ss.load_token()
    assert len(token) >= 16
    with open(ss.TOKEN_FILE) as f:
        assert f.read() == token + "\n"
    assert ss.load_token() == token


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(ss, "TOKEN", "secret")
    httpd = ss.ThreadingHTTPServer(("127.0.0.1", 0), ss.Handler)
    monkeypatch.setattr(ss.Handler, "log_message", lambda *a: None)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def request(port, method, path, body=None, token=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    hdrs = dict(headers or {})
    if token is not None:
        hdrs["X-Desk-Token"] = token
    conn.request(method, path, body=body, headers=hdrs)
    response = conn.getresponse()
    data = json.loads(response.read() or b"null")
    conn.close()
    return response.status, data


def test_http_health_and_status(server):
    assert request(server, "GET", "/health") == (200, {"ok": True})
    assert request(server, "GET", "/status") == (401, {"ok": False})
    ss.apply_event("s", "p", "idle")
    status, data = request(server, "GET", "/status", token="secret")
    assert status == 200 and set(data["sessions"]) == {"s"}
    assert request(server, "GET", "/nope")[0] == 404


def test_http_event(server):
    body = json.dumps({"session": "abc", "project": "x" * 100, "state": "needs_you"})
    assert request(server, "POST", "/event", body, token="secret") == (200, {"ok": True})
    session = ss.read_sessions()["abc"]
    assert session["state"] == "needs_you" and session["project"] == "x" * 60


@pytest.mark.parametrize("token", ["wrong", None])
def test_http_event_needs_password(server, token):
    # An empty body: the server answers before reading it, and on Windows an
    # unread body makes the connection reset before the reply can be read.
    assert request(server, "POST", "/event", "", token=token, headers={"Content-Length": "0"})[0] == 401


@pytest.mark.parametrize("body,token,expected", [
    ("not json", "secret", 400),
    (json.dumps({"state": "sleeping"}), "secret", 400),
    (json.dumps(["working"]), "secret", 400),
])
def test_http_event_rejects(server, body, token, expected):
    assert request(server, "POST", "/event", body, token=token)[0] == expected
    assert ss.read_sessions() == {}


def test_http_event_defaults_and_wrong_path(server):
    assert request(server, "POST", "/other", "", token="secret", headers={"Content-Length": "0"})[0] == 404
    assert request(server, "POST", "/event", json.dumps({"state": "done", "session": "s" * 300}),
                   token="secret")[0] == 200
    assert list(ss.read_sessions()) == ["s" * 100]
    ss.apply_event("s" * 100, "", "ended")
    request(server, "POST", "/event", json.dumps({"state": "done"}), token="secret")
    assert list(ss.read_sessions()) == ["unknown"]


def test_http_body_too_big(server):
    # Claimed size only (see test_http_event_needs_password about unread bodies).
    assert request(server, "POST", "/event", "", token="secret",
                   headers={"Content-Length": str(ss.MAX_BODY + 1)})[0] == 400


def test_http_empty_body(server):
    assert request(server, "POST", "/event", "", token="secret",
                   headers={"Content-Length": "0"})[0] == 400


def test_state_files_live_in_state_dir():
    assert ss.STATE_DIR == os.environ["DESK_STATE_DIR"]


# ---- Plan usage ---------------------------------------------------------------------
GOOD_USAGE = {"five_hour": {"used_percentage": 23.5, "resets_at": 1_781_003_600},
              "seven_day": {"used_percentage": 41, "resets_at": 1_781_300_000}}


def test_clean_limits():
    assert ss.clean_limits(GOOD_USAGE) == {
        "five_hour": {"used_percentage": 23.5, "resets_at": 1_781_003_600},
        "seven_day": {"used_percentage": 41.0, "resets_at": 1_781_300_000}}
    assert ss.clean_limits({"five_hour": {"used_percentage": 150, "resets_at": 5.7}}) == \
        {"five_hour": {"used_percentage": 100.0, "resets_at": 5}}
    assert ss.clean_limits({"seven_day": {"used_percentage": -3, "resets_at": 9}})["seven_day"]["used_percentage"] == 0.0
    for bad in (None, [], "x", {}, {"other": GOOD_USAGE["five_hour"]},
                {"five_hour": {"used_percentage": "50", "resets_at": 9}},
                {"five_hour": {"used_percentage": True, "resets_at": 9}},
                {"five_hour": {"used_percentage": float("nan"), "resets_at": 9}},
                {"five_hour": {"used_percentage": 5, "resets_at": 0}},
                {"five_hour": {"used_percentage": 5}}, {"five_hour": 5}):
        assert ss.clean_limits(bad) == {}, bad
    assert set(ss.clean_limits({"five_hour": {"used_percentage": 5}, "seven_day": GOOD_USAGE["seven_day"]})) == {"seven_day"}


def test_apply_and_read_usage():
    assert ss.read_usage() == {}
    ss.apply_usage(ss.clean_limits(GOOD_USAGE), now=1000)
    usage = ss.read_usage()
    assert usage["updated"] == 1000 and usage["limits"]["five_hour"]["used_percentage"] == 23.5
    for junk in ("not json", "[]", '{"limits": 5}'):
        with open(ss.USAGE_FILE, "w") as f:
            f.write(junk)
        assert ss.read_usage() == {}
    assert os.path.dirname(ss.USAGE_FILE) == ss.STATE_DIR


def test_http_usage(server):
    body = json.dumps(GOOD_USAGE)
    assert request(server, "POST", "/usage", body) == (401, {"ok": False})
    assert ss.read_usage() == {}
    assert request(server, "POST", "/usage", body, token="secret") == (200, {"ok": True})
    assert ss.read_usage()["limits"]["seven_day"]["used_percentage"] == 41.0
    assert request(server, "POST", "/usage", json.dumps({"five_hour": 3}), token="secret")[0] == 400
    assert request(server, "POST", "/usage", "nope", token="secret")[0] == 400
    status, data = request(server, "GET", "/status", token="secret")
    assert data["usage"]["limits"]["five_hour"]["resets_at"] == 1_781_003_600
    assert ss.read_sessions() == {}                          # usage never touches the sessions
