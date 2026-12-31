"""Screen snapshots: every screen drawn with time frozen and a fixed font, then
compared pixel for pixel (by hash) with the recorded pictures.

These guard drawing refactors: any change in what an app draws shows up here.
Record the fingerprints on a known-good commit with:

    DESK_UPDATE_GOLDEN=1 python3 -m pytest tests/test_screens.py

They are stored per pygame version, so on a machine with another pygame they
are skipped until recorded there.
"""

import datetime

import pygame
import pytest

import launcher
import osk
import status_server
import theme
import timekeeping as tk
import wifi
from support import FIXED_EPOCH, Golden, app_attr, freeze_time, load_app

_golden = Golden()


@pytest.fixture(scope="module", autouse=True)
def golden_store():
    yield
    _golden.save()


_fonts = {}


def fixed_font(size, bold=False):
    """pygame's bundled font, the same on every computer."""
    key = (int(size), bool(bold))
    if key not in _fonts:
        font = pygame.font.Font(None, int(size))
        font.set_bold(bool(bold))
        _fonts[key] = font
    return _fonts[key]


ZONE_OFFSETS = {"America/New_York": -4, "Europe/London": 1, "Asia/Tokyo": 9, "Australia/Sydney": 10}


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(theme, "font", fixed_font)
    clock = freeze_time(monkeypatch)

    def zone_now(zone):
        if zone not in ZONE_OFFSETS:
            return None
        tz = datetime.timezone(datetime.timedelta(hours=ZONE_OFFSETS[zone]))
        return datetime.datetime.fromtimestamp(clock.now, tz)
    monkeypatch.setattr(tk, "zone_now", zone_now)
    monkeypatch.setattr(tk, "current_timezone", lambda: "America/Chicago")
    monkeypatch.setattr(tk, "play_alarm", lambda: None)
    return clock


def check(name, surface):
    _golden.check(name, surface)


def big_surface():
    return pygame.Surface((1280, 720))


# ---- launcher -------------------------------------------------------------------
@pytest.mark.parametrize("dark", [False, True])
def test_launcher_home(screen, frozen, dark):
    theme.apply(dark)
    home = launcher.Home(screen)
    home.draw()
    check("launcher_home_%s" % ("dark" if dark else "light"), screen)


def test_launcher_states(screen, frozen):
    status_server.apply_event("s", "proj", "needs_you", now=frozen.now)
    clock = tk.load_clock()
    tk.cd_start(clock["timer"], frozen.now - 30)
    tk.save_clock(clock)
    home = launcher.Home(screen)
    home.sel = 4
    home.message = ("Settings: ValueError: boom", pygame.time.get_ticks() + 10 ** 9)
    home.draw()
    check("launcher_busy", screen)
    home.opening, home.opening_started = 2, frozen.now - 0.3
    home.draw()
    check("launcher_opening", screen)
    home.opening, home.message = None, None
    home.pick_up(1)
    home.place(3)
    home.draw()
    check("launcher_moving", screen)


def test_launcher_alarm_and_big_screen(frozen):
    clock = tk.load_clock()
    tk.cd_start(clock["pomodoro"]["cd"], frozen.now - 10_000)
    tk.save_clock(clock)
    surface = big_surface()
    home = launcher.Home(surface)
    home.draw()
    check("launcher_alarm_1280", surface)


def test_launcher_many_apps(screen, frozen, monkeypatch):
    apps = launcher.discover_apps()
    many = [dict(apps[i % len(apps)], name="App %d" % i) for i in range(15)]
    monkeypatch.setattr(launcher, "discover_apps", lambda: many)
    home = launcher.Home(screen)
    home.sel = 13
    home.draw()
    check("launcher_page2", screen)


# ---- settings ----------------------------------------------------------------------
def settings_app(screen, dark=False):
    theme.apply(dark)
    load_app("settings")                    # starts in the current mode, as the real app does
    return app_attr("settings", "App")(screen)


def draw_settings(app, name):
    app.draw()
    check("settings_" + name, app.screen)


@pytest.mark.parametrize("dark", [False, True])
def test_settings_pages(screen, frozen, dark):
    mode = "dark" if dark else "light"
    app = settings_app(screen, dark)
    app.sel = 2
    draw_settings(app, "menu_" + mode)
    app.go("display")
    draw_settings(app, "display_%s" % mode)
    app.act("LEFT")
    app.act("LEFT")
    app.act("DOWN")
    draw_settings(app, "display_dark_row_%s" % mode)
    app.go("time")
    draw_settings(app, "time_%s" % mode)
    app.act("DOWN")
    draw_settings(app, "time_zone_row_%s" % mode)
    app.go("zones")
    app.act("DOWN")
    app.act("GREEN")
    draw_settings(app, "zones_%s" % mode)
    app.go("power")
    app.act("DOWN")
    draw_settings(app, "power_%s" % mode)
    app.act("GREEN")
    app.act("RIGHT")
    draw_settings(app, "confirm_%s" % mode)


