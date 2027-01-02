"""hardware.py - single source of truth for this device's hardware.

Everything that touches the physical device (GPIO pins, buttons, screen,
audio) lives here. Apps should import from this module and never hardcode
GPIO numbers, so if a wire moves, it is a one-line change in this file.

Hardware: Raspberry Pi 4B, official 5" Touch Display 2, audio HAT with
built-in mics, a 5-way switch (4 directions plus a center press called
SELECT), 3 buttons named by color (YELLOW, GREEN, RED), small speaker.

Run `python3 hardware.py` to test the controls. Press each one and watch
the terminal. Add --once to exit after the first press.

Pin numbers are BCM (GPIO) numbers, not physical header positions.
"""

import glob
import os
import queue
import re
import subprocess
import threading
import time
import traceback

try:
    from gpiozero import InputDevice
    HAVE_GPIO = True
except Exception:  # gpiozero missing, or not running on a Pi
    HAVE_GPIO = False


# --------------------------------------------------------------------------
# Pins (BCM numbering). Physical header pin shown in the comment.
# Every input connects between its GPIO pin and any ground pin; the Pi's
# internal pull-up resistors are used, so no external resistors are needed.
# --------------------------------------------------------------------------
PINS = {
    "UP":     5,   # physical pin 29, joystick up
    "DOWN":   6,   # physical pin 31, joystick down
    "LEFT":   13,  # physical pin 33, joystick left
    "RIGHT":  23,  # physical pin 16, joystick right (was GPIO26, now damaged)
    "SELECT": 24,  # physical pin 18, joystick center press: select, hold to edit
    "GREEN":  16,  # physical pin 36, green button: OK / the main action
    "RED":    12,  # physical pin 32, red button: back, hold to go home (swapped with YELLOW for cable length)
    "YELLOW": 22,  # physical pin 15, yellow button (center): tap for Claude, hold to talk
}

# BCM pins used by the audio HAT. Do NOT assign these to anything else.
#   2, 3             I2C control bus for the audio chip
#   18, 19, 20, 21   I2S audio data
RESERVED_PINS = {2, 3, 18, 19, 20, 21}

# Not GPIO, listed so nothing else claims them:
#   Physical pins 2, 4, 6: power for the touch display (5V / GND)
#   Physical pin 1 (3.3V) + pin 9 (GND): cooling fan

# GPIO26 (physical pin 37) is damaged and does not work. Never use it.
DAMAGED_PINS = {26}

assert not (set(PINS.values()) & RESERVED_PINS), "a button pin clashes with the audio HAT"
assert not (set(PINS.values()) & DAMAGED_PINS), "a button is assigned to a damaged pin"


# --------------------------------------------------------------------------
# Screen. Native panel is 720x1280 (portrait). The case uses landscape,
# so the OS display rotation should be set to match. See CLAUDE.md.
# SCREEN_W / SCREEN_H are defaults; prefer screen.get_size() at runtime.
# --------------------------------------------------------------------------
SCREEN_W = 1280
SCREEN_H = 720


def open_screen(caption="Desk"):
    """Open the display and return a pygame surface.

    Full screen on the device. Set DESK_WINDOWED=1 to get a normal window
    instead (handy when developing on a laptop).
    """
    import pygame
    pygame.display.init()
    pygame.font.init()
    if os.environ.get("DESK_WINDOWED"):
        screen = pygame.display.set_mode((960, 540))
    else:
        screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        pygame.mouse.set_visible(False)
    pygame.display.set_caption(caption)
    return screen


# --------------------------------------------------------------------------
# Controls
# --------------------------------------------------------------------------

# What the buttons mean is decided here, once, so it is the same in every app:
#
#   joystick center   a tap reports "SELECT" (when it is let go), holding it
#                     EDIT_HOLD_SECONDS reports "EDIT". A press that happens while
#                     the stick is pushed in a direction is a slip, not a select,
#                     and is dropped (see clean_select).
#   RED               a tap reports "RED" (when it is let go). Holding it
#                     HOME_HOLD_SECONDS ends the app and returns home. This runs on
#                     the polling thread, so it works even if the app's own loop
#                     has hung. Do not remove it: without it, a bad app would need
#                     a power cycle to escape.
#   YELLOW            "YELLOW" is reported when it goes down (hold to talk: voice
#                     apps watch is_down("YELLOW")). A tap, let go within
#                     CLAUDE_TAP_SECONDS, ends the app and opens the Claude app.
#   the rest          reported when pressed.
SELECT = "SELECT"
EDIT = "EDIT"
EDIT_HOLD_SECONDS = 0.8
HOME = "HOME"
HOME_BUTTON = "RED"
HOME_HOLD_SECONDS = 1.0
CLAUDE = "CLAUDE"
CLAUDE_BUTTON = "YELLOW"
CLAUDE_TAP_SECONDS = 0.4
OPEN_CLAUDE_EXIT = 75       # the exit code that asks the launcher to open the Claude app
DIRECTIONS = ("UP", "DOWN", "LEFT", "RIGHT")
SELECT_QUIET_SECONDS = 0.1  # a direction this recently makes a center press a slip
RELEASE_REPORTED = (SELECT, HOME_BUTTON)    # these report when let go, so a hold can mean more

