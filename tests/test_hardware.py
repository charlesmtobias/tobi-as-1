"""hardware.Controls with a pretend GPIO library.

These pin down the rules in CLAUDE.md: the pins are polled (no gpiozero
callbacks), a button already held when Controls() starts is not a press, and
double-tapping HOME ends the process.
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
    assert set(hardware.PINS) == {"UP", "DOWN", "LEFT", "RIGHT", "HOME", "GREEN", "RED", "YELLOW"}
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
    assert controls.is_down("GREEN") is False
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
    FakePin.pins = {hardware.PINS["GREEN"]: True}
    controls = make(gpio)
    settle()
    assert controls.is_down("GREEN")
    assert controls.get_events() == []
    press("GREEN", False)
    settle()
    press("GREEN")
    settle()
    assert controls.get_events() == ["GREEN"]


def test_callbacks_run_and_a_bad_one_does_not_stop_polling(gpio, capsys):
    controls = make(gpio)
    seen = []

    def bad():
        raise ValueError("boom")
    controls.on("RED", bad)
    controls.on("RED", lambda: seen.append("RED"))
    press("RED")
    settle()
    press("RED", False)
    settle()
    press("RED")
    settle()
    assert seen == ["RED", "RED"]
    assert controls.get_events() == ["RED", "RED"]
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


def tap(name):
    press(name)
    settle(0.05)
    press(name, False)
    settle(0.05)


def test_double_tapping_home_goes_home(gpio, monkeypatch):
    exits, stopped = fake_exit(monkeypatch)
    controls = make(gpio)
    tap("HOME")
    assert exits == []                              # one tap does nothing
    press("HOME")
    assert stopped.wait(2.0)
    assert exits == [0]
    assert controls.get_events() == []              # the app never saw HOME
    assert hardware.HOME_BUTTON == "HOME" and hardware.HOME_DOUBLE_TAP_SECONDS == 0.4


def test_two_slow_taps_do_not_go_home(gpio, monkeypatch):
    exits, _ = fake_exit(monkeypatch)
    monkeypatch.setattr(hardware, "HOME_DOUBLE_TAP_SECONDS", 0.15)
    controls = make(gpio)
    tap("HOME")
    settle(0.3)
    tap("HOME")
    assert exits == []
    press("HOME")                                   # but a quick one after the second does
    settle()
    assert exits == [0]
    assert controls.is_down("HOME")                 # is_down still shows it


def test_holding_home_or_other_buttons_does_not_go_home(gpio, monkeypatch):
    exits, _ = fake_exit(monkeypatch)
    controls = make(gpio)
    press("HOME")
    settle(0.3)
    press("GREEN")
    press("RED")
    settle(0.2)
    assert exits == []
    assert controls.get_events() == ["GREEN", "RED"]  # other buttons arrive at once


def test_holding_home_reports_edit(gpio, monkeypatch):
    exits, _ = fake_exit(monkeypatch)
    monkeypatch.setattr(hardware, "EDIT_HOLD_SECONDS", 0.3)
    controls = make(gpio)
    press("HOME")
    settle(0.15)
    assert controls.get_events() == []               # not yet
    settle(0.3)
    assert controls.get_events() == ["EDIT"]         # while it is still held
    settle(0.4)
    assert controls.get_events() == []               # once per hold
    press("HOME", False)
    settle(0.05)
    tap("HOME")                                      # the hold was not the first half of a double-tap
    assert exits == []
    press("HOME")                                    # a real double-tap still goes home
    settle()
    assert exits == [0]


def test_edit_hold_is_not_reported_for_home_held_at_start(gpio, monkeypatch):
    monkeypatch.setattr(hardware, "EDIT_HOLD_SECONDS", 0.1)
    FakePin.pins = {hardware.PINS["HOME"]: True}    # still held from leaving the last app
    controls = make(gpio)
    settle(0.3)
    assert controls.get_events() == []


def test_launcher_controls_report_edit_too(gpio, monkeypatch):
    monkeypatch.setattr(hardware, "EDIT_HOLD_SECONDS", 0.1)
    controls = make(gpio, home=False)
    press("HOME")
    settle(0.3)
    assert controls.get_events() == ["HOME", "EDIT"]


def test_edit_hold_lasts_0_8_seconds():
    assert hardware.EDIT == "EDIT" and hardware.EDIT_HOLD_SECONDS == 0.8
    assert hardware.PYGAME_KEYMAP["EDIT"] == "K_e"


def test_home_held_at_start_is_not_a_tap(gpio, monkeypatch):
    exits, _ = fake_exit(monkeypatch)
    FakePin.pins = {hardware.PINS["HOME"]: True}    # still held from leaving the last app
    controls = make(gpio)
    settle()
    press("HOME", False)
    settle(0.05)
    press("HOME")                                   # the first real tap
    settle()
    assert exits == [] and controls.get_events() == []


def test_launcher_controls_report_home_and_never_exit(gpio, monkeypatch):
    exits, _ = fake_exit(monkeypatch)
    controls = make(gpio, home=False)
    tap("HOME")
    tap("HOME")
    assert exits == []
    assert controls.get_events() == ["HOME", "HOME"]


def test_close_releases_pins_and_factory(gpio):
    controls = hardware.Controls()
    devices = list(FakePin.live.values())
    controls.close()
    assert all(d.closed for d in devices)
    assert gpio.factory.closed
    assert gpio.device.pin_factory is None
    assert controls.is_down("GREEN") is False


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
            return ["UP", "DOWN", "LEFT", "RIGHT", "HOME", "GREEN", "RED", "YELLOW"]
    pygame.event.clear()
    hardware.post_pygame_events(Fake())
    keys = [e.key for e in pygame.event.get(pygame.KEYDOWN)]
    assert keys == [pygame.K_UP, pygame.K_DOWN, pygame.K_LEFT, pygame.K_RIGHT, pygame.K_HOME,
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