def test_settings_display_messages(screen, frozen):
    app = settings_app(screen)
    app.go("display")
    app.brightness = None
    app.message = "No permission to change brightness"
    draw_settings(app, "display_no_backlight")
    app.display_sel = 1
    draw_settings(app, "display_no_backlight_row2")
    app.go("power")
    app.message = "Could not run: nope"
    draw_settings(app, "power_error")


def test_settings_big_screen(frozen):
    app = settings_app(big_surface())
    app.go("display")
    draw_settings(app, "display_1280")
    app.go("time")
    draw_settings(app, "time_1280")


def test_settings_info_pages(screen, frozen):
    app = settings_app(screen)
    rows = {
        "netinfo": [("Wi-Fi", "HomeNet", "ok"), ("Signal", "78%", None), ("IP address", "192.168.1.20", "ok"),
                    ("Name", "desk.local", None), ("Log in with", "ssh pi@192.168.1.20", None)],
        "status": [("Receiver", "NOT running", "bad"), ("Host", "desk.local", None), ("Port", "8765", None),
                   ("Password", "abc123", None), ("Sessions", "0", None)],
        "system": [("Temperature", "72.5 C", "warn"), ("Memory", "2.8 of 3.7 GB free", None),
                   ("Power", "Under-voltage right now", "bad")],
    }
    for page, page_rows in rows.items():
        app.go(page)
        app.rows, app.rows_time = page_rows, frozen.now
        draw_settings(app, "info_" + page)


@pytest.mark.parametrize("dark", [False, True])
def test_settings_wifi(screen, frozen, dark):
    mode = "dark" if dark else "light"
    app = settings_app(screen, dark)
    app.go("network")
    app.summary, app.rows_time = ("HomeNet", "78", "192.168.1.20"), frozen.now
    app.net_sel = 1
    draw_settings(app, "network_%s" % mode)
    app.summary = (None, None, None)
    draw_settings(app, "network_offline_%s" % mode)
    app.page, app.wifi, app.job = "wifi_scan", wifi.scan(), None
    app.wifi_sel = 2
    draw_settings(app, "wifi_scan_%s" % mode)
    app.wifi_sel = 7
    app.message = "Already connected to HomeNet"
    draw_settings(app, "wifi_scan_bottom_%s" % mode)
    app.message = "Wi-Fi is turned off"
    app.wifi, app.wifi_sel = [], 0
    draw_settings(app, "wifi_scan_error_%s" % mode)
    app.page, app.job, app.job_kind = "wifi_scan", object(), "scan"
    draw_settings(app, "wifi_scanning_%s" % mode)
    app.job = None
    app.page, app.last_connect, app.connect_started = "wifi_connecting", {"ssid": "Neighbor 5G"}, frozen.now - 7.3
    draw_settings(app, "wifi_connecting_%s" % mode)
    app.page, app.wifi_result, app.wifi_after = "wifi_result", (False, "Wrong password"), "HomeNet"
    draw_settings(app, "wifi_wrong_password_%s" % mode)
    app.wifi_result, app.wifi_after = (False, "Timed out"), None
    app.last_connect = {"ssid": "Neighbor 5G", "saved": False}
    draw_settings(app, "wifi_failed_%s" % mode)
    app.wifi_result = (True, "Connected to Neighbor 5G")
    draw_settings(app, "wifi_ok_%s" % mode)
    app.go("saved")
    app.saved_sel = 1
    app.message = "Forgot Old Cafe"
    draw_settings(app, "saved_%s" % mode)
    app.act("GREEN")
    draw_settings(app, "confirm_forget_%s" % mode)
    app.confirm = None
    app.ask_forget("HomeNet")
    draw_settings(app, "confirm_forget_active_%s" % mode)


def test_settings_saved_empty_and_bye(screen, frozen, monkeypatch):
    app = settings_app(screen)
    monkeypatch.setattr(wifi, "saved_networks", lambda: [])
    app.go("saved")
    draw_settings(app, "saved_empty")
    app.page, app.bye_text = "bye", "Shutting down. You can unplug the power in a few seconds."
    draw_settings(app, "bye")
    app.page = "menu"
    app.begin_password("HomeNet")
    draw_settings(app, "keyboard")


