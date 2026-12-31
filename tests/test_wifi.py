import subprocess

import pytest

import wifi
from support import FakeRun


@pytest.mark.parametrize("line,fields", [
    ("yes:78:Home", ["yes", "78", "Home"]),
    (r"*:My\:Net:55:WPA2", ["*", "My:Net", "55", "WPA2"]),
    (r"a\\b:c", ["a\\b", "c"]),
    ("", [""]),
    ("trailing:", ["trailing", ""]),
])
def test_split_terse(line, fields):
    assert wifi.split_terse(line) == fields


@pytest.mark.parametrize("text,message", [
    ("Error: Secrets were required, but not provided", "Wrong password"),
    ("activation failed (7)", "Wrong password"),
    ("Error: No network with SSID 'x' found.", "Network not found. Is it in range?"),
    ("timeout", "Timed out"),
    ("Error: Not authorized to control networking.", "Not allowed (needs admin rights)"),
    ("Wi-Fi radio is disabled", "Wi-Fi is turned off"),
    ("something else", "Couldn't connect"),
])
def test_explain(text, message):
    assert wifi.explain(text) == message


# ---- pretend networks (used in test mode) ------------------------------------
def test_fake_mode_is_on_in_dry_run():
    assert wifi.FAKE is True


def test_fake_scan_order():
    nets = wifi.scan()
    assert nets[0] == {"ssid": "HomeNet", "signal": 82, "secured": True, "in_use": True, "saved": True}
    assert [n["ssid"] for n in nets] == ["HomeNet", "Neighbor 5G", "Old Cafe", "Coffee Shop Guest",
                                         "Mike's iPhone", "Linksys"]
    assert [n["saved"] for n in nets] == [True, False, True, False, False, False]


def test_fake_connect_and_forget():
    assert wifi.connect("Linksys", "wrong-one") == (False, "Wrong password")
    assert wifi.active_connection() == "HomeNet"
    assert wifi.connect("Linksys", "right") == (True, "Connected to Linksys")
    assert wifi.active_connection() == "Linksys"
    assert wifi.saved_networks() == ["HomeNet", "Old Cafe", "Linksys"]
    assert wifi.forget("Linksys") == (True, "Forgot Linksys")
    assert wifi.active_connection() is None
    assert wifi.saved_networks() == ["HomeNet", "Old Cafe"]


# ---- real mode, with nmcli faked ---------------------------------------------
@pytest.fixture
def nmcli(monkeypatch):
    monkeypatch.setattr(wifi, "FAKE", False)
    monkeypatch.setattr(wifi.time, "sleep", lambda s: None)
    run = FakeRun()
    monkeypatch.setattr(subprocess, "run", run)
    return run


SAVED = "Home:802-11-wireless\nWired:802-3-ethernet\nCafe:wifi\n"


def test_saved_networks(nmcli):
    nmcli.replies[("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show")] = (0, SAVED, "")
    assert wifi.saved_networks() == ["Home", "Cafe"]


def test_saved_networks_error(nmcli):
    nmcli.replies[("nmcli",)] = (10, "", "Error: Not authorized to control networking.")
    nmcli.replies[("sudo",)] = (1, "", "sudo: a password is required")
    with pytest.raises(wifi.WifiError):
        wifi.saved_networks()
    assert nmcli.calls[1][:3] == ["sudo", "-n", "nmcli"]


def test_active_connection(nmcli):
    nmcli.replies[("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active")] = (
        0, "Wired:802-3-ethernet\nCafe:802-11-wireless\n", "")
    assert wifi.active_connection() == "Cafe"
    nmcli.replies[("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active")] = (1, "", "x")
    assert wifi.active_connection() is None


def test_scan_dedupes_and_sorts(nmcli):
    listing = "\n".join([
        " :Neighbor:40:WPA2",
        " :Neighbor:60:WPA2",            # same name on another band: the stronger one stays
        "*:Home:50:WPA2",
        " :Home:90:WPA2",                # the one in use wins over a stronger duplicate
        " ::70:WPA2",                    # hidden network: skipped
        " :Open Cafe:60:",
        " :Dash:60:--",
        " :Bad:x:WPA2",
        "short:line",
    ])
    nmcli.replies[("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY")] = (0, listing, "")
    nmcli.replies[("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show")] = (0, "Home:wifi\n", "")
    nets = wifi.scan()
    assert nets == [
        {"ssid": "Home", "signal": 50, "secured": True, "in_use": True, "saved": True},
        {"ssid": "Dash", "signal": 60, "secured": False, "in_use": False, "saved": False},
        {"ssid": "Neighbor", "signal": 60, "secured": True, "in_use": False, "saved": False},
        {"ssid": "Open Cafe", "signal": 60, "secured": False, "in_use": False, "saved": False},
        {"ssid": "Bad", "signal": 0, "secured": True, "in_use": False, "saved": False},
    ]
    assert nmcli.calls[0][-2:] == ["--rescan", "yes"]


def test_scan_turns_radio_on_once(nmcli):
    nmcli.replies[("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY")] = (10, "", "Wi-Fi is disabled")
    nmcli.replies[("nmcli", "radio")] = (0, "", "")
    with pytest.raises(wifi.WifiError, match="Wi-Fi is turned off"):
        wifi.scan()
    assert ["nmcli", "radio", "wifi", "on"] in nmcli.calls
    assert sum(1 for c in nmcli.calls if "IN-USE,SSID,SIGNAL,SECURITY" in c) == 2


