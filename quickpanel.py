"""quickpanel.py - the panel that slides down from the top of the screen in any app:
volume, brightness, and the Wi-Fi network, with a button to its settings.

Open it by swiping down from the very top edge of the screen. While it is open it
takes all input, so the app underneath gets nothing (a game is paused):

    drag a slider, or UP / DOWN choose a row and LEFT / RIGHT change it
    GREEN or a tap on Wi-Fi     open Settings > Network (see request)
    RED, a swipe up, or a tap below the panel     close it

ui.run(..., screen=screen) puts one in an app. An app with its own loop adds:

    panel = quickpanel.QuickPanel(screen)
    # each pygame event:   if panel.event(event, now): continue
    # each button press:   if panel.act(name, now): continue
    # after drawing:       panel.draw(now)
    # and while panel.open, pause anything that moves on its own

Volume and brightness are saved (state/settings.json), and the launcher re-applies
them at boot. The opening swipe still reaches the app until the panel opens; it is
long enough that ui.Touch treats it as a slide, not a tap.
"""

import os
import struct
import tempfile
import threading
import wave

import pygame

import hardware
import theme
import timekeeping as tk

EDGE = 0.04             # a swipe must start in this top part of the screen (share of height)
PULL = 0.08             # and go this far down to open the panel
SLIDE_SECONDS = 0.18
STEP = 0.1              # LEFT / RIGHT change a slider by this much
ROWS = ("volume", "brightness", "wifi")
ARROW_KEYS = {pygame.K_UP: "UP", pygame.K_DOWN: "DOWN", pygame.K_LEFT: "LEFT", pygame.K_RIGHT: "RIGHT",
              pygame.K_SPACE: "GREEN", pygame.K_RETURN: "GREEN", pygame.K_BACKSPACE: "RED",
              pygame.K_LCTRL: "RED", pygame.K_ESCAPE: "RED"}
_tick_path = []