# How often the pins are read. Presses are debounced in software.
POLL_SECONDS = 0.01


def leave_for_claude():
    """End this app and ask the launcher to open the Claude app. For an app made
    with Controls(claude=False) that gets "CLAUDE" events: tidy up, then call this."""
    os._exit(OPEN_CLAUDE_EXIT)


class Controls:
    """Reads the buttons and joystick.

    Two ways to use it:
      * polling:   controls.is_down("GREEN") for held state
      * events:    for name in controls.get_events(): ...   (presses since
                   the last call; good for a game loop or menu)

    A small background thread reads the pins every POLL_SECONDS and debounces
    them in software. This deliberately does NOT use gpiozero's edge
    callbacks (Button.when_pressed and friends). Those run on one library
    thread shared by every pin, and it dies permanently if a late event
    arrives while pins are being released, which silently killed every button
    after the launcher handed the pins to an app. Do not add them back.

    A button that is already held when Controls() is created is NOT reported as a
    press. It counts as down (is_down) until it is released, and only a fresh press
    after that makes an event. Without this, holding RED to leave an app made the
    launcher see a press at once.

    Only ONE process can hold the buttons at a time. Create a single
    Controls per process. The launcher closes its own before starting an
    app and makes a new one when the app exits.

    Callbacks registered with on() run on the polling thread, so keep them
    short and avoid touching the screen from inside them.

    home=True (the default) makes holding RED end the whole process. With
    home=False (the launcher) the hold is reported as "HOME" instead.

    claude=True (the default) makes a tap of YELLOW end the process with
    OPEN_CLAUDE_EXIT, so the launcher opens the Claude app. With claude=False
    (the launcher, the Claude app, Notes) the tap is reported as "CLAUDE"; an app
    that needs to tidy up first (Notes stops a recording) then calls
    leave_for_claude() itself.

    clean_select=True (the default) drops a center press made while a direction
    is pushed, or within SELECT_QUIET_SECONDS of one: the stick was steered and
    the center clicked by accident. An app that wants "hold a direction and click"
    passes False. is_down("SELECT") is always the raw state.

    If gpiozero is unavailable (for example while developing on a laptop),
    Controls still works but never reports presses, so apps can be tested.
    """

    def __init__(self, bounce=0.02, home=True, claude=True, clean_select=True):
        self._q = queue.Queue()
        self._devices = {}
        self._callbacks = {}
        self._down = {}
        self._stop = threading.Event()
        self._thread = None
        self._home = home
        self._claude = claude
        self._clean_select = clean_select
        if not HAVE_GPIO:
            print("hardware: gpiozero not available, controls disabled")
            return
        self._claim_pins()
        time.sleep(0.01)                    # let the pull-ups settle before the first look
        self._down = {name: self._reading(device) for name, device in self._devices.items()}
        self._thread = threading.Thread(target=self._poll, args=(bounce,), daemon=True)
        self._thread.start()

    @staticmethod
    def _reading(device):
        try:
            return bool(device.is_active)
        except Exception:
            return False

    def _claim_pins(self, attempts=15):
        """Claim every pin, retrying for a few seconds. Another process may
        still be letting go of them (for example, the launcher handing the
        buttons to an app)."""
        for attempt in range(attempts):
            try:
                for name, pin in PINS.items():
                    self._devices[name] = InputDevice(pin, pull_up=True)
                return
            except Exception:
                for device in self._devices.values():
                    device.close()
                self._devices.clear()
                if attempt == attempts - 1:
                    raise
                time.sleep(0.2)

    def _poll(self, bounce):
        needed = max(1, round(bounce / POLL_SECONDS))    # samples that must agree
        stable = dict(self._down)           # what is held right now is not a new press
        changing = {name: 0 for name in self._devices}
        since = {}                          # a fresh press of a button -> when it went down
        held_out = set()                    # presses whose hold has been reported (EDIT, HOME)
        direction_at = None                 # when a direction last changed
        slip = False                        # the current center press touched a direction
        while not self._stop.wait(POLL_SECONDS):
            now = time.monotonic()
            for name, limit in ((SELECT, EDIT_HOLD_SECONDS), (HOME_BUTTON, HOME_HOLD_SECONDS)):
                if name in since and name not in held_out and now - since[name] >= limit:
                    held_out.add(name)
                    if name == SELECT:
                        if not (slip and self._clean_select):
                            self._pressed(EDIT)
                    elif self._home:
                        os._exit(0)
                    else:
                        self._pressed(HOME)
            for name, device in self._devices.items():
                try:
                    raw = bool(device.is_active)
                except Exception:
                    continue
                if raw == stable[name]:
                    changing[name] = 0
                    continue
                changing[name] += 1
                if changing[name] < needed:
                    continue
                stable[name] = raw
                changing[name] = 0
                if name in DIRECTIONS:
                    direction_at = now
                    if raw and SELECT in since:
                        slip = True
                if raw:
                    since[name] = now
                    held_out.discard(name)
                    if name == SELECT:
                        slip = (any(stable.get(d) for d in DIRECTIONS) or
                                (direction_at is not None and now - direction_at < SELECT_QUIET_SECONDS))
                    if name not in RELEASE_REPORTED:
                        self._pressed(name)
                    continue
                began = since.pop(name, None)
                if began is None or name in held_out:
                    held_out.discard(name)
                    continue                # held at start, or its hold was already reported
                if name == SELECT:
                    if not (slip and self._clean_select):
                        self._pressed(SELECT)
                elif name == HOME_BUTTON:
                    self._pressed(HOME_BUTTON)
                elif name == CLAUDE_BUTTON and now - began < CLAUDE_TAP_SECONDS:
                    if self._claude:
                        os._exit(OPEN_CLAUDE_EXIT)
                    else:
                        self._pressed(CLAUDE)
            self._down = dict(stable)

    def _pressed(self, name):
        self._q.put(name)
        for callback in self._callbacks.get(name, []):
            try:
                callback()
            except Exception:       # a buggy callback must not stop the polling
                traceback.print_exc()

    def on(self, name, callback):
        """Call callback() whenever the named control is pressed."""
        self._callbacks.setdefault(name, []).append(callback)

    def is_down(self, name):
        """True while the named control is held."""
        return bool(self._down.get(name, False))

    def get_events(self):
        """Return a list of control names pressed since the last call."""
        events = []
        while True:
            try:
                events.append(self._q.get_nowait())
            except queue.Empty:
                return events

    def close(self):
        """Release the GPIO pins so another process can use them.

        Closing the devices alone is not enough: gpiozero's lgpio backend
        keeps the pins claimed until its pin factory is closed, so that is
        closed here too. A new factory is created the next time Controls()
        is built.
        """
        self._stop.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        for device in self._devices.values():
            device.close()
        self._devices.clear()
        self._down = {}
        if HAVE_GPIO:
            from gpiozero import Device
            factory = Device.pin_factory
            if factory is not None:
                factory.close()
                Device.pin_factory = None


