"""hardware.Controls with a pretend GPIO library.

These pin down the rules in CLAUDE.md: the pins are polled (no gpiozero
callbacks), a button already held when Controls() starts is not a press, and
holding SELECT (the home button) ends the process.
"""

import sys
import threading
import time
import types

import pygame
import pytest

import hardware


class FakePin:
    """Stands in for gpiozero.InputDevice. is_active is True while pressed."""

    pins = {}
    fail_claims = 0

    def __init__(self, pin, pull_up=False):
        if FakePin.fail_claims:
            FakePin.fail_claims -= 1
            raise RuntimeError("pin busy")
        assert pull_up is True
        self.pin = pin
        self.is_active = FakePin.pins.get(pin, False)
        self.closed = False
        FakePin.live[pin] = self

    def close(self):
        self.closed = True


class FakeFactory:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


@pytest.fixture
def gpio(monkeypatch):
    FakePin.pins = {}
    FakePin.live = {}
    FakePin.fail_claims = 0
    factory = FakeFactory()
    device = types.SimpleNamespace(pin_factory=factory)
    monkeypatch.setitem(sys.modules, "gpiozero", types.SimpleNamespace(Device=device, InputDevice=FakePin))
    monkeypatch.setattr(hardware, "HAVE_GPIO", True)
    monkeypatch.setattr(hardware, "InputDevice", FakePin, raising=False)
    made = []
    yield types.SimpleNamespace(made=made, factory=factory, device=device)
    for c in made:
        c.close()


def press(name, down=True):
    FakePin.live[hardware.PINS[name]].is_active = down


def settle(seconds=0.12):
    time.sleep(seconds)


def make(gpio, **kwargs):
    controls = hardware.Controls(**kwargs)
    gpio.made.append(controls)
    return controls


def test_pin_table():
    assert set(hardware.PINS) == {"UP", "DOWN", "LEFT", "RIGHT", "SELECT", "A", "B", "TALK"}
    pins = list(hardware.PINS.values())
    assert len(set(pins)) == len(pins)
    assert not set(pins) & hardware.RESERVED_PINS
    assert not set(pins) & hardware.DAMAGED_PINS
    assert hardware.RESERVED_PINS == {2, 3, 18, 19, 20, 21}
    assert hardware.DAMAGED_PINS == {26}


def test_no_gpio_means_silent_controls(monkeypatch, capsys):
    monkeypatch.setattr(hardware, "HAVE_GPIO", False)
    controls = hardware.Controls()
    assert "controls disabled" in capsys.readouterr().out
    assert controls.get_events() == []
    assert controls.is_down("A") is False
    controls.close()


def test_press_is_reported_once(gpio):
    controls = make(gpio)
    assert set(FakePin.live) == set(hardware.PINS.values())
    press("UP")
    settle()
    assert controls.is_down("UP")
    assert controls.get_events() == ["UP"]
    assert controls.get_events() == []
    press("UP", False)
    settle()
    assert not controls.is_down("UP")
    assert controls.get_events() == []


def test_button_held_at_start_is_not_a_press(gpio):
    FakePin.pins = {hardware.PINS["A"]: True}
    controls = make(gpio)
    settle()
    assert controls.is_down("A")
    assert controls.get_events() == []
    press("A", False)
    settle()
    press("A")
    settle()
    assert controls.get_events() == ["A"]


def test_callbacks_run_and_a_bad_one_does_not_stop_polling(gpio, capsys):
    controls = make(gpio)
    seen = []

    def bad():
        raise ValueError("boom")
    controls.on("B", bad)
    controls.on("B", lambda: seen.append("B"))
    press("B")
    settle()
    press("B", False)
    settle()
    press("B")
    settle()
    assert seen == ["B", "B"]
    assert controls.get_events() == ["B", "B"]
    assert "boom" in capsys.readouterr().err


def test_no_gpiozero_callbacks_are_used():
    import glob
    import os
    import re
    root = os.path.dirname(hardware.__file__)
    for path in glob.glob(os.path.join(root, "*.py")) + glob.glob(os.path.join(root, "apps", "*", "*.py")):
        source = open(path, encoding="utf-8").read()
        assert not re.search(r"\.when_\w+\s*=", source), path
        assert not re.search(r"\bButton\(", source), path


def fake_exit(monkeypatch):
    exits = []
    stopped = threading.Event()

    def exit_(code):
        exits.append(code)
        stopped.set()
    monkeypatch.setattr(hardware.os, "_exit", exit_)
    return exits, stopped


def test_holding_select_goes_home(gpio, monkeypatch):
    exits, stopped = fake_exit(monkeypatch)
    monkeypatch.setattr(hardware, "HOME_SECONDS", 0.1)
    controls = make(gpio)
    press("SELECT")
    settle(0.05)
    assert controls.is_down("SELECT")
    assert stopped.wait(2.0)
    assert exits == [0]
    assert controls.get_events() == []              # the app never saw a SELECT press


def test_a_short_select_is_a_press_when_let_go(gpio, monkeypatch):
    exits, _ = fake_exit(monkeypatch)
    controls = make(gpio)                           # the real 1.5 seconds
    seen = []
    controls.on("SELECT", lambda: seen.append("cb"))
    press("SELECT")
    settle(0.3)
    assert controls.get_events() == [] and seen == []    # not yet: it may become a hold
    press("SELECT", False)
    settle()
    assert controls.get_events() == ["SELECT"] and seen == ["cb"]
    assert exits == []
    assert hardware.HOME_BUTTON == "SELECT" and hardware.HOME_SECONDS == 1.5


