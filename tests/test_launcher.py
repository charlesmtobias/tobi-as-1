import os
import re
import sys
import textwrap

import pygame
import pytest

import launcher
import status_server
import theme
import timekeeping as tk
from support import APPS, click, freeze_time, key, release, run_main, FakeTime


# ---- finding apps -------------------------------------------------------------
def test_real_apps_are_found_with_their_names_and_icons():
    found = [(a["name"], a["glyph"], os.path.basename(a["dir"])) for a in launcher.discover_apps()]
    assert found == [
        ("Hello World", "globe", "hello"),
        ("Claude", "claude", "status"),
        ("Asteroids", "asteroids", "asteroids"),
        ("Picture Frame", "photos", "picture_frame"),
        ("Clock", "clock", "clock"),
        ("Settings", "settings", "settings"),
        ("Notes", "notes", "notes"),
    ]


def test_every_app_declares_name_at_the_top():
    """The launcher reads NAME (and ICON, ICON_COLOR) with a regex from the first
    4000 characters, without importing the app."""
    for folder in sorted(os.listdir(APPS)):
        path = os.path.join(APPS, folder, "app.py")
        if os.path.isfile(path):
            head = open(path, encoding="utf-8").read(4000)
            assert re.search(r'^NAME\s*=\s*["\'](.+?)["\']', head, re.MULTILINE), path


def write_app(folder, text):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "app.py"), "w", encoding="utf-8") as f:
        f.write(textwrap.dedent(text))
    return os.path.join(folder, "app.py")


def test_read_meta(tmp_path):
    path = write_app(tmp_path / "x", '''
        """doc"""
        NAME = "My Game"
        ICON = "game"
        ICON_COLOR = "#FF9500"
    ''')
    assert launcher._read_meta(path, "x") == ("My Game", "game", (255, 149, 0))
    path = write_app(tmp_path / "y", "NAME = 'Plain'\nICON_COLOR = '00ff10'\n")
    assert launcher._read_meta(path, "y") == ("Plain", "letter", (0, 255, 16))


def test_read_meta_defaults(tmp_path):
    path = write_app(tmp_path / "my_cool-app", "print('no name')\n")
    name, glyph, color = launcher._read_meta(path, "my_cool-app")
    assert (name, glyph) == ("My Cool App", "letter")
    assert color == theme.PALETTE[sum(ord(c) for c in name) % len(theme.PALETTE)]
    assert launcher._read_meta(str(tmp_path / "missing.py"), "gone")[0] == "Gone"


def test_read_meta_builtin_icons(tmp_path):
    path = write_app(tmp_path / "clock", "NAME = 'Clock'\n")
    assert launcher._read_meta(path, "clock") == ("Clock", "clock", theme.RED)
    path = write_app(tmp_path / "clock2", "NAME = 'Clock'\nICON = 'notes'\n")
    assert launcher._read_meta(path, "clock")[1] == "notes"
    path = write_app(tmp_path / "x", "x = 1\n  NAME = 'Indented'\n")
    assert launcher._read_meta(path, "x")[0] == "X"          # must start the line


def test_discover_apps_with_icon_picture(tmp_path, monkeypatch):
    write_app(tmp_path / "b_app", "NAME = 'B'\n")
    write_app(tmp_path / "a_app", "NAME = 'A'\n")
    os.makedirs(tmp_path / "not_an_app")
    (tmp_path / "a_app" / "icon.png").write_bytes(b"")
    monkeypatch.setattr(launcher, "APPS_DIR", str(tmp_path))
    apps = launcher.discover_apps()
    assert [a["name"] for a in apps] == ["A", "B"]
    assert apps[0]["image"] == os.path.join(str(tmp_path), "a_app", "icon.png")
    assert apps[1]["image"] is None
    monkeypatch.setattr(launcher, "APPS_DIR", str(tmp_path / "nowhere"))
    assert launcher.discover_apps() == []


# ---- moving around the grid ------------------------------------------------------
L, R, U, D = pygame.K_LEFT, pygame.K_RIGHT, pygame.K_UP, pygame.K_DOWN


@pytest.mark.parametrize("sel,k,count,expected", [
    (0, L, 6, 5), (5, R, 6, 0), (2, R, 6, 3),
    (0, D, 6, 0), (2, D, 14, 8), (8, D, 14, 2), (11, D, 14, 5), (4, D, 3, 0),
    (8, U, 14, 2), (2, U, 14, 8), (5, U, 14, 11), (1, U, 14, 13), (3, U, 8, 3),
    (3, pygame.K_a, 6, 3), (4, L, 0, 0),
])
def test_move(sel, k, count, expected):
    assert launcher.move(sel, k, count) == expected