# Key mapping so pygame games can use normal keyboard-style events.
PYGAME_KEYMAP = {
    "UP": "K_UP",
    "DOWN": "K_DOWN",
    "LEFT": "K_LEFT",
    "RIGHT": "K_RIGHT",
    "SELECT": "K_RETURN",
    "HOME": "K_HOME",
    "CLAUDE": "K_c",
    "GREEN": "K_SPACE",
    "RED": "K_LCTRL",
    "YELLOW": "K_t",
    "EDIT": "K_e",
}


def post_pygame_events(controls):
    """Turn control presses into pygame KEYDOWN events.

    Call once per frame, before pygame.event.get(). Only KEYDOWN is posted;
    use controls.is_down(name) if you need to know a control is held.
    """
    import pygame
    for name in controls.get_events():
        key = getattr(pygame, PYGAME_KEYMAP[name])
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key))


# --------------------------------------------------------------------------
# Audio. Uses ALSA command-line tools (aplay / arecord).
# --------------------------------------------------------------------------
# Set this once you know the HAT's card name. Run `aplay -l` and
# `arecord -l`, find the HAT, and use e.g. "hw:1,0". None means "system
# default", which may or may not be the HAT.
AUDIO_CARD = None

RECORD_RATE = 16000     # Hz, a good fit for speech
RECORD_CHANNELS = 2     # the audio chip may require 2; change to 1 if it works


def play_wav(path):
    """Play a WAV file without blocking. Returns the subprocess."""
    cmd = ["aplay", "-q"]
    if AUDIO_CARD:
        cmd += ["-D", AUDIO_CARD]
    cmd.append(path)
    return subprocess.Popen(cmd)


