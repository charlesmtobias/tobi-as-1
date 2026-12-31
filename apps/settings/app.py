"""Settings: device info and a few controls.

Pages:
    Network             Wi-Fi name and signal; join another Wi-Fi network (with an
                        on-screen keyboard), forget saved ones; IP address, SSH login
    Claude status setup receiver status, host, port, and password for the hook
    Display & sound     brightness, dark mode, volume
    Time & clock        12 or 24-hour clock, time zone
    System              temperature, memory, disk, uptime, power health
    Power               restart and shut down

Controls: UP / DOWN choose, GREEN opens or confirms, RED goes back (and leaves the
app from the top menu). LEFT / RIGHT change brightness and volume. Touch works too.
DESK_SETTINGS_PAGE=<page> opens straight on that page (the quick panel's Wi-Fi
button uses it for "network").

Test mode: DESK_SETTINGS_DRY_RUN=1 changes nothing on the system (brightness
is simulated, restart and shut down only print what they would do).
On a laptop: DESK_WINDOWED=1 DESK_SETTINGS_DRY_RUN=1 python3 apps/settings/app.py

The app is split over a few files in this folder:
    app.py              this file: the App (moving between pages, input) and main()
    settings_pages.py   Display, Time & clock, Power, information pages, dialogs
    settings_wifi.py    the Network and Wi-Fi pages
    settings_system.py  reading device information (network, receiver, health)
    settings_device.py  changing the device (brightness, power, time zone)
"""

NAME = "Settings"
ORDER = 6                       # place on the home screen

import os

import pygame

import hardware
import settings_device as device
import theme
import timekeeping as tk
import ui
from settings_pages import Pages, make_fonts
from settings_wifi import WifiPages

MENU = [
    ("Network", "network"),
    ("Claude status setup", "status"),
    ("Display & sound", "display"),
    ("Time & clock", "time"),
    ("System", "system"),
    ("Power", "power"),
]


