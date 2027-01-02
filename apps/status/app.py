"""Claude: shows what Claude Code is doing on the owner's computer.

Reads the state kept by status_server.py (which must be running) and fills
the top of the screen with one color:

    blue    Working     Claude is busy
    orange  Needs you   waiting on a permission or an answer
    green   Done        finished its turn
    light   Idle        nothing happening

If several sessions are open, the top of the screen becomes a grid with a
tile for each, colored by its state, the ones that most need attention first. A short chime plays when the
state changes to "Needs you" or "Done". The Chime button (bottom right) turns it on
and off. A tap of YELLOW in any other app comes here.

Hold the joystick's center (or a finger on the screen) to connect a computer: the page shows a
code and the one command to type there (see connect_page.py).

When Claude asks permission to use a tool (and the hook script on the computer
is set up for it, see tools/claude_status_hook.py), the request shows in a card:
GREEN (or a tap on Allow) allows it, RED (or Deny) denies it. Answering on the
computer instead clears the card. Unanswered, it goes back to the computer's
usual prompt after the hook's wait (30 seconds by default).

Below that is the plan usage: how much of the 5-hour and weekly limits is
used, and when each resets. It comes from Claude Code's status line on the
owner's computer (see tools/claude_status_hook.py), which only reports it for
Pro, Max, and Ultra plans, and only runs in a terminal (not the desktop app).
Figures over half an hour old are greyed and say how old they are.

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
from connect_page import ConnectPage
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


STALE_SECONDS = 30 * 60     # usage older than this is greyed, with its age


def usage_age(usage, now):
    """Seconds since the usage figures arrived, or None if they are fresh (or absent).
    They only come while Claude Code runs in a terminal, so they can be hours old."""
    updated = (usage or {}).get("updated")
    if not isinstance(updated, (int, float)) or now - updated <= STALE_SECONDS:
        return None
    return now - updated


def short_age(seconds):
    if seconds < 3600:
        return "%d min" % (seconds // 60)
    if seconds < 2 * 86400:
        return "%d h" % (seconds // 3600)
    return "%d days" % (seconds // 86400)


def limit_rows(usage, now):
    """[(label, percent used or None, detail)] for each limit that has been reported.
    Once a limit's reset time passes, its old figure no longer applies. Old figures
    say how old they are ("23% as of 2 h ago")."""
    rows = []
    limits = (usage or {}).get("limits") or {}
    age = usage_age(usage, now)
    as_of = " as of %s ago" % short_age(age) if age else ""
    for name, label in LIMITS:
        window = limits.get(name)
        if not window:
            continue
        if window["resets_at"] <= now:
            rows.append((label, None, "reset; updates when Claude Code is next used"))
        else:
            rows.append((label, window["used_percentage"],
                         "%d%%%s  \u00b7  %s" % (round(window["used_percentage"]), as_of,
                                                  reset_text(window["resets_at"], now))))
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
        "tile": theme.font(int(height * 0.058), bold=True),
        "cmd": theme.font(int(height * 0.042), bold=True),
    }


GRID_MAX = 6                    # tiles in the session grid; past this the last says "+N more"


def fit(font, text, width):
    """text, shortened with "..." if needed to fit in width pixels."""
    if font.size(text)[0] <= width:
        return text
    while text and font.size(text + "...")[0] > width:
        text = text[:-1]
    return text + "..."


def grid_layout(count):
    """(columns, rows) for this many tiles."""
    if count <= 3:
        return count, 1
    if count == 4:
        return 2, 2
    return 3, 2


def session_grid(screen, fonts, items, now, area):
    """One tile per session, most urgent first, in area."""
    w, h = screen.get_size()
    tiles = items if len(items) <= GRID_MAX else items[:GRID_MAX - 1]
    extra = len(items) - len(tiles)
    cols, rows = grid_layout(len(tiles) + (1 if extra else 0))
    gap = int(w * 0.02)
    tw = (area.width - gap * (cols - 1)) // cols
    th = (area.height - gap * (rows - 1)) // rows
    big = fonts["big"] if rows == 1 or cols < 3 else fonts["tile"]
    for i in range(len(tiles) + (1 if extra else 0)):
        rect = pygame.Rect(area.x + (i % cols) * (tw + gap), area.y + (i // cols) * (th + gap), tw, th)
        if i == len(tiles):                                     # the "+N more" tile
            theme.card(screen, rect, theme.CARD)
            ui.blit_center(screen, big.render("+%d more" % extra, True, theme.DIM), rect.center)
            continue
        session = tiles[i]
        state = session["state"]
        idle = state == "idle"
        if idle:
            theme.card(screen, rect, theme.CARD)
        else:
            pygame.draw.rect(screen, COLORS[state], rect, border_radius=int(h * 0.03))
        fg, sub = (theme.TEXT, theme.DIM) if idle else (WHITE, LIGHT)
        pad = int(w * 0.02)
        name = big.render(fit(big, session.get("project") or "Claude Code", tw - 2 * pad), True, fg)
        label = fonts["mid"].render(LABELS[state], True, fg)
        detail = phrase(state, now - session.get("since", now))
        lines = [name, label] + ([fonts["small"].render(detail, True, sub)] if detail else [])
        y = rect.centery - sum(line.get_height() for line in lines) // 2
        for line in lines:
            ui.blit_center(screen, line, (rect.centerx, y + line.get_height() // 2))
            y += line.get_height()


def request_card(screen, fonts, card, request, now):
    """A permission request, with Deny and Allow. Returns the buttons' taps."""
    w, h = screen.get_size()
    theme.card(screen, card, theme.CARD)
    pad = int(w * 0.03)
    title = "Allow %s?" % (request.get("tool") or "this tool")
    screen.blit(fonts["big"].render(title, True, theme.TEXT), (card.x + pad, card.y + int(h * 0.025)))
    left = max(0, int(request.get("expires", now) - now))
    where = "%s  |  %ds left" % ((request.get("project") or "Claude Code")[:30], left)
    info = fonts["small"].render(where, True, theme.DIM)
    screen.blit(info, (card.right - pad - info.get_width(), card.y + int(h * 0.045)))
    detail = request.get("detail") or ""
    font = fonts["mid"]
    room = card.width - 2 * pad
    if font.size(detail)[0] > room:
        while detail and font.size(detail + "...")[0] > room:
            detail = detail[:-1]
        detail += "..."
    screen.blit(font.render(detail, True, theme.TEXT), (card.x + pad, card.y + int(h * 0.105)))
    bw, bh = int(w * 0.22), int(h * 0.09)
    by = card.bottom - bh - int(h * 0.03)
    deny = pygame.Rect(card.right - pad - bw, by, bw, bh)
    allow = pygame.Rect(deny.x - int(w * 0.02) - bw, by, bw, bh)
    ui.pill_button(screen, allow, "Allow", fonts["mid"], fill=theme.GREEN, color=WHITE)
    ui.pill_button(screen, deny, "Deny", fonts["mid"], fill=theme.RED, color=WHITE)
    return [(allow, "GREEN"), (deny, "RED")]


