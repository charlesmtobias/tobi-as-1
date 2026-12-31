"""Status, Hello, and the Asteroids helpers."""

import json
import os
import wave

import pygame
import pytest

import hardware
import status_server
from support import freeze_time, key, load_app, run_main


# ---- Status ---------------------------------------------------------------------
@pytest.fixture
def status():
    return load_app("status")


def test_summarize(status):
    assert status.summarize({}) == ("idle", None, [])
    sessions = {
        "a": {"state": "done", "since": 5},
        "b": {"state": "working", "since": 1},
        "c": {"state": "working", "since": 9},
        "d": {"state": "ended"},
        "e": {"state": "needs_you", "since": 0},
    }
    state, top, others = status.summarize(sessions)
    assert state == "needs_you" and top is sessions["e"]
    assert others == [sessions["c"], sessions["b"], sessions["a"]]


@pytest.mark.parametrize("state,seconds,text", [
    ("done", 30, "30 sec ago"), ("working", 125, "for 2 min"), ("needs_you", 3725, "for 1 h 2 min"),
    ("idle", 50, ""), ("working", -3, "for 0 sec"),
])
def test_phrase(status, state, seconds, text):
    assert status.phrase(state, seconds) == text


def test_demo_sessions_cycle(status):
    states = [status.summarize(status.demo_sessions(t))[0] for t in (0, 4, 8, 12, 16)]
    assert states == ["working", "needs_you", "done", "idle", "working"]


def test_make_tone(status, tmp_path):
    path = status.make_tone(str(tmp_path / "t.wav"), [(440, 0.1), (0, 0.05)])
    with wave.open(path) as w:
        assert w.getnchannels() == 2 and w.getnframes() == 2205 + 1102


def test_render_all_states(status, screen):
    fonts = status.make_fonts(screen.get_height())
    for t in (0, 4, 8, 12):
        status.render(screen, fonts, status.demo_sessions(t), True, t)
    many = {str(i): {"state": "done", "since": 0, "project": "p%d" % i} for i in range(6)}
    status.render(screen, fonts, many, False, 10)


def test_status_main_loop_chimes(status, monkeypatch):
    played = []
    monkeypatch.setattr(hardware, "play_wav", played.append)
    fake = freeze_time(monkeypatch)
    status_server.apply_event("s", "proj", "working", now=fake.now)

    def later(state):
        return lambda: status_server.apply_event("s", "proj", state, now=fake.now)
    steps = {3: later("needs_you"), 10: later("done"), 18: later("working"), 26: later("done")}
    frames = []
    for i in range(34):
        frames.append(([], []))
    script = list(frames)
    # TALK on frame 15 turns the chime off before "working" and "done" arrive.
    script[15] = (["TALK"], [])
    script[33] = ([], [key(pygame.K_t), key(pygame.K_ESCAPE)])

    real_get = pygame.event.get
    count = [0]

    def get(*a, **k):
        count[0] += 1
        if count[0] in steps:
            steps[count[0]]()
        return real_get(*a, **k)
    monkeypatch.setattr(pygame.event, "get", get)
    made, clock = run_main(monkeypatch, status, script, fake_time=fake)
    names = [os.path.basename(p) for p in played]
    assert names == ["needs.wav", "done.wav"]
    assert set(clock.ticks) == {10}
    assert made[0].closed


# ---- Hello -------------------------------------------------------------------------
def test_hello_main_loop(monkeypatch):
    hello = load_app("hello")
    script = [(["A", "UP"], []), ([], [pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(3, 4), button=1)]),
              ([], [key(pygame.K_ESCAPE)])]
    made, clock = run_main(monkeypatch, hello, script, held={"B"})
    assert made[0].closed
    assert set(clock.ticks) == {30}


# ---- Asteroids -----------------------------------------------------------------------
@pytest.fixture
def asteroids():
    return load_app("asteroids")


def test_wrapped_distance(asteroids):
    assert asteroids.wdist2(0, 0, 3, 4, 100, 100) == 25
    assert asteroids.wdist2(2, 2, 98, 97, 100, 100) == 16 + 25


def test_high_score(asteroids, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(asteroids, "STATE_DIR", str(tmp_path))
    monkeypatch.setattr(asteroids, "SCORE_FILE", str(tmp_path / "asteroids.json"))
    assert asteroids.load_high_score() == 0
    assert asteroids.save_high_score(1234) is True
    assert asteroids.load_high_score() == 1234
    (tmp_path / "asteroids.json").write_text(json.dumps({"high_score": -1}))
    assert asteroids.load_high_score() == 0
    assert "ignoring" in capsys.readouterr().out


def test_held(asteroids):
    class C:
        def is_down(self, name):
            return name == "A"
    keys = {k: False for k in asteroids.KEY_FOR.values()}
    keys[pygame.K_LEFT] = True
    assert asteroids.held(C(), keys, "A") and asteroids.held(C(), keys, "LEFT")
    assert not asteroids.held(C(), keys, "RIGHT")