# ---- on-screen keyboard -------------------------------------------------------------
@pytest.mark.parametrize("dark", [False, True])
def test_keyboard(screen, frozen, dark):
    mode = "dark" if dark else "light"
    theme.apply(dark)
    kb = osk.Keyboard("Note title", prompt="Say something")
    for ch in "Hello there":
        kb.type_char(ch, shifted=False)
    kb.draw(screen)
    check("osk_letters_%s" % mode, screen)
    kb.press("SHIFT")
    kb.press("SHIFT")
    kb.act("DOWN")
    kb.draw(screen)
    check("osk_caps_%s" % mode, screen)
    kb.press("SYM")
    kb.draw(screen)
    check("osk_symbols_%s" % mode, screen)
    secret = osk.Keyboard("Wi-Fi password", prompt="Network: Home", secret=True, min_len=8)
    secret.type_char("a")
    secret.draw(screen)
    check("osk_secret_%s" % mode, screen)
    secret.press("DONE")
    secret.press("SHOW")
    frozen.advance(0.5)                         # the cursor blinks off
    secret.draw(screen)
    check("osk_secret_shown_%s" % mode, screen)


# ---- clock ---------------------------------------------------------------------------
def clock_app(screen, dark=False):
    theme.apply(dark)
    return load_app("clock").ClockApp(screen)


def draw_clock(app, name, now):
    app.draw(now)
    check("clock_" + name, app.screen)


@pytest.mark.parametrize("dark", [False, True])
def test_clock_tabs(screen, frozen, dark):
    mode = "dark" if dark else "light"
    app = clock_app(screen, dark)
    now = frozen.now
    draw_clock(app, "analog_%s" % mode, now)
    app.data["face"] = "digital"
    draw_clock(app, "digital_%s" % mode, now)
    tk.set_setting("clock_24h", True)
    draw_clock(app, "digital_24h_%s" % mode, now)
    tk.set_setting("clock_24h", False)
    app.data["face"] = "world_analog"
    draw_clock(app, "world_analog_%s" % mode, now)
    app.data["face"] = "world_digital"
    draw_clock(app, "world_%s" % mode, now)
    app.data["seconds"] = app.data["date"] = False
    app.data["face"] = "analog"
    draw_clock(app, "analog_plain_%s" % mode, now)
    app.data["face"] = "digital"
    draw_clock(app, "digital_plain_%s" % mode, now)
    app.act("EDIT")
    draw_clock(app, "settings_%s" % mode, now)
    app.act("GREEN")
    app.act("DOWN")
    draw_clock(app, "pick_%s" % mode, now)
    app.message = "Up to 5 cities"
    draw_clock(app, "pick_message_%s" % mode, now)
    app.mode, app.message = "main", ""
    app.tab = 1
    draw_clock(app, "stopwatch_idle_%s" % mode, now)
    sw = app.data["stopwatch"]
    tk.sw_start(sw, now - 100)
    for t in (12.5, 30.25, 61.0, 88.75):
        sw["laps"].append(t)
    draw_clock(app, "stopwatch_running_%s" % mode, now)
    tk.sw_stop(sw, now)
    draw_clock(app, "stopwatch_stopped_%s" % mode, now)
    app.tab = 2
    draw_clock(app, "timer_idle_%s" % mode, now)
    tk.cd_start(app.data["timer"], now - 75)
    draw_clock(app, "timer_running_%s" % mode, now)
    tk.cd_pause(app.data["timer"], now)
    draw_clock(app, "timer_paused_%s" % mode, now)
    tk.cd_start(app.data["timer"], now - 1000)
    draw_clock(app, "timer_ringing_%s" % mode, now)
    draw_clock(app, "timer_ringing_blink_%s" % mode, now + 0.5)
    tk.cd_reset(app.data["timer"])
    app.tab = 3
    draw_clock(app, "pomodoro_fresh_%s" % mode, now)
    pomo = app.data["pomodoro"]
    pomo["done"] = 2
    tk.cd_start(pomo["cd"], now - 600)
    draw_clock(app, "pomodoro_running_%s" % mode, now)
    tk.cd_pause(pomo["cd"], now)
    draw_clock(app, "pomodoro_paused_%s" % mode, now)
    tk.cd_start(pomo["cd"], now - 10_000)
    draw_clock(app, "pomodoro_ringing_%s" % mode, now)
    pomo["phase"], pomo["cd"] = "long", tk.cd_new(tk.POMO_LENGTHS["long"])
    draw_clock(app, "pomodoro_long_%s" % mode, now)
    pomo["cd"] = tk.cd_new(tk.POMO_LENGTHS["long"])


