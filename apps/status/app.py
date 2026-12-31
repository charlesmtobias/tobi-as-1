"""Status: shows what Claude Code is doing on the owner's computer.

Reads the state kept by status_server.py (which must be running) and fills
the top of the screen with one color:

    blue    Working     Claude is busy
    orange  Needs you   waiting on a permission or an answer
    green   Done        finished its turn
    light   Idle        nothing happening

If several sessions are open, the one that most needs attention is shown
large and the others are listed below it. A short chime plays when the
state changes to "Needs you" or "Done". YELLOW turns the chime on and off.

Below that is the plan usage: how much of the 5-hour and weekly limits is
used, and when each resets. It comes from Claude Code's status line on the
owner's computer (see tools/claude_status_hook.py), which only reports it for
Pro, Max, and Ultra plans.

Try it without any hooks:  DESK_STATUS_DEMO=1 python3 apps/status/app.py
"""

NAME = "Claude"
ORDER = 2                       # place on the home screen

import datetime
import math
import os
import struct
import tempfile
import wave

import pygame

import hardware
import status_server
import theme
import timekeeping as tk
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
LIMITS = (("five_hour", "5-hour limit"), ("seven_day", "Weekly limit"))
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


def reset_text(resets_at, now):
    """'resets 3:40 PM' today, or 'resets Tue 9:00 AM' on another day."""
    local_now = tk.now_local()
    when = local_now + datetime.timedelta(seconds=resets_at - now)
    day = "" if when.date() == local_now.date() else when.strftime("%a ")
    return "resets %s%s" % (day, tk.format_time(when))


def limit_rows(usage, now):
    """[(label, percent used or None, detail)] for each limit that has been reported.
    Once a limit's reset time passes, its old figure no longer applies."""
    rows = []
    limits = (usage or {}).get("limits") or {}
    for name, label in LIMITS:
        window = limits.get(name)
        if not window:
            continue
        if window["resets_at"] <= now:
            rows.append((label, None, "reset; updates when Claude Code is next used"))
        else:
            rows.append((label, window["used_percentage"],
                         "%d%%  \u00b7  %s" % (round(window["used_percentage"]), reset_text(window["resets_at"], now))))
    return rows


def level_color(percent):
    """The color of a usage bar: the app's orange, deepening toward red near the limit."""
    if percent >= 90:
        return theme.RED
    if percent >= 70:
        return tuple((o + r) // 2 for o, r in zip(theme.ORANGE, theme.RED))     # halfway to red
    return theme.ORANGE


def demo_usage(now):
    return {"limits": {"five_hour": {"used_percentage": 37.0, "resets_at": now + 2 * 3600 + 900},
                       "seven_day": {"used_percentage": 82.0, "resets_at": now + 3 * 86400}},
            "updated": now - 120}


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


def render(screen, fonts, sessions, chime_on, now, usage=None):
    state, top, others = summarize(sessions)
    w, h = screen.get_size()
    idle = state == "idle"
    fg = theme.TEXT if idle else WHITE        # main text on the status band
    sub = theme.DIM if idle else LIGHT        # secondary text on the status band
    band = pygame.Rect(0, 0, w, int(h * 0.55))
    screen.blit(theme.background((w, h)), (0, 0))
    screen.fill(theme.IDLE_BG if idle else COLORS[state], band)

    def center(text, font, y, color=None):
        ui.blit_hcenter(screen, font.render(text, True, color or fg), y)

    # The status band: the session that most needs attention, and the others.
    center(LABELS[state], fonts["huge"], int(h * 0.04))
    if top:
        center((top.get("project") or "Claude Code")[:40], fonts["big"], int(h * 0.245))
        detail = phrase(state, now - top.get("since", now))
        if detail:
            center(detail, fonts["mid"], int(h * 0.335), sub)
    else:
        center("No Claude sessions yet", fonts["mid"], int(h * 0.28), sub)
    if others:
        names = ["%s: %s" % ((s.get("project") or "session")[:18], LABELS[s["state"]]) for s in others[:2]]
        more = "  +%d more" % (len(others) - 2) if len(others) > 2 else ""
        center("Also  " + "   ".join(names) + more, fonts["small"], int(h * 0.445), sub)

    # The usage card: the plan limits, with when each resets.
    card = pygame.Rect(int(w * 0.05), int(h * 0.60), int(w * 0.90), int(h * 0.29))
    theme.card(screen, card, theme.CARD)
    rows = limit_rows(usage, now)
    if not rows:
        ui.blit_hcenter(screen, fonts["mid"].render("No plan usage yet", True, theme.TEXT), card.y + int(h * 0.07))
        hint = "It appears after Claude Code replies on a computer with the status line set up"
        ui.blit_hcenter(screen, fonts["small"].render(hint, True, theme.DIM), card.y + int(h * 0.155))
    pad = int(w * 0.03)
    y = card.y + int(h * 0.03)
    for label, percent, detail in rows:
        line = pygame.Rect(card.x + pad, y, card.width - 2 * pad, fonts["mid"].get_height())
        screen.blit(fonts["mid"].render(label, True, theme.TEXT), (line.x, line.y))
        text = fonts["small"].render(detail, True, theme.TEXT if percent is not None else theme.DIM)
        screen.blit(text, (line.right - text.get_width(), line.centery - text.get_height() // 2))
        bar = pygame.Rect(line.x, y + int(h * 0.075), line.width, int(h * 0.028))
        if percent is None:                     # reset: nothing known yet, so an empty track
            pygame.draw.rect(screen, theme.TRACK, bar, border_radius=bar.height // 2)
        else:
            ui.progress_bar(screen, bar, percent, 100, fill=level_color(percent), track=theme.TRACK)
        y += int(h * 0.13)

    footer = "YELLOW: chime %s" % ("on" if chime_on else "off")
    if usage and usage.get("updated"):
        footer = "Usage updated %s ago  |  " % duration(now - usage["updated"]) + footer
    ui.blit_hcenter(screen, fonts["small"].render(footer, True, theme.DIM), int(h * 0.92))


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------
def main():
    screen = hardware.open_screen("Claude")
    controls = hardware.Controls()
    fonts = make_fonts(screen.get_height())
    demo = bool(os.environ.get("DESK_STATUS_DEMO"))
    chimes = make_chimes()
    state = {"chime_on": True, "sessions": {}, "usage": {}, "last_read": 0.0, "previous": None, "running": True}

    def toggle_chime():
        state["chime_on"] = not state["chime_on"]

    def on_control(name, now):
        if name == "YELLOW":
            toggle_chime()

    def on_event(event, now):
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                state["running"] = False
            elif event.key == pygame.K_t:       # laptop stand-in for YELLOW
                toggle_chime()

    def frame(now):
        if now - state["last_read"] > 0.5:
            state["last_read"] = now
            state["sessions"] = demo_sessions(now) if demo else status_server.read_active_sessions()
            state["usage"] = demo_usage(now) if demo else status_server.read_usage()
            current = summarize(state["sessions"])[0]
            previous = state["previous"]
            if previous is not None and current != previous and state["chime_on"] and current in chimes:
                play(chimes[current])
            state["previous"] = current
        render(screen, fonts, state["sessions"], state["chime_on"], now, state["usage"])

    ui.run(controls, on_control, on_event, frame, fps=10, done=lambda: not state["running"])
    controls.close()
    pygame.quit()


if __name__ == "__main__":
    main()
