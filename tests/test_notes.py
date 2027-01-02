import os
import wave

import pygame
import pytest

import hardware
from support import ScriptedControls, freeze_time, key, keyup, load_app, recorder


class FakeProc:
    """Stands in for an aplay / arecord process."""

    def __init__(self, path):
        self.path, self.code, self.terminated = path, None, False

    def poll(self):
        return self.code

    @property
    def returncode(self):
        return self.code

    def terminate(self):
        self.terminated = True
        if self.code is None:
            self.code = -15

    def wait(self, timeout=None):
        return self.code


def write_wav(path, seconds, loud=0):
    with wave.open(path, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        sample = int(loud).to_bytes(2, "little", signed=True)
        wav.writeframes(sample * 2 * int(16000 * seconds))


@pytest.fixture
def notes():
    return load_app("notes")


@pytest.fixture
def audio(monkeypatch):
    """Fake recording and playing. A recording writes `seconds` of sound when stopped."""
    log = {"played": [], "recorded": [], "stopped": [], "seconds": 2.0, "limits": []}

    def start_recording(path, max_seconds=None):
        log["limits"].append(max_seconds)
        proc = FakeProc(path)
        log["recorded"].append(proc)
        return proc

    def stop_recording(proc):
        log["stopped"].append(proc)
        proc.terminate()
        if log["seconds"] is not None:
            write_wav(proc.path, log["seconds"])

    def play_wav(path):
        proc = FakeProc(path)
        log["played"].append(proc)
        return proc

    monkeypatch.setattr(hardware, "start_recording", start_recording)
    monkeypatch.setattr(hardware, "stop_recording", stop_recording)
    monkeypatch.setattr(hardware, "play_wav", play_wav)
    return log


@pytest.fixture
def app(notes, screen, monkeypatch):
    freeze_time(monkeypatch)
    return notes.NotesApp(screen)


def add_note(notes, stamp, seconds):
    os.makedirs(notes.NOTES_DIR, exist_ok=True)
    path = os.path.join(notes.NOTES_DIR, "note-%s.wav" % stamp)
    write_wav(path, seconds)
    return path


def test_helpers(notes, tmp_path):
    assert notes.length_text(0) == "0:00" and notes.length_text(75.4) == "1:15" and notes.length_text(599.6) == "10:00"
    path = str(tmp_path / "note-20261231-154102.wav")
    write_wav(path, 1.5, loud=16384)
    assert notes.note_time(path).isoformat() == "2026-12-31T15:41:02"
    assert notes.wav_seconds(path) == 1.5
    assert notes.peak_level(path) == 0.5
    broken = tmp_path / "broken.wav"                       # header never finished: judged by size
    broken.write_bytes(b"\0" * 44 + b"\0" * 64000)
    assert notes.wav_seconds(str(broken)) == 1.0
    assert notes.note_time(str(broken)).year >= 2026      # no time in the name: the file's own time
    assert notes.peak_level(str(tmp_path / "missing.wav")) == 0.0
    assert notes.wav_seconds(str(tmp_path / "missing.wav")) == 0.0


def test_hold_yellow_to_record(app, notes, audio, monkeypatch):
    now = 1000.0
    app.act("YELLOW", now)
    assert app.state == "recording" and audio["limits"] == [notes.MAX_SECONDS]
    path = audio["recorded"][0].path
    assert os.path.dirname(path) == notes.NOTES_DIR and os.path.basename(path).startswith("note-")
    app.act("GREEN", now)                                  # nothing else while recording
    app.act("YELLOW", now)                                 # a second press does not start another
    assert len(audio["recorded"]) == 1 and audio["played"] == []
    app.update(now + 1, yellow_held=True)
    assert app.state == "recording"
    app.update(now + 3, yellow_held=False)                 # let go: saved
    assert app.state == "idle" and audio["stopped"] == audio["recorded"]
    assert [n["path"] for n in app.notes] == [path] and app.notes[0]["seconds"] == 2.0
    assert app.message == ("Saved", True)


def test_a_slip_of_the_finger_is_not_kept(app, notes, audio):
    app.act("YELLOW", 1000.0)
    app.update(1000.3, yellow_held=False)
    assert app.notes == [] and os.listdir(notes.NOTES_DIR) == []
    assert app.message[1] is False and "Too short" in app.message[0]


def test_recording_stops_by_itself_and_problems_show(app, notes, audio, monkeypatch):
    app.act("YELLOW", 0.0)
    app.update(notes.MAX_SECONDS, yellow_held=True)        # five minutes: stops and saves
    assert app.state == "idle" and len(app.notes) == 1
    app.act("YELLOW", 1000.0)
    audio["recorded"][-1].code = 1                         # arecord gave up
    app.update(1001.0, yellow_held=True)
    assert app.state == "idle" and "arecord code 1" in app.message[0] and len(app.notes) == 1

    def missing(*args, **kwargs):
        raise FileNotFoundError(2, "No such file", "arecord")
    monkeypatch.setattr(hardware, "start_recording", missing)
    app.act("YELLOW", 2000.0)
    assert app.state == "idle" and app.message == ("Can't record: arecord is not installed", False)


def test_live_level_while_recording(app, notes, audio):
    app.act("YELLOW", 0.0)
    write_wav(app.rec_path, 0.1, loud=-32768)               # arecord writing as it goes
    app.update(0.5, yellow_held=True)
    assert app.level == 1.0
    write_wav(app.rec_path, 0.1, loud=0)
    app.update(0.6, yellow_held=True)
    assert app.level == pytest.approx(0.85)                 # falls gently
    assert app.notes == []                                  # the note being made is not listed yet


def test_play_stop_choose_and_delete(app, notes, audio):
    old = add_note(notes, "20261230-090000", 5)
    new = add_note(notes, "20261231-090000", 3)
    app.scan()
    assert [n["path"] for n in app.notes] == [new, old]     # newest first
    app.act("GREEN", 0)
    assert app.state == "playing" and audio["played"][0].path == new
    app.act("GREEN", 0)                                     # again: stop
    assert app.state == "idle" and audio["played"][0].terminated
    app.act("DOWN", 0)
    app.act("GREEN", 0)
    assert audio["played"][1].path == old
    app.act("UP", 0)                                        # choosing another does not stop it
    app.act("GREEN", 0)                                     # playing another stops the first
    assert audio["played"][1].terminated and audio["played"][2].path == new
    audio["played"][2].code = 0                             # finished by itself
    app.update(1, yellow_held=False)
    assert app.state == "idle" and app.message is None
    app.act("GREEN", 2)
    audio["played"][3].code = 1
    app.update(3, yellow_held=False)
    assert "aplay code 1" in app.message[0]
    app.act("GREEN", 4)
    app.act("RED", 4)                                       # RED stops playing first
    assert app.state == "idle" and os.path.exists(new) and not app.confirm
    app.act("RED", 5)                                       # then asks to delete
    assert app.confirm
    app.act("UP", 5)                                        # nothing else while asking
    app.act("RED", 5)                                       # cancel
    assert not app.confirm and os.path.exists(new)
    app.act("RED", 6)
    app.act("GREEN", 6)                                     # delete
    assert not os.path.exists(new) and [n["path"] for n in app.notes] == [old]
    app.act("RED", 8)
    app.act("GREEN", 8)
    assert app.notes == [] and app.sel == 0
    app.act("RED", 9)                                       # nothing left to delete
    assert not app.confirm


def test_recording_stops_playback(app, notes, audio):
    add_note(notes, "20261231-090000", 3)
    app.scan()
    app.act("GREEN", 0)
    app.act("YELLOW", 0)
    assert audio["played"][0].terminated and app.state == "recording"


def test_touch(app, notes, audio, screen):
    add_note(notes, "20261230-090000", 5)
    add_note(notes, "20261231-090000", 3)
    app.scan()
    app.draw(0)
    rows = [(r, v) for r, (k, v) in app.taps if k == "note"]
    app.tap(rows[1][0].center, 0)                           # tap a note: chosen and playing
    assert app.sel == 1 and app.state == "playing"
    app.tap(rows[1][0].center, 0)                           # again: stops
    assert app.state == "idle"
    app.draw(0)
    delete = [r for r, (k, v) in app.taps if k == "delete"][0]
    app.tap(delete.center, 0)
    assert app.confirm
    app.draw(0)
    cancel = [r for r, (k, v) in app.taps if v == "RED"][0]
    app.tap(cancel.center, 0)
    assert not app.confirm and len(app.notes) == 2
    app.draw(0)
    bar = [r for r, (k, v) in app.taps if k == "record"][0]
    app.tap(bar.center, 10)                                 # tap the bar: records until tapped again
    app.update(12, yellow_held=False)
    assert app.state == "recording" and app.source == "touch"
    app.tap(bar.center, 12)
    assert app.state == "idle" and len(app.notes) == 3
    app.tap((-5, -5), 13)


def test_draws_every_state(app, notes, audio):
    app.draw(0)                                             # empty
    for i in range(7):
        add_note(notes, "2026123%d-0%d0000" % (i % 2, i), 1 + i)
    app.scan()
    app.sel = 6
    app.draw(0)                                             # scrolled
    app.act("GREEN", 0)
    app.draw(1)                                             # playing
    app.act("YELLOW", 2)
    app.draw(3)                                             # recording
    app.update(4, yellow_held=False)
    app.act("RED", 5)
    app.draw(5)                                             # asking to delete
    app.message = ("Something went wrong", False)
    app.draw(5)


def test_main_loop(notes, audio, monkeypatch):
    """YELLOW held on the device records until it is let go; T does the same on a
    laptop; a recording in progress is saved on the way out."""
    acts = recorder(monkeypatch, notes.NotesApp, "act")
    monkeypatch.setattr(notes, "MIN_SECONDS", 0.05)          # a few frames are long enough here

    held_by_frame = [{"YELLOW"}] * 4 + [set()]

    class Held(ScriptedControls):
        def get_events(self):
            self.held = held_by_frame.pop(0) if held_by_frame else set()
            return super().get_events()

    script = [(["YELLOW"], [])] + [([], [])] * 5 + [
        ([], [key(pygame.K_t)]), ([], []), ([], []), ([], []), ([], []), ([], []), ([], []), ([], [keyup(pygame.K_t)]),
        ([], [key(pygame.K_t)]), ([], []), ([], []), ([], []), ([], []), ([], []), ([], []), ([], [key(pygame.K_ESCAPE)]),
    ]
    fake = freeze_time(monkeypatch)
    monkeypatch.setattr(hardware, "Controls", lambda *a, **k: Held(script))
    monkeypatch.setattr(pygame.time, "Clock", lambda: __import__("support").FakePygameClock(fake))
    monkeypatch.setattr(pygame, "quit", lambda: None)
    notes.main()
    assert acts[0][0] == "YELLOW"
    assert len(audio["recorded"]) == 3 and audio["stopped"] == audio["recorded"]
    assert len(os.listdir(notes.NOTES_DIR)) == 3


def test_tap_of_yellow_stops_recording_and_goes_to_claude(notes, audio, monkeypatch):
    """A tap of YELLOW starts a recording for a moment (it is also the talk
    button), so Notes stops it, keeps nothing, and then leaves for Claude."""
    left = []
    monkeypatch.setattr(hardware, "leave_for_claude", lambda: left.append(True))
    made = []

    def controls(*a, **k):
        made.append(k)
        return ScriptedControls([(["YELLOW"], []), (["CLAUDE"], []), ([], [])], held={"YELLOW"})
    fake = freeze_time(monkeypatch)
    monkeypatch.setattr(hardware, "Controls", controls)
    monkeypatch.setattr(pygame.time, "Clock", lambda: __import__("support").FakePygameClock(fake))
    monkeypatch.setattr(pygame, "quit", lambda: None)
    notes.main()
    assert made == [{"claude": False}]
    assert left == [True]
    assert audio["stopped"] == audio["recorded"] and len(audio["recorded"]) == 1
    assert os.listdir(notes.NOTES_DIR) == []                 # too short to keep
