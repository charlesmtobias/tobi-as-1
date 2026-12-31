"""The quick panel: swipe down from the top for volume, brightness, and Wi-Fi."""

import pygame
import pytest

import hardware
import quickpanel
import timekeeping as tk


@pytest.fixture
def panel(monkeypatch):
    pygame.font.init()
    screen = pygame.Surface((1280, 720))        # not the display, which other tests share
    monkeypatch.setattr(hardware, "SIMULATE", True)
    monkeypatch.setattr(hardware, "_simulated", {"volume": 0.5, "brightness": 1.0})
    monkeypatch.setattr(hardware, "play_wav", lambda path: None)
    monkeypatch.setattr(quickpanel.QuickPanel, "_find_network", lambda self: setattr(self, "network", "HomeNet"))
    return quickpanel.QuickPanel(screen)


def down(pos):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos)


def move(pos):
    return pygame.event.Event(pygame.MOUSEMOTION, buttons=(1, 0, 0), pos=pos, rel=(0, 0))


def up(pos):
    return pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=pos)


def swipe_open(panel):
    assert not panel.event(down((640, 5)), 0)
    assert not panel.event(move((640, 120)), 0)     # the app still sees the slide
    assert panel.open
    assert panel.event(up((640, 120)), 0)            # but not the lift
    panel.draw(1.0)


def test_swipe_from_the_top_opens_it(panel):
    swipe_open(panel)
    assert panel.values == {"volume": 0.5, "brightness": 1.0}


def test_swipe_lower_down_does_not(panel):
    panel.event(down((640, 300)), 0)
    panel.event(move((640, 500)), 0)
    assert not panel.open


def test_it_takes_every_press_while_open(panel):
    assert not panel.act("GREEN", 0)                 # closed: the app gets it
    swipe_open(panel)
    assert panel.act("RIGHT", 0)
    assert panel.values["volume"] == 0.6 and tk.get_setting("volume") == 0.6
    assert hardware.read_volume() == 0.6
    panel.act("DOWN", 0)
    for _ in range(12):
        panel.act("LEFT", 0)
    assert panel.values["brightness"] == 0.1         # never too dark to see
    assert tk.get_setting("brightness") == 0.1
    panel.act("RED", 0)
    assert not panel.open


def test_drag_a_slider(panel):
    swipe_open(panel)
    bar = panel.rects["volume"]
    panel.event(down((bar.x + bar.width // 4, bar.centery)), 0)
    panel.event(move((bar.x, bar.centery)), 0)
    panel.event(up((bar.x, bar.centery)), 0)
    assert panel.values["volume"] == 0.0 and panel.open


def test_wifi_button_asks_for_the_settings(panel):
    swipe_open(panel)
    row = panel.rects["row_wifi"]
    panel.event(down(row.center), 0)
    panel.event(up(row.center), 0)
    assert not panel.open and panel.take_request() == "wifi"
    assert panel.take_request() is None
    swipe_open(panel)
    panel.act("UP", 0)                               # wraps round to Wi-Fi
    panel.act("GREEN", 0)
    assert panel.take_request() == "wifi"


def test_tap_below_or_swipe_up_closes(panel):
    swipe_open(panel)
    panel.event(down((640, 700)), 0)
    panel.event(up((640, 700)), 0)
    assert not panel.open
    swipe_open(panel)
    row = panel.rects["row_wifi"]
    panel.event(down((200, row.bottom)), 0)
    panel.event(move((200, row.bottom - 200)), 0)
    assert not panel.open


def test_no_volume_control(panel, monkeypatch):
    monkeypatch.setattr(hardware, "read_volume", lambda: None)
    swipe_open(panel)
    panel.act("RIGHT", 0)
    assert panel.values["volume"] is None and "volume" not in panel.rects


def test_tick_sound_is_a_wav():
    import wave
    with wave.open(quickpanel.tick_sound()) as sound:
        assert sound.getnframes() > 0


def test_hardware_volume_with_amixer(monkeypatch):
    monkeypatch.setattr(hardware, "SIMULATE", False)
    calls = []

    class Done:
        returncode = 0
        stdout = "  Front Left: Playback 100 [62%] [-10dB]\n  Front Right: Playback 100 [58%]\n"

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return Done()
    monkeypatch.setattr(hardware.subprocess, "run", fake_run)
    assert hardware.read_volume() == 0.6
    assert hardware.write_volume(1.4) is None
    assert calls[-1][-2:] == ["Speaker", "100%"] and "wm8960soundcard" in calls[-1]
    Done.returncode = 1
    assert hardware.write_volume(0.5) == "Could not change the volume"


def test_ui_run_uses_the_apps_screen(monkeypatch):
    """On the Pi's SDL, get_surface() swaps the window surface and the app's own
    screen then fails every blit. ui.run must use the screen it is given."""
    import ui

    def forbidden():
        raise AssertionError("ui.run must not call pygame.display.get_surface()")
    monkeypatch.setattr(pygame.display, "get_surface", forbidden)
    monkeypatch.setattr(pygame.display, "flip", lambda: None)
    pygame.font.init()
    screen = pygame.Surface((1280, 720))

    class NoButtons:
        def get_events(self):
            return []
    frames = []
    ui.run(NoButtons(), lambda name, now: None, lambda event, now: None,
           lambda now: frames.append(now), fps=1000, done=lambda: len(frames) >= 2, screen=screen)
    assert len(frames) == 2
