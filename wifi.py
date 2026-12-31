"""wifi.py - find, join, and forget Wi-Fi networks, using NetworkManager (nmcli).

Everything here can block for a while (scanning takes a few seconds, joining up
to about 40), so call it from a background thread. Nothing here draws anything.

    scan()                  -> [{"ssid", "signal", "secured", "in_use", "saved"}, ...]
    saved_networks()        -> ["Home", "Cafe", ...]  names of remembered networks
    connect(ssid, password=None, hidden=False, use_saved=False) -> (ok, message)
    forget(name)            -> (ok, message)

connect() puts things back if it fails: the half-made network entry is removed and
the previous network is joined again, so a typo in a password does not leave the
device offline.

Set DESK_WIFI_FAKE=1 (or DESK_SETTINGS_DRY_RUN=1) to use a pretend set of networks
instead of nmcli, for trying the screens on a laptop. In that mode any password
that starts with "wrong" is rejected, and anything else works.
"""

import os
import subprocess
import time

FAKE = bool(os.environ.get("DESK_WIFI_FAKE") or os.environ.get("DESK_SETTINGS_DRY_RUN"))


class WifiError(Exception):
    pass


# --------------------------------------------------------------------------
# Talking to nmcli
# --------------------------------------------------------------------------
def _run(cmd, timeout):
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except Exception as error:
        return 127, "", str(error)


def _nmcli(args, timeout=20):
    """Run nmcli, trying again with sudo if it says the user is not allowed to."""
    code, out, err = _run(["nmcli"] + args, timeout)
    if code != 0 and ("not authorized" in err.lower() or "insufficient privileges" in err.lower()):
        code, out, err = _run(["sudo", "-n", "nmcli"] + args, timeout)
    return code, out, err


def split_terse(line):
    """Split one line of 'nmcli -t' output. Fields are separated by colons, and a
    colon or backslash inside a field is written \\: or \\\\."""
    fields, current, i = [], "", 0
    while i < len(line):
        ch = line[i]
        if ch == "\\" and i + 1 < len(line):
            current += line[i + 1]
            i += 2
        elif ch == ":":
            fields.append(current)
            current, i = "", i + 1
        else:
            current += ch
            i += 1
    fields.append(current)
    return fields


def explain(text):
    """Turn nmcli's error text into something a person can act on."""
    t = text.lower()
    if "secrets were required" in t or "(7)" in t or "authentication" in t or "wrong password" in t:
        return "Wrong password"
    if "no network with ssid" in t or "not found" in t:
        return "Network not found. Is it in range?"
    if "timeout" in t or "timed out" in t:
        return "Timed out"
    if "not authorized" in t or "insufficient privileges" in t:
        return "Not allowed (needs admin rights)"
    if "disabled" in t or "radio" in t:
        return "Wi-Fi is turned off"
    return "Couldn't connect"


# --------------------------------------------------------------------------
# Fake networks, for developing without a Pi
# --------------------------------------------------------------------------
_fake = {"active": "HomeNet", "saved": ["HomeNet", "Old Cafe"]}
_FAKE_NETS = [("HomeNet", 82, True), ("Neighbor 5G", 55, True), ("Old Cafe", 47, True),
              ("Coffee Shop Guest", 40, False), ("Mike's iPhone", 30, True), ("Linksys", 20, True)]


def _fake_scan():
    nets = [{"ssid": s, "signal": sig, "secured": sec, "in_use": s == _fake["active"],
             "saved": s in _fake["saved"]} for s, sig, sec in _FAKE_NETS]
    return sorted(nets, key=lambda n: (not n["in_use"], -n["signal"]))


# --------------------------------------------------------------------------
# What the rest of the device calls
# --------------------------------------------------------------------------
def saved_networks():
    """Names of the Wi-Fi networks the device remembers."""
    if FAKE:
        return list(_fake["saved"])
    code, out, err = _nmcli(["-t", "-f", "NAME,TYPE", "connection", "show"])
    if code != 0:
        raise WifiError(explain(err))
    names = []
    for line in out.splitlines():
        fields = split_terse(line)
        if len(fields) >= 2 and fields[1] in ("802-11-wireless", "wifi"):
            names.append(fields[0])
    return names


def active_connection():
    """The name of the Wi-Fi network the device is connected to now, or None."""
    if FAKE:
        return _fake["active"]
    code, out, err = _nmcli(["-t", "-f", "NAME,TYPE", "connection", "show", "--active"])
    if code != 0:
        return None
    for line in out.splitlines():
        fields = split_terse(line)
        if len(fields) >= 2 and fields[1] in ("802-11-wireless", "wifi"):
            return fields[0]
    return None


