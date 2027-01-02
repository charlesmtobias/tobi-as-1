#!/usr/bin/env python3
"""connect_computer.py - connects a computer's Claude Code to the desk device.

Run it on the computer where you use Claude Code, with the code the device shows
(Claude app, hold the joystick's center: "Connect a computer"). The device serves this script with
its own address filled in, so the whole setup is one line:

    Mac / Linux:          curl -s http://tobi-as-1.local:8765/connect.py | python3 - 123456
    Windows PowerShell:   curl.exe -s http://tobi-as-1.local:8765/connect.py | python - 123456

It:
  1. trades the code for the device's password,
  2. downloads the hook script to ~/claude_status_hook.py,
  3. writes ~/.desk_status.json (the device's address and password), and
  4. adds the hooks and the status line to ~/.claude/settings.json, keeping a
     backup, and keeping your own status line (it runs through the hook script).

Restart Claude Code afterwards. To disconnect this computer again:

    curl -s http://tobi-as-1.local:8765/connect.py | python3 - --remove

This file must stay plain ASCII: Windows PowerShell mangles other characters when
it pipes text into Python.
"""

import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request

ADDRESS = "__DESK_ADDRESS__"           # filled in by the device when it serves this file
HOME = os.path.expanduser("~")
HOOK_PATH = os.path.join(HOME, "claude_status_hook.py")
CONFIG_PATH = os.path.join(HOME, ".desk_status.json")
SETTINGS_PATH = os.path.join(HOME, ".claude", "settings.json")
MARK = "claude_status_hook.py"         # how our own entries in settings.json are recognized
# Claude Code event -> what the hook script is told, and a timeout where it needs one.
HOOKS = (
    ("SessionStart", "idle", None),
    ("UserPromptSubmit", "working", None),
    ("PostToolUse", "working", None),
    ("PermissionRequest", "permission", 120),   # waits for GREEN / RED on the device
    ("StopFailure", "needs_you", None),
    ("Stop", "done", None),
    ("SessionEnd", "ended", None),
)


class Problem(Exception):
    """Something the person running this needs to fix; the message says what."""


def split_address(address):
    """("host", port) from "host:port" (or "[v6]:port")."""
    if address.startswith("["):
        host, _, rest = address[1:].partition("]")
        return host, int(rest.lstrip(":") or 8765)
    host, _, port = address.partition(":")
    return host, int(port or 8765)


def python_command():
    """How hooks should start Python: a plain name on the PATH when there is one
    (as Claude Code's own docs do), else this interpreter's full path."""
    if os.name != "nt" and shutil.which("python3"):
        return "python3"
    if shutil.which("python"):
        return "python"
    path = sys.executable.replace("\\", "/")
    return '"%s"' % path if " " in path else path


def hook_command(python, argument):
    return '%s "%s" %s' % (python, HOOK_PATH.replace("\\", "/"), argument)


def ours(group):
    """True for a settings.json hook group that runs our hook script."""
    hooks = group.get("hooks") if isinstance(group, dict) else None
    return isinstance(hooks, list) and any(MARK in str(h.get("command", "")) for h in hooks if isinstance(h, dict))


def read_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except ValueError as exc:
        raise Problem("%s is not valid JSON (%s). Fix it, or move it aside, and run this again." % (path, exc))
    if not isinstance(data, dict):
        raise Problem("%s does not hold a JSON object. Fix it, or move it aside, and run this again." % path)
    return data


def write_json(path, data, backup=True):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    if backup and os.path.exists(path):
        copy = path + ".bak-desk"
        if os.path.exists(copy):
            copy = "%s.bak-desk-%d" % (path, int(time.time()))
        shutil.copy2(path, copy)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def add_hooks(settings, config, python):
    """settings.json with our hooks and status line (replacing earlier ones of ours)."""
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}
    for event in list(hooks):
        if isinstance(hooks[event], list):
            hooks[event] = [g for g in hooks[event] if not ours(g)]
            if not hooks[event]:
                del hooks[event]
    for event, argument, timeout in HOOKS:
        hook = {"type": "command", "command": hook_command(python, argument)}
        if timeout:
            hook["timeout"] = timeout
        hooks.setdefault(event, []).append({"hooks": [hook]})
    settings["hooks"] = hooks
    current = settings.get("statusLine")
    if isinstance(current, dict) and current.get("command") and MARK not in current["command"]:
        config["statusline_command"] = current["command"]     # still shown, through our script
    settings["statusLine"] = {"type": "command", "command": hook_command(python, "statusline")}
    return settings


