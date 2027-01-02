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
    # The Chime button (T on a laptop) turns it off before "working" and "done" arrive.
    script[15] = ([], [key(pygame.K_t)])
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


def test_status_limit_rows(status, monkeypatch):
    fake = freeze_time(monkeypatch)                    # 1_781_000_000 is a Tuesday, 5:13 AM at UTC-5
    now = fake.now
    monkeypatch.setattr(status.tk, "use_24h", lambda: False)
    assert status.limit_rows(None, now) == [] and status.limit_rows({}, now) == []
    usage = {"limits": {"seven_day": {"used_percentage": 82.6, "resets_at": now + 3 * 86400},
                        "five_hour": {"used_percentage": 37.4, "resets_at": now + 3600}}}
    assert status.limit_rows(usage, now) == [
        ("5-hour limit", 37.4, "37%  \u00b7  resets 6:13 AM"),
        ("Weekly limit", 82.6, "83%  \u00b7  resets Fri 5:13 AM")]
    usage["limits"]["five_hour"]["resets_at"] = now                   # the window has reset
    assert status.limit_rows(usage, now)[0] == ("5-hour limit", None, "reset; updates when Claude Code is next used")
    monkeypatch.setattr(status.tk, "use_24h", lambda: True)
    assert status.reset_text(now + 20 * 3600, now) == "resets Wed 01:13"


def test_status_old_usage_says_how_old(status, monkeypatch):
    fake = freeze_time(monkeypatch)
    now = fake.now
    monkeypatch.setattr(status.tk, "use_24h", lambda: False)
    usage = {"limits": {"five_hour": {"used_percentage": 16, "resets_at": now + 3600}}, "updated": now - 1800}
    assert status.usage_age(usage, now) is None                        # half an hour: still fresh
    assert status.limit_rows(usage, now)[0][2] == "16%  \u00b7  resets 6:13 AM"
    usage["updated"] = now - 2 * 3600 - 600
    assert status.usage_age(usage, now) == 2 * 3600 + 600
    assert status.limit_rows(usage, now)[0][2] == "16% as of 2 h ago  \u00b7  resets 6:13 AM"
    assert status.short_age(45 * 60) == "45 min" and status.short_age(3 * 86400) == "3 days"
    assert status.usage_age({"limits": {}}, now) is None


