"""Status: shows what Claude Code is doing on the owner's computer.

Reads the state kept by status_server.py (which must be running) and fills
the screen with one color:

    blue    Working     Claude is busy
    orange  Needs you   waiting on a permission or an answer
    green   Done        finished its turn
    light   Idle        nothing happening

If several sessions are open, the one that most needs attention is shown
large and the others are listed below it. A short chime plays when the
state changes to "Needs you" or "Done". TALK turns the chime on and off.

Try it without any hooks:  DESK_STATUS_DEMO=1 python3 apps/status/app.py
"""

NAME = "Status"

import math
import os
import struct
import tempfile
import wave

import pygame

import hardware
import status_server
import theme
import ui

COLORS = {                      # the idle screen uses theme.IDLE_BG, which follows light / dark mode
    "working":   theme.BLUE,
    "needs_you": theme.ORANGE,
    "done":      theme.GREEN,
}
LABELS = {
    "working": "Working",
    "needs_you": "Needs you",
    "done": "Done",
    "idle": "Idle",
}
PRIORITY = ("needs_you", "working", "done", "idle")   # most urgent first
WHITE = (255, 255, 255)
LIGHT = (240, 244, 255)         # secondary text on a colored screen


# --------------------------------------------------------------------------
# Working out what to show
# --------------------------------------------------------------------------
def summarize(sessions):
    """Return (state, top_session, other_sessions)."""
    items = [s for s in sessions.values() if s.get("state") in PRIORITY]
    if not items:
        return "idle", None, []
    items.sort(key=lambda s: (PRIORITY.index(s["state"]), -s.get("since", 0)))
    return items[0]["state"], items[0], items[1:]


def duration(seconds):
    seconds = max(0, int(seconds))
    if seconds < 60:
        return "%d sec" % seconds
    if seconds < 3600:
        return "%d min" % (seconds // 60)
    return "%d h %d min" % (seconds // 3600, (seconds % 3600) // 60)


def phrase(state, seconds):
    if state == "done":
        return "%s ago" % duration(seconds)
    if state in ("working", "needs_you"):
        return "for %s" % duration(seconds)
    return ""


def demo_sessions(now):
    """Cycles through the states every few seconds, for testing the look."""
    step = int(now // 4) % 4
    state = ("working", "needs_you", "done", "idle")[step]
    if state == "idle":
        return {}
    return {
        "demo": {"state": state, "project": "my-project",
                 "since": now - (now % 4), "updated": now},
        "demo2": {"state": "done", "project": "blog-posts",
                  "since": now - 600, "updated": now},
    }


# --------------------------------------------------------------------------
# Chimes (tiny generated tones, so there are no sound files to manage)
# --------------------------------------------------------------------------
def make_tone(path, notes):
    """Write a stereo WAV. notes is a list of (frequency_hz, seconds);
    a frequency of 0 is silence."""
    rate = 22050
    frames = bytearray()
    for freq, secs in notes:
        count = int(rate * secs)
        for i in range(count):
            fade = min(1.0, i / (rate * 0.01), (count - i) / (rate * 0.03))
            value = int(14000 * fade * math.sin(2 * math.pi * freq * i / rate))
            frames += struct.pack("<hh", value, value)
    with wave.open(path, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))
    return path


def make_chimes():
    folder = tempfile.mkdtemp(prefix="desk-status-")
    return {
        "needs_you": make_tone(os.path.join(folder, "needs.wav"),
                               [(880, 0.12), (0, 0.06), (880, 0.12)]),
        "done": make_tone(os.path.join(folder, "done.wav"),
                          [(660, 0.12), (880, 0.20)]),
    }


def play(path):
    try:
        hardware.play_wav(path)
    except Exception:       # no audio set up yet: the screen still works
        pass


# --------------------------------------------------------------------------
# Drawing
# --------------------------------------------------------------------------
def make_fonts(height):
    return {
        "huge": theme.font(int(height * 0.17), bold=True),
        "big": theme.font(int(height * 0.075), bold=True),
        "mid": theme.font(int(height * 0.055)),
        "small": theme.font(int(height * 0.040)),
    }


def render(screen, fonts, sessions, chime_on, now):
    state, top, others = summarize(sessions)
    w, h = screen.get_size()
    idle = state == "idle"
    fg = theme.TEXT if idle else WHITE        # main text
    sub = theme.DIM if idle else LIGHT        # secondary text
    screen.fill(theme.IDLE_BG if idle else COLORS[state])

    def center(text, font, y, color=None):
        ui.blit_hcenter(screen, font.render(text, True, color or fg), y)

    center(LABELS[state], fonts["huge"], int(h * 0.20))
    if top:
        center((top.get("project") or "Claude Code")[:40], fonts["big"], int(h * 0.50))
        detail = phrase(state, now - top.get("since", now))
        if detail:
            center(detail, fonts["mid"], int(h * 0.61), sub)
    else:
        center("No Claude sessions yet", fonts["mid"], int(h * 0.55), sub)

    y = int(h * 0.74)
    for session in others[:3]:
        name = (session.get("project") or "session")[:24]
        center("%s: %s" % (name, LABELS[session["state"]]), fonts["small"], y, sub)
        y += int(h * 0.055)
    if len(others) > 3:
        center("+%d more" % (len(others) - 3), fonts["small"], y, sub)

    footer = "TALK: chime %s  |  hold A + B to leave" % ("on" if chime_on else "off")
    center(footer, fonts["small"], int(h * 0.93), sub)


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------
def main():
    screen = hardware.open_screen("Status")
    controls = hardware.Controls()
    fonts = make_fonts(screen.get_height())
    demo = bool(os.environ.get("DESK_STATUS_DEMO"))
    chimes = make_chimes()
    state = {"chime_on": True, "sessions": {}, "last_read": 0.0, "previous": None, "running": True}

    def toggle_chime():
        state["chime_on"] = not state["chime_on"]

    def on_control(name, now):
        if name == "TALK":
            toggle_chime()

    def on_event(event, now):
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                state["running"] = False
            elif event.key == pygame.K_t:       # laptop stand-in for TALK
                toggle_chime()

    def frame(now):
        if now - state["last_read"] > 0.5:
            state["last_read"] = now
            state["sessions"] = demo_sessions(now) if demo else status_server.read_active_sessions()
            current = summarize(state["sessions"])[0]
            previous = state["previous"]
            if previous is not None and current != previous and state["chime_on"] and current in chimes:
                play(chimes[current])
            state["previous"] = current
        render(screen, fonts, state["sessions"], state["chime_on"], now)

    ui.run(controls, on_control, on_event, frame, fps=10, done=lambda: not state["running"])
    controls.close()
    pygame.quit()


if __name__ == "__main__":
    main()
