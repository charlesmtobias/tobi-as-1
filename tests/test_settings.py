"""The Settings app, in test mode (DESK_SETTINGS_DRY_RUN=1: brightness is
simulated, power only prints, Wi-Fi uses pretend networks)."""

import json
import os
import socket
import getpass
import subprocess
import time

import pygame

import hardware
import pytest

import theme
import timekeeping as tk
import wifi
from support import (FakeRun, app_attr, click, fake_files, freeze_time, key, load_app,
                     patch_app, recorder, run_main)


@pytest.fixture
def settings():
    return load_app("settings")


@pytest.fixture
def app(settings, screen):
    return app_attr("settings", "App")(screen)


def wait_for_job(app):
    deadline = time.monotonic() + 5
    while app.job and not app.job.done:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    app.update()


def press(app, *names):
    for name in names:
        app.act(name)


def taps_of(app, kind):
    app.draw()
    return [(rect, value) for rect, (k, value) in app.taps if k == kind]


# ---- the menu -------------------------------------------------------------------
def test_menu(app):
    assert app.page == "menu" and app.sel == 0
    press(app, "UP")
    assert app.sel == 5
    press(app, "DOWN", "DOWN")
    assert app.sel == 1
    press(app, "GREEN")
    assert app.page == "status"
    press(app, "RED")
    assert app.page == "menu" and not app.quit
    press(app, "RED")
    assert app.quit


def test_menu_pages(app, settings):
    pages = [page for _, page in app_attr("settings", "MENU")]
    assert pages == ["network", "status", "display", "time", "system", "power"]
    for i, page in enumerate(pages):
        rect = taps_of(app, "open")[i][0]
        app.tap(rect.center)
        assert app.page == page and app.sel == i
        app.go("menu")


def test_header_back_button(app):
    app.go("system")
    app.rows, app.rows_time = [("System", "x", None)], time.time()
    app.draw()
    back = [rect for rect, value in app.taps if value == ("act", "RED")]
    assert len(back) == 1
    app.tap(back[0].center)
    assert app.page == "menu"


