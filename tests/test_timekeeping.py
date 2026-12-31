import datetime
import json
import os
import wave

import pytest

import timekeeping as tk
from support import FakeRun


def dt(hour, minute=0, second=0):
    return datetime.datetime(2026, 6, 9, hour, minute, second)


# ---- settings -------------------------------------------------------------
def test_settings_round_trip_keeps_other_keys():
    tk.set_setting("a", 1)
    tk.set_setting("b", [1, 2])
    tk.set_setting("a", 3)
    assert tk.get_setting("a") == 3
    assert tk.get_setting("b") == [1, 2]
    assert tk.get_setting("missing", "dflt") == "dflt"


def test_settings_survive_damaged_file():
    with open(tk.SETTINGS_FILE, "w") as f:
        f.write("{not json")
    assert tk.get_setting("x", 5) == 5
    with open(tk.SETTINGS_FILE, "w") as f:
        json.dump([1, 2], f)                 # valid JSON but not a dict
    assert tk.get_setting("x", 6) == 6
    tk.set_setting("x", 7)
    assert tk.get_setting("x") == 7


def test_use_24h():
    assert tk.use_24h() is False
    tk.set_setting("clock_24h", True)
    assert tk.use_24h() is True


# ---- formatting -------------------------------------------------------------
@pytest.mark.parametrize("hour,minute,h24,seconds,expected", [
    (21, 41, False, False, "9:41 PM"),
    (21, 41, True, False, "21:41"),
    (0, 5, False, False, "12:05 AM"),
    (12, 0, False, False, "12:00 PM"),
    (9, 7, True, False, "09:07"),
    (21, 41, False, True, "9:41:07 PM"),
    (21, 41, True, True, "21:41:07"),
])
def test_format_time(hour, minute, h24, seconds, expected):
    assert tk.format_time(dt(hour, minute, 7), h24, seconds) == expected


def test_format_time_reads_setting_when_not_given():
    tk.set_setting("clock_24h", True)
    assert tk.format_time(dt(15, 30)) == "15:30"


def test_format_date():
    assert tk.format_date(dt(10)) == "Tuesday, June 9"


@pytest.mark.parametrize("seconds,kwargs,expected", [
    (272.07, {}, "04:32"),
    (272.07, {"hundredths": True}, "04:32.07"),
    (272.07, {"compact": True}, "4:32"),
    (3723, {}, "1:02:03"),
    (3723, {"compact": True}, "1:02:03"),
    (-5, {}, "00:00"),
    (0.29, {"hundredths": True}, "00:00.29"),
    (59.999, {}, "00:59"),
])
def test_format_duration(seconds, kwargs, expected):
    assert tk.format_duration(seconds, **kwargs) == expected


@pytest.mark.parametrize("remaining,expected", [(0.2, "00:01"), (0, "00:00"), (60, "01:00"), (60.01, "01:01")])
def test_format_countdown_rounds_up(remaining, expected):
    assert tk.format_countdown(remaining) == expected


# ---- countdowns ---------------------------------------------------------------
def test_countdown_lifecycle():
    cd = tk.cd_new(60)
    assert cd == {"length": 60.0, "end": None, "left": 60.0}
    assert tk.cd_state(cd, 0) == "idle"
    tk.cd_start(cd, 100)
    assert cd["end"] == 160
    assert tk.cd_state(cd, 130) == "running"
    assert tk.cd_remaining(cd, 130) == 30
    tk.cd_pause(cd, 130)
    assert tk.cd_state(cd, 500) == "paused"
    assert tk.cd_remaining(cd, 500) == 30
    tk.cd_start(cd, 1000)
    assert cd["end"] == 1030
    assert tk.cd_state(cd, 1030) == "ringing"
    assert tk.cd_remaining(cd, 2000) == 0
    tk.cd_start(cd, 2000)                      # already has an end: unchanged
    assert cd["end"] == 1030
    tk.cd_reset(cd)
    assert tk.cd_state(cd, 0) == "idle" and cd["left"] == 60
    tk.cd_set_length(cd, 120)
    assert cd == {"length": 120.0, "end": None, "left": 120.0}


def test_countdown_start_after_running_out_restarts_full_length():
    cd = {"length": 30.0, "end": None, "left": 0.0}
    tk.cd_start(cd, 10)
    assert cd["end"] == 40


def test_pause_when_not_running_does_nothing():
    cd = tk.cd_new(30)
    tk.cd_pause(cd, 5)
    assert cd == tk.cd_new(30)