def scan(rescan=True):
    """Nearby networks, the connected one first and then strongest first. Each name
    appears once, even when a router broadcasts on several bands."""
    if FAKE:
        return _fake_scan()
    args = ["-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list",
            "--rescan", "yes" if rescan else "no"]
    code, out, err = _nmcli(args, timeout=30)
    if code != 0 and "disabled" in err.lower():           # the Wi-Fi radio is off: turn it on, once
        _nmcli(["radio", "wifi", "on"])
        time.sleep(3)
        code, out, err = _nmcli(args, timeout=30)
    if code != 0:
        raise WifiError(explain(err))
    try:
        saved = set(saved_networks())
    except WifiError:
        saved = set()
    best = {}
    for line in out.splitlines():
        fields = split_terse(line)
        if len(fields) < 4 or not fields[1]:          # a blank name is a hidden network
            continue
        in_use, ssid, signal, security = fields[0], fields[1], fields[2], fields[3]
        try:
            strength = int(signal)
        except ValueError:
            strength = 0
        entry = {"ssid": ssid, "signal": strength, "secured": security not in ("", "--"),
                 "in_use": in_use.strip() == "*", "saved": ssid in saved}
        old = best.get(ssid)
        if old is None or entry["in_use"] or (not old["in_use"] and strength > old["signal"]):
            best[ssid] = entry
    return sorted(best.values(), key=lambda n: (not n["in_use"], -n["signal"], n["ssid"].lower()))


def connect(ssid, password=None, hidden=False, use_saved=False):
    """Join a network. Returns (ok, message). On failure the previous network is restored."""
    if FAKE:
        if password and password.startswith("wrong"):
            return False, "Wrong password"
        _fake["active"] = ssid
        if ssid not in _fake["saved"]:
            _fake["saved"].append(ssid)
        return True, "Connected to %s" % ssid

    try:
        before = set(saved_networks())
    except WifiError:
        before = set()
    previous = active_connection()
    aside = None                                      # the saved entry, while a new password is tried
    if use_saved and ssid in before:
        args = ["--wait", "40", "connection", "up", "id", ssid]
    else:
        if password and ssid in before:               # a new password for a saved network
            aside = set_aside(ssid)
            if aside:
                before.discard(ssid)
            else:                                     # could not keep it: replace it, as before
                _nmcli(["connection", "delete", "id", ssid])
                before.discard(ssid)
        args = ["--wait", "40", "device", "wifi", "connect", ssid]
        if password:
            args += ["password", password]
        if hidden:
            args += ["hidden", "yes"]
    code, out, err = _nmcli(args, timeout=60)
    if code == 0:
        if aside:                                     # the new password works: drop the old entry
            _nmcli(["connection", "delete", "uuid", aside[0]])
        return True, "Connected to %s" % ssid
    message = explain(err or out)
    if ssid not in before:                            # remove the entry that failed
        _nmcli(["connection", "delete", "id", ssid])
    if aside:                                         # and put the saved one back, password and all
        uuid, autoconnect = aside
        _nmcli(["connection", "modify", "uuid", uuid, "connection.id", ssid,
                "connection.autoconnect", autoconnect])
        if previous == ssid:                          # it was in use: rejoin it
            _nmcli(["--wait", "20", "connection", "up", "uuid", uuid], timeout=30)
    if previous and previous != ssid:                 # and go back to where we were
        _nmcli(["--wait", "20", "connection", "up", "id", previous], timeout=30)
    return False, message


def set_aside(ssid):
    """Rename a saved network out of the way (and stop it joining by itself) while a
    new password is tried, so a wrong one does not lose it. Returns (uuid, the old
    autoconnect setting) to put it back with, or None if that was not possible."""
    code, out, err = _nmcli(["-g", "connection.uuid,connection.autoconnect",
                             "connection", "show", "id", ssid])
    lines = out.strip().splitlines()
    if code != 0 or len(lines) < 2 or not lines[0].strip():
        return None
    uuid, autoconnect = lines[0].strip(), lines[1].strip() or "yes"
    code, out, err = _nmcli(["connection", "modify", "uuid", uuid,
                             "connection.id", ssid + " (saved)", "connection.autoconnect", "no"])
    return (uuid, autoconnect) if code == 0 else None


def forget(name):
    """Remove a remembered network. Returns (ok, message)."""
    if FAKE:
        if name in _fake["saved"]:
            _fake["saved"].remove(name)
        if _fake["active"] == name:
            _fake["active"] = None
        return True, "Forgot %s" % name
    code, out, err = _nmcli(["connection", "delete", "id", name])
    if code != 0:
        return False, explain(err or out)
    return True, "Forgot %s" % name