def test_status_level_color(status):
    import theme
    deeper = tuple((o + r) // 2 for o, r in zip(theme.ORANGE, theme.RED))
    assert [status.level_color(p) for p in (0, 69.9, 70, 89, 90, 100)] == \
        [theme.ORANGE, theme.ORANGE, deeper, deeper, theme.RED, theme.RED]


def test_status_main_reads_usage(status, monkeypatch):
    fake = freeze_time(monkeypatch)
    usage = {"limits": {"five_hour": {"used_percentage": 5, "resets_at": fake.now + 60}}, "updated": fake.now}
    monkeypatch.setattr(status_server, "read_usage", lambda: usage)
    seen = []
    monkeypatch.setattr(status, "render", lambda screen, fonts, sessions, chime, now, u=None, *rest: seen.append(u))
    run_main(monkeypatch, status, [([], [])] * 3, fake_time=fake)
    assert seen and seen[0] is usage


def test_status_grid_helpers(status, screen):
    assert [status.grid_layout(n) for n in (1, 2, 3, 4, 5, 6)] == [(1, 1), (2, 1), (3, 1), (2, 2), (3, 2), (3, 2)]
    font = status.make_fonts(screen.get_height())["mid"]
    assert status.fit(font, "short", 1000) == "short"
    cut = status.fit(font, "a-very-long-project-name-indeed", 120)
    assert cut.endswith("...") and font.size(cut)[0] <= 120


def test_status_grid_for_several_sessions(status, screen, monkeypatch):
    drawn = []
    real = status.session_grid
    monkeypatch.setattr(status, "session_grid", lambda s, f, items, now, area: (drawn.append(items), real(s, f, items, now, area)))
    fonts = status.make_fonts(screen.get_height())
    one = {"a": {"state": "working", "project": "p", "since": 0}}
    status.render(screen, fonts, one, True, 10)
    assert drawn == []                                            # one session: the big band
    many = {str(i): {"state": ("idle", "done", "working", "needs_you")[i % 4], "project": "p%d" % i, "since": i}
            for i in range(9)}
    status.render(screen, fonts, many, True, 100)
    assert [s["state"] for s in drawn[0][:3]] == ["needs_you", "needs_you", "working"]   # most urgent first
    assert len(drawn[0]) == 9


def test_status_permission_card(status, screen):
    fonts = status.make_fonts(screen.get_height())
    request = {"id": "r1", "tool": "Bash", "project": "desk", "detail": "x" * 400, "asked": 0, "expires": 30}
    taps = status.render(screen, fonts, {}, True, 5, None, request)
    assert [value for _, value in taps] == ["GREEN", "RED"]
    assert [v for _, v in status.render(screen, fonts, {}, True, 5, None, None, "Allowed Bash")] == ["CHIME"]
    status.render(screen, fonts, {}, True, 5, None, {"id": "r2"})            # sparse: still draws


def test_status_answers_with_green_red_and_touch(status, monkeypatch):
    """GREEN, RED, the keyboard, and the card's buttons answer the oldest request."""
    fake = freeze_time(monkeypatch)
    waiting = [{"id": "r%d" % i, "tool": "Bash", "asked": fake.now + i, "expires": fake.now + 60} for i in range(5)]
    answers = []

    def answer(rid, choice):
        answers.append((rid, choice))
        waiting[:] = [r for r in waiting if r["id"] != rid]
        return rid != "r3"                                    # r3 was already answered elsewhere
    monkeypatch.setattr(status_server, "read_permissions", lambda: list(waiting))
    monkeypatch.setattr(status_server, "answer_permission", answer)
    notes = []
    real_render = status.render

    def render(*args):
        notes.append(args[7])
        return real_render(*args)
    monkeypatch.setattr(status, "render", render)
    script = [([], []), (["GREEN"], []), ([], []), (["RED"], []), ([], []), ([], [key(pygame.K_SPACE)]), ([], [])]
    run_main(monkeypatch, status, script + [([], [])] * 8, fake_time=fake)
    assert answers == [("r0", "allow"), ("r1", "deny"), ("r2", "allow")]
    assert "Allowed Bash" in notes and "Denied Bash" in notes
    # Touch: tap Allow on the card, then the next one is too late.
    from support import click, release
    screen = pygame.display.get_surface()
    w, h = screen.get_size()
    deny_center = (int(w * 0.95 - w * 0.03 - w * 0.11), int(h * 0.90 - h * 0.03 - h * 0.045))
    taps = [([], []), ([], [click(deny_center)]), ([], [release(deny_center)]), ([], [])]
    run_main(monkeypatch, status, taps + [([], [])] * 5, fake_time=fake)
    assert answers[3] == ("r3", "deny")
    assert any(n and n.startswith("Too late") for n in notes)
    run_main(monkeypatch, status, [(["GREEN"], [])] * 3, fake_time=fake)
    assert answers[4] == ("r4", "allow")
    run_main(monkeypatch, status, [(["GREEN"], [])] * 3, fake_time=fake)  # none left: nothing happens
    assert len(answers) == 5


def test_status_joystick_click_never_allows(status, monkeypatch):
    """Only GREEN allows: a stray click of the joystick's center must not run a
    command on the owner's computer."""
    fake = freeze_time(monkeypatch)
    waiting = [{"id": "r0", "tool": "Bash", "asked": fake.now, "expires": fake.now + 60}]
    answers = []
    monkeypatch.setattr(status_server, "read_permissions", lambda: list(waiting))
    monkeypatch.setattr(status_server, "answer_permission", lambda rid, choice: answers.append(choice) or True)
    made, _ = run_main(monkeypatch, status, [([], []), (["SELECT"], []), (["CLAUDE"], []), ([], [])] + [([], [])] * 3,
                       fake_time=fake)
    assert answers == []
    assert made[0].kwargs == {"claude": False}


# ---- Hello -------------------------------------------------------------------------
def test_hello_main_loop(monkeypatch):
    hello = load_app("hello")
    script = [(["GREEN", "UP"], []), ([], [pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=(3, 4), button=1)]),
              ([], [key(pygame.K_ESCAPE)])]
    made, clock = run_main(monkeypatch, hello, script, held={"RED"})
    assert made[0].closed
    assert set(clock.ticks) == {30}


