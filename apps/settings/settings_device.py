"""Settings: changing the device (brightness, restart and shut down, time zone).

Test mode: DESK_SETTINGS_DRY_RUN=1 changes nothing on the system (brightness
and the time zone are simulated, restart and shut down only print).
"""

import glob
import os
import subprocess

import timekeeping as tk
from settings_system import read_text

DRY_RUN = bool(os.environ.get("DESK_SETTINGS_DRY_RUN"))
MIN_BRIGHTNESS = 0.1        # never allow a screen too dark to see and fix

_simulated_brightness = [1.0]       # used in test mode
_simulated_zone = ["America/Chicago"]


def backlight_dir():
    for folder in sorted(glob.glob("/sys/class/backlight/*")):
        if (os.path.isfile(os.path.join(folder, "brightness"))
                and os.path.isfile(os.path.join(folder, "max_brightness"))):
            return folder
    return None


def read_brightness():
    """Return brightness from 0 to 1, or None if it cannot be adjusted."""
    if DRY_RUN:
        return _simulated_brightness[0]
    folder = backlight_dir()
    if not folder:
        return None
    try:
        maximum = int(read_text(os.path.join(folder, "max_brightness")))
        current = int(read_text(os.path.join(folder, "brightness")))
        return current / maximum if maximum else None
    except ValueError:
        return None


def write_brightness(fraction):
    """Set brightness. Returns an error message, or None on success."""
    fraction = max(MIN_BRIGHTNESS, min(1.0, fraction))
    if DRY_RUN:
        _simulated_brightness[0] = fraction
        return None
    folder = backlight_dir()
    if not folder:
        return "No adjustable backlight found"
    try:
        maximum = int(read_text(os.path.join(folder, "max_brightness")))
        with open(os.path.join(folder, "brightness"), "w", encoding="utf-8") as f:
            f.write(str(int(round(fraction * maximum))))
    except PermissionError:
        return "No permission to change brightness"
    except (OSError, ValueError):
        return "Could not change brightness"
    return None


def power_command(action):
    """action is "reboot" or "poweroff". Returns an error message or None."""
    if DRY_RUN:
        print("settings (test mode): would run systemctl", action)
        return None
    try:
        result = subprocess.run(["systemctl", action], capture_output=True,
                                text=True, timeout=10)
    except Exception as error:
        return "Could not run: %s" % error
    if result.returncode != 0:
        lines = [ln for ln in result.stderr.splitlines() if ln.strip()]
        return lines[-1][:80] if lines else "The command failed"
    return None


def current_zone():
    return _simulated_zone[0] if DRY_RUN else tk.current_timezone()


def set_timezone(zone):
    """Change the device's time zone. Returns an error message or None."""
    if DRY_RUN:
        _simulated_zone[0] = zone
        print("settings (test mode): would run timedatectl set-timezone", zone)
        return None
    try:
        result = subprocess.run(["sudo", "-n", "timedatectl", "set-timezone", zone],
                                capture_output=True, text=True, timeout=10)
    except Exception as error:
        return "Could not run: %s" % error
    if result.returncode != 0:
        return "Could not change it (needs admin rights)"
    return None
