import pygame
import pytest

import timekeeping as tk
from support import ScriptedControls, app_attr, freeze_time, key, keyup, load_app, recorder, run_main


@pytest.fixture
def clock_mod():
    return load_app("clock")


@pytest.fixture
def fake(monkeypatch):
    rings = []
    monkeypatch.setattr(tk, "play_alarm", lambda: rings.append(1))
    t = freeze_time(monkeypatch)
    t.rings = rings
    return t


@pytest.fixture
def app(clock_mod, screen, fake):
    return clock_mod.ClockApp(screen)


def saved():
    return tk.load_clock()


def taps_of(app, kind, now):
    app.draw(now)
    return [(rect, value) for rect, (k, value) in app.taps if k == kind]


def test_tabs_wrap_and_are_saved_by_name(app, clock_mod):
    assert clock_mod.TABS[0] == "Clock" and app.tab == clock_mod.CLOCK
    app.act("LEFT")
    assert app.tab == clock_mod.WORLD and saved()["tab"] == "World Clock"
    app.act("RIGHT")
    app.act("RIGHT")
    assert app.tab == clock_mod.STOPWATCH and saved()["tab"] == "Stopwatch"


def test_tab_restored_from_saved_state(clock_mod, screen, fake):
    data = tk.load_clock()
    data["tab"] = "Pomodoro"
    tk.save_clock(data)
    assert clock_mod.ClockApp(screen).tab == clock_mod.POMODORO
    data["tab"] = "Gone"                                     # a tab that no longer exists
    tk.save_clock(data)
    assert clock_mod.ClockApp(screen).tab == clock_mod.CLOCK


def test_clock_designs(app, clock_mod, fake):
    assert app.data["face"] == "analog"
    app.act("DOWN")
    assert saved()["face"] == "digital"
    app.act("DOWN")                                          # wraps round
    assert saved()["face"] == "analog"
    app.act("UP")
    assert saved()["face"] == "digital"
    app.act("GREEN")
    assert saved()["face"] == "analog"
    app.act("RED")                                           # nothing to do here
    assert saved()["face"] == "analog" and app.tab == clock_mod.CLOCK
    taps = taps_of(app, "face", fake.now)
    assert taps[0][1] == "digital"                           # tapping the clock shows the next design
    app.tap(taps[0][0].center)
    assert saved()["face"] == "digital"
    dot = [r for r, v in taps_of(app, "face", fake.now)[1:] if v == "analog"][0]
    app.tap(dot.center)
    assert saved()["face"] == "analog"
    for face in clock_mod.FACES:                             # both designs draw, in 12 and 24-hour time
        for h24 in (False, True):
            app.data["face"] = face
            tk.set_setting("clock_24h", h24)
            app.draw(fake.now)


def test_stopwatch(app, fake):
    app.tab = 1
    app.act("GREEN")
    assert saved()["stopwatch"]["running"]
    fake.advance(3)
    app.act("RED")                                   # lap
    fake.advance(2)
    app.act("GREEN")                                   # stop
    sw = saved()["stopwatch"]
    assert sw["laps"] == [3.0] and sw["elapsed"] == 5.0 and not sw["running"]
    app.act("UP")                                  # nothing
    app.act("RED")                                   # reset
    assert saved()["stopwatch"] == tk.sw_new()


def test_timer_adjust_start_pause_reset(app, fake):
    app.tab = 2
    app.act("UP")
    assert saved()["timer"]["length"] == 6 * 60
    for _ in range(10):
        app.act("DOWN")
    assert saved()["timer"]["length"] == 60                  # at least 1 minute
    app.adjust_timer(500)
    assert saved()["timer"]["length"] == 180 * 60            # at most 3 hours
    app.set_timer_minutes(10)
    app.act("GREEN")
    assert tk.cd_state(saved()["timer"], fake.now) == "running"
    app.act("UP")                                            # can't change while running
    app.set_timer_minutes(1)
    assert saved()["timer"]["length"] == 600
    fake.advance(60)
    app.act("GREEN")
    assert tk.cd_state(saved()["timer"], fake.now) == "paused"
    app.act("RED")
    assert tk.cd_state(saved()["timer"], fake.now) == "idle"


def test_timer_rings_jumps_tab_and_dismisses(app, fake):
    app.tab = 2
    app.set_timer_minutes(1)
    app.act("GREEN")
    app.act("RIGHT")                                         # go to Pomodoro
    fake.advance(61)
    app.update(ScriptedControls(), fake.now)
    assert app.tab == 2 and fake.rings == [1]
    fake.advance(1)
    app.update(ScriptedControls(), fake.now)
    assert fake.rings == [1]
    fake.advance(2.5)
    app.update(ScriptedControls(), fake.now)
    assert fake.rings == [1, 1]
    app.act("LEFT")                                          # not GREEN/RED: changes tab, still ringing
    assert app.tab == 1
    app.act("RED")                                             # silences rather than resetting stopwatch
    assert tk.ringing(saved(), fake.now) == []
    assert app.tab == 1