class App(Pages, WifiPages):
    def __init__(self, screen):
        self.screen = screen
        self.fonts = make_fonts(screen.get_height())
        self.page = "menu"
        self.sel = 0                    # selected row on the main menu
        self.power_sel = 0
        self.time_sel = 0               # row on the Time & clock page
        self.display_sel = 0            # row on the Display page (0 brightness, 1 dark mode)
        self.zone_sel = 0               # row on the time zone list
        self.zone_current = ""
        self.confirm = None             # "reboot" / "poweroff" / "forget:<name>" while confirming
        self.confirm_note = ""
        self.net_sel = 0                # row on the Network page
        self.summary = (None, None, None)       # (Wi-Fi name, signal, IP address)
        self.wifi, self.wifi_sel = [], 0        # networks from the last scan
        self.saved, self.saved_sel = [], 0      # remembered networks
        self.active_name = None
        self.keyboard, self.typing = None, None  # an osk.Keyboard while typing, and what for
        self.job, self.job_kind = None, ""       # a slow task running in the background
        self.connect_started = 0.0
        self.last_connect = {}
        self.wifi_result = (False, "")
        self.wifi_after = None          # the network we ended up on after a join attempt
        self.confirm_sel = 0            # 0 = Cancel, 1 = Yes
        self.message = ""
        self.message_ok = True          # the saved-networks page shows a failed forget in red
        self.bye_text = ""
        self.brightness = device.read_brightness()
        self.volume = device.read_volume()
        self.rows = []
        self.rows_time = 0.0
        self.taps = []                  # [(rect, (kind, value))] rebuilt each frame
        self.quit = False

    # ---- moving between pages ---------------------------------------------
    def go(self, page):
        self.page = page
        self.message = ""
        self.rows = []
        self.rows_time = 0.0
        if page == "display":
            self.brightness = device.read_brightness()
            self.volume = device.read_volume()
            self.display_sel = 0
        if page == "power":
            self.power_sel = 0
        if page in ("time", "zones"):
            self.zone_current = device.current_zone()
        if page == "time":
            self.time_sel = 0
        if page == "zones":
            zones = [zone for _, zone in tk.ZONES]
            self.zone_sel = zones.index(self.zone_current) if self.zone_current in zones else 0
        if page == "network":
            self.net_sel = 0
        if page == "wifi_scan":
            self.start_scan()
        if page == "saved":
            self.load_saved()
            self.saved_sel = 0

    # ---- input ----------------------------------------------------------------
    def act(self, name):
        """name is UP, DOWN, LEFT, RIGHT, GREEN, RED, or EDIT (which nothing here uses yet)."""
        if self.page == "bye":
            return
        if self.keyboard:
            self.keyboard.act(name)
            self.after_keyboard()
            return
        if self.confirm:
            self.act_confirm(name)
        else:
            getattr(self, "act_" + self.page, self.act_info)(name)

    def act_menu(self, name):
        if name == "UP":
            self.sel = (self.sel - 1) % len(MENU)
        elif name == "DOWN":
            self.sel = (self.sel + 1) % len(MENU)
        elif name == "GREEN":
            self.go(MENU[self.sel][1])
        elif name == "RED":
            self.quit = True

    def tap(self, pos):
        if self.keyboard:
            self.keyboard.tap(pos)
            self.after_keyboard()
            return
        found = ui.hit(self.taps, pos)
        if found is None:
            return
        kind, value = found
        if kind == "act":
            self.act(value)
        elif kind == "open":
            self.sel = value
            self.go(MENU[value][1])
        elif kind == "bar":
            self.display_sel = 0
            self.set_brightness((pos[0] - value.x) / value.width)
        elif kind == "vol_bar":
            self.display_sel = 2
            self.set_volume((pos[0] - value.x) / value.width)
        elif kind == "display_row":
            self.display_sel = value
            if value == 1:
                self.toggle_dark()
        elif kind == "time_row":
            self.time_sel = value
            self.activate_time_row(value)
        elif kind == "zone":
            self.zone_sel = value
            self.apply_zone(value)
        elif kind == "result":
            if value == 0:
                self.result_primary()
            else:
                self.go("network")
        else:                           # select a row, then press GREEN on it
            selection = {"power": "power_sel", "confirm": "confirm_sel", "net_row": "net_sel",
                         "wifi_row": "wifi_sel", "saved_row": "saved_sel"}[kind]
            setattr(self, selection, value)
            self.act("GREEN")

    # ---- drawing ----------------------------------------------------------------
    def draw(self):
        self.taps = []
        if self.keyboard:
            self.keyboard.draw(self.screen)
            return
        self.screen.blit(theme.background(self.screen.get_size()), (0, 0))
        getattr(self, "draw_" + self.page, self.draw_info)()
        if self.confirm:
            self.draw_confirm()

    def draw_menu(self):
        w, h = self.screen.get_size()
        self.header("Settings", "< Exit")
        margin, row_h, gap, top = int(w * 0.04), int(h * 0.095), int(h * 0.015), int(h * 0.20)
        for i, (label, _) in enumerate(MENU):
            rect = pygame.Rect(margin, top + i * (row_h + gap), w - 2 * margin, row_h)
            ui.row(self.screen, rect, label, self.fonts["item"], i == self.sel)
            self.taps.append((rect, ("open", i)))
        self.hint("UP / DOWN choose  |  GREEN opens  |  RED leaves")


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------
KEYS = {**ui.NAV_KEYS, pygame.K_ESCAPE: "RED"}


def main():
    screen = hardware.open_screen("Settings")
    controls = hardware.Controls()
    app = App(screen)
    page = os.environ.get("DESK_SETTINGS_PAGE")
    if page in [p for _, p in MENU]:
        app.go(page)

    def on_event(event, now):
        if event.type == pygame.KEYDOWN and app.keyboard:
            app.keyboard_key(event)
        elif event.type == pygame.KEYDOWN and event.key in KEYS:
            app.act(KEYS[event.key])
        elif ui.is_tap(event):
            app.tap(event.pos)

    def frame(now):
        app.update()
        app.draw()

    ui.run(controls, lambda name, now: app.act(name), on_event, frame,
           fps=lambda: 30 if (app.keyboard or app.job) else 10, done=lambda: app.quit,
           on_panel_request=lambda request: app.go("network"),
           screen=screen)
    controls.close()
    pygame.quit()


if __name__ == "__main__":
    main()