class FakeSound:
    """Stands in for an aplay / arecord process."""

    def __init__(self, path, code=None):
        self.path, self.code, self.terminated = path, code, False

    def poll(self):
        return self.code

    @property
    def returncode(self):
        return self.code

    def finish(self, code=0):
        self.code = code

    def terminate(self):
        self.terminated = True
        if self.code is None:
            self.code = -15

    def wait(self, timeout=None):
        return self.code


def write_wav(path, samples, channels=2):
    with wave.open(path, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"".join(int(v).to_bytes(2, "little", signed=True) for v in samples))


@pytest.fixture
def sound_hw(monkeypatch):
    """Fake play_wav / start_recording / stop_recording. A recording "hears"
    the samples in sound_hw.heard."""
    log = {"played": [], "recorded": [], "stopped": [], "heard": [0, 9830, -16384, 100]}

    def play_wav(path):
        proc = FakeSound(path)
        log["played"].append(proc)
        return proc

    def start_recording(path):
        proc = FakeSound(path)
        log["recorded"].append(proc)
        return proc

    def stop_recording(proc):
        log["stopped"].append(proc)
        proc.terminate()
        if log["heard"] is not None:
            write_wav(proc.path, log["heard"])

    monkeypatch.setattr(hardware, "play_wav", play_wav)
    monkeypatch.setattr(hardware, "start_recording", start_recording)
    monkeypatch.setattr(hardware, "stop_recording", stop_recording)
    return log


def test_hello_chime(tmp_path):
    hello = load_app("hello")
    chime = hello.make_chime(str(tmp_path / "chime.wav"))
    with wave.open(chime) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (2, 2, 22050)
        assert 0.5 < wav.getnframes() / 22050 < 0.7


def test_hello_layout_matches_the_device():
    hello = load_app("hello")
    w, h = 1280, 720
    layout = hello.control_layout(w, h)
    margin = int(w * 0.05)
    left, r = layout["LEFT"]
    assert left[0] - r == margin                                    # the joystick starts at the left margin
    (yellow, _), (green, _), (red, big) = layout["YELLOW"], layout["GREEN"], layout["RED"]
    assert yellow[0] == w // 2                                      # yellow in the middle
    assert red[0] + big == w - margin                               # red ends at the right margin
    assert yellow[0] < green[0] < red[0]
    assert layout["SELECT"][0][1] == yellow[1] == green[1] == red[1]


def test_hello_speaker_test(sound_hw):
    hello = load_app("hello")
    sound = hello.SoundTest()
    assert sound.speaker_label() == "Test speaker"
    sound.test_speaker()
    assert sound.state == "speaker" and sound.speaker_label() == "Playing..."
    assert sound_hw["played"][0].path == sound.chime and os.path.isfile(sound.chime)
    sound.update(100)
    assert sound.state == "speaker"                          # still playing
    sound_hw["played"][0].finish(0)
    sound.update(100)
    assert sound.state == "idle" and sound.error is None
    sound.test_speaker()
    sound_hw["played"][1].finish(1)
    sound.update(100)
    assert sound.error == "Speaker: aplay failed (code 1). Check AUDIO_CARD in hardware.py"
    sound.test_speaker()                                    # trying again clears the error
    assert sound.error is None
    sound.test_speaker()                                    # and cuts a playing chime short
    assert sound_hw["played"][2].terminated and not sound_hw["played"][3].terminated
    folder = sound.folder
    sound.close()
    assert sound_hw["played"][3].terminated and not os.path.exists(folder)