def test_fit():
    font = theme.font(20)
    assert launcher.fit("Hi", font, 500) == "Hi"
    short = launcher.fit("A very long application name", font, 80)
    assert short.endswith("...") and font.size(short)[0] <= 80
    assert launcher.fit("Long", font, 1) == "..."


# ---- running apps ------------------------------------------------------------------
def test_run_app_success_error_and_code(tmp_path):
    ok = write_app(tmp_path / "ok", """
        import os, hardware, sys
        assert os.path.basename(os.getcwd()) == "ok"
        sys.stderr.write("just a warning\\n")
    """)
    ticks = []
    assert launcher.run_app({"path": ok, "dir": os.path.dirname(ok)}, tick=lambda: ticks.append(1)) is None
    assert ticks
    bad = write_app(tmp_path / "bad", "raise ValueError('it broke')\n")
    assert launcher.run_app({"path": bad, "dir": os.path.dirname(bad)}) == "ValueError: it broke"
    code = write_app(tmp_path / "code", "import sys\nsys.exit(3)\n")
    assert launcher.run_app({"path": code, "dir": os.path.dirname(code)}) == "exited with code 3"


def test_apply_saved_brightness(tmp_path, monkeypatch):
    light = tmp_path / "panel"
    light.mkdir()
    (light / "max_brightness").write_text("200\n")
    (light / "brightness").write_text("200")
    import glob
    monkeypatch.setattr(glob, "glob", lambda pattern: [str(light)])
    monkeypatch.setattr(launcher.hardware, "SIMULATE", False)
    monkeypatch.setattr(launcher.hardware, "write_volume", lambda value: None)
    launcher.apply_saved_brightness()                       # nothing saved: unchanged
    assert (light / "brightness").read_text() == "200"
    tk.set_setting("brightness", 0.5)
    launcher.apply_saved_brightness()
    assert (light / "brightness").read_text() == "100"
    tk.set_setting("brightness", 0.01)
    launcher.apply_saved_brightness()
    assert (light / "brightness").read_text() == "20"
    tk.set_setting("brightness", "bright")
    launcher.apply_saved_brightness()
    assert (light / "brightness").read_text() == "20"


# ---- the home screen ---------------------------------------------------------------
def test_claude_state_priority(screen, monkeypatch):
    fake = freeze_time(monkeypatch)
    home = launcher.Home(screen)
    assert home.claude_state() == "idle"
    status_server.apply_event("a", "p", "done", now=fake.now)
    status_server.apply_event("b", "p", "working", now=fake.now)
    fake.advance(1)
    assert home.claude_state() == "working"
    status_server.apply_event("c", "p", "needs_you", now=fake.now)
    assert home.claude_state() == "working"                 # read at most twice a second
    fake.advance(1)
    assert home.claude_state() == "needs_you"


def test_alarm_rings_and_is_dismissed(screen, monkeypatch):
    fake = freeze_time(monkeypatch)
    rings = []
    monkeypatch.setattr(tk, "play_alarm", lambda: rings.append(fake.now))
    clock = tk.load_clock()
    tk.cd_start(clock["timer"], fake.now - 1000)
    tk.save_clock(clock)
    home = launcher.Home(screen)
    home.update_clock()
    assert home.alarm == "timer" and len(rings) == 1
    fake.advance(1)
    home.update_clock()
    assert len(rings) == 1
    fake.advance(3)
    home.update_clock()
    assert len(rings) == 2
    home.dismiss_alarm()
    assert home.alarm is None
    assert tk.cd_state(tk.load_clock()["timer"], fake.now) == "idle"


def test_layout_and_taps(screen, monkeypatch):
    freeze_time(monkeypatch)
    home = launcher.Home(screen)
    L = home.layout()
    assert (L["cols"], L["rows"], L["per_page"], L["tile"]) == (6, 2, 12, 108)
    home.draw()
    indexes = [index for rect, index in home.taps]
    clock_index = home.clock_app_index()
    assert indexes == [("clock", clock_index)] + list(range(len(home.apps)))
    assert set(home.centers) == set(range(len(home.apps)))


# ---- the main loop -----------------------------------------------------------------
@pytest.fixture
def launched(monkeypatch):
    calls = []
    errors = {}

    def fake_run_app(app, tick=None, page=None):
        calls.append(app["name"] if page is None else (app["name"], page))
        if tick:
            tick()
        return errors.get(app["name"])
    monkeypatch.setattr(launcher, "run_app", fake_run_app)
    monkeypatch.setattr(launcher, "apply_saved_brightness", lambda: None)
    return calls, errors


