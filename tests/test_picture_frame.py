import os
import random
import time

import pygame
import pytest

import timekeeping as tk
from conftest import PICTURES_DIR
from support import click, freeze_time, key, load_app, recorder, release, run_main


@pytest.fixture
def pf():
    return load_app("picture_frame")


def make_photo(name, size=(64, 48), color=(200, 30, 30)):
    path = os.path.join(PICTURES_DIR, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    surface = pygame.Surface(size)
    surface.fill(color)
    pygame.image.save(surface, path)
    return path


def test_scan_pictures(pf):
    a = make_photo("b.png")
    b = make_photo("a.bmp")
    c = make_photo(os.path.join("sub", "c.png"))
    make_photo(os.path.join(".hidden", "d.png"))
    make_photo(".dot.png")
    for name in ("x.heic", "y.HEIF", "notes.txt"):
        open(os.path.join(PICTURES_DIR, name), "w").close()
    found, skipped = pf.scan_pictures()
    assert found == [b, a, c] and skipped == 2
    assert pf.PICTURES_DIR == PICTURES_DIR


def test_nice_path(pf):
    home = os.path.expanduser("~")
    assert pf.nice_path(os.path.join(home, "desk", "pictures")) == "~" + os.sep + os.path.join("desk", "pictures")
    assert pf.nice_path("/srv/pics") == "/srv/pics"


def test_compose_pygame_fit_and_fill(pf, screen):
    path = make_photo("wide.png", size=(200, 100))
    fit = pf.compose_pygame(path, (100, 100), fill=False)
    assert fit.get_at((50, 50))[:3] == (200, 30, 30)
    assert fit.get_at((50, 5))[:3] == (0, 0, 0)
    fill = pf.compose_pygame(path, (100, 100), fill=True)
    assert fill.get_at((50, 5))[:3] == (200, 30, 30)


def test_compose_raises_on_bad_file(pf, screen):
    path = os.path.join(PICTURES_DIR, "bad.png")
    with open(path, "wb") as f:
        f.write(b"nope")
    with pytest.raises(Exception):
        pf.compose(path, (10, 10), False)


def test_settings_are_loaded_and_checked(pf, screen):
    tk.set_setting("frame", {"interval": 7, "shuffle": "yes", "fade": False, "clock": True, "bogus": 1})
    frame = pf.Frame(screen, 0)
    assert frame.cfg == dict(pf.DEFAULTS, fade=False, clock=True)
    tk.set_setting("frame", "weird")
    assert pf.Frame(screen, 0).cfg == pf.DEFAULTS


def frame_with(pf, screen, n, shuffle=False, **cfg):
    for i in range(n):
        make_photo("p%02d.png" % i)
    tk.set_setting("frame", dict(cfg, shuffle=shuffle))
    return pf.Frame(screen, 0.0)


def test_step_in_order(pf, screen):
    frame = frame_with(pf, screen, 3)
    assert frame.order == [0, 1, 2] and frame.pos == 0
    frame.act("RIGHT", 5)
    assert frame.pos == 1 and frame.next_at == 5 + 30
    frame.act("LEFT", 5)
    frame.act("LEFT", 5)
    assert frame.pos == 2
    assert os.path.basename(frame.current_path()) == "p02.png"


def test_step_needs_two_photos(pf, screen):
    frame = frame_with(pf, screen, 1)
    frame.step(1, 0)
    assert frame.pos == 0


def test_shuffle_never_repeats_across_reshuffle(pf, screen):
    random.seed(4)
    frame = frame_with(pf, screen, 4, shuffle=True)
    for _ in range(40):
        last = frame.order[frame.pos]
        frame.step(1, 0)
        assert frame.order[frame.pos] != last
        assert sorted(frame.order) == [0, 1, 2, 3]


def test_paused_frame_reopens_on_same_photo(pf, screen):
    frame = frame_with(pf, screen, 5, shuffle=True)
    frame.shown_path = frame.photos[3]
    frame.toggle_pause(0)
    assert tk.get_setting("frame")["paused"] is True
    assert tk.get_setting("frame")["last"] == frame.photos[3]
    again = pf.Frame(screen, 0)
    assert again.current_path() == frame.photos[3]
    in_order = frame_with(pf, screen, 5, paused=True, last=frame.photos[2])
    assert in_order.current_path() == frame.photos[2]


def test_act_and_overlay(pf, screen):
    frame = frame_with(pf, screen, 2)
    frame.act("DOWN", 10)
    assert frame.overlay_until == 10 + pf.OVERLAY_SECONDS
    frame.act("DOWN", 11)
    assert frame.overlay_until == 0.0
    frame.act("DOWN", 11)
    frame.act("RED", 11)                        # red hides the controls
    assert frame.overlay_until == 0.0
    frame.act("GREEN", 12)
    assert frame.cfg["paused"] and frame.indicator_until == 14
    frame.act("YELLOW", 12)                     # YELLOW is free: it does nothing here
    assert not frame.settings_open
    frame.act("EDIT", 12)                       # holding HOME opens the settings
    assert frame.settings_open and frame.sel == 0
    frame.act("EDIT", 12)                       # and does nothing inside them
    assert frame.settings_open


def test_settings_panel(pf, screen):
    frame = frame_with(pf, screen, 3)
    frame.act("EDIT", 0)
    frame.act("RIGHT", 0)
    assert frame.cfg["interval"] == 60
    frame.act("LEFT", 0)
    frame.act("LEFT", 0)
    assert frame.cfg["interval"] == 10
    frame.act("DOWN", 0)
    frame.act("GREEN", 0)
    assert frame.cfg["shuffle"] is True
    assert tk.get_setting("frame")["shuffle"] is True
    frame.act("UP", 0)
    frame.act("UP", 0)
    assert frame.sel == 5
    frame.act("RIGHT", 0)                       # the Done row: no change
    frame.act("GREEN", 0)                       # GREEN on Done closes
    assert not frame.settings_open
    frame.act("RED", 0)
    frame.act("RED", 0)
    assert not frame.settings_open


def test_interval_wraps(pf, screen):
    frame = frame_with(pf, screen, 1, interval=3600)
    frame.change("interval")
    assert frame.cfg["interval"] == 5
    frame.change("interval", -1)
    assert frame.cfg["interval"] == 3600


def test_taps_and_swipes(pf, screen):
    frame = frame_with(pf, screen, 3)
    frame.tap((10, 10), 100)                    # nothing there: shows the controls
    assert frame.overlay_until == 100 + pf.OVERLAY_SECONDS
    frame.shown, frame.shown_path = pygame.Surface(frame.size), frame.photos[0]
    frame.draw(100)
    buttons = {value: rect for rect, (kind, value) in frame.taps if kind == "button"}
    assert set(buttons) == {"prev", "play", "next", "settings"}
    frame.tap(buttons["next"].center, 101)
    assert frame.pos == 1 and frame.overlay_until == 101 + pf.OVERLAY_SECONDS
    frame.tap(buttons["prev"].center, 101)
    frame.tap(buttons["play"].center, 101)
    assert frame.pos == 0 and frame.cfg["paused"]
    frame.tap(buttons["settings"].center, 101)
    assert frame.settings_open
    frame.draw(101)
    rows = [(rect, v) for rect, (kind, v) in frame.taps if kind == "row"]
    assert [v for r, v in rows] == [0, 1, 2, 3, 4, 5]
    frame.tap(rows[3][0].center, 102)
    assert frame.cfg["fade"] is False and frame.sel == 3
    frame.swipe(-200, 103)
    assert frame.pos == 0                       # no swiping behind the settings panel
    frame.tap((1, 1), 104)
    assert frame.settings_open
    frame.tap(rows[5][0].center, 104)
    assert not frame.settings_open
    frame.swipe(-200, 105)
    assert frame.pos == 1
    frame.swipe(200, 105)
    assert frame.pos == 0


def wait_until(check, timeout=5):
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_update_loads_and_advances(pf, screen):
    frame = frame_with(pf, screen, 3, interval=5)
    frame.update(0)
    wait_until(lambda: frame.loader.get(frame.current_path(), frame.size, False) is not None)
    frame.update(1)
    assert frame.shown is not None and frame.shown_path == frame.photos[0]
    assert frame.next_at == 6
    frame.update(6)
    assert frame.pos == 1
    wait_until(lambda: frame.loader.get(frame.current_path(), frame.size, False) is not None)
    frame.update(7)
    assert frame.fading is not None and frame.shown_path == frame.photos[1]
    frame.draw(7.4)
    assert frame.fading is not None
    frame.draw(8)
    assert frame.fading is None


def test_unreadable_photo_is_skipped(pf, screen):
    make_photo("a.png")
    bad = os.path.join(PICTURES_DIR, "b.png")
    with open(bad, "wb") as f:
        f.write(b"broken")
    make_photo("c.png")
    tk.set_setting("frame", {"shuffle": False})
    frame = pf.Frame(screen, 0)
    frame.pos = 1
    frame.update(0)
    wait_until(lambda: frame.loader.failed_path(bad, frame.size, False))
    frame.update(1)
    assert bad not in frame.photos and len(frame.photos) == 2
    assert os.path.basename(frame.current_path()) == "c.png"
    frame.rescan(100)
    assert bad not in frame.photos                 # remembered until the file changes
    os.utime(bad, (12345, 12345))
    frame.rescan(200)
    assert bad in frame.photos


def test_rescan_picks_up_new_photos(pf, screen):
    frame = frame_with(pf, screen, 1)
    make_photo("zz.png")
    frame.update(30)
    assert len(frame.photos) == 1
    frame.update(61)
    assert len(frame.photos) == 2


def test_empty_folder(pf, screen):
    frame = pf.Frame(screen, 0)
    frame.update(0)
    frame.draw(0)
    assert frame.shown is None and frame.photos == []


def test_main_loop(pf, monkeypatch, screen):
    for i in range(3):
        make_photo("p%d.png" % i)
    acts = recorder(monkeypatch, pf.Frame, "act")
    taps = recorder(monkeypatch, pf.Frame, "tap")
    swipes = recorder(monkeypatch, pf.Frame, "swipe")
    w = screen.get_width()
    script = [
        (["RIGHT", "DOWN"], []),
        ([], [key(pygame.K_LEFT), key(pygame.K_RETURN), key(pygame.K_SPACE), key(pygame.K_BACKSPACE)]),
        ([], [key(pygame.K_e), key(pygame.K_ESCAPE), key(pygame.K_e), key(pygame.K_DOWN)]),   # ESC closes settings
        ([], [key(pygame.K_ESCAPE)]),
        ([], [click((500, 300)), release((500 - w // 5, 310))]),
        ([], [click((500, 300)), release((510, 310))]),
        ([], [click((500, 300)), release((560, 300))]),          # neither a tap nor a swipe
        ([], [release((500, 300))]),
        ([], [click((600, 300))]),                                # a finger held still...
    ] + [([], [])] * 30 + [
        ([], [release((605, 300)), key(pygame.K_ESCAPE)]),        # ...opens the settings, and its lift is no tap
        ([], [key(pygame.K_ESCAPE)]),
    ]
    fake = freeze_time(monkeypatch)
    made, clock = run_main(monkeypatch, pf, script, fake_time=fake)
    names = [a[0] for a in acts]
    assert names == ["RIGHT", "DOWN", "LEFT", "GREEN", "GREEN", "RED", "EDIT", "EDIT", "DOWN", "EDIT"]
    assert [s[0] for s in swipes] == [-(w // 5)]
    assert [t[0] for t in taps] == [(500, 300)]                 # a tap counts where the finger went down
    assert made[0].closed
    assert tk.get_setting("frame") is not None          # saved on the way out
