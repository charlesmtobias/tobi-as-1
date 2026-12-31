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
    script[15] = (["YELLOW"], [])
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


def test_status_level_color(status):
    import theme
    assert [status.level_color(p) for p in (0, 69.9, 70, 89, 90, 100)] == \
        [theme.ACCENT, theme.ACCENT, theme.ORANGE, theme.ORANGE, theme.RED, theme.RED]


def test_status_main_reads_usage(status, monkeypatch):
    fake = freeze_time(monkeypatch)
    usage = {"limits": {"five_hour": {"used_percentage": 5, "resets_at": fake.now + 60}}, "updated": fake.now}
    monkeypatch.setattr(status_server, "read_usage", lambda: usage)
    seen = []
    monkeypatch.setattr(status, "render", lambda screen, fonts, sessions, chime, now, u=None: seen.append(u))
    run_main(monkeypatch, status, [([], [])] * 3, fake_time=fake)
    assert seen and seen[0] is usage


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


def test_hello_chime_and_peak_level(tmp_path):
    hello = load_app("hello")
    chime = hello.make_chime(str(tmp_path / "chime.wav"))
    with wave.open(chime) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (2, 2, 22050)
        assert 0.5 < wav.getnframes() / 22050 < 0.7
    assert 0.45 < hello.peak_level(chime) < 0.5
    silent = str(tmp_path / "silent.wav")
    write_wav(silent, [0] * 100)
    assert hello.peak_level(silent) == 0.0
    write_wav(silent, [])
    assert hello.peak_level(silent) == 0.0
    loud = str(tmp_path / "loud.wav")
    write_wav(loud, [5, -32768, 3])
    assert hello.peak_level(loud) == 1.0
    unfinished = tmp_path / "unfinished.wav"                # header never filled in, odd byte at the end
    unfinished.write_bytes(b"RIFF\0\0\0\0WAVEfmt " + bytes(20) + b"data\0\0\0\0" + (16384).to_bytes(2, "little") + b"\1")
    assert hello.peak_level(str(unfinished)) == pytest.approx(0.5, abs=0.01)
    (tmp_path / "junk.wav").write_bytes(b"not a recording")
    with pytest.raises(ValueError):
        hello.peak_level(str(tmp_path / "junk.wav"))


def test_hello_speaker_test(sound_hw):
    hello = load_app("hello")
    sound = hello.SoundTest()
    sound.test_speaker()
    assert sound.state == "speaker"
    assert sound_hw["played"][0].path == sound.chime and os.path.isfile(sound.chime)
    sound.update(100)
    assert sound.state == "speaker"                          # still playing
    sound_hw["played"][0].finish(0)
    sound.update(100)
    assert sound.state == "idle" and sound.status(100) == ("Speaker: done. Did you hear a chime?", "ok")
    sound.test_speaker()
    sound_hw["played"][1].finish(1)
    sound.update(100)
    assert sound.status(100) == ("Speaker: aplay failed (code 1). Check AUDIO_CARD in hardware.py", "bad")
    sound.test_speaker()                                    # pressing again cuts the chime short and restarts
    sound.test_speaker()
    assert sound_hw["played"][2].terminated and not sound_hw["played"][3].terminated
    folder = sound.folder
    sound.close()
    assert sound_hw["played"][3].terminated and not os.path.exists(folder)


def test_hello_mic_test(sound_hw):
    hello = load_app("hello")
    sound = hello.SoundTest()
    sound.start_recording(100, "YELLOW")
    assert sound.state == "recording" and sound.held_by == "YELLOW"
    assert sound.status(102.25) == ("Mic: recording... 2.2 s (let go to hear it)", None)
    sound.test_speaker()                                    # ignored while recording
    assert sound_hw["played"] == []
    sound.start_recording(101, "touch")                     # already recording
    assert len(sound_hw["recorded"]) == 1
    sound.stop_recording(103)
    assert sound.state == "playback" and sound.held_by is None
    assert sound_hw["played"][0].path == sound.recording
    assert sound.status(103) == ("Mic: loudest sound 50%. Playing it back...", None)
    sound_hw["played"][0].finish(0)
    sound.update(104)
    assert sound.status(104) == ("Mic: loudest sound 50%. Did you hear yourself?", "ok")
    sound.close()