def test_main_keys_launch_and_escape(monkeypatch, launched):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    script = [([], [key(pygame.K_RIGHT)]), ([], [key(pygame.K_RETURN)])]
    made, clock = run_main(monkeypatch, launcher, script, fake_time=fake,
                           controls_list=[[([], [key(pygame.K_ESCAPE)])]])
    assert calls == ["Claude"]
    assert made[0].kwargs == {"home": False, "claude": False}
    assert made[0].closed                       # handed over before the app ran
    assert len(made) == 2 and made[1].kwargs == {"home": False, "claude": False}
    assert made[1].closed                       # closed on the way out
    assert set(clock.ticks) == {15}


def test_main_yellow_tap_opens_claude(monkeypatch, launched):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    script = [([], [key(pygame.K_c)])]             # a tap of YELLOW arrives as C
    run_main(monkeypatch, launcher, script, fake_time=fake,
             controls_list=[[([], [key(pygame.K_ESCAPE)])]])
    assert calls == ["Claude"]


def test_main_app_asking_for_claude_opens_it_next(monkeypatch, launched):
    calls, errors = launched
    errors["Clock"] = launcher.OPEN_CLAUDE         # the Clock was left with a tap of YELLOW
    fake = freeze_time(monkeypatch)
    apps = launcher.discover_apps()
    clock = [a["name"] for a in apps].index("Clock")
    script = [([], [key(pygame.K_RIGHT)] * clock), ([], [key(pygame.K_RETURN)])]
    run_main(monkeypatch, launcher, script, fake_time=fake,
             controls_list=[[([], [])], [([], [key(pygame.K_ESCAPE)])]])
    assert calls == ["Clock", "Claude"]            # straight on, without a stop at home


def test_main_controls_launch(monkeypatch, launched):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    script = [(["DOWN"], []), (["LEFT"], []), (["GREEN"], [])]
    run_main(monkeypatch, launcher, script, fake_time=fake)
    assert calls == ["Settings"]


def test_main_select_launch_and_error_message(monkeypatch, launched):
    calls, errors = launched
    errors["Hello World"] = "ValueError: boom"
    fake = freeze_time(monkeypatch)
    seen = {}
    real_draw = launcher.Home.draw

    def spy(self):
        seen["message"] = self.message
        real_draw(self)
    monkeypatch.setattr(launcher.Home, "draw", spy)
    run_main(monkeypatch, launcher, [(["HOME"], [])], fake_time=fake, controls_list=[[([], [])]])
    assert calls == []                                      # HOME does nothing at home
    run_main(monkeypatch, launcher, [(["GREEN"], [])], fake_time=fake, controls_list=[[([], [])]])
    assert calls == ["Hello World"]
    assert seen["message"][0] == "Hello World: ValueError: boom"


def test_main_ignores_presses_just_after_an_app(monkeypatch, launched):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    after = [(["GREEN"], [])] + [([], [])] * 9 + [(["GREEN"], [])]      # 10 frames at 15 fps is 0.67 s
    run_main(monkeypatch, launcher, [(["GREEN"], [])], fake_time=fake, controls_list=[after])
    assert calls == ["Hello World", "Hello World"]


def test_main_ignores_presses_within_half_a_second(monkeypatch, launched):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    after = [(["GREEN"], [])] + [([], [])] * 5 + [(["GREEN"], [])]       # 6 frames: 0.4 s
    run_main(monkeypatch, launcher, [(["GREEN"], [])], fake_time=fake, controls_list=[after])
    assert calls == ["Hello World"]


def test_main_tap_launches(monkeypatch, launched, screen):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    home = launcher.Home(screen)
    home.draw()
    rect = [r for r, i in home.taps if i == 4][0]
    run_main(monkeypatch, launcher, [([], []), ([], [click(rect.center)])], fake_time=fake)
    assert calls == []                                      # the touch alone opens nothing
    run_main(monkeypatch, launcher, [([], []), ([], [click(rect.center)]), ([], [release(rect.center)])],
             fake_time=fake)
    assert calls == ["Clock"]                            # it opens when the finger lifts
    right_click = [([], []), ([], [click(rect.center, button=3), release(rect.center, button=3)])]
    calls.clear()
    run_main(monkeypatch, launcher, right_click, fake_time=fake)
    assert calls == []


def test_main_tap_must_lift_on_the_same_icon(monkeypatch, launched, screen):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    home = launcher.Home(screen)
    home.draw()
    clock = [r for r, i in home.taps if i == 4][0]
    other = [r for r, i in home.taps if i == 3][0]
    slid = [([], []), ([], [click(clock.center)]), ([], [release(other.center)])]
    run_main(monkeypatch, launcher, slid, fake_time=fake)
    assert calls == []
    lifted_only = [([], []), ([], [release(clock.center)])]   # e.g. a finger lifted after an app closed
    run_main(monkeypatch, launcher, lifted_only, fake_time=fake)
    assert calls == []


def test_launcher_keeps_its_window_when_an_app_takes_focus():
    assert os.environ.get("SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS") == "0"