def remove_hooks(settings, config):
    """settings.json without our hooks, and with the owner's own status line back."""
    hooks = settings.get("hooks")
    if isinstance(hooks, dict):
        for event in list(hooks):
            if isinstance(hooks[event], list):
                hooks[event] = [g for g in hooks[event] if not ours(g)]
                if not hooks[event]:
                    del hooks[event]
        if not hooks:
            del settings["hooks"]
    line = settings.get("statusLine")
    if isinstance(line, dict) and MARK in str(line.get("command", "")):
        if config.get("statusline_command"):
            settings["statusLine"] = {"type": "command", "command": config["statusline_command"]}
        else:
            del settings["statusLine"]
    return settings


def request(base, path, data=None, token=None):
    """(status, reply JSON or text) from the device."""
    body = None if data is None else json.dumps(data).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Desk-Token"] = token
    req = urllib.request.Request(base + path, data=body, headers=headers, method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    except Exception as exc:
        raise Problem("Could not reach the device at %s (%s). Check that this computer is on the same "
                      "network as the device." % (base, exc))
    text = raw.decode("utf-8", "replace")
    try:
        return status, json.loads(text)
    except ValueError:
        return status, text


def connect(code, address):
    host, port = split_address(address)
    base = "http://%s" % address
    settings = read_json(SETTINGS_PATH, {})                   # check it first, before the code is used up
    config = read_json(CONFIG_PATH, {})
    status, reply = request(base, "/pair", {"code": code})
    if status != 200 or not isinstance(reply, dict) or not reply.get("token"):
        error = reply.get("error") if isinstance(reply, dict) else None
        raise Problem(error or "The device refused the code (HTTP %d)." % status)
    token = reply["token"]
    status, script = request(base, "/claude_status_hook.py")
    if status != 200 or not isinstance(script, str):
        raise Problem("Could not download the hook script from the device (HTTP %d)." % status)
    with open(HOOK_PATH, "w", encoding="utf-8") as f:
        f.write(script)
    config.update(host=host, port=port, token=token)
    write_json(CONFIG_PATH, config, backup=False)
    write_json(SETTINGS_PATH, add_hooks(settings, config, python_command()))
    write_json(CONFIG_PATH, config, backup=False)             # may now hold the owner's own status line
    status, _ = request(base, "/event", {"session": "connect-check", "project": "", "state": "ended"}, token)
    print("Connected to the desk device at %s." % host)
    print("  hook script:  %s" % HOOK_PATH)
    print("  device info:  %s" % CONFIG_PATH)
    print("  Claude Code:  %s (a backup is beside it)" % SETTINGS_PATH)
    if status != 200:
        print("Warning: a test message did not get through (HTTP %d)." % status)
    print("Restart Claude Code, and its status will show in the device's Claude app.")


def disconnect():
    config = read_json(CONFIG_PATH, {})
    settings = read_json(SETTINGS_PATH, None)
    if settings is not None:
        write_json(SETTINGS_PATH, remove_hooks(settings, config))
    for path in (CONFIG_PATH, HOOK_PATH):
        if os.path.exists(path):
            os.remove(path)
    print("This computer is disconnected from the desk device. Restart Claude Code.")


def main(argv):
    """argv: [script, code or --remove, optional device address]. The address is
    needed only when this file is run from a copy of the project rather than
    downloaded from the device, e.g. ... 123456 tobi-as-1.local:8765"""
    address = argv[2] if len(argv) == 3 else ADDRESS
    if len(argv) not in (2, 3) or argv[1] in ("-h", "--help"):
        print("Usage: python3 connect_computer.py <code shown on the device> [device address]   (or --remove)")
        return 2
    try:
        if argv[1] == "--remove":
            disconnect()
        elif address.startswith("__"):
            raise Problem("No device address. Add it after the code, e.g. 123456 tobi-as-1.local:8765")
        else:
            connect(argv[1], address)
    except Problem as exc:
        print("Not connected: %s" % exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
