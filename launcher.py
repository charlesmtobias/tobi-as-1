#!/usr/bin/env python3
"""launcher.py - the home screen this device boots into.

An icon grid, like a phone's home screen. Every folder in apps/ that contains
an app.py becomes an icon. Each app runs as its own process, so a crashed or
frozen app cannot take the home screen down. While an app runs, the launcher
releases the screen and the buttons (only one process can hold them at a time)
and takes them back when the app exits.

The clock at the top opens the Clock app when tapped, a running stopwatch, timer,
or pomodoro shows as a small pill, and a finished timer rings here.

Controls:  the joystick moves, a press of it (or GREEN) opens, or tap an icon.
           Hold RED inside an app to come back here. A tap of YELLOW opens the
           Claude app, from here or from any app.
Rearrange: hold the joystick's center (or a finger on an icon) to pick the icon up. The
           joystick moves it, or tap the place it should go. GREEN or RED puts
           it down. The order is saved as app_order in state/settings.json.
Laptop:    DESK_WINDOWED=1 python3 launcher.py
           Arrow keys move, ENTER or SPACE opens, E picks up, C opens Claude, ESC quits.

Giving an app its own icon: near the top of the app's app.py, add

    NAME = "My Game"
    ICON = "game"              # status, settings, hello, asteroids, clock,
                               # notes, game; anything else shows the first letter
    ICON_COLOR = "#FF9500"     # optional; otherwise a color is picked for it

or put a picture named icon.png in the app's folder (apps/my_game/icon.png).
A picture replaces the drawn icon. Square, at least 300 x 300 pixels, works best.
"""

import math
import os
import re
import subprocess
import sys
import tempfile
import time

import pygame

import hardware
import quickpanel
import status_server
import theme
import timekeeping as tk
import ui

ROOT = os.path.dirname(os.path.abspath(__file__))
APPS_DIR = os.path.join(ROOT, "apps")

COLUMNS = 6

# Normally the launcher keeps its window up behind an app, so switching apps never
# shows the desktop. If that ever misbehaves, DESK_RELEASE_SCREEN=1 goes back to
# closing the launcher's window while an app runs.
RELEASE_SCREEN = bool(os.environ.get("DESK_RELEASE_SCREEN"))

# SDL minimizes a full-screen window when another window takes the focus. The
# app's window does exactly that, so the launcher was minimized behind it and was
# gone when the app closed. Keep it up. (Set before the display opens; apps
# started from here inherit it, which is harmless.)
os.environ.setdefault("SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS", "0")

# Icons for the apps that ship with the device (matched by folder name).
# An app can override these with ICON and ICON_COLOR in its own file.
# Colors are named, not copied, so they follow light and dark mode (GRAPHITE changes).
BUILTIN_ICONS = {
    "status":    ("claude", "ORANGE"),
    "settings":  ("settings", "GRAY"),
    "hello":     ("globe", "BLUE"),
    "asteroids": ("asteroids", "BLACK"),
    "clock":     ("clock", "RED"),
    "notes":     ("notes", "YELLOW"),
    "picture_frame": ("photos", "GREEN"),
}

CLAUDE_LABELS = {"needs_you": "Needs you", "working": "Working", "done": "Done", "idle": "Idle"}
CLAUDE_COLORS = {"needs_you": theme.ORANGE, "working": theme.BLUE,
                 "done": theme.GREEN, "idle": theme.GRAY}