def test_clock_world_unavailable(screen, frozen, monkeypatch):
    app = clock_app(screen)
    monkeypatch.setattr(tk, "zone_now", lambda zone: None)
    app.data["face"] = "world_digital"
    draw_clock(app, "world_unavailable", frozen.now)


def test_clock_big_screen(frozen):
    app = clock_app(big_surface())
    app.tab = 2
    draw_clock(app, "timer_1280", frozen.now)


# ---- status --------------------------------------------------------------------------
@pytest.mark.parametrize("dark", [False, True])
def test_status(screen, frozen, dark):
    mode = "dark" if dark else "light"
    theme.apply(dark)
    status = load_app("status")
    fonts = status.make_fonts(screen.get_height())
    for t in (0, 4, 8, 12):
        status.render(screen, fonts, status.demo_sessions(FIXED_EPOCH + t), t % 8 == 0, FIXED_EPOCH + t + 1)
        check("status_%d_%s" % (t, mode), screen)
    many = {str(i): {"state": "working" if i == 0 else "done", "since": FIXED_EPOCH - 100 * i,
                     "project": "project-%d" % i} for i in range(6)}
    status.render(screen, fonts, many, True, FIXED_EPOCH)
    check("status_many_%s" % mode, screen)
    for count in (2, 4):
        some = {str(i): {"state": ("needs_you", "working", "done", "idle")[i], "since": FIXED_EPOCH - 90 * i,
                         "project": "project-with-a-long-name-%d" % i} for i in range(count)}
        status.render(screen, fonts, some, True, FIXED_EPOCH)
        check("status_grid_%d_%s" % (count, mode), screen)
    usage = {"limits": {"five_hour": {"used_percentage": 37.4, "resets_at": FIXED_EPOCH + 8100},
                        "seven_day": {"used_percentage": 93, "resets_at": FIXED_EPOCH + 3 * 86400}},
             "updated": FIXED_EPOCH - 120}
    status.render(screen, fonts, status.demo_sessions(FIXED_EPOCH), False, FIXED_EPOCH, usage)
    check("status_usage_%s" % mode, screen)
    usage["updated"] = FIXED_EPOCH - 7200                               # old figures: greyed
    status.render(screen, fonts, status.demo_sessions(FIXED_EPOCH), False, FIXED_EPOCH, usage)
    check("status_usage_stale_%s" % mode, screen)
    usage = {"limits": {"five_hour": {"used_percentage": 75, "resets_at": FIXED_EPOCH - 5}}, "updated": FIXED_EPOCH - 9000}
    status.render(screen, fonts, {}, True, FIXED_EPOCH, usage)
    check("status_usage_reset_%s" % mode, screen)
    request = {"id": "r", "tool": "Bash", "project": "tobi-as-1", "asked": FIXED_EPOCH - 6, "expires": FIXED_EPOCH + 24,
               "detail": "git push origin master && python -m pytest -q tests/test_status_server.py --maxfail=1"}
    needs = {"s": {"state": "needs_you", "project": "tobi-as-1", "since": FIXED_EPOCH - 20}}
    status.render(screen, fonts, needs, True, FIXED_EPOCH, usage, request)
    check("status_permission_%s" % mode, screen)


@pytest.mark.parametrize("dark", [False, True])
def test_status_connect_page(screen, frozen, dark, monkeypatch):
    mode = "dark" if dark else "light"
    theme.apply(dark)
    status = load_app("status")
    import connect_page
    info = {"code": "482913", "expires": FIXED_EPOCH + 583, "locked": False, "paired_at": None}
    monkeypatch.setattr(status_server, "start_pairing_code", lambda: {"code": info["code"]})
    monkeypatch.setattr(status_server, "pairing_info", lambda: dict(info))
    page = connect_page.ConnectPage(screen, status.make_fonts(screen.get_height()), "tobi-as-1.local:8765")
    page.open(FIXED_EPOCH)
    page.draw(FIXED_EPOCH)
    check("connect_code_%s" % mode, screen)
    page.info = dict(info, paired_at=FIXED_EPOCH + 5)
    page.draw(FIXED_EPOCH)
    check("connect_done_%s" % mode, screen)
    page.info = dict(info, code=None)
    page.sel, page.confirm = 1, True
    page.draw(FIXED_EPOCH)
    check("connect_confirm_%s" % mode, screen)
    page.info, page.confirm = None, False
    page.draw(FIXED_EPOCH)
    check("connect_no_receiver_%s" % mode, screen)