def test_hold_to_repeat(app, fake):
    app.tab = 2
    held = ScriptedControls(held={"UP"})
    app.update(held, fake.now)
    fake.advance(0.6)
    app.update(held, fake.now)
    assert saved()["timer"]["length"] == 6 * 60
    fake.advance(0.05)
    app.update(held, fake.now)                               # too soon to repeat
    assert saved()["timer"]["length"] == 6 * 60
    fake.advance(1.5)
    app.update(held, fake.now)                               # held over 2 s: 5 minutes at a time
    assert saved()["timer"]["length"] == 11 * 60
    app.update(ScriptedControls(), fake.now)
    assert app.hold == {}


def test_pomodoro(app, fake):
    app.tab = 3
    app.act("GREEN")
    assert tk.cd_state(saved()["pomodoro"]["cd"], fake.now) == "running"
    app.act("UP")
    assert app.message == "Pause first to reset"
    app.act("GREEN")
    app.act("RED")
    assert saved()["pomodoro"]["phase"] == "short"
    app.act("UP")
    assert saved()["pomodoro"] == tk.pomo_new()
    app.act("DOWN")
    assert app.message == ""


def test_world_clock_picker(app):
    app.tab = 4
    app.act("UP")                                            # nothing on this tab
    app.act("GREEN")
    assert app.mode == "pick" and app.pick_sel == 0
    app.act("GREEN")                                             # Eastern Time is in the default list
    assert "America/New_York" not in saved()["world"]
    app.act("GREEN")
    assert saved()["world"][-1] == "America/New_York"
    app.act("DOWN")
    app.act("GREEN")                                             # now 5 cities
    app.act("UP")
    app.act("UP")
    app.act("GREEN")
    assert app.message == "Up to 5 cities"
    assert len(saved()["world"]) == 5
    app.act("RED")
    assert app.mode == "main"


def test_taps(app, fake):
    rect = [r for r, v in taps_of(app, "tab", fake.now) if v == 2][0]
    app.tap(rect.center)
    assert app.tab == 2
    rect = [r for r, v in taps_of(app, "preset", fake.now) if v == 15][0]
    app.tap(rect.center)
    assert saved()["timer"]["length"] == 15 * 60
    rect = [r for r, v in taps_of(app, "step", fake.now) if v == 1][0]
    app.tap(rect.center)
    assert saved()["timer"]["length"] == 16 * 60
    rect = [r for r, v in taps_of(app, "act", fake.now) if v == "GREEN"][0]
    app.tap(rect.center)
    assert tk.cd_state(saved()["timer"], fake.now) == "running"
    app.tab = 4
    rect = [r for r, v in taps_of(app, "act", fake.now) if v == "GREEN"][0]
    app.tap(rect.center)
    assert app.mode == "pick"
    rect, index = taps_of(app, "pick", fake.now)[1]
    app.tap(rect.center)
    assert app.pick_sel == index
    rect = [r for r, v in taps_of(app, "tab", fake.now) if v == 0][0]
    app.tap(rect.center)
    assert app.mode == "main" and app.tab == 0
    app.tap((-5, -5))


def test_draw_every_tab_and_state(app, fake):
    for tab in range(5):
        app.tab = tab
        app.draw(fake.now)
    app.tab = 2
    app.act("GREEN")
    app.draw(fake.now)
    fake.advance(10_000)
    app.draw(fake.now)


def test_main_loop_keys(clock_mod, monkeypatch):
    acts = recorder(monkeypatch, clock_mod.ClockApp, "act")
    script = [
        (["GREEN", "YELLOW"], []),
        ([], [key(pygame.K_RIGHT), key(pygame.K_UP), key(pygame.K_UP), key(pygame.K_DOWN)]),
        ([], [key(pygame.K_SPACE), key(pygame.K_SPACE), keyup(pygame.K_SPACE), key(pygame.K_SPACE)]),
        ([], [key(pygame.K_RETURN), key(pygame.K_BACKSPACE), key(pygame.K_LCTRL), key(pygame.K_LEFT)]),
        ([], [key(pygame.K_a), key(pygame.K_ESCAPE), key(pygame.K_LEFT)]),
    ]
    fake = freeze_time(monkeypatch)
    monkeypatch.setattr(tk, "play_alarm", lambda: None)
    made, clock = run_main(monkeypatch, clock_mod, script, fake_time=fake)
    # A repeated key (KEYDOWN again with no KEYUP between) is ignored, except UP and
    # DOWN: the second SPACE and the last LEFT are dropped. Keys after ESC in the
    # same frame are still handled.
    assert acts == ["GREEN", "YELLOW", "RIGHT", "UP", "UP", "DOWN", "GREEN", "GREEN", "GREEN", "RED", "RED", "LEFT"]
    assert made[0].closed


def test_main_loop_frame_rate(clock_mod, monkeypatch):
    fake = freeze_time(monkeypatch)
    script = [(["RIGHT"], []), (["GREEN"], []), ([], []), (["RIGHT"], []), ([], [])]
    made, clock = run_main(monkeypatch, clock_mod, script, fake_time=fake)
    assert clock.ticks[:5] == [10, 30, 30, 10, 10]           # fast only while the stopwatch runs