def start_recording(path, max_seconds=None):
    """Start recording from the mics to a WAV file. Returns the subprocess.

    Push-to-talk pattern: call this when YELLOW goes down, then pass the
    returned process to stop_recording() when YELLOW is released.

    max_seconds makes arecord stop by itself after that long. Use it: if the
    app is ended suddenly (holding RED skips its clean-up), arecord
    would otherwise keep recording after the app is gone.
    """
    cmd = ["arecord", "-q", "-f", "S16_LE",
           "-r", str(RECORD_RATE), "-c", str(RECORD_CHANNELS)]
    if max_seconds:
        cmd += ["-d", str(int(max_seconds))]
    if AUDIO_CARD:
        cmd += ["-D", AUDIO_CARD]
    cmd.append(path)
    return subprocess.Popen(cmd)


def stop_recording(proc):
    """Stop a recording started with start_recording()."""
    proc.terminate()
    proc.wait(timeout=2)


# --------------------------------------------------------------------------
# Volume and brightness. Both are 0.0 to 1.0. In test mode
# (DESK_SETTINGS_DRY_RUN=1, also used on a laptop) they are only remembered here.
# --------------------------------------------------------------------------
# The speaker's volume control on the audio HAT (`amixer -c wm8960soundcard
# scontrols` lists them). The volume is set on the card directly, whatever
# AUDIO_CARD says; playback goes to AUDIO_CARD (or the system default).
MIXER_CARD = "wm8960soundcard"
MIXER_CONTROL = "Speaker"
MIN_BRIGHTNESS = 0.1        # never a screen too dark to see and fix

SIMULATE = bool(os.environ.get("DESK_SETTINGS_DRY_RUN"))
_simulated = {"volume": 0.7, "brightness": 1.0}


def _simulating():
    return SIMULATE


def read_volume():
    """The speaker volume, 0 to 1, or None if it cannot be read."""
    if _simulating():
        return _simulated["volume"]
    try:
        out = subprocess.run(["amixer", "-M", "-c", MIXER_CARD, "sget", MIXER_CONTROL],
                             capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    levels = [int(m) for m in re.findall(r"\[(\d+)%\]", out)]
    return sum(levels) / len(levels) / 100.0 if levels else None


def write_volume(fraction):
    """Set the speaker volume (0 is silent). Returns an error message, or None."""
    fraction = max(0.0, min(1.0, fraction))
    if _simulating():
        _simulated["volume"] = fraction
        return None
    try:
        done = subprocess.run(["amixer", "-q", "-M", "-c", MIXER_CARD, "sset", MIXER_CONTROL,
                               "%d%%" % round(fraction * 100)], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return "Could not change the volume (amixer is missing)"
    if done.returncode != 0:
        return "Could not change the volume"
    return None


def backlight_dir():
    """The screen's backlight folder in /sys, or None."""
    for folder in sorted(glob.glob("/sys/class/backlight/*")):
        if os.path.isfile(os.path.join(folder, "brightness")) and \
                os.path.isfile(os.path.join(folder, "max_brightness")):
            return folder
    return None


def read_brightness():
    """The screen brightness, 0 to 1, or None if it cannot be adjusted."""
    if _simulating():
        return _simulated["brightness"]
    folder = backlight_dir()
    if not folder:
        return None
    try:
        with open(os.path.join(folder, "max_brightness"), encoding="utf-8") as f:
            maximum = int(f.read().strip())
        with open(os.path.join(folder, "brightness"), encoding="utf-8") as f:
            current = int(f.read().strip())
        return current / maximum if maximum else None
    except (OSError, ValueError):
        return None


def write_brightness(fraction):
    """Set the brightness (never below MIN_BRIGHTNESS). Returns an error message, or None."""
    fraction = max(MIN_BRIGHTNESS, min(1.0, fraction))
    if _simulating():
        _simulated["brightness"] = fraction
        return None
    folder = backlight_dir()
    if not folder:
        return "No adjustable backlight found"
    try:
        with open(os.path.join(folder, "max_brightness"), encoding="utf-8") as f:
            maximum = int(f.read().strip())
        with open(os.path.join(folder, "brightness"), "w", encoding="utf-8") as f:
            f.write(str(int(round(fraction * maximum))))
    except PermissionError:
        return "No permission to change brightness"
    except (OSError, ValueError):
        return "Could not change brightness"
    return None


# --------------------------------------------------------------------------
# Self-test: python3 hardware.py [--once]
# --------------------------------------------------------------------------
if __name__ == "__main__":
    import sys

    once = "--once" in sys.argv
    ctl = Controls()
    print("Press each button and the joystick directions. Ctrl-C to quit.")
    try:
        while True:
            for event in ctl.get_events():
                print("pressed:", event)
                if once:
                    ctl.close()
                    sys.exit(0)
            time.sleep(0.01)
    except KeyboardInterrupt:
        print("\nbye")
        ctl.close()