def test_hello_mic_problems(sound_hw):
    hello = load_app("hello")
    sound = hello.SoundTest()
    sound.start_recording(100, "key")
    sound.stop_recording(100.3)
    assert sound.state == "idle" and sound_hw["played"] == []
    assert sound.status(101) == ("Mic: hold it a little longer, then let go", None)

    sound.start_recording(200, "key")
    sound_hw["recorded"][-1].finish(1)                      # arecord gave up by itself
    sound.update(201)
    assert sound.state == "idle" and sound.held_by is None
    assert sound.status(201) == ("Mic: arecord failed (code 1). Check AUDIO_CARD in hardware.py", "bad")

    sound_hw["heard"] = None                                # arecord wrote no file
    sound.start_recording(300, "key")
    sound.stop_recording(302)
    assert sound.status(302) == ("Mic: nothing recorded. Check AUDIO_CARD in hardware.py", "bad")

    sound_hw["heard"] = [0, 100]
    sound.start_recording(400, "key")
    sound.update(400 + hello.MAX_RECORD_SECONDS)            # stops by itself after the limit
    assert sound.state == "playback" and sound_hw["stopped"][-1] is sound_hw["recorded"][-1]

    sound.start_recording(500, "key")                       # recording while playing back stops the playback
    assert sound_hw["played"][-1].terminated and sound.state == "recording"
    recorder = sound_hw["recorded"][-1]
    sound.close()                                           # leaving mid-recording stops the recorder
    assert sound_hw["stopped"][-1] is recorder


def test_hello_without_audio_tools(monkeypatch):
    hello = load_app("hello")

    def missing(path):
        raise FileNotFoundError(2, "No such file or directory", "aplay")
    monkeypatch.setattr(hardware, "play_wav", missing)
    sound = hello.SoundTest()
    sound.test_speaker()
    assert sound.state == "idle" and sound.status(0) == ("Speaker: aplay is not installed", "bad")
    monkeypatch.setattr(hardware, "start_recording", lambda path: missing(path))
    sound.start_recording(0, "YELLOW")
    assert sound.state == "idle" and sound.held_by is None
    sound.close()


def test_hello_main_loop_sound(monkeypatch, sound_hw):
    """SELECT, ENTER and the speaker button play the chime; TALK, T and the record
    button record while held."""
    hello = load_app("hello")
    w, h = 960, 540
    speaker = (int(w * 0.50) + 10, int(h * 0.05) + 10)
    record = (int(w * 0.735) + 10, int(h * 0.05) + 10)
    click = lambda pos: pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=1)
    lift = lambda pos: pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=1)
    keyup = lambda k: pygame.event.Event(pygame.KEYUP, key=k)
    script = [(["GREEN"], []), ([], [key(pygame.K_RETURN)]), ([], [click(speaker)]),
              ([], [key(pygame.K_t)])] + [([], [])] * 20 + [([], [keyup(pygame.K_t)])] + \
             [([], [click(record)])] + [([], [])] * 20 + [([], [lift(record)])]
    fake = freeze_time(monkeypatch)
    run_main(monkeypatch, hello, script, fake_time=fake)
    assert [p.path.endswith("chime.wav") for p in sound_hw["played"]] == [True, True, True, False, False]
    assert len(sound_hw["recorded"]) == len(sound_hw["stopped"]) == 2

    # TALK: recording starts on the press and stops when it is no longer held.
    from support import ScriptedControls
    held_by_frame = [{"YELLOW"}] * 20 + [set()]

    class Talk(ScriptedControls):
        def get_events(self):
            self.held = held_by_frame.pop(0) if held_by_frame else set()
            return super().get_events()
    sound_hw["played"].clear(), sound_hw["recorded"].clear(), sound_hw["stopped"].clear()
    monkeypatch.setattr(hardware, "Controls", lambda **kw: Talk([(["YELLOW"], [])] + [([], [])] * 22))
    monkeypatch.setattr(pygame.time, "Clock", lambda: __import__("support").FakePygameClock(fake))
    monkeypatch.setattr(pygame, "quit", lambda: None)
    hello.main()
    assert len(sound_hw["recorded"]) == len(sound_hw["stopped"]) == 1
    assert sound_hw["played"][0].path.endswith("recording.wav")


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