def test_hello_mic_test_records_then_plays_back(sound_hw):
    hello = load_app("hello")
    sound = hello.SoundTest()
    assert sound.mic_label(100) == "Test mic"
    sound.test_mic(100)
    assert sound.state == "recording"
    assert [sound.mic_label(t) for t in (100, 100.5, 101.2, 102.9)] == \
        ["Recording 3", "Recording 3", "Recording 2", "Recording 1"]
    sound.test_speaker()                                    # ignored while recording
    sound.test_mic(101)
    assert sound_hw["played"] == [] and len(sound_hw["recorded"]) == 1
    sound.update(102.9)
    assert sound.state == "recording"
    sound.update(100 + hello.MIC_SECONDS)                   # stops by itself and plays it back
    assert sound.state == "playback" and sound.mic_label(104) == "Playing back..."
    assert sound_hw["stopped"] == sound_hw["recorded"]
    assert sound_hw["played"][0].path == sound.recording
    sound_hw["played"][0].finish(0)
    sound.update(104)
    assert sound.state == "idle" and sound.error is None and sound.mic_label(104) == "Test mic"
    sound.test_mic(200)                                     # recording again while playing back stops it
    sound.update(200 + hello.MIC_SECONDS)
    sound.test_mic(300)
    assert sound_hw["played"][-1].terminated
    recorder = sound_hw["recorded"][-1]
    sound.close()                                           # leaving mid-recording stops the recorder
    assert sound_hw["stopped"][-1] is recorder


def test_hello_mic_problems(sound_hw):
    hello = load_app("hello")
    sound = hello.SoundTest()
    sound.test_mic(200)
    sound_hw["recorded"][-1].finish(1)                      # arecord gave up by itself
    sound.update(201)
    assert sound.state == "idle"
    assert sound.error == "Mic: arecord failed (code 1). Check AUDIO_CARD in hardware.py"
    sound_hw["heard"] = None                                # arecord wrote no file
    sound.test_mic(300)
    assert sound.error is None
    sound.update(300 + hello.MIC_SECONDS)
    assert sound.error == "Mic: nothing recorded. Check AUDIO_CARD in hardware.py"
    assert sound_hw["played"] == []
    sound.close()


def test_hello_without_audio_tools(monkeypatch):
    hello = load_app("hello")

    def missing(path):
        raise FileNotFoundError(2, "No such file or directory", "aplay")
    monkeypatch.setattr(hardware, "play_wav", missing)
    sound = hello.SoundTest()
    sound.test_speaker()
    assert sound.state == "idle" and sound.error == "Speaker: aplay is not installed"
    monkeypatch.setattr(hardware, "start_recording", missing)
    sound.test_mic(0)
    assert sound.state == "idle" and sound.error == "Mic: aplay is not installed"
    sound.close()


def test_hello_sound_tests_are_touch_only(monkeypatch, sound_hw):
    """The buttons only light up the controls: GREEN, YELLOW, and the keyboard never
    set off a sound test. The two on-screen buttons do."""
    hello = load_app("hello")
    w, h = 960, 540
    gap = int(w * 0.03)
    speaker = (w // 2 - gap // 2 - 10, int(h * 0.93) - 10)
    mic = (w // 2 + gap // 2 + 10, int(h * 0.93) - 10)
    click = lambda pos: pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=1)
    script = [(["GREEN", "YELLOW", "RED", "UP"], [key(pygame.K_RETURN), key(pygame.K_t), key(pygame.K_SPACE)]),
              ([], [])]
    fake = freeze_time(monkeypatch)
    run_main(monkeypatch, hello, script, held={"YELLOW", "GREEN"}, fake_time=fake)
    assert sound_hw["played"] == [] and sound_hw["recorded"] == []
    script = [([], [click(speaker)]), ([], []), ([], [click(mic)])] + [([], [])] * 5
    run_main(monkeypatch, hello, script, fake_time=fake)
    assert [p.path.endswith("chime.wav") for p in sound_hw["played"]] == [True]
    assert len(sound_hw["recorded"]) == 1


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
            return name == "GREEN"
    keys = {k: False for k in asteroids.KEY_FOR.values()}
    keys[pygame.K_LEFT] = True
    assert asteroids.held(C(), keys, "GREEN") and asteroids.held(C(), keys, "LEFT")
    assert not asteroids.held(C(), keys, "RIGHT")