# ---- stopwatch ----------------------------------------------------------------
def test_stopwatch_lifecycle():
    sw = tk.sw_new()
    assert tk.sw_elapsed(sw, 50) == 0
    tk.sw_lap(sw, 50)                          # not running: no lap
    assert sw["laps"] == []
    tk.sw_start(sw, 100)
    tk.sw_start(sw, 105)                       # already running: start unchanged
    assert sw["start"] == 100
    assert tk.sw_elapsed(sw, 110) == 10
    tk.sw_lap(sw, 110)
    tk.sw_stop(sw, 120)
    assert sw["running"] is False and sw["elapsed"] == 20
    tk.sw_stop(sw, 130)
    assert sw["elapsed"] == 20
    tk.sw_start(sw, 200)
    assert tk.sw_elapsed(sw, 205) == 25
    tk.sw_lap(sw, 205)
    assert sw["laps"] == [10, 25]
    tk.sw_reset(sw)
    assert sw == tk.sw_new()


def test_stopwatch_keeps_at_most_99_laps():
    sw = tk.sw_new()
    tk.sw_start(sw, 0)
    for i in range(120):
        tk.sw_lap(sw, i)
    assert len(sw["laps"]) == 99


# ---- pomodoro -----------------------------------------------------------------
def test_pomodoro_cycle():
    p = tk.pomo_new()
    assert p["phase"] == "focus" and p["cd"]["length"] == 25 * 60
    phases = []
    for _ in range(8):
        tk.pomo_advance(p)
        phases.append(p["phase"])
    assert phases == ["short", "focus", "short", "focus", "short", "focus", "long", "focus"]
    assert p["done"] == 4
    assert p["cd"]["length"] == tk.POMO_LENGTHS["focus"]


# ---- saved clock -----------------------------------------------------------------
def test_load_clock_defaults():
    clock = tk.load_clock()
    assert clock["stopwatch"] == tk.sw_new()
    assert clock["timer"] == tk.cd_new(tk.TIMER_DEFAULT)
    assert clock["pomodoro"] == tk.pomo_new()
    assert clock["world"] == tk.DEFAULT_WORLD
    assert clock["tab"] == "Clock" and clock["face"] == "analog"


def test_load_clock_round_trip():
    clock = tk.load_clock()
    tk.sw_start(clock["stopwatch"], 5)
    clock["world"] = ["Asia/Tokyo"]
    clock["tab"] = "Pomodoro"
    clock["face"] = "digital"
    tk.save_clock(clock)
    assert tk.load_clock() == clock


def test_load_clock_replaces_damaged_parts():
    data = {
        "stopwatch": {"running": "yes"},
        "timer": {"length": 0, "left": 0, "end": None},
        "pomodoro": {"phase": "nap", "done": 0, "cd": tk.cd_new(5)},
        "world": ["A", "B", "C", "D", "E", "F", "G"],
        "tab": 6,
        "face": "sundial",
    }
    with open(tk.CLOCK_FILE, "w") as f:
        json.dump(data, f)
    clock = tk.load_clock()
    assert clock["stopwatch"] == tk.sw_new()
    assert clock["timer"] == tk.cd_new(tk.TIMER_DEFAULT)
    assert clock["pomodoro"] == tk.pomo_new()
    assert clock["world"] == ["A", "B", "C", "D", "E"]
    assert clock["tab"] == "Pomodoro"                       # old tab numbers become names
    assert clock["face"] == "analog"
    for number, name in enumerate(["Stopwatch", "Timer", "Pomodoro", "World Clock"]):
        with open(tk.CLOCK_FILE, "w") as f:
            json.dump({"tab": number}, f)
        assert tk.load_clock()["tab"] == name
    with open(tk.CLOCK_FILE, "w") as f:
        json.dump({"tab": True}, f)
    assert tk.load_clock()["tab"] == "Clock"


def test_load_clock_rejects_bad_world_and_bool_numbers():
    with open(tk.CLOCK_FILE, "w") as f:
        json.dump({"world": ["ok", 3], "tab": "1",
                   "timer": {"length": True, "left": 1, "end": None}}, f)
    clock = tk.load_clock()
    assert clock["world"] == tk.DEFAULT_WORLD
    assert clock["tab"] == "1"                              # a name; the Clock app ignores ones it does not know
    assert clock["timer"] == tk.cd_new(tk.TIMER_DEFAULT)


def test_save_clock_writes_into_state_dir():
    tk.save_clock(tk.load_clock())
    assert os.path.dirname(tk.CLOCK_FILE) == os.environ["DESK_STATE_DIR"]
    assert os.path.exists(tk.CLOCK_FILE)
    assert not os.path.exists(tk.CLOCK_FILE + ".tmp")