# ---- display ----------------------------------------------------------------------
def test_brightness(app):
    app.go("display")
    assert app.brightness == 1.0 and app.display_sel == 0
    press(app, "RIGHT")
    assert app.brightness == 1.0
    for _ in range(12):
        press(app, "LEFT")
    assert app.brightness == 0.1                     # never darker than 10 %
    assert tk.get_setting("brightness") == 0.1
    press(app, "RIGHT")
    assert app.brightness == 0.2
    bar = taps_of(app, "bar")[0][1]
    app.tap((bar.x + bar.width * 3 // 4, bar.centery))
    assert app.brightness == 0.75
    assert app_attr("settings", "read_brightness")() == 0.75


def test_dark_mode_switch(app):
    app.go("display")
    press(app, "DOWN")
    assert app.display_sel == 1
    press(app, "GREEN")
    assert theme.is_dark() and tk.get_setting("dark_mode") is True
    press(app, "LEFT")
    assert not theme.is_dark() and tk.get_setting("dark_mode") is False
    row = [rect for rect, value in taps_of(app, "display_row") if value == 1][0]
    app.tap(row.center)
    assert theme.is_dark()
    press(app, "UP", "RED")
    assert app.page == "menu"


def test_brightness_errors(app, settings, monkeypatch, tmp_path):
    patch_app(monkeypatch, "settings", "DRY_RUN", False)
    monkeypatch.setattr(hardware, "SIMULATE", False)
    monkeypatch.setattr("glob.glob", lambda pattern: [])
    app.go("display")
    assert app.brightness is None
    press(app, "RIGHT")
    assert app.message == "No adjustable backlight found"
    light = tmp_path / "bl"
    light.mkdir()
    (light / "max_brightness").write_text("255")
    (light / "brightness").write_text("255")
    monkeypatch.setattr("glob.glob", lambda pattern: [str(light)])
    app.go("display")
    assert app.brightness == 1.0
    press(app, "LEFT")
    assert (light / "brightness").read_text() == str(int(round(0.9 * 255)))
    fake_files(monkeypatch, {os.path.join(str(light), "brightness"): "255"})
    assert app_attr("settings", "write_brightness")(0.5) == "No permission to change brightness"


def test_read_brightness_bad_values(app, monkeypatch, tmp_path):
    patch_app(monkeypatch, "settings", "DRY_RUN", False)
    monkeypatch.setattr(hardware, "SIMULATE", False)
    light = tmp_path / "bl"
    light.mkdir()
    (light / "max_brightness").write_text("0")
    (light / "brightness").write_text("5")
    monkeypatch.setattr("glob.glob", lambda pattern: [str(light)])
    assert app_attr("settings", "read_brightness")() is None
    (light / "max_brightness").write_text("ten")
    assert app_attr("settings", "read_brightness")() is None
    assert app_attr("settings", "write_brightness")(0.5) == "Could not change brightness"


# ---- time ---------------------------------------------------------------------------
def test_time_page(app):
    app.go("time")
    assert app.zone_current == "America/Chicago" and app.time_sel == 0
    press(app, "GREEN")
    assert tk.use_24h()
    press(app, "GREEN")
    assert not tk.use_24h()
    press(app, "DOWN", "GREEN")
    assert app.page == "zones"
    zones = [z for _, z in tk.ZONES]
    assert app.zone_sel == zones.index("America/Chicago")
    press(app, "UP", "GREEN")
    assert app.zone_current == "America/New_York"
    assert app.message == "Time zone set to Eastern Time"
    assert app_attr("settings", "current_zone")() == "America/New_York"
    press(app, "RED")
    assert app.page == "time" and app.message == ""
    row = [rect for rect, value in taps_of(app, "time_row") if value == 1][0]
    app.tap(row.center)
    assert app.page == "zones"
    rect, index = taps_of(app, "zone")[0]
    app.tap(rect.center)
    assert app.zone_current == tk.ZONES[index][1]


def test_set_timezone_for_real(app, monkeypatch):
    patch_app(monkeypatch, "settings", "DRY_RUN", False)
    run = FakeRun({("sudo",): (0, "", "")})
    monkeypatch.setattr(subprocess, "run", run)
    set_timezone = app_attr("settings", "set_timezone")
    assert set_timezone("Asia/Tokyo") is None
    assert run.calls == [["sudo", "-n", "timedatectl", "set-timezone", "Asia/Tokyo"]]
    run.replies[("sudo",)] = (1, "", "a password is required")
    assert set_timezone("Asia/Tokyo") == "Could not change it (needs admin rights)"
    run.replies[("sudo",)] = OSError("no sudo")
    assert set_timezone("Asia/Tokyo") == "Could not run: no sudo"


# ---- power ----------------------------------------------------------------------------
def test_power_confirm_defaults_to_cancel(app, capsys):
    app.go("power")
    press(app, "GREEN")
    assert app.confirm == "reboot" and app.confirm_sel == 0
    press(app, "GREEN")
    assert app.confirm is None and app.message == ""
    press(app, "DOWN", "GREEN")
    assert app.confirm == "poweroff"
    press(app, "RIGHT")
    assert app.confirm_sel == 1
    press(app, "RED")
    assert app.confirm is None
    press(app, "GREEN", "LEFT", "GREEN")
    assert app.message == "(test mode) would run: systemctl poweroff"
    assert "would run systemctl poweroff" in capsys.readouterr().out


def test_power_for_real(app, monkeypatch):
    patch_app(monkeypatch, "settings", "DRY_RUN", False)
    run = FakeRun({("systemctl",): (0, "", "")})
    monkeypatch.setattr(subprocess, "run", run)
    app.go("power")
    press(app, "GREEN", "UP", "GREEN")
    assert run.calls == [["systemctl", "reboot"]]
    assert app.page == "bye" and app.bye_text == "Restarting..."
    press(app, "RED")
    assert app.page == "bye"                          # nothing works any more


def test_power_errors(app, monkeypatch):
    patch_app(monkeypatch, "settings", "DRY_RUN", False)
    monkeypatch.setattr(subprocess, "run", FakeRun({("systemctl",): (1, "", "\nFailed: access denied\n")}))
    power_command = app_attr("settings", "power_command")
    assert power_command("reboot") == "Failed: access denied"
    monkeypatch.setattr(subprocess, "run", FakeRun({("systemctl",): (1, "", "")}))
    assert power_command("reboot") == "The command failed"
    monkeypatch.setattr(subprocess, "run", FakeRun())
    assert power_command("reboot").startswith("Could not run:")
    app.go("power")
    monkeypatch.setattr(subprocess, "run", FakeRun({("systemctl",): (1, "", "nope")}))
    rect = taps_of(app, "power")[1][0]
    app.tap(rect.center)
    assert app.confirm == "poweroff"
    yes = [r for r, v in taps_of(app, "confirm") if v == 1][0]
    app.tap(yes.center)
    assert app.message == "nope" and app.page == "power"


def test_confirm_dialog_takes_over_taps(app):
    app.go("power")
    press(app, "GREEN")
    app.draw()
    assert sorted(v for r, (k, v) in app.taps if k == "confirm") == [0, 1]
    assert all(k == "confirm" for r, (k, v) in app.taps)


# ---- network and Wi-Fi ------------------------------------------------------------------
def test_network_page_navigation(app):
    app.go("network")
    press(app, "UP")
    assert app.net_sel == 2
    press(app, "GREEN")
    assert app.page == "netinfo"
    press(app, "GREEN")
    assert app.page == "network"
    press(app, "DOWN", "GREEN")
    assert app.page == "saved"
    press(app, "RED", "RED")
    assert app.page == "menu"


def test_wifi_scan_and_rows(app):
    app.go("wifi_scan")
    assert app.job_kind == "scan"
    wait_for_job(app)
    rows = app.wifi_rows()
    assert [kind for kind, _ in rows] == ["net"] * 6 + ["other", "rescan"]
    press(app, "UP")
    assert app.wifi_sel == 7
    press(app, "GREEN")
    assert app.job_kind == "scan" and app.wifi == []
    wait_for_job(app)
    assert len(app.wifi) == 6
    press(app, "GREEN")                                   # HomeNet, already in use
    assert app.message == "Already connected to HomeNet"
    press(app, "RED")
    assert app.page == "network"


def test_join_secured_network_with_keyboard(app):
    app.go("wifi_scan")
    wait_for_job(app)
    app.wifi_sel = 1                                  # Neighbor 5G: secured, not saved
    press(app, "GREEN")
    kb = app.keyboard
    assert kb.title == "Wi-Fi password" and kb.secret and kb.min_len == 8
    assert app.typing == ("password", "Neighbor 5G", False)
    for ch in "wrongpass":
        kb.type_char(ch, shifted=False)
    app.keyboard_key(key(pygame.K_RETURN))
    assert app.keyboard is None and app.page == "wifi_connecting"
    wait_for_job(app)
    assert app.page == "wifi_result"
    assert app.wifi_result == (False, "Wrong password") and app.wifi_after == "HomeNet"
    assert app.can_retry()
    press(app, "GREEN")                                   # Try again
    assert app.keyboard and app.typing == ("password", "Neighbor 5G", False)
    for ch in "rightpass":
        app.keyboard.type_char(ch, shifted=False)
    app.keyboard.press("DONE")
    app.after_keyboard()
    wait_for_job(app)
    assert app.wifi_result == (True, "Connected to Neighbor 5G")
    assert not app.can_retry()
    press(app, "GREEN")
    assert app.page == "network"


def test_join_open_and_saved_networks(app):
    app.go("wifi_scan")
    wait_for_job(app)
    app.wifi_sel = 3                                  # Coffee Shop Guest: open
    press(app, "GREEN")
    assert app.last_connect == {"ssid": "Coffee Shop Guest", "hidden": False, "saved": False}
    wait_for_job(app)
    assert app.wifi_result[0]
    app.go("wifi_scan")
    wait_for_job(app)
    saved = [i for i, (k, n) in enumerate(app.wifi_rows()) if k == "net" and n["ssid"] == "Old Cafe"][0]
    app.wifi_sel = saved
    press(app, "GREEN")
    assert app.last_connect == {"ssid": "Old Cafe", "hidden": False, "saved": True}
    wait_for_job(app)
    assert app.wifi_after == "Old Cafe"


def test_join_hidden_network(app):
    app.go("wifi_scan")
    wait_for_job(app)
    app.wifi_sel = 6
    press(app, "GREEN")
    assert app.keyboard.title == "Network name" and app.typing == ("name",)
    app.keyboard.press("DONE")                        # empty name: back to the list
    app.after_keyboard()
    assert app.keyboard is None and app.page == "wifi_scan"
    press(app, "GREEN")
    for ch in "  Secret Net ":
        app.keyboard.type_char(ch, shifted=False)
    app.keyboard.press("DONE")
    app.after_keyboard()
    assert app.typing == ("password", "Secret Net", True) and app.keyboard.min_len == 0
    assert "leave empty" in app.keyboard.prompt
    app.keyboard.press("DONE")
    app.after_keyboard()
    assert app.last_connect == {"ssid": "Secret Net", "hidden": True, "saved": False}


def test_keyboard_cancel_and_buttons(app):
    app.go("wifi_scan")
    wait_for_job(app)
    app.wifi_sel = 1
    press(app, "GREEN")
    press(app, "GREEN")                                   # types "q" on the keyboard
    assert app.keyboard.text == "q"
    press(app, "RED")                                   # backspace, not back
    assert app.keyboard.text == ""
    app.keyboard_key(key(pygame.K_ESCAPE))
    assert app.keyboard is None and app.page == "wifi_scan"


def test_connect_failure_result(app, monkeypatch):
    def broken(*args):
        raise RuntimeError("radio fell off")
    patch_app(monkeypatch, "settings", "connect_job", broken)
    app.start_connect("X")
    wait_for_job(app)
    assert app.wifi_result == (False, "radio fell off") and app.wifi_after is None
    assert not app.can_retry()
    rect = taps_of(app, "result")[0][0]
    app.tap(rect.center)
    assert app.page == "network"


def test_retry_saved_network_failure(app, monkeypatch):
    patch_app(monkeypatch, "settings", "connect_job", lambda *a: (False, "Timed out", "HomeNet"))
    app.start_connect("Old Cafe", use_saved=True)
    wait_for_job(app)
    assert app.can_retry()
    assert [v for r, v in taps_of(app, "result")] == [0, 1]
    rect = taps_of(app, "result")[1][0]
    app.tap(rect.center)
    assert app.page == "network"


def test_scan_error(app, monkeypatch):
    def broken():
        raise wifi.WifiError("Wi-Fi is turned off")
    monkeypatch.setattr(wifi, "scan", broken)
    app.go("wifi_scan")
    wait_for_job(app)
    assert app.wifi == [] and app.message == "Wi-Fi is turned off"
    assert [k for k, _ in app.wifi_rows()] == ["other", "rescan"]


def test_forget_saved_network(app):
    app.go("saved")
    assert app.saved == ["HomeNet", "Old Cafe"] and app.active_name == "HomeNet"
    press(app, "GREEN")
    assert app.confirm == "forget:HomeNet"
    assert app.confirm_note == "You will be disconnected from it."
    press(app, "DOWN", "GREEN")
    assert app.saved == ["Old Cafe"] and app.message == "Forgot HomeNet"
    press(app, "DOWN", "GREEN")
    assert app.confirm == "forget:Old Cafe" and app.confirm_note == ""
    press(app, "GREEN")                                   # Cancel
    assert app.saved == ["Old Cafe"]
    rect = taps_of(app, "saved_row")[0][0]
    app.tap(rect.center)
    assert app.confirm == "forget:Old Cafe"
    assert app_attr("settings", "confirm_title")(app.confirm) == "Forget this network?"


def test_failed_forget_is_not_shown_as_done(app, monkeypatch):
    app.go("saved")
    monkeypatch.setattr(wifi, "forget", lambda name: (False, "Not allowed to change Wi-Fi"))
    app.do_forget("HomeNet")
    assert app.message == "Not allowed to change Wi-Fi" and app.message_ok is False
    monkeypatch.setattr(wifi, "forget", lambda name: (True, "Forgot HomeNet"))
    app.do_forget("HomeNet")
    assert app.message_ok is True


def test_saved_page_empty(app, monkeypatch):
    monkeypatch.setattr(wifi, "saved_networks", lambda: [])
    app.go("saved")
    press(app, "DOWN", "GREEN")
    assert app.confirm is None
    monkeypatch.setattr(wifi, "saved_networks", lambda: 1 / 0)
    app.load_saved()
    assert app.saved == [] and app.active_name is None


def test_connecting_page_ignores_buttons(app, monkeypatch):
    patch_app(monkeypatch, "settings", "connect_job", lambda *a: time.sleep(0.2) or (True, "ok", "X"))
    app.start_connect("X")
    press(app, "RED", "GREEN")
    assert app.page == "wifi_connecting"
    wait_for_job(app)


# ---- information pages --------------------------------------------------------------
def test_wifi_info_and_ip(app, monkeypatch):
    run = FakeRun({
        ("nmcli",): (0, "no:40:Other\nyes:78:My\\:Net\n", ""),
        ("hostname", "-I"): (0, "fe80::1 192.168.1.20 10.0.0.2\n", ""),
    })
    monkeypatch.setattr(subprocess, "run", run)
    assert app_attr("settings", "wifi_info")() == ("My:Net", "78")
    assert app_attr("settings", "ip_address")() == "192.168.1.20"
    run.replies[("nmcli",)] = (0, "no:40:Other\n", "")
    run.replies[("iwgetid",)] = (0, "Fallback\n", "")
    assert app_attr("settings", "wifi_info")() == ("Fallback", None)
    del run.replies[("iwgetid",)]
    assert app_attr("settings", "wifi_info")() == (None, None)


def test_network_rows(app, monkeypatch):
    monkeypatch.setattr(socket, "gethostname", lambda: "desk")
    monkeypatch.setattr(getpass, "getuser", lambda: "pi")
    run = FakeRun({("nmcli",): (0, "yes:78:Home\n", ""), ("hostname", "-I"): (0, "192.168.1.20\n", "")})
    monkeypatch.setattr(subprocess, "run", run)
    rows = app_attr("settings", "network_rows")()
    assert rows == [("Wi-Fi", "Home", "ok"), ("Signal", "78%", None), ("IP address", "192.168.1.20", "ok"),
                    ("Name", "desk.local", None), ("Log in with", "ssh pi@192.168.1.20", None)]
    run.replies[("nmcli",)] = (0, "", "")
    rows = app_attr("settings", "network_rows")()
    assert rows[0] == ("Wi-Fi", "not on Wi-Fi", None) and rows[1] == ("Signal", "-", None)
    run.replies[("hostname", "-I")] = (1, "", "")
    rows = app_attr("settings", "network_rows")()
    assert rows[0] == ("Wi-Fi", "not connected", "bad")
    assert rows[2] == ("IP address", "none", "bad")
    assert rows[4] == ("Log in with", "ssh pi@desk.local", None)


def test_status_rows(app, monkeypatch):
    import status_server
    import urllib.request
    monkeypatch.setattr(socket, "gethostname", lambda: "desk")
    monkeypatch.setattr(subprocess, "run", FakeRun({("hostname", "-I"): (0, "10.1.2.3\n", "")}))

    def down(*a, **k):
        raise OSError("refused")
    monkeypatch.setattr(urllib.request, "urlopen", down)
    rows = app_attr("settings", "status_rows")()
    assert rows == [("Receiver", "NOT running", "bad"), ("Host", "desk.local", None),
                    ("IP address", "10.1.2.3", None), ("Port", "8765", None),
                    ("Password", "created when the receiver first starts", None), ("Sessions", "0", None)]
    with open(status_server.TOKEN_FILE, "w") as f:
        f.write("tok123\n")
    status_server.apply_event("s", "p", "working")

    class Ok:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(urllib.request, "urlopen", lambda url, timeout: Ok())
    rows = app_attr("settings", "status_rows")()
    assert rows[0] == ("Receiver", "running", "ok")
    assert rows[4] == ("Password", "tok123", None) and rows[5] == ("Sessions", "1", None)
    monkeypatch.setenv("DESK_STATUS_TOKEN", "envtok")
    assert app_attr("settings", "status_rows")()[4] == ("Password", "envtok", None)


PROC = {
    "/sys/class/thermal/thermal_zone0/temp": "72500\n",
    "/proc/meminfo": "MemTotal:        3884356 kB\nMemFree:  100 kB\nMemAvailable:    2936012 kB\n",
    "/proc/uptime": "93784.12 1000.0\n",
    "/proc/device-tree/model": "Raspberry Pi 4 Model B Rev 1.5\x00",
}


def test_system_rows(app, monkeypatch):
    import shutil
    from collections import namedtuple
    fake_files(monkeypatch, PROC)
    monkeypatch.setattr(subprocess, "run", FakeRun({("vcgencmd",): (0, "throttled=0x50000\n", "")}))
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(64e9, 52.3e9, 11.7e9))
    assert app_attr("settings", "system_rows")() == [
        ("Temperature", "72.5 C", "warn"), ("Memory", "2.8 of 3.7 GB free", None),
        ("Disk", "11.7 GB free", None), ("Uptime", "1 days 2 h", None),
        ("Power", "Dipped since boot", "warn"), ("Model", "Raspberry Pi 4 Model B Rev 1.5", None)]


def test_system_rows_nothing_available(app, monkeypatch):
    import shutil
    fake_files(monkeypatch, {path: FileNotFoundError(path) for path in PROC})
    monkeypatch.setattr(subprocess, "run", FakeRun())

    def no_disk(path):
        raise OSError("no")
    monkeypatch.setattr(shutil, "disk_usage", no_disk)
    assert app_attr("settings", "system_rows")() == [("System", "no information available here", None)]


@pytest.mark.parametrize("seconds,text", [(59, "0 min"), (3599, "59 min"), (3600, "1 h 0 min"),
                                          (86399, "23 h 59 min"), (90000, "1 days 1 h")])
def test_uptime_text(app, monkeypatch, seconds, text):
    fake_files(monkeypatch, {"/proc/uptime": "%d.5 1\n" % seconds})
    assert app_attr("settings", "uptime_text")() == text


@pytest.mark.parametrize("out,result", [
    ("throttled=0x0", ("OK", "ok")), ("throttled=0x50005", ("Under-voltage right now", "bad")),
    ("throttled=0x4", ("Throttled right now", "bad")), ("throttled=0x20000", ("Dipped since boot", "warn")),
    ("", None), ("throttled=zz", None),
])
def test_power_health(app, monkeypatch, out, result):
    monkeypatch.setattr(subprocess, "run", FakeRun({("vcgencmd",): (0, out, "")}))
    assert app_attr("settings", "power_health")() == result


@pytest.mark.parametrize("temp,tone", [("85000", "bad"), ("80000", "bad"), ("69999", "ok"), ("70000", "warn")])
def test_temperature_tone(app, monkeypatch, temp, tone):
    fake_files(monkeypatch, {"/sys/class/thermal/thermal_zone0/temp": temp})
    monkeypatch.setattr(subprocess, "run", FakeRun())
    rows = app_attr("settings", "system_rows")()
    assert rows[0][0] == "Temperature" and rows[0][2] == tone


def test_info_pages_refresh_every_two_seconds(app, monkeypatch):
    fake = freeze_time(monkeypatch)
    count = []
    monkeypatch.setitem(app_attr("settings", "INFO_PAGES"), "system",
                        ("System", lambda: count.append(1) or [("GREEN", "b", None)], ""))
    app.go("system")
    app.draw()
    app.draw()
    assert len(count) == 1
    fake.advance(2.5)
    app.draw()
    assert len(count) == 2
    press(app, "GREEN")
    assert app.page == "menu"


# ---- main loop ------------------------------------------------------------------------
def test_main_loop_key_mapping(settings, monkeypatch):
    App = app_attr("settings", "App")
    acts = recorder(monkeypatch, App, "act")
    script = [
        (["GREEN"], []),                            # opens Network
        (["YELLOW"], []),
        ([], [key(pygame.K_UP), key(pygame.K_DOWN), key(pygame.K_LEFT), key(pygame.K_RIGHT)]),
        ([], [key(pygame.K_ESCAPE), key(pygame.K_SPACE), key(pygame.K_BACKSPACE)]),
        ([], [key(pygame.K_RETURN), key(pygame.K_a), key(pygame.K_LCTRL)]),
    ]
    made, clock = run_main(monkeypatch, settings, script)
    assert acts == ["GREEN", "YELLOW", "UP", "DOWN", "LEFT", "RIGHT", "RED", "GREEN", "RED", "GREEN", "RED"]
    assert made[0].closed
    assert set(clock.ticks) == {10}


def test_main_loop_keyboard_gets_real_keys(settings, monkeypatch):
    App = app_attr("settings", "App")
    keys = recorder(monkeypatch, App, "keyboard_key")
    acts = recorder(monkeypatch, App, "act")
    taps = recorder(monkeypatch, App, "tap")
    script = [([], [click((5, 5)), click((5, 5), button=3)])]
    original_init = App.__init__

    def init(self, screen):
        original_init(self, screen)
        self.begin_name()
    monkeypatch.setattr(App, "__init__", init)
    script += [([], [key(pygame.K_x, unicode="x"), key(pygame.K_ESCAPE)]), ([], [key(pygame.K_ESCAPE)])]
    made, clock = run_main(monkeypatch, settings, script)
    assert [e.key for e in keys] == [pygame.K_x, pygame.K_ESCAPE]
    assert acts == ["RED"]
    assert taps == [(5, 5)]
    assert clock.ticks[0] == 30                     # faster while typing