def render(screen, fonts, sessions, chime_on, now, usage=None, request=None, note=None):
    """Draw the screen. Returns the taps: [(rect, "GREEN" | "RED")] while a
    permission request is showing, else []."""
    state, top, others = summarize(sessions)
    w, h = screen.get_size()
    idle = state == "idle"
    fg = theme.TEXT if idle else WHITE        # main text on the status band
    sub = theme.DIM if idle else LIGHT        # secondary text on the status band
    band = pygame.Rect(0, 0, w, int(h * 0.55))
    screen.blit(theme.background((w, h)), (0, 0))
    if others:                                  # several sessions: a tile for each
        area = pygame.Rect(int(w * 0.05), int(h * 0.04), int(w * 0.90), int(h * 0.50))
        session_grid(screen, fonts, [top] + others, now, area)
    else:
        screen.fill(theme.IDLE_BG if idle else COLORS[state], band)

    def center(text, font, y, color=None):
        ui.blit_hcenter(screen, font.render(text, True, color or fg), y)

    # The status band, for one session (or none).
    if not others:
        center(LABELS[state], fonts["huge"], int(h * 0.04))
        if top:
            center((top.get("project") or "Claude Code")[:40], fonts["big"], int(h * 0.245))
            detail = phrase(state, now - top.get("since", now))
            if detail:
                center(detail, fonts["mid"], int(h * 0.335), sub)
        else:
            center("No Claude sessions yet", fonts["mid"], int(h * 0.28), sub)

    # The usage card: the plan limits, with when each resets. A permission
    # request takes its place while it waits.
    card = pygame.Rect(int(w * 0.05), int(h * 0.60), int(w * 0.90), int(h * 0.29))
    if request:
        taps = request_card(screen, fonts, pygame.Rect(card.x, int(h * 0.58), card.width, int(h * 0.32)), request, now)
        footer = "Waiting %s" % duration(now - request.get("asked", now))
        ui.blit_hcenter(screen, fonts["small"].render(footer, True, theme.DIM), int(h * 0.92))
        return taps
    theme.card(screen, card, theme.CARD)
    rows = limit_rows(usage, now)
    if not rows:
        ui.blit_hcenter(screen, fonts["mid"].render("No plan usage yet", True, theme.TEXT), card.y + int(h * 0.07))
        hint = "It appears after Claude Code replies on a computer with the status line set up"
        ui.blit_hcenter(screen, fonts["small"].render(hint, True, theme.DIM), card.y + int(h * 0.155))
    pad = int(w * 0.03)
    y = card.y + int(h * 0.03)
    stale = usage_age(usage, now) is not None       # old figures: grey, so they don't read as live
    for label, percent, detail in rows:
        line = pygame.Rect(card.x + pad, y, card.width - 2 * pad, fonts["mid"].get_height())
        screen.blit(fonts["mid"].render(label, True, theme.DIM if stale else theme.TEXT), (line.x, line.y))
        text = fonts["small"].render(detail, True, theme.TEXT if percent is not None and not stale else theme.DIM)
        screen.blit(text, (line.right - text.get_width(), line.centery - text.get_height() // 2))
        bar = pygame.Rect(line.x, y + int(h * 0.075), line.width, int(h * 0.028))
        if percent is None:                     # reset: nothing known yet, so an empty track
            pygame.draw.rect(screen, theme.TRACK, bar, border_radius=bar.height // 2)
        else:
            ui.progress_bar(screen, bar, percent, 100, fill=theme.DIM if stale else level_color(percent),
                            track=theme.TRACK)
        y += int(h * 0.13)

    footer = ""
    if usage and usage.get("updated"):
        footer = "Usage updated %s ago" % duration(now - usage["updated"])
    if note:
        footer = note
    if footer:
        ui.blit_hcenter(screen, fonts["small"].render(footer, True, theme.DIM), int(h * 0.92))
    chime = pygame.Rect(0, 0, int(w * 0.15), int(h * 0.065))
    chime.midright = (card.right, int(h * 0.92) + fonts["small"].get_height() // 2)
    ui.pill_button(screen, chime, "Chime on" if chime_on else "Chime off", fonts["small"],
                   theme.ACCENT if chime_on else theme.TRACK, theme.TEXT_ON_ACCENT if chime_on else theme.DIM)
    return [(chime.inflate(20, 20), "CHIME")]


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------
def main():
    screen = hardware.open_screen("Claude")
    controls = hardware.Controls(claude=False)      # already here: a tap of YELLOW does nothing
    fonts = make_fonts(screen.get_height())
    demo = bool(os.environ.get("DESK_STATUS_DEMO"))
    chimes = make_chimes()
    state = {"chime_on": True, "sessions": {}, "usage": {}, "last_read": 0.0, "previous": None, "running": True,
             "requests": [], "taps": [], "note": None}
    touch = ui.Touch()
    connect = ConnectPage(screen, fonts)        # hold the joystick (or a finger): connect a computer

    def toggle_chime():
        state["chime_on"] = not state["chime_on"]

    def answer(name, now):
        """GREEN allows and RED denies the oldest waiting permission request."""
        if not state["requests"]:
            return
        request = state["requests"].pop(0)
        allowed = name == "GREEN"
        if status_server.answer_permission(request["id"], "allow" if allowed else "deny"):
            note = "Allowed %s" % request.get("tool", "") if allowed else "Denied %s" % request.get("tool", "")
        else:
            note = "Too late: that request was already answered or closed"
        state["note"] = (note.strip(), now + 3)
        state["last_read"] = 0.0                # read again at once

    def on_control(name, now):
        if not connect.closed:
            connect.act("GREEN" if name == "SELECT" else name, now)
        elif name == "EDIT":
            connect.open(now)
        elif name in ("GREEN", "RED"):          # only GREEN allows: never a stray joystick click
            answer(name, now)

    def on_event(event, now):
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                state["running"] = False
            elif not connect.closed or ui.NAV_KEYS.get(event.key) == "EDIT":
                if event.key in ui.NAV_KEYS:
                    on_control(ui.NAV_KEYS[event.key], now)
            elif event.key == pygame.K_t:       # laptop stand-in for YELLOW
                toggle_chime()
            elif ui.NAV_KEYS.get(event.key) in ("GREEN", "RED"):
                answer(ui.NAV_KEYS[event.key], now)
        tapped = touch.event(event, now)
        if tapped and not connect.closed:
            connect.tap(tapped, now)
            return
        choice = ui.hit(state["taps"], tapped) if tapped else None
        if choice == "CHIME":
            toggle_chime()
        elif choice:
            answer(choice, now)

    def frame(now):
        if touch.held(now) and connect.closed:
            connect.open(now)
        if not connect.closed:
            connect.update(now)
            connect.draw(now)
            return
        if now - state["last_read"] > 0.5:
            state["last_read"] = now
            state["sessions"] = demo_sessions(now) if demo else status_server.read_active_sessions()
            state["usage"] = demo_usage(now) if demo else status_server.read_usage()
            state["requests"] = [] if demo else status_server.read_permissions()
            current = summarize(state["sessions"])[0]
            previous = state["previous"]
            if previous is not None and current != previous and state["chime_on"] and current in chimes:
                play(chimes[current])
            state["previous"] = current
        note = state["note"][0] if state["note"] and now < state["note"][1] else None
        request = state["requests"][0] if state["requests"] else None
        state["taps"] = render(screen, fonts, state["sessions"], state["chime_on"], now, state["usage"],
                               request, note)

    ui.run(controls, on_control, on_event, frame, fps=10, done=lambda: not state["running"],
           screen=screen, select_is_green=False)
    controls.close()
    pygame.quit()


if __name__ == "__main__":
    main()
