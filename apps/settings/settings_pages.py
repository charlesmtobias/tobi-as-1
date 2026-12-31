"""Settings: the Display, Time & clock, time zone, Power, and information pages,
the confirmation dialog, and the drawing helpers every page shares.

Pages is a mixin for the App in app.py: it uses self.screen, self.fonts,
self.taps, and the selection state the App keeps.
"""

import time

import pygame

import settings_device as device
import theme
import timekeeping as tk
import ui
from settings_system import network_rows, status_rows, system_rows

INFO_PAGES = {
    "netinfo": ("Connection details", network_rows, ""),
    "status": ("Claude status setup", status_rows,
               "Put these in ~/.desk_status.json on the computer that runs Claude Code"),
    "system": ("System", system_rows, ""),
}
POWER_ITEMS = [("Restart", "reboot"), ("Shut down", "poweroff")]
CONFIRM_TEXT = {"reboot": "Restart now?", "poweroff": "Shut down now?"}
BYE_TEXT = {"reboot": "Restarting...",
            "poweroff": "Shutting down. You can unplug the power in a few seconds."}


def confirm_title(action):
    return "Forget this network?" if action.startswith("forget:") else CONFIRM_TEXT[action]


def tone(name):
    """The text color for a row's tone ("ok", "warn", "bad", or None)."""
    return {"ok": theme.TEXT_GREEN, "warn": theme.TEXT_ORANGE, "bad": theme.TEXT_RED, None: theme.TEXT}[name]


def make_fonts(height):
    return {
        "title": theme.font(int(height * 0.075), bold=True),
        "item": theme.font(int(height * 0.058)),
        "small": theme.font(int(height * 0.040)),
        "tiny": theme.font(int(height * 0.033)),
    }