def tick_sound():
    """A short soft tick, generated once, to hear the new volume."""
    if not _tick_path:
        path = os.path.join(tempfile.gettempdir(), "desk-volume-tick.wav")
        rate, frames = 16000, []
        for i in range(int(rate * 0.08)):
            fade = 1.0 - i / (rate * 0.08)
            value = int(9000 * fade * (1 if (i * 880 * 2 // rate) % 2 else -1))
            frames.append(struct.pack("<h", value))
        with wave.open(path, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(rate)
            out.writeframes(b"".join(frames))
        _tick_path.append(path)
    return _tick_path[0]


class QuickPanel:
    def __init__(self, screen):
        self.screen = screen
        self.open = False
        self.opened = 0.0
        self.sel = 0
        self.values = {"volume": None, "brightness": None}
        self.network = None          # the Wi-Fi network's name; "" if none, None while finding out
        self.request = None          # "wifi" when the owner asked for the Wi-Fi settings
        self.message = None
        self.rects = {}
        self._pull = None            # where an opening swipe started
        self._swallow_up = False     # the opening swipe's finger is still down
        self._drag = None            # the slider being dragged
        self._press = None           # (pos, row) of a finger down inside the open panel
        self._outside = False        # a finger went down below the panel

    # ---- opening and closing ---------------------------------------------------------
    def show(self, now):
        self.open, self.opened, self.sel, self.message = True, now, 0, None
        self.values = {"volume": hardware.read_volume(), "brightness": hardware.read_brightness()}
        self.network = None
        threading.Thread(target=self._find_network, daemon=True).start()

    def _find_network(self):
        try:
            import wifi
            self.network = wifi.active_connection() or ""
        except Exception:
            self.network = ""

    def close(self):
        self.open = False
        self._drag = self._press = None
        self._outside = False

    def take_request(self):
        request, self.request = self.request, None
        return request

    # ---- changing things --------------------------------------------------------------
    def set_value(self, name, fraction, sound=False):
        if self.values[name] is None:
            return
        fraction = round(max(hardware.MIN_BRIGHTNESS if name == "brightness" else 0.0, min(1.0, fraction)), 2)
        write = hardware.write_volume if name == "volume" else hardware.write_brightness
        error = write(fraction)
        if error:
            self.message = error
            return
        self.values[name] = fraction
        tk.set_setting(name, fraction)
        if sound and name == "volume":
            self.tick()

    def tick(self):
        try:
            hardware.play_wav(tick_sound())
        except OSError:
            pass                     # no aplay (a laptop): the tick is only a nicety

    def act(self, name, now):
        """A button press. True if the panel took it (it takes all while open)."""
        if not self.open:
            return False
        if name == "SELECT":
            name = "GREEN"
        row = ROWS[self.sel]
        if name == "UP":
            self.sel = (self.sel - 1) % len(ROWS)
        elif name == "DOWN":
            self.sel = (self.sel + 1) % len(ROWS)
        elif name in ("LEFT", "RIGHT") and row != "wifi":
            current = self.values[row]
            if current is not None:
                self.set_value(row, current + (STEP if name == "RIGHT" else -STEP), sound=True)
        elif name == "GREEN" and row == "wifi":
            self.request = "wifi"
            self.close()
        elif name in ("RED", "EDIT"):
            self.close()
        return True

    # ---- touch and keys ---------------------------------------------------------------
    def event(self, event, now):
        """A pygame event. True if the panel took it, so the app should skip it."""
        h = self.screen.get_height()
        if not self.open:
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                self._pull = event.pos if event.pos[1] <= h * EDGE else None
            elif event.type == pygame.MOUSEMOTION and self._pull and event.buttons and event.buttons[0]:
                if event.pos[1] - self._pull[1] >= h * PULL:
                    self._pull = None
                    self._swallow_up = True
                    self.show(now)
                    return False     # the app sees this slide too, so it forgets the touch
            elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                self._pull = None
                if self._swallow_up:
                    self._swallow_up = False
                    return True
            return False
        if event.type == pygame.KEYDOWN and event.key in ARROW_KEYS:
            self.act(ARROW_KEYS[event.key], now)
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1 and self._swallow_up:
            self._swallow_up = False
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self._down(event.pos, now)
        elif event.type == pygame.MOUSEMOTION and event.buttons and event.buttons[0]:
            self._motion(event.pos)
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self._up(event.pos)
        return True

    def _down(self, pos, now):
        panel = self.rects.get("panel")
        if panel is None or not panel.collidepoint(pos):
            self._outside = True
            return
        for name in ("volume", "brightness"):
            bar = self.rects.get(name)
            if bar and bar.inflate(0, int(self.screen.get_height() * 0.06)).collidepoint(pos):
                self.sel = ROWS.index(name)
                self._drag = name
                self.set_value(name, (pos[0] - bar.x) / bar.width)
                return
        row = next((r for r in ROWS if self.rects.get("row_" + r, pygame.Rect(0, 0, 0, 0)).collidepoint(pos)), None)
        self._press = (pos, row)

    def _motion(self, pos):
        if self._drag:
            bar = self.rects[self._drag]
            self.set_value(self._drag, (pos[0] - bar.x) / bar.width)
        elif self._press and self._press[0][1] - pos[1] >= self.screen.get_height() * PULL:
            self.close()             # swiped back up

    def _up(self, pos):
        if self._drag:
            if self._drag == "volume":
                self.tick()
            self._drag = None
            return
        if self._outside:
            self.close()
            return
        if self._press:
            start, row = self._press
            self._press = None
            if row == "wifi" and self.rects["row_wifi"].collidepoint(pos):
                self.request = "wifi"
                self.close()
            elif row:
                self.sel = ROWS.index(row)

    # ---- drawing ----------------------------------------------------------------------
    def draw(self, now):
        if not self.open:
            return
        screen = self.screen
        w, h = screen.get_size()
        shown = min(1.0, (now - self.opened) / SLIDE_SECONDS)
        shown = 1 - (1 - shown) ** 3                       # ease out
        veil = pygame.Surface((w, h), pygame.SRCALPHA)
        veil.fill((0, 0, 0, int(110 * shown)))
        screen.blit(veil, (0, 0))
        height = int(h * 0.60)
        panel = pygame.Rect(int(w * 0.04), int(-height + (height + h * 0.02) * shown), int(w * 0.92), height)
        theme.card(screen, panel, theme.CARD)
        self.rects = {"panel": panel}
        pad = int(w * 0.03)
        label = theme.font(int(h * 0.05), bold=True)
        small = theme.font(int(h * 0.04))
        row_h = int(h * 0.17)
        y = panel.y + int(h * 0.03)
        for i, name in enumerate(ROWS):
            row = pygame.Rect(panel.x + pad // 2, y, panel.width - pad, row_h)
            self.rects["row_" + name] = row
            if i == self.sel:
                pygame.draw.rect(screen, theme.TRACK, row, border_radius=int(h * 0.025))
            x, right = row.x + pad // 2 + pad // 2, row.right - pad
            if name == "wifi":
                screen.blit(label.render("Wi-Fi", True, theme.TEXT), (x, row.centery - label.get_height() // 2))
                network = "Finding the network..." if self.network is None else (self.network or "Not connected")
                text = small.render(network[:28], True, theme.DIM)
                screen.blit(text, (x + label.size("Wi-Fi")[0] + pad, row.centery - text.get_height() // 2))
                button = pygame.Rect(0, 0, int(w * 0.22), int(h * 0.085))
                button.midright = (right, row.centery)
                pygame.draw.rect(screen, theme.ACCENT, button, border_radius=button.height // 2)
                go = small.render("Wi-Fi settings", True, theme.TEXT_ON_ACCENT)
                screen.blit(go, go.get_rect(center=button.center))
            else:
                title = "Volume" if name == "volume" else "Brightness"
                screen.blit(label.render(title, True, theme.TEXT), (x, row.y + int(h * 0.02)))
                value = self.values[name]
                if value is None:
                    note = small.render("Not available on this device", True, theme.DIM)
                    screen.blit(note, (right - note.get_width(), row.y + int(h * 0.03)))
                else:
                    shown_value = "Off" if name == "volume" and value <= 0 else "%d%%" % round(value * 100)
                    percent = label.render(shown_value, True, theme.TEXT)
                    screen.blit(percent, (right - percent.get_width(), row.y + int(h * 0.02)))
                    bar = pygame.Rect(x, row.y + int(h * 0.105), right - x, int(h * 0.035))
                    self.rects[name] = bar
                    pygame.draw.rect(screen, theme.BG_BOTTOM if i == self.sel else theme.TRACK, bar,
                                     border_radius=bar.height // 2)
                    filled = bar.copy()
                    filled.width = max(bar.height, int(bar.width * value))
                    pygame.draw.rect(screen, theme.ACCENT, filled, border_radius=bar.height // 2)
                    pygame.draw.circle(screen, (255, 255, 255), (filled.right - bar.height // 2, bar.centery), int(bar.height * 0.9))
                    pygame.draw.circle(screen, theme.ACCENT, (filled.right - bar.height // 2, bar.centery), int(bar.height * 0.9), 3)
            y += row_h + int(h * 0.01)
        if self.message:
            text = small.render(self.message, True, theme.RED)
            screen.blit(text, text.get_rect(midbottom=(panel.centerx, panel.bottom - int(h * 0.04))))
        handle = pygame.Rect(0, 0, int(w * 0.08), max(4, int(h * 0.008)))
        handle.midbottom = (panel.centerx, panel.bottom - int(h * 0.015))
        pygame.draw.rect(screen, theme.TRACK, handle, border_radius=handle.height)


def switch_to_settings(controls, page):
    """Leave this app for Settings, on page, in the same process: the launcher is
    waiting on this process, so it returns home when Settings closes."""
    import sys
    controls.close()
    pygame.quit()
    root = os.path.dirname(os.path.abspath(__file__))
    folder = os.path.join(root, "apps", "settings")
    env = dict(os.environ, DESK_SETTINGS_PAGE=page)
    os.chdir(folder)
    os.execve(sys.executable, [sys.executable, os.path.join(folder, "app.py")], env)