# --------------------------------------------------------------------------
# Finding and running apps
# --------------------------------------------------------------------------
def _read_meta(path, folder):
    """Read NAME, ICON, ICON_COLOR from the top of app.py without importing it."""
    head = ""
    try:
        with open(path, encoding="utf-8") as f:
            head = f.read(4000)
    except OSError:
        pass

    def grab(pattern):
        match = re.search(pattern, head, re.MULTILINE)
        return match.group(1) if match else None

    name = grab(r'^NAME\s*=\s*["\'](.+?)["\']') or folder.replace("_", " ").replace("-", " ").title()
    glyph = grab(r'^ICON\s*=\s*["\'](\w+)["\']')
    hex_color = grab(r'^ICON_COLOR\s*=\s*["\']#?([0-9a-fA-F]{6})["\']')
    builtin = BUILTIN_ICONS.get(folder)
    if glyph is None and builtin:
        glyph = builtin[0]
    if hex_color:
        color = tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))
    elif builtin:
        color = getattr(theme, builtin[1])
    else:
        color = theme.PALETTE[sum(ord(c) for c in name) % len(theme.PALETTE)]
    return name, glyph or "letter", color


def _read_order(path):
    """ORDER = <number> from the top of app.py (its place on the home screen),
    or None if it has none."""
    try:
        with open(path, encoding="utf-8") as f:
            head = f.read(4000)
    except OSError:
        return None
    match = re.search(r"^ORDER\s*=\s*(\d+)", head, re.MULTILINE)
    return int(match.group(1)) if match else None


def discover_apps():
    """Return a list of {"name", "path", "dir", "glyph", "color"} for each app.
    Apps with an ORDER come first, in that order; the rest follow by name."""
    apps = []
    if not os.path.isdir(APPS_DIR):
        return apps
    for folder in sorted(os.listdir(APPS_DIR)):
        path = os.path.join(APPS_DIR, folder, "app.py")
        if os.path.isfile(path):
            name, glyph, color = _read_meta(path, folder)
            image = os.path.join(os.path.dirname(path), "icon.png")
            apps.append({"name": name, "path": path, "dir": os.path.dirname(path),
                         "glyph": glyph, "color": color, "order": _read_order(path),
                         "image": image if os.path.isfile(image) else None})
    apps.sort(key=lambda a: (a["order"] is None, a["order"] or 0, a["name"].lower()))
    return apply_saved_order(apps)


def folder_of(app):
    return os.path.basename(app["dir"])


def apply_saved_order(apps):
    """Put apps in the order the owner arranged them (app_order in
    state/settings.json, a list of folder names). Apps missing from it, such as
    newly added ones, follow in their usual order."""
    saved = tk.get_setting("app_order", [])
    if not isinstance(saved, list):
        return apps
    rank = {name: i for i, name in enumerate(saved) if isinstance(name, str)}
    arranged = sorted((a for a in apps if folder_of(a) in rank), key=lambda a: rank[folder_of(a)])
    return arranged + [a for a in apps if folder_of(a) not in rank]


OPEN_CLAUDE = object()      # run_app's answer when the app asked for the Claude app


def claude_app(apps):
    """The Claude app (apps/status), or None if it has been removed."""
    return next((a for a in apps if folder_of(a) == "status"), None)


def run_app(app, tick=None, page=None):
    """Run an app to completion. Returns an error string, or None if it exited
    cleanly (including holding RED to go home), or OPEN_CLAUDE if a tap of YELLOW
    asked for the Claude app. While it runs, tick() is called
    about ten times a second, so the launcher can keep its own window alive.
    page opens Settings on that page (DESK_SETTINGS_PAGE)."""
    env = dict(os.environ)
    if page:
        env["DESK_SETTINGS_PAGE"] = page
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    with tempfile.TemporaryFile("w+") as errors:
        process = subprocess.Popen([sys.executable, app["path"]], cwd=app["dir"], env=env,
                                   stderr=errors, text=True)
        while process.poll() is None:
            if tick:
                tick()
            else:
                time.sleep(0.05)
        errors.seek(0)
        text = errors.read()
    if text:
        sys.stderr.write(text)
    if process.returncode == hardware.OPEN_CLAUDE_EXIT:
        return OPEN_CLAUDE                  # a tap of YELLOW: open the Claude app next
    if process.returncode != 0:
        lines = [ln for ln in text.splitlines() if ln.strip()]
        return lines[-1] if lines else "exited with code %d" % process.returncode
    return None