# ---- picture frame ---------------------------------------------------------------------
def photo_surface(size):
    surface = pygame.Surface(size)
    for x in range(0, size[0], 40):
        pygame.draw.rect(surface, ((x * 3) % 256, 120, 200 - x % 200), pygame.Rect(x, 0, 40, size[1]))
    return surface


@pytest.mark.parametrize("dark", [False, True])
def test_picture_frame(screen, frozen, dark, monkeypatch):
    from conftest import PICTURES_DIR
    mode = "dark" if dark else "light"
    theme.apply(dark)
    pf = load_app("picture_frame")
    monkeypatch.setattr(pf, "HAVE_PIL", False)                      # the same note on every computer
    monkeypatch.setattr(pf, "PICTURES_DIR", "/home/pi/desk/pictures")
    monkeypatch.setattr(pf.getpass, "getuser", lambda: "pi")
    monkeypatch.setattr(pf.socket, "gethostname", lambda: "desk")
    monkeypatch.setattr(pf, "scan_pictures", lambda folder=None: ([], 2))
    frame = pf.Frame(screen, frozen.now)
    frame.draw(frozen.now)
    check("frame_empty_%s" % mode, screen)
    photos = ["/p/beach.jpg", "/p/city.jpg", "/p/dog.jpg"]
    monkeypatch.setattr(pf, "scan_pictures", lambda folder=None: (list(photos), 1))
    frame = pf.Frame(screen, frozen.now)
    frame.cfg.update(shuffle=False, clock=True)
    frame.rebuild_order()
    frame.draw(frozen.now)
    check("frame_loading_%s" % mode, screen)
    frame.shown, frame.shown_path = photo_surface(frame.size), photos[0]
    frame.overlay_until = frozen.now + 5
    frame.draw(frozen.now)
    check("frame_controls_%s" % mode, screen)
    frame.cfg["paused"] = True
    frame.indicator_until = frozen.now + 2
    frame.overlay_until = 0
    frame.draw(frozen.now)
    check("frame_paused_%s" % mode, screen)
    frame.act("EDIT", frozen.now)
    frame.act("DOWN", frozen.now)
    frame.draw(frozen.now)
    check("frame_settings_%s" % mode, screen)
    frame.sel = 5
    frame.draw(frozen.now)
    check("frame_settings_done_%s" % mode, screen)
    frame.settings_open = False
    old = photo_surface(frame.size)
    old.fill((10, 200, 10))
    frame.fading = (old, frozen.now - 0.4)
    frame.cfg["clock"] = False
    frame.draw(frozen.now)
    check("frame_fade_%s" % mode, screen)


# ---- notes ---------------------------------------------------------------------------
@pytest.mark.parametrize("dark", [False, True])
def test_notes(screen, frozen, dark):
    import os
    import wave
    mode = "dark" if dark else "light"
    theme.apply(dark)
    notes = load_app("notes")
    app = notes.NotesApp(screen)
    app.draw(frozen.now)
    check("notes_empty_%s" % mode, screen)
    os.makedirs(notes.NOTES_DIR, exist_ok=True)
    for i, seconds in enumerate([12, 75, 4, 31, 9, 150]):
        with wave.open(os.path.join(notes.NOTES_DIR, "note-202612%02d-1%d3000.wav" % (20 + i, i)), "wb") as wav:
            wav.setnchannels(2)
            wav.setsampwidth(2)
            wav.setframerate(16000)
            wav.writeframes(b"\0\0\0\0" * 16000 * seconds)
    app.scan()
    app.sel = 1
    app.draw(frozen.now)
    check("notes_list_%s" % mode, screen)

    class Proc:
        def poll(self):
            return None
    app.state, app.playing, app.proc, app.started = "playing", app.notes[1]["path"], Proc(), frozen.now - 4
    app.draw(frozen.now)
    check("notes_playing_%s" % mode, screen)
    app.state, app.playing, app.rec_path, app.started, app.level = "recording", None, "x", frozen.now - 7, 0.6
    app.draw(frozen.now)
    check("notes_recording_%s" % mode, screen)
    app.state, app.confirm = "idle", True
    app.draw(frozen.now)
    check("notes_delete_%s" % mode, screen)