class Pages:
    # ---- shared drawing -------------------------------------------------------
    def text(self, string, font, color, x, y):
        surface = self.fonts[font].render(string, True, color)
        self.screen.blit(surface, (x, y))
        return surface

    def center(self, string, font, color, y):
        ui.blit_hcenter(self.screen, self.fonts[font].render(string, True, color), y)

    def hint(self, string):
        w, h = self.screen.get_size()
        self.text(string, "small", theme.DIM, int(w * 0.04), int(h * 0.93))

    def header(self, title, back_label):
        w, h = self.screen.get_size()
        x, y, height = int(w * 0.04), int(h * 0.04), int(h * 0.09)
        label = self.fonts["small"].render(back_label, True, theme.ACCENT)
        rect = pygame.Rect(x, y, label.get_width() + 40, height)
        theme.card(self.screen, rect, theme.CARD, radius=14)
        ui.blit_left(self.screen, label, rect, 20)
        self.taps.append((rect, ("act", "RED")))
        heading = self.fonts["title"].render(title, True, theme.TEXT)
        self.screen.blit(heading, (rect.right + 30, y + (height - heading.get_height()) // 2))

    # ---- Display ----------------------------------------------------------------
    def act_display(self, name):
        if name in ("UP", "DOWN"):
            self.display_sel = (self.display_sel + (1 if name == "DOWN" else -1)) % 3
        elif name in ("LEFT", "RIGHT"):
            step = 0.1 if name == "RIGHT" else -0.1
            if self.display_sel == 0:
                self.set_brightness((self.brightness or 1.0) + step)
            elif self.display_sel == 2:
                if self.volume is not None:
                    self.set_volume(self.volume + step)
            else:
                self.toggle_dark()
        elif name == "GREEN" and self.display_sel == 1:
            self.toggle_dark()
        elif name == "RED":
            self.go("menu")

    def toggle_dark(self):
        tk.set_setting("dark_mode", not theme.is_dark())
        theme.reload()                  # switch this app's colors right away

    def set_brightness(self, fraction):
        if self.brightness is None and not device.DRY_RUN:
            self.message = "No adjustable backlight found"
            return
        error = device.write_brightness(fraction)
        if error:
            self.message = error
            return
        self.message = ""
        self.brightness = round(max(device.MIN_BRIGHTNESS, min(1.0, fraction)), 2)
        tk.set_setting("brightness", self.brightness)

    def set_volume(self, fraction):
        if self.volume is None:
            self.message = "The volume can't be changed on this device"
            return
        fraction = round(max(0.0, min(1.0, fraction)), 2)
        error = device.write_volume(fraction)
        if error:
            self.message = error
            return
        self.message = ""
        self.volume = fraction
        tk.set_setting("volume", fraction)

    def draw_display(self):
        w, h = self.screen.get_size()
        self.header("Display & sound", "< Back")
        margin, top, gap = int(w * 0.04), int(h * 0.20), int(h * 0.02)

        # Brightness: a card with a slider
        card = pygame.Rect(margin, top, w - 2 * margin, int(h * 0.24))
        selected = self.display_sel == 0
        theme.card(self.screen, card, theme.ACCENT if selected else theme.CARD, radius=18)
        fg = ui.on_color(selected)
        self.screen.blit(self.fonts["item"].render("Brightness", True, fg), (card.x + 30, card.y + int(h * 0.03)))
        if self.brightness is None:
            note = self.fonts["small"].render("No adjustable backlight found", True,
                                              theme.TEXT_ON_ACCENT if selected else tone("bad"))
            self.screen.blit(note, (card.x + 30, card.y + int(h * 0.13)))
        else:
            percent = self.fonts["item"].render("%d%%" % round(self.brightness * 100), True, fg)
            self.screen.blit(percent, (card.right - 30 - percent.get_width(), card.y + int(h * 0.03)))
            bar = pygame.Rect(card.x + 30, card.y + int(h * 0.145), card.width - 60, int(h * 0.05))
            track = tuple(int(c * 0.72) for c in theme.ACCENT) if selected else theme.TRACK
            ui.progress_bar(self.screen, bar, self.brightness,
                            fill=theme.TEXT_ON_ACCENT if selected else theme.ACCENT, track=track)
            self.taps.append((bar.inflate(0, 40), ("bar", bar)))     # checked before the card
        self.taps.append((card, ("display_row", 0)))

        # Dark mode: a card with a switch
        row = pygame.Rect(margin, card.bottom + gap, w - 2 * margin, int(h * 0.12))
        ui.row(self.screen, row, "Dark mode", self.fonts["item"], self.display_sel == 1)
        ui.switch(self.screen, row.right - 30, row.centery, theme.is_dark())
        self.taps.append((row, ("display_row", 1)))

        # Volume: a smaller card with a slider
        card = pygame.Rect(margin, row.bottom + gap, w - 2 * margin, int(h * 0.20))
        selected = self.display_sel == 2
        theme.card(self.screen, card, theme.ACCENT if selected else theme.CARD, radius=18)
        fg = ui.on_color(selected)
        self.screen.blit(self.fonts["item"].render("Volume", True, fg), (card.x + 30, card.y + int(h * 0.025)))
        if self.volume is None:
            note = self.fonts["small"].render("Can't be changed on this device", True,
                                              theme.TEXT_ON_ACCENT if selected else tone("bad"))
            self.screen.blit(note, (card.right - 30 - note.get_width(), card.y + int(h * 0.035)))
        else:
            shown = "Off" if self.volume <= 0 else "%d%%" % round(self.volume * 100)
            percent = self.fonts["item"].render(shown, True, fg)
            self.screen.blit(percent, (card.right - 30 - percent.get_width(), card.y + int(h * 0.025)))
            bar = pygame.Rect(card.x + 30, card.y + int(h * 0.12), card.width - 60, int(h * 0.045))
            track = tuple(int(c * 0.72) for c in theme.ACCENT) if selected else theme.TRACK
            ui.progress_bar(self.screen, bar, max(self.volume, 0.0001),
                            fill=theme.TEXT_ON_ACCENT if selected else theme.ACCENT, track=track)
            self.taps.append((bar.inflate(0, 40), ("vol_bar", bar)))
        self.taps.append((card, ("display_row", 2)))

        if self.message:
            self.center(self.message, "small", tone("bad"), int(h * 0.855))
        self.hint("UP / DOWN choose  |  LEFT / RIGHT change  |  RED goes back")

    # ---- Time & clock, and the time zone list -------------------------------------
    def act_time(self, name):
        if name in ("UP", "DOWN"):
            self.time_sel = 1 - self.time_sel
        elif name == "GREEN":
            self.activate_time_row(self.time_sel)
        elif name == "RED":
            self.go("menu")

    def activate_time_row(self, row):
        if row == 0:
            tk.set_setting("clock_24h", not tk.use_24h())
        else:
            self.go("zones")

    def act_zones(self, name):
        if name == "UP":
            self.zone_sel = (self.zone_sel - 1) % len(tk.ZONES)
        elif name == "DOWN":
            self.zone_sel = (self.zone_sel + 1) % len(tk.ZONES)
        elif name == "GREEN":
            self.apply_zone(self.zone_sel)
        elif name == "RED":
            self.go("time")

    def apply_zone(self, index):
        name, zone = tk.ZONES[index]
        error = device.set_timezone(zone)
        if error:
            self.message = error
        else:
            self.zone_current = zone
            self.message = "Time zone set to %s" % name

    def draw_time(self):
        w, h = self.screen.get_size()
        self.header("Time & clock", "< Back")
        margin, row_h, gap, top = int(w * 0.04), int(h * 0.12), int(h * 0.02), int(h * 0.20)
        zone = tk.zone_label(self.zone_current) if self.zone_current else "unknown"
        for i, label in enumerate(("24-hour clock", "Time zone")):
            rect = pygame.Rect(margin, top + i * (row_h + gap), w - 2 * margin, row_h)
            selected = i == self.time_sel
            ui.row(self.screen, rect, label, self.fonts["item"], selected)
            if i == 0:
                ui.switch(self.screen, rect.right - 30, rect.centery, tk.use_24h())
            else:
                value = self.fonts["item"].render(zone + "   >", True,
                                                  theme.TEXT_ON_ACCENT if selected else theme.DIM)
                ui.blit_right(self.screen, value, rect, 30)
            self.taps.append((rect, ("time_row", i)))
        now = tk.now_local()
        preview = "Now:  %s   %s" % (tk.format_time(now), tk.format_date(now))
        self.text(preview, "small", theme.DIM, margin, top + 2 * (row_h + gap) + int(h * 0.03))
        self.hint("UP / DOWN choose  |  GREEN changes it  |  RED goes back")

    def draw_zones(self):
        w, h = self.screen.get_size()
        self.header("Time zone", "< Back")
        visible, row_h, margin = 5, int(h * 0.105), int(w * 0.04)
        first = max(0, min(self.zone_sel - 2, len(tk.ZONES) - visible))
        for k in range(visible):
            index = first + k
            if index >= len(tk.ZONES):
                break
            name, zone = tk.ZONES[index]
            rect = pygame.Rect(margin, int(h * 0.20) + k * row_h, w - 2 * margin, row_h - 10)
            selected = index == self.zone_sel
            ui.row(self.screen, rect, name, self.fonts["item"], selected, radius=16, pad=28, shadow_on=selected)
            current = zone == self.zone_current
            color = theme.TEXT_ON_ACCENT if selected else theme.TEXT_GREEN if current else theme.DIM
            ui.blit_right(self.screen, self.fonts["small"].render("current" if current else zone, True, color),
                          rect, 28)
            self.taps.append((rect, ("zone", index)))
        if self.message:
            ok = self.message.startswith("Time zone set")
            self.center(self.message, "small", tone("ok") if ok else tone("bad"), int(h * 0.86))
        self.hint("UP / DOWN choose  |  GREEN applies  |  RED goes back")

    # ---- Power -------------------------------------------------------------------
    def act_power(self, name):
        if name in ("UP", "DOWN"):
            self.power_sel = 1 - self.power_sel
        elif name == "GREEN":
            self.confirm = POWER_ITEMS[self.power_sel][1]
            self.confirm_sel = 0
        elif name == "RED":
            self.go("menu")

    def do_power(self, action):
        error = device.power_command(action)
        if error:
            self.message = error
        elif device.DRY_RUN:
            self.message = "(test mode) would run: systemctl %s" % action
        else:
            self.bye_text = BYE_TEXT[action]
            self.page = "bye"

    def draw_power(self):
        w, h = self.screen.get_size()
        self.header("Power", "< Back")
        margin, row_h, gap, top = int(w * 0.04), int(h * 0.13), int(h * 0.03), int(h * 0.22)
        for i, (label, _) in enumerate(POWER_ITEMS):
            rect = pygame.Rect(margin, top + i * (row_h + gap), w - 2 * margin, row_h)
            ui.row(self.screen, rect, label, self.fonts["item"], i == self.power_sel)
            self.taps.append((rect, ("power", i)))
        if self.message:
            self.center(self.message, "small", tone("bad"), int(h * 0.74))
        self.hint("UP / DOWN choose  |  GREEN selects  |  RED goes back")

    def draw_bye(self):
        h = self.screen.get_height()
        self.center(self.bye_text, "item", theme.TEXT, int(h * 0.42))

    # ---- information pages (Connection details, Claude status setup, System) -------
    def act_info(self, name):
        if name in ("GREEN", "RED"):
            self.go("network" if self.page == "netinfo" else "menu")

    def draw_info(self):
        w, h = self.screen.get_size()
        title, gather, hint = INFO_PAGES[self.page]
        if time.time() - self.rows_time > 2.0:
            self.rows = gather()
            self.rows_time = time.time()
        self.header(title, "< Back")
        margin, row_h, top = int(w * 0.04), int(h * 0.105), int(h * 0.20)
        for i, (label, value, row_tone) in enumerate(self.rows):
            rect = pygame.Rect(margin, top + i * row_h, w - 2 * margin, row_h - 8)
            theme.card(self.screen, rect, theme.CARD, radius=14, shadow_on=False)
            ui.blit_left(self.screen, self.fonts["small"].render(label, True, theme.DIM), rect, 24)
            ui.blit_left(self.screen, self.fonts["item"].render(str(value)[:44], True, tone(row_tone)),
                         rect, int(w * 0.26))
        self.hint(hint or "RED or tap Back to return")

    # ---- the confirmation dialog -------------------------------------------------------
    def act_confirm(self, name):
        if name in ("UP", "DOWN", "LEFT", "RIGHT"):
            self.confirm_sel = 1 - self.confirm_sel
        elif name == "RED":
            self.confirm = None
        elif name == "GREEN":
            action, yes = self.confirm, self.confirm_sel == 1
            self.confirm = None
            if yes:
                if action.startswith("forget:"):
                    self.do_forget(action[len("forget:"):])
                else:
                    self.do_power(action)

    def draw_confirm(self):
        w, h = self.screen.get_size()
        ui.shade(self.screen, 85)
        self.taps = []                  # the dialog takes over all taps
        box = pygame.Rect(int(w * 0.18), int(h * 0.28), int(w * 0.64), int(h * 0.44))
        theme.card(self.screen, box, theme.CARD, radius=24)
        self.center(confirm_title(self.confirm), "title", theme.TEXT, box.y + int(h * 0.06))
        if self.confirm.startswith("forget:"):
            self.center(self.confirm[len("forget:"):][:34], "item", theme.DIM, box.y + int(h * 0.125))
            if self.confirm_note:
                self.center(self.confirm_note, "small", tone("warn"), box.y + int(h * 0.175))
        for i, label in enumerate(("Cancel", "Yes")):
            rect = pygame.Rect(box.x + int(box.width * (0.07 + 0.47 * i)), box.y + int(h * 0.22),
                               int(box.width * 0.39), int(h * 0.12))
            selected = i == self.confirm_sel
            ui.pill_button(self.screen, rect, label, self.fonts["item"],
                           theme.ACCENT if selected else theme.TRACK, ui.on_color(selected), radius=16)
            self.taps.append((rect, ("confirm", i)))