def apply_saved_brightness():
    """Re-apply the brightness and volume chosen in Settings or the quick panel:
    the screen resets to full brightness at boot, and the speaker may too."""
    for name, write in (("brightness", hardware.write_brightness), ("volume", hardware.write_volume)):
        try:
            value = tk.get_setting(name, None)
            if value is not None and not isinstance(value, bool):
                write(float(value))
        except (TypeError, ValueError):
            continue


# --------------------------------------------------------------------------
# Moving around the grid
# --------------------------------------------------------------------------
def move(sel, key, count, cols=COLUMNS):
    """Return the new selection after pressing an arrow key. Wraps around."""
    if count <= 0:
        return 0
    if key == pygame.K_LEFT:
        return (sel - 1) % count
    if key == pygame.K_RIGHT:
        return (sel + 1) % count
    if key == pygame.K_DOWN:
        nxt = sel + cols
        return nxt if nxt < count else sel % cols if sel % cols < count else 0
    if key == pygame.K_UP:
        nxt = sel - cols
        if nxt >= 0:
            return nxt
        last = ((count - 1) // cols) * cols + sel % cols      # bottom of the same column
        return last if last < count else max(0, last - cols)
    return sel


# --------------------------------------------------------------------------
# The home screen
# --------------------------------------------------------------------------
def fit(text, font, max_width):
    """Shorten text with ... so it fits in max_width pixels."""
    if font.size(text)[0] <= max_width:
        return text
    while text and font.size(text + "...")[0] > max_width:
        text = text[:-1]
    return text + "..."


class Home:
    def __init__(self, screen):
        self.screen = screen
        self.apps = discover_apps()
        self.sel = 0
        self.message = None             # (text, expires_at_ms)
        self.taps = []                  # [(rect, app_index)] rebuilt each frame
        self.cache = {}                 # icon and ring pictures
        self._claude = "idle"
        self._claude_read = 0.0
        self.clock = tk.load_clock()    # timers, stopwatch (saved by the Clock app)
        self.h24 = tk.use_24h()
        self._clock_read = 0.0
        self.alarm = None               # name of a finished timer waiting to be dismissed
        self._last_chime = 0.0
        self.centers = {}               # app index -> middle of its icon, from the last draw
        self.opening = None             # index of the app being started (shows a spinner)
        self.panel = None               # the quick panel, drawn over everything (main() sets it)
        self.opening_started = 0.0
        self.ready_at = 0.0             # ignore presses until then (just back from an app)
        self.moving = False             # the selected icon is picked up, being rearranged

    # ---- rearranging -----------------------------------------------------------
    def pick_up(self, index=None):
        """Start moving an icon (the selected one, or the one at index)."""
        if self.apps:
            if index is not None:
                self.sel = index
            self.moving = True

    def shift(self, key):
        """Move the picked-up icon one step with an arrow key."""
        target = move(self.sel, key, len(self.apps))
        self.place(target)

    def place(self, index):
        """Move the picked-up icon to position index."""
        app = self.apps.pop(self.sel)
        self.apps.insert(index, app)
        self.sel = index

    def put_down(self):
        """Stop moving and save the order."""
        self.moving = False
        tk.set_setting("app_order", [folder_of(a) for a in self.apps])

    def clock_app_index(self):
        for i, app in enumerate(self.apps):
            if os.path.basename(app["dir"]) == "clock":
                return i
        return None

    def update_clock(self):
        """Reload timers twice a second; ring when one has finished."""
        now = time.time()
        if now - self._clock_read > 0.5:
            self._clock_read = now
            self.clock = tk.load_clock()
            self.h24 = tk.use_24h()
            ringing = tk.ringing(self.clock, now)
            self.alarm = ringing[0] if ringing else None
        if self.alarm and now - self._last_chime > 3.0:
            self._last_chime = now
            tk.play_alarm()

    def dismiss_alarm(self):
        if self.alarm:
            tk.dismiss(self.clock, self.alarm)
            tk.save_clock(self.clock)
            self.alarm = None
            self._clock_read = 0.0

    def opening_ticker(self, app):
        """A function for run_app: keeps this window alive and animated while the
        app starts up and runs. The app's own window opens on top of ours, and
        covers it, so nothing but the app is ever seen; when the app closes we
        are already there."""
        self.opening = self.apps.index(app)
        self.opening_started = time.time()

        def tick():
            pygame.event.get()                      # keep the window responsive; taps are ignored
            self.draw()
            time.sleep(0.07 if time.time() - self.opening_started < 4 else 0.5)
        return tick

    def draw_opening(self, L):
        center = self.centers.get(self.opening)
        if center is None:
            return
        tile = L["tile"]
        shade = pygame.Surface((tile, tile), pygame.SRCALPHA)
        pygame.draw.rect(shade, (10, 10, 14, 220), shade.get_rect(), border_radius=int(tile * 0.225))
        self.screen.blit(shade, (center[0] - tile // 2, center[1] - tile // 2))
        head = int((time.time() - self.opening_started) * 12) % 12
        radius = int(tile * 0.26)
        for i in range(12):
            angle = i * 6.28318 / 12 - 1.5708
            level = 255 - int(((head - i) % 12) * 17)
            pygame.draw.circle(self.screen, (level, level, level),
                               (center[0] + int(radius * math.cos(angle)), center[1] + int(radius * math.sin(angle))),
                               max(3, int(tile * 0.04)))

    def refresh_apps(self):
        self.apps = discover_apps()
        self.sel = min(self.sel, max(len(self.apps) - 1, 0))

    # ---- Claude status (for the small pill at the top right) -------------
    def claude_state(self):
        now = time.time()
        if now - self._claude_read > 0.5:
            self._claude_read = now
            try:
                states = [s.get("state") for s in status_server.read_active_sessions().values()]
            except Exception:
                states = []
            self._claude = next((s for s in ("needs_you", "working", "done") if s in states), "idle")
        return self._claude

    # ---- layout ------------------------------------------------------------
    def layout(self):
        w, h = self.screen.get_size()
        pad = int(w * 0.045)
        L = {"w": w, "h": h, "cols": COLUMNS, "tile": int(h * 0.20), "pad": pad,
             "col_w": (w - 2 * pad) // COLUMNS,
             "row_pitch": int(h * 0.31), "status_h": int(h * 0.15), "bottom_h": int(h * 0.12),
             "label_h": int(h * 0.07)}
        available = h - L["status_h"] - L["bottom_h"]
        L["rows"] = max(1, (available + int(h * 0.04)) // L["row_pitch"])
        L["per_page"] = L["cols"] * L["rows"]
        return L

    def icon(self, app, tile):
        letter = app["name"][:1].upper()
        stamp = None
        if app.get("image"):
            try:
                stamp = os.path.getmtime(app["image"])     # a changed file is reloaded
            except OSError:
                stamp = None
        key = ("icon", app["glyph"], app["color"], letter, tile, app.get("image"), stamp)
        if key not in self.cache:
            picture = None
            if stamp is not None:
                picture = theme.make_image_icon(tile, app["image"], app["color"])
            self.cache[key] = picture or theme.make_icon(tile, app["color"], app["glyph"], letter)
        return self.cache[key]

    def ring(self, tile):
        key = ("ring", tile)
        if key not in self.cache:
            self.cache[key] = theme.make_ring(tile, theme.ACCENT, 5, 10)
        return self.cache[key]

    # ---- drawing -------------------------------------------------------------
    def draw(self):
        L = self.layout()
        w, h = L["w"], L["h"]
        self.taps = []
        self.update_clock()
        self.screen.blit(theme.background((w, h)), (0, 0))
        self.draw_status_bar(L)
        self.draw_grid(L)
        self.draw_bottom(L)
        if self.alarm:
            self.draw_alarm(L)
        if self.opening is not None:
            self.draw_opening(L)
        if self.panel is not None:
            self.panel.draw(time.time())        # the quick panel, over everything
        pygame.display.flip()

    def pill(self, right, y, height, dot_color, text, font):
        """A small rounded label with a colored dot. Returns its rectangle."""
        h = height
        label = font.render(text, True, theme.TEXT)
        dot = int(h * 0.34)
        width = label.get_width() + dot + int(h * 1.0)
        rect = pygame.Rect(right - width, y, width, h)
        theme.card(self.screen, rect, theme.CARD, radius=h // 2)
        pygame.draw.circle(self.screen, dot_color, (rect.x + int(h * 0.40) + dot // 2, rect.centery), dot // 2)
        self.screen.blit(label, (rect.x + int(h * 0.40) + dot + int(h * 0.18),
                                 rect.centery - label.get_height() // 2))
        return rect

    def draw_status_bar(self, L):
        w, h = L["w"], L["h"]
        margin = int(w * 0.05)
        now = tk.now_local()
        big = theme.font(int(h * 0.070), bold=True)
        small = theme.font(int(h * 0.036))
        clock_img = big.render(tk.format_time(now, self.h24), True, theme.TEXT)
        date_img = small.render(tk.format_date(now), True, theme.DIM)
        top = int(h * 0.030)
        self.screen.blit(clock_img, (margin, top))
        self.screen.blit(date_img, (margin, top + clock_img.get_height() - 2))

        clock_index = None if self.moving else self.clock_app_index()
        if clock_index is not None:             # tap the time to open the Clock app
            area = pygame.Rect(margin - 12, top - 6, max(clock_img.get_width(), date_img.get_width()) + 24,
                               clock_img.get_height() + date_img.get_height() + 6)
            self.taps.append((area, ("clock", clock_index)))

        pill_h, pill_y = int(h * 0.075), int(h * 0.045)
        state = self.claude_state()
        font = theme.font(int(h * 0.036))
        claude = self.pill(w - margin, pill_y, pill_h, CLAUDE_COLORS[state],
                           "Claude: %s" % CLAUDE_LABELS[state], font)
        running = tk.active_summary(self.clock)
        if running:
            timer = self.pill(claude.x - 16, pill_y, pill_h, theme.ACCENT, "%s  %s" % running, font)
            if clock_index is not None:
                self.taps.append((timer, ("clock", clock_index)))

    def draw_grid(self, L):
        w, h, cols, tile = L["w"], L["h"], L["cols"], L["tile"]
        if not self.apps:
            text = theme.font(int(h * 0.05)).render("No apps found in apps/", True, theme.DIM)
            self.screen.blit(text, ((w - text.get_width()) // 2, h // 2))
            return
        first = (self.sel // L["per_page"]) * L["per_page"]
        items = self.apps[first:first + L["per_page"]]
        rows_used = (len(items) + cols - 1) // cols
        block_h = (rows_used - 1) * L["row_pitch"] + tile + L["label_h"]
        top = L["status_h"] + (h - L["status_h"] - L["bottom_h"] - block_h) // 2
        centered = len(items) <= cols            # one row: center it; more: a left-aligned grid
        label_normal = theme.font(int(h * 0.036))
        label_bold = theme.font(int(h * 0.036), bold=True)

        for k, app in enumerate(items):
            index = first + k
            col, row = k % cols, k // cols
            offset = (cols - len(items)) * L["col_w"] // 2 if centered else 0
            cx = L["pad"] + offset + col * L["col_w"] + L["col_w"] // 2
            x, y = cx - tile // 2, top + row * L["row_pitch"]
            self.centers[index] = (cx, y + tile // 2)
            selected = index == self.sel

            if selected and self.moving:                # picked up: bigger, raised, and gently bobbing
                lifted = int(tile * 1.12)
                rise = int(tile * 0.08 + tile * 0.03 * math.sin(time.time() * 6))
                self.screen.blit(theme.shadow(tile, tile, int(tile * 0.225), alpha=55),
                                 (x - theme.BLUR, y - theme.BLUR + 6))
                picture = pygame.transform.smoothscale(self.icon(app, tile), (lifted, lifted))
                self.screen.blit(picture, picture.get_rect(center=(cx, y + tile // 2 - rise)))
            else:                                       # flat, no shadow
                self.screen.blit(self.icon(app, tile), (x, y))
                if selected:
                    self.screen.blit(self.ring(tile), (x - 10, y - 10))

            font = label_bold if selected else label_normal
            text = fit(app["name"], font, L["col_w"] - 4)
            image = font.render(text, True, theme.TEXT if selected else theme.DIM)
            self.screen.blit(image, (cx - image.get_width() // 2, y + tile + int(h * 0.022)))
            self.taps.append((pygame.Rect(cx - L["col_w"] // 2 + 8, y - 12,
                                          L["col_w"] - 16, tile + L["label_h"] + 12), index))

    def draw_alarm(self, L):
        w, h = L["w"], L["h"]
        ui.shade(self.screen, 95)
        title, subtitle = tk.alarm_text(self.clock, self.alarm)
        box = pygame.Rect(0, 0, int(w * 0.52), int(h * 0.46))
        box.center = (w // 2, h // 2)
        theme.card(self.screen, box, theme.CARD, radius=28)
        blink = int(time.time() * 2) % 2 == 0
        pygame.draw.circle(self.screen, theme.ORANGE if blink else theme.TRACK,
                           (box.centerx, box.y + int(h * 0.075)), int(h * 0.028))
        for text, font, color, dy in ((title, theme.font(int(h * 0.075), bold=True), theme.TEXT, 0.13),
                                      (subtitle, theme.font(int(h * 0.048)), theme.DIM, 0.235)):
            image = font.render(text, True, color)
            self.screen.blit(image, (box.centerx - image.get_width() // 2, box.y + int(h * dy)))
        button = pygame.Rect(0, 0, int(w * 0.22), int(h * 0.075))
        button.center = (box.centerx, box.bottom - int(h * 0.075))
        ui.pill_button(self.screen, button, "Dismiss", theme.font(int(h * 0.04), bold=True),
                       theme.ACCENT, theme.TEXT_ON_ACCENT)

    def draw_bottom(self, L):
        w, h = L["w"], L["h"]
        margin = int(w * 0.05)
        small = theme.font(int(h * 0.034))
        pages = max(1, math.ceil(len(self.apps) / L["per_page"]))
        if pages > 1:
            current = self.sel // L["per_page"]
            radius = max(4, int(h * 0.009))
            spacing = radius * 4
            x0 = w // 2 - spacing * (pages - 1) // 2
            for p in range(pages):
                color = theme.TEXT if p == current else theme.DOT_INACTIVE
                pygame.draw.circle(self.screen, color, (x0 + p * spacing, h - int(h * 0.07)), radius)
        self.screen.blit(small.render("", True, theme.DIM),
                         (margin, h - int(h * 0.075)))
        if self.message and pygame.time.get_ticks() < self.message[1]:
            image = small.render(self.message[0][:90], True, theme.TEXT_RED)
            rect = image.get_rect(center=(w // 2, int(h * 0.865))).inflate(40, 22)
            theme.card(self.screen, rect, theme.CARD, radius=rect.height // 2)
            self.screen.blit(image, image.get_rect(center=rect.center))


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------
def main():
    apply_saved_brightness()
    controls = hardware.Controls(home=False, claude=False)   # holding RED and a tap of YELLOW arrive as keys
    screen = hardware.open_screen("Desk")
    home = Home(screen)
    clock = pygame.time.Clock()
    pressed = None          # the icon a finger went down on; it opens when the finger lifts there
    touch = ui.Touch()      # a finger held on an icon picks it up
    panel = quickpanel.QuickPanel(screen)   # swipe down from the top: volume, brightness, Wi-Fi
    home.panel = panel

    queued = None           # an app to open straight away: the Claude app, asked for by a tap of YELLOW
    try:
        while True:
            launch, queued = queued, None
            forced = launch is not None
            hardware.post_pygame_events(controls)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return
                if home.alarm:          # a finished timer: any press or tap silences it
                    if event.type == pygame.MOUSEBUTTONDOWN or (
                            event.type == pygame.KEYDOWN and
                            event.key in (pygame.K_RETURN, pygame.K_SPACE, pygame.K_ESCAPE)):
                        home.dismiss_alarm()
                    continue
                if panel.event(event, time.time()):
                    continue
                tapped = touch.event(event, time.time())
                if home.moving:                 # rearranging: nothing opens
                    if event.type == pygame.KEYDOWN:
                        if event.key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_UP, pygame.K_DOWN):
                            home.shift(event.key)
                        elif event.key in (pygame.K_SPACE, pygame.K_RETURN, pygame.K_LCTRL,
                                           pygame.K_BACKSPACE, pygame.K_ESCAPE):
                            home.put_down()     # GREEN or RED (or ESC on a laptop)
                    elif tapped:
                        index = ui.hit(reversed(home.taps), tapped)
                        if isinstance(index, int):
                            home.place(index)   # tap where it should go
                        home.put_down()
                    continue
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        return
                    if event.key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_UP, pygame.K_DOWN):
                        home.sel = move(home.sel, event.key, len(home.apps))
                    elif home.apps and event.key in (pygame.K_SPACE, pygame.K_RETURN):
                        launch = home.apps[home.sel]
                    elif event.key == pygame.K_e:       # EDIT: holding the joystick's center
                        home.pick_up()
                    elif event.key == pygame.K_c:       # a tap of YELLOW: the Claude app
                        launch = claude_app(home.apps)
                elif ui.is_tap(event):
                    # Open on the lift, not the touch: the lift must reach this window.
                    # If it went to the app's window instead, SDL would keep waiting
                    # for that finger here and ignore every touch after it.
                    pressed = ui.hit(reversed(home.taps), event.pos)   # the last one drawn wins
                    if isinstance(pressed, int):
                        home.sel = pressed
                elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                    index = ui.hit(reversed(home.taps), event.pos)
                    if tapped and index is not None and index == pressed:
                        launch = home.apps[index[1] if isinstance(index, tuple) else index]
                    pressed = None

            if not home.alarm and touch.held(time.time()):
                if isinstance(pressed, int) and not home.moving:
                    home.pick_up(pressed)       # a finger held on an icon picks it up
                pressed = None

            if launch and not forced and time.time() < home.ready_at:
                launch = None                       # just back from an app: ignore stray presses
            page = None
            if panel.take_request():                # the panel's Wi-Fi settings button
                launch = next((a for a in home.apps if folder_of(a) == "settings"), None)
                page = "network"

            if launch:
                controls.close()                    # the app takes over the buttons
                if RELEASE_SCREEN:
                    pygame.display.quit()
                    error = run_app(launch, page=page)
                    screen = hardware.open_screen("Desk")
                    home.screen = panel.screen = screen
                else:
                    error = run_app(launch, tick=home.opening_ticker(launch), page=page)
                theme.reload()                      # Settings may have switched light / dark mode
                controls = hardware.Controls(home=False, claude=False)
                pygame.event.clear()
                pressed = None
                touch = ui.Touch()
                home.opening = None
                home.ready_at = time.time() + 0.5
                home.refresh_apps()                 # pick up apps added meanwhile
                home.message = None
                if error is OPEN_CLAUDE:            # straight on to the Claude app, without a stop here
                    queued = claude_app(home.apps) if folder_of(launch) != "status" else None
                elif error:
                    home.message = ("%s: %s" % (launch["name"], error),
                                    pygame.time.get_ticks() + 8000)
                continue

            home.draw()
            clock.tick(30 if panel.open else 15)
    finally:
        controls.close()
        pygame.quit()


if __name__ == "__main__":
    main()
