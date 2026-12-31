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


# ---- permission requests --------------------------------------------------------------
def test_permission_request_lifecycle():
    rid = ss.open_permission("s1", "proj", "Bash", "ls", 30, now=100)
    waiting = ss.read_permissions(now=101)
    assert [r["id"] for r in waiting] == [rid] and waiting[0]["tool"] == "Bash" and waiting[0]["expires"] == 130
    assert ss.permission_answer(rid, now=101) is None               # still open
    assert ss.answer_request(rid, "maybe", now=102) is False
    assert ss.answer_request(rid, "allow", now=102) is True
    assert ss.answer_request(rid, "deny", now=102) is False         # answered once only
    assert ss.read_permissions(now=102) == []
    assert ss.permission_answer(rid, now=103) == "allow"
    assert ss.permission_answer(rid, now=103) == "gone"             # handed over once
    assert ss.permission_answer("nope", now=103) == "gone"


def test_permission_requests_time_out_and_are_withdrawn():
    old = ss.open_permission("s1", "", "Bash", "", 10, now=0)
    assert ss.read_permissions(now=10) == [] and ss.permission_answer(old, now=10) == "gone"
    assert ss.answer_request(old, "allow", now=11) is False
    a = ss.open_permission("s1", "", "Edit", "", 9999, now=20)      # capped at five minutes
    b = ss.open_permission("s2", "", "Write", "", 30, now=21)
    assert ss.read_permissions(now=22)[0]["expires"] == 20 + ss.MAX_PERMISSION_SECONDS
    ss.apply_event("s1", "", "needs_you", now=23)                   # still waiting: kept
    assert len(ss.read_permissions(now=23)) == 2
    ss.apply_event("s1", "", "working", now=24)                     # answered on the computer
    assert [r["id"] for r in ss.read_permissions(now=24)] == [b]
    assert ss.permission_answer(a, now=24) == "gone"
    ss.withdraw_permissions(rid=b, now=25)
    assert ss.read_permissions(now=25) == []
    ss.open_permission("s3", "", "Bash", "", 30, now=1000)          # closed ones are forgotten later
    assert set(ss._read_requests()) != {old, a, b} and old not in ss._read_requests()


def test_permissions_damaged_file():
    with open(ss.PERMISSION_FILE, "w") as f:
        f.write("[1]")
    assert ss.read_permissions() == []


def test_http_permission_round_trip(server, monkeypatch):
    body = json.dumps({"session": "s", "project": "p", "tool": "Bash", "detail": "rm -rf build", "seconds": 30})
    assert request(server, "POST", "/permission", body)[0] == 401
    status, data = request(server, "POST", "/permission", body, token="secret")
    rid = data["id"]
    assert status == 200 and ss.read_permissions()[0]["detail"] == "rm -rf build"
    assert request(server, "GET", "/permission/" + rid) == (401, {"ok": False})
    assert request(server, "GET", "/permission/" + rid, token="secret") == (200, {"answer": None})
    monkeypatch.setattr(ss, "PORT", server)
    assert ss.answer_permission(rid, "deny") is True                 # how the Claude app answers
    assert ss.answer_permission(rid, "allow") is False               # too late
    assert request(server, "GET", "/permission/" + rid, token="secret") == (200, {"answer": "deny"})
    assert request(server, "POST", "/permission", json.dumps({"seconds": "soon"}), token="secret")[0] == 400
    assert request(server, "POST", "/permission", "[1]", token="secret")[0] == 400
    assert request(server, "POST", "/permission/zz/answer", json.dumps({"answer": "allow"}))[0] == 404


def test_http_permission_cancel_and_only_the_device_answers(server, monkeypatch):
    rid = ss.open_permission("s", "", "Bash", "", 30)
    monkeypatch.setattr(ss, "LOCAL_ADDRESSES", ())                   # as if asked from elsewhere
    answer = json.dumps({"answer": "allow"})
    assert request(server, "POST", "/permission/%s/answer" % rid, answer, token="secret")[0] == 403
    assert ss.permission_answer(rid) is None
    assert request(server, "POST", "/permission/%s/cancel" % rid, "{}")[0] == 401
    assert request(server, "POST", "/permission/%s/cancel" % rid, "{}", token="secret")[0] == 200
    assert ss.read_permissions() == []
    monkeypatch.setattr(ss, "PORT", 9)                                 # nothing listening
    assert ss.answer_permission(rid, "allow") is False