def connect_replies(nmcli, saved, active, result):
    nmcli.replies[("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show")] = (0, saved, "")
    nmcli.replies[("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show", "--active")] = (0, active, "")
    nmcli.replies[("nmcli", "--wait", "40")] = result
    nmcli.replies[("nmcli", "--wait", "20")] = (0, "", "")
    nmcli.replies[("nmcli", "connection", "delete")] = (0, "", "")


def test_connect_new_network(nmcli):
    connect_replies(nmcli, "Home:wifi\n", "Home:wifi\n", (0, "ok", ""))
    assert wifi.connect("Cafe", "pw123456") == (True, "Connected to Cafe")
    assert ["nmcli", "--wait", "40", "device", "wifi", "connect", "Cafe", "password", "pw123456"] in nmcli.calls


def test_connect_failure_cleans_up_and_goes_back(nmcli):
    connect_replies(nmcli, "Home:wifi\n", "Home:wifi\n", (4, "", "Secrets were required"))
    assert wifi.connect("Cafe", "badpass1", hidden=True) == (False, "Wrong password")
    assert ["nmcli", "--wait", "40", "device", "wifi", "connect", "Cafe", "password", "badpass1",
            "hidden", "yes"] in nmcli.calls
    assert ["nmcli", "connection", "delete", "id", "Cafe"] in nmcli.calls
    assert ["nmcli", "--wait", "20", "connection", "up", "id", "Home"] in nmcli.calls


def test_connect_saved_network(nmcli):
    connect_replies(nmcli, "Home:wifi\nCafe:wifi\n", "Home:wifi\n", (4, "", "timed out"))
    assert wifi.connect("Cafe", use_saved=True) == (False, "Timed out")
    assert ["nmcli", "--wait", "40", "connection", "up", "id", "Cafe"] in nmcli.calls
    assert ["nmcli", "connection", "delete", "id", "Cafe"] not in nmcli.calls     # kept: it was saved before


def set_aside_replies(nmcli):
    nmcli.replies[("nmcli", "-g")] = (0, "u-123\nyes\n", "")
    nmcli.replies[("nmcli", "connection", "modify")] = (0, "", "")


def test_connect_new_password_replaces_saved_entry(nmcli):
    connect_replies(nmcli, "Cafe:wifi\n", "", (0, "", ""))
    set_aside_replies(nmcli)
    assert wifi.connect("Cafe", "newpass1") == (True, "Connected to Cafe")
    aside = nmcli.calls.index(["nmcli", "connection", "modify", "uuid", "u-123", "connection.id",
                               "Cafe (saved)", "connection.autoconnect", "no"])
    join = nmcli.calls.index(["nmcli", "--wait", "40", "device", "wifi", "connect", "Cafe", "password", "newpass1"])
    assert aside < join
    assert nmcli.calls[-1] == ["nmcli", "connection", "delete", "uuid", "u-123"]     # the old entry goes


def test_wrong_new_password_keeps_the_saved_entry(nmcli):
    connect_replies(nmcli, "Cafe:wifi\n", "Cafe:wifi\n", (4, "", "Secrets were required"))
    set_aside_replies(nmcli)
    assert wifi.connect("Cafe", "wrongpw1") == (False, "Wrong password")
    assert ["nmcli", "connection", "delete", "uuid", "u-123"] not in nmcli.calls
    failed = nmcli.calls.index(["nmcli", "connection", "delete", "id", "Cafe"])       # the new, failed entry
    back = nmcli.calls.index(["nmcli", "connection", "modify", "uuid", "u-123", "connection.id", "Cafe",
                              "connection.autoconnect", "yes"])
    assert failed < back
    assert nmcli.calls[-1] == ["nmcli", "--wait", "20", "connection", "up", "uuid", "u-123"]


def test_new_password_when_the_entry_cannot_be_set_aside(nmcli):
    connect_replies(nmcli, "Cafe:wifi\n", "", (0, "", ""))
    nmcli.replies[("nmcli", "-g")] = (10, "", "Error")
    assert wifi.connect("Cafe", "newpass1") == (True, "Connected to Cafe")
    delete = nmcli.calls.index(["nmcli", "connection", "delete", "id", "Cafe"])
    join = nmcli.calls.index(["nmcli", "--wait", "40", "device", "wifi", "connect", "Cafe", "password", "newpass1"])
    assert delete < join


def test_forget(nmcli):
    nmcli.replies[("nmcli", "connection", "delete")] = (0, "", "")
    assert wifi.forget("Cafe") == (True, "Forgot Cafe")
    nmcli.replies[("nmcli", "connection", "delete")] = (10, "", "Error: unknown connection 'X' not found")
    assert wifi.forget("X") == (False, "Network not found. Is it in range?")


def test_run_handles_timeouts_and_missing_programs(monkeypatch):
    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("nmcli", 1)
    monkeypatch.setattr(subprocess, "run", timeout)
    assert wifi._run(["nmcli"], 1) == (124, "", "timeout")
    monkeypatch.setattr(subprocess, "run", FakeRun())
    code, out, err = wifi._run(["nmcli"], 1)
    assert (code, out) == (127, "") and "nmcli" in err