# ---- alarms -----------------------------------------------------------------
def test_ringing_alarm_text_and_dismiss():
    clock = tk.load_clock()
    assert tk.ringing(clock, 100) == []
    tk.cd_start(clock["timer"], 0)
    tk.cd_start(clock["pomodoro"]["cd"], 0)
    assert tk.ringing(clock, 10_000) == ["timer", "pomodoro"]
    assert tk.alarm_text(clock, "timer") == ("Timer finished", "Time's up")
    assert tk.alarm_text(clock, "pomodoro") == ("Focus complete", "Time for a break")
    tk.dismiss(clock, "timer")
    assert tk.cd_state(clock["timer"], 10_000) == "idle"
    tk.dismiss(clock, "pomodoro")
    assert clock["pomodoro"]["phase"] == "short"
    assert tk.alarm_text(clock, "pomodoro") == ("Break over", "Back to focus")


def test_active_summary():
    clock = tk.load_clock()
    assert tk.active_summary(clock, 0) is None
    tk.sw_start(clock["stopwatch"], 0)
    assert tk.active_summary(clock, 65) == ("Stopwatch", "1:05")
    tk.cd_start(clock["timer"], 0)                       # 5 minutes
    assert tk.active_summary(clock, 0.5) == ("Timer", "5:00")
    tk.cd_start(clock["pomodoro"]["cd"], -1490)          # 25 min started earlier: 10 s left
    assert tk.active_summary(clock, 0) == ("Focus", "0:10")
    assert tk.active_summary(clock, 400) == ("Stopwatch", "6:40")   # both rang


def test_alarm_wav_is_made_once(monkeypatch):
    monkeypatch.setattr(tk, "_alarm_file", [None])
    path = tk.alarm_wav()
    assert tk.alarm_wav() == path
    with wave.open(path) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (2, 2, 22050)
        assert w.getnframes() == int(22050 * 0.14) * 2 + int(22050 * 0.08) * 2 + int(22050 * 0.24)


def test_play_alarm_ignores_missing_sound(monkeypatch):
    import hardware

    def broken(path):
        raise OSError("no aplay")
    monkeypatch.setattr(hardware, "play_wav", broken)
    tk.play_alarm()
    played = []
    monkeypatch.setattr(hardware, "play_wav", played.append)
    tk.play_alarm()
    assert played == [tk.alarm_wav()]


# ---- time zones -------------------------------------------------------------
def test_zone_label():
    assert tk.zone_label("America/Chicago") == "Central Time"
    assert tk.zone_label("America/Port_of_Spain") == "Port of Spain"


def test_zone_now_unknown_zone():
    assert tk.zone_now("Not/AZone") is None


def tz(hours, minutes=0):
    return datetime.timezone(datetime.timedelta(hours=hours, minutes=minutes))


@pytest.mark.parametrize("zone_dt,local_dt,expected", [
    (datetime.datetime(2026, 6, 9, 12, tzinfo=tz(0)), datetime.datetime(2026, 6, 9, 12, tzinfo=tz(0)),
     "Today, Same time"),
    (datetime.datetime(2026, 6, 10, 3, tzinfo=tz(9)), datetime.datetime(2026, 6, 9, 13, tzinfo=tz(-5)),
     "Tomorrow, +14 hr"),
    (datetime.datetime(2026, 6, 8, 22, tzinfo=tz(-10)), datetime.datetime(2026, 6, 9, 3, tzinfo=tz(-5)),
     "Yesterday, -5 hr"),
    (datetime.datetime(2026, 6, 9, 23, 30, tzinfo=tz(5, 30)), datetime.datetime(2026, 6, 9, 13, tzinfo=tz(-5)),
     "Today, +10:30 hr"),
    (datetime.datetime(2026, 6, 11, 3, tzinfo=tz(9)), datetime.datetime(2026, 6, 9, 13, tzinfo=tz(-5)),
     "+14 hr"),
])
def test_relative_label(zone_dt, local_dt, expected):
    assert tk.relative_label(zone_dt, local_dt) == expected


def test_current_timezone(monkeypatch):
    import subprocess
    run = FakeRun({("timedatectl",): (0, "America/Denver\n", "")})
    monkeypatch.setattr(subprocess, "run", run)
    assert tk.current_timezone() == "America/Denver"
    assert run.calls == [["timedatectl", "show", "-p", "Timezone", "--value"]]


def test_current_timezone_falls_back(monkeypatch, tmp_path):
    import subprocess
    from support import fake_files
    monkeypatch.setattr(subprocess, "run", FakeRun({("timedatectl",): (1, "", "nope")}))
    fake_files(monkeypatch, {"/etc/timezone": "Europe/Paris\n"})
    assert tk.current_timezone() == "Europe/Paris"
    fake_files(monkeypatch, {"/etc/timezone": FileNotFoundError("x")})
    assert tk.current_timezone() == ""