def test_other_buttons_and_a_plus_b_no_longer_go_home(gpio, monkeypatch):
    exits, _ = fake_exit(monkeypatch)
    monkeypatch.setattr(hardware, "HOME_SECONDS", 0.05)
    controls = make(gpio)
    press("A")
    press("B")
    settle(0.3)
    assert exits == []
    assert controls.get_events() == ["A", "B"]      # and they arrive at once, as before


def test_select_held_at_start_neither_presses_nor_goes_home(gpio, monkeypatch):
    exits, _ = fake_exit(monkeypatch)
    monkeypatch.setattr(hardware, "HOME_SECONDS", 0.05)
    FakePin.pins = {hardware.PINS["SELECT"]: True}  # still held from leaving the last app
    controls = make(gpio)
    settle(0.3)
    press("SELECT", False)
    settle()
    assert exits == [] and controls.get_events() == []


def test_launcher_controls_have_no_home_button(gpio, monkeypatch):
    exits, _ = fake_exit(monkeypatch)
    monkeypatch.setattr(hardware, "HOME_SECONDS", 0.02)
    controls = make(gpio, exit_combo=False)
    press("SELECT")
    settle(0.2)
    assert exits == []
    assert controls.get_events() == ["SELECT"]      # the launcher gets SELECT at once


def test_close_releases_pins_and_factory(gpio):
    controls = hardware.Controls()
    devices = list(FakePin.live.values())
    controls.close()
    assert all(d.closed for d in devices)
    assert gpio.factory.closed
    assert gpio.device.pin_factory is None
    assert controls.is_down("A") is False


def test_claim_retries_while_pins_are_busy(gpio, monkeypatch):
    monkeypatch.setattr(hardware.time, "sleep", lambda s: None)
    FakePin.fail_claims = 3
    controls = make(gpio)
    assert len(FakePin.live) == len(hardware.PINS)


def test_claim_gives_up_eventually(gpio, monkeypatch):
    monkeypatch.setattr(hardware.time, "sleep", lambda s: None)
    FakePin.fail_claims = 100
    with pytest.raises(RuntimeError):
        hardware.Controls()


def test_post_pygame_events():
    class Fake:
        def get_events(self):
            return ["UP", "DOWN", "LEFT", "RIGHT", "SELECT", "A", "B", "TALK"]
    pygame.event.clear()
    hardware.post_pygame_events(Fake())
    keys = [e.key for e in pygame.event.get(pygame.KEYDOWN)]
    assert keys == [pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT, pygame.K_RETURN,
                    pygame.K_SPACE, pygame.K_LCTRL, pygame.K_t]


def test_open_screen_windowed(screen):
    assert screen.get_size() == (960, 540)


def test_audio_commands(monkeypatch):
    calls = []
    monkeypatch.setattr(hardware.subprocess, "Popen", lambda cmd: calls.append(cmd) or cmd)
    hardware.play_wav("/tmp/x.wav")
    hardware.start_recording("/tmp/r.wav")
    monkeypatch.setattr(hardware, "AUDIO_CARD", "hw:1,0")
    hardware.play_wav("/tmp/x.wav")
    assert calls == [
        ["aplay", "-q", "/tmp/x.wav"],
        ["arecord", "-q", "-f", "S16_LE", "-r", "16000", "-c", "2", "/tmp/r.wav"],
        ["aplay", "-q", "-D", "hw:1,0", "/tmp/x.wav"],
    ]


def test_stop_recording():
    class Proc:
        log = []

        def terminate(self):
            self.log.append("terminate")

        def wait(self, timeout):
            self.log.append(("wait", timeout))
    proc = Proc()
    hardware.stop_recording(proc)
    assert proc.log == ["terminate", ("wait", 2)]


# BCM GPIO number -> physical pin on the Pi's 40-pin header.
HEADER = {2: 3, 3: 5, 4: 7, 5: 29, 6: 31, 7: 26, 8: 24, 9: 21, 10: 19, 11: 23, 12: 32, 13: 33,
          14: 8, 15: 10, 16: 36, 17: 11, 18: 12, 19: 35, 20: 38, 21: 40, 22: 15, 23: 16, 24: 18,
          25: 22, 26: 37, 27: 13}


def test_wiring_docs_match_the_pins():
    """The wiring table in CLAUDE.md and the comments in hardware.py must agree
    with PINS, so a re-wire cannot leave the documentation behind."""
    import os
    import re
    root = os.path.dirname(hardware.__file__)
    table = {}
    for line in open(os.path.join(root, "CLAUDE.md"), encoding="utf-8"):
        match = re.match(r"\|\s*([A-Z]+)\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|", line)
        if match:
            table[match.group(1)] = (int(match.group(2)), int(match.group(3)))
    assert table == {name: (pin, HEADER[pin]) for name, pin in hardware.PINS.items()}
    source = open(hardware.__file__, encoding="utf-8").read()
    for name, pin in hardware.PINS.items():
        line = re.search(r'"%s":\s*%d,\s*# physical pin (\d+)' % (name, pin), source)
        assert line and int(line.group(1)) == HEADER[pin], name