def test_main_tap_on_clock_opens_clock(monkeypatch, launched, screen):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    home = launcher.Home(screen)
    home.draw()
    rect = home.taps[0][0]
    run_main(monkeypatch, launcher, [([], []), ([], [click(rect.center), release(rect.center)])],
             fake_time=fake)
    assert calls == ["Clock"]


def test_main_alarm_swallows_presses(monkeypatch, launched):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    monkeypatch.setattr(tk, "play_alarm", lambda: None)
    clock = tk.load_clock()
    tk.cd_start(clock["timer"], fake.now - 1000)
    tk.save_clock(clock)
    script = [([], []), ([], [key(pygame.K_RIGHT)]), ([], [key(pygame.K_RETURN)]), ([], []),
              ([], [key(pygame.K_RETURN)])]
    run_main(monkeypatch, launcher, script, fake_time=fake)
    assert calls == ["Hello World"]                           # RIGHT was swallowed, first RETURN dismissed
    assert tk.cd_state(tk.load_clock()["timer"], fake.now) == "idle"


def test_main_reloads_theme_after_an_app(monkeypatch, launched):
    calls, errors = launched
    fake = freeze_time(monkeypatch)

    def switch_mode(app, tick=None, page=None):
        tk.set_setting("dark_mode", True)
        calls.append(app["name"])
    monkeypatch.setattr(launcher, "run_app", switch_mode)
    run_main(monkeypatch, launcher, [(["GREEN"], [])], fake_time=fake)
    assert theme.is_dark()


# ---- rearranging ---------------------------------------------------------------------
def folders(apps):
    return [os.path.basename(a["dir"]) for a in apps]


DEFAULT_ORDER = ["hello", "status", "asteroids", "picture_frame", "clock", "settings", "notes"]


def test_saved_order_comes_first_and_new_apps_follow():
    assert folders(launcher.discover_apps()) == DEFAULT_ORDER
    tk.set_setting("app_order", ["settings", "gone_app", "hello", 7])
    assert folders(launcher.discover_apps()) == ["settings", "hello", "status", "asteroids", "picture_frame", "clock", "notes"]
    tk.set_setting("app_order", "nonsense")
    assert folders(launcher.discover_apps()) == DEFAULT_ORDER


def test_rearranging_with_the_buttons(monkeypatch, launched):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    script = [(["RIGHT"], []), (["EDIT"], []), (["RIGHT"], []), (["RIGHT"], []), (["GREEN"], []),
              (["GREEN"], [])]
    run_main(monkeypatch, launcher, script, fake_time=fake)
    order = ["hello", "asteroids", "picture_frame", "status", "clock", "settings", "notes"]
    assert tk.get_setting("app_order") == order              # Claude moved two places right
    assert calls == ["Claude"]                               # then GREEN opened it, still selected
    calls.clear()
    run_main(monkeypatch, launcher, [(["EDIT"], []), (["LEFT"], []), (["RED"], [])], fake_time=fake)
    assert tk.get_setting("app_order")[-1] == "hello"        # LEFT from the first wraps to the end
    script = [(["DOWN"], []), (["EDIT"], []), (["EDIT"], []), (["UP"], []), (["RED"], [])]
    run_main(monkeypatch, launcher, script, fake_time=fake)
    assert tk.get_setting("app_order")[0] == "hello"         # on the second row, UP takes it to the first
    assert calls == []                                       # nothing opens while rearranging


def test_rearranging_by_touch(monkeypatch, launched, screen):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    home = launcher.Home(screen)
    home.draw()
    first = [r for r, i in home.taps if i == 0][0]
    fifth = [r for r, i in home.taps if i == 4][0]
    script = [([], []), ([], [click(first.center)])] + [([], [])] * 14 + [   # 15 frames at 15 fps: held 1 s
        ([], [release(first.center)]),                          # the lift after a hold opens nothing
        ([], [click(fifth.center)]), ([], [release(fifth.center)]),   # tap where it goes
    ]
    run_main(monkeypatch, launcher, script, fake_time=fake)
    assert calls == []
    assert tk.get_setting("app_order") == ["status", "asteroids", "picture_frame", "clock", "hello", "settings", "notes"]


def test_holding_the_clock_or_empty_space_picks_nothing_up(monkeypatch, launched, screen):
    calls, errors = launched
    fake = freeze_time(monkeypatch)
    home = launcher.Home(screen)
    home.draw()
    time_area = home.taps[0][0]
    script = [([], []), ([], [click(time_area.center)])] + [([], [])] * 14 + [([], [release(time_area.center)])] + \
             [([], [click((5, screen.get_height() - 5))])] + [([], [])] * 14 + [([], [release((5, screen.get_height() - 5))])]
    run_main(monkeypatch, launcher, script, fake_time=fake)
    assert calls == [] and tk.get_setting("app_order") is None
