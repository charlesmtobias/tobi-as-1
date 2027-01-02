"""The Claude app's "Connect a computer" page (hold the joystick's center, or a finger, to open it).

It shows a 6-digit code and the one command to type on the computer where Claude
Code runs. That command (tools/connect_computer.py, served by the receiver) trades
the code for the device's password and sets up Claude Code's hooks. The page
notices when a computer connects. "Disconnect all computers" makes a new password,
so every computer connected so far stops sending (it asks first).

    LEFT / RIGHT   choose a button        GREEN   press it
    RED            close (or cancel the question)
"""

import socket

import pygame

import status_server
import theme
import ui

WHITE = (255, 255, 255)
BUTTONS = ("New code", "Disconnect all computers", "Done")


def device_address():
    return "%s.local:%d" % (socket.gethostname(), status_server.PORT)


def commands(address, code):
    """The command to type, for Mac / Linux and for Windows."""
    url = "http://%s/connect.py" % address
    return [("Mac / Linux", "curl -s %s | python3 - %s" % (url, code)),
            ("Windows", "curl.exe -s %s | python - %s" % (url, code))]


class ConnectPage:
    def __init__(self, screen, fonts, address=None):
        self.screen, self.fonts = screen, fonts
        self.address = address or device_address()
        self.sel = 0
        self.confirm = False
        self.closed = True
        self.info = None              # the receiver's pairing status (None: not reachable)
        self.opened = 0.0
        self.message = None           # (text, good)
        self.last_poll = 0.0
        self.taps = []

    # ---- actions -------------------------------------------------------------
    def open(self, now):
        self.closed, self.confirm, self.sel, self.message = False, False, 0, None
        self.opened = now
        self.new_code(now)

    def new_code(self, now):
        started = status_server.start_pairing_code()
        self.info = status_server.pairing_info() if started else None
        if started:
            self.message = None
        self.last_poll = now

    def disconnect_all(self, now):
        self.confirm = False
        if status_server.disconnect_all_computers():
            self.message = ("All computers are disconnected. Connect each again with a new code.", True)
            self.new_code(now)
            self.message = ("All computers are disconnected. Connect each again with a new code.", True)
        else:
            self.message = ("Could not make a new password. Is the receiver running?", False)

    def act(self, name, now):
        if self.confirm:
            if name == "GREEN":
                self.disconnect_all(now)
            elif name == "RED":
                self.confirm = False
            return
        if name == "RED":
            self.closed = True
        elif name in ("LEFT", "UP"):
            self.sel = (self.sel - 1) % len(BUTTONS)
        elif name in ("RIGHT", "DOWN"):
            self.sel = (self.sel + 1) % len(BUTTONS)
        elif name == "GREEN":
            self.press(self.sel, now)

    def press(self, index, now):
        self.sel = index
        if index == 0:
            self.new_code(now)
        elif index == 1:
            self.confirm = True
        else:
            self.closed = True

    def tap(self, pos, now):
        choice = ui.hit(self.taps, pos)
        if choice is None:
            return
        kind, value = choice
        if kind == "button":
            self.press(value, now)
        elif kind == "confirm":
            self.act(value, now)

    def update(self, now):
        if now - self.last_poll >= 0.5:
            self.last_poll = now
            self.info = status_server.pairing_info()

    def connected(self):
        """True once a computer has paired since the page opened."""
        return bool(self.info and (self.info.get("paired_at") or 0) >= self.opened)

    # ---- drawing -------------------------------------------------------------
    def draw(self, now):
        screen, fonts = self.screen, self.fonts
        w, h = screen.get_size()
        self.taps = []
        screen.blit(theme.background((w, h)), (0, 0))
        x = int(w * 0.05)
        screen.blit(fonts["big"].render("Connect a computer", True, theme.TEXT), (x, int(h * 0.05)))
        card = pygame.Rect(x, int(h * 0.17), int(w * 0.90), int(h * 0.56))
        theme.card(screen, card, theme.CARD)
        pad = int(w * 0.03)
        inner = card.width - 2 * pad
        info = self.info
        if info is None:
            self.centered("The status receiver is not running", fonts["mid"], card.y + int(h * 0.18), theme.TEXT)
            self.centered("It starts at boot (desk-status). Try: sudo systemctl restart desk-status",
                          fonts["small"], card.y + int(h * 0.27), theme.DIM)
        elif self.connected():
            self.centered("Connected!", fonts["huge"], card.y + int(h * 0.08), theme.GREEN)
            self.centered("Restart Claude Code on that computer, and its status shows here.",
                          fonts["mid"], card.y + int(h * 0.33), theme.TEXT)
        elif not info.get("code"):
            self.centered("That code has expired", fonts["mid"], card.y + int(h * 0.18), theme.TEXT)
            self.centered("Press New code for another", fonts["small"], card.y + int(h * 0.27), theme.DIM)
        else:
            y = card.y + int(h * 0.03)
            steps = "On the computer where you use Claude Code, open a terminal and type:"
            screen.blit(fonts["small"].render(steps, True, theme.DIM), (card.x + pad, y))
            y += int(h * 0.075)
            for label, command in commands(self.address, info["code"]):
                screen.blit(fonts["small"].render(label, True, theme.DIM), (card.x + pad, y))
                text = fonts["cmd"].render(command, True, theme.TEXT)
                if text.get_width() > inner:
                    text = pygame.transform.smoothscale(
                        text, (inner, max(1, text.get_height() * inner // text.get_width())))
                screen.blit(text, (card.x + pad, y + int(h * 0.045)))
                y += int(h * 0.125)
            code = "%s %s" % (info["code"][:3], info["code"][3:])
            left = max(0, int(info.get("expires", now) - now))
            screen.blit(fonts["big"].render("Code  " + code, True, theme.TEXT), (card.x + pad, y + int(h * 0.01)))
            note = "Too many wrong codes: press New code" if info.get("locked") else \
                "works once, for %d:%02d more" % (left // 60, left % 60)
            shown = fonts["small"].render(note, True, theme.RED if info.get("locked") else theme.DIM)
            screen.blit(shown, (card.right - pad - shown.get_width(), y + int(h * 0.03)))
        if self.message:
            text, good = self.message
            self.centered(text, fonts["small"], int(h * 0.755), theme.GREEN if good else theme.RED)
        bh = int(h * 0.10)
        widths = (0.20, 0.36, 0.16)
        gap = int(w * 0.02)
        bx = x
        for i, (label, share) in enumerate(zip(BUTTONS, widths)):
            rect = pygame.Rect(bx, int(h * 0.83), int(w * share), bh)
            selected = i == self.sel and not self.confirm
            fill = theme.ACCENT if selected else theme.CARD
            ui.pill_button(screen, rect, label, fonts["mid"], fill=fill, color=ui.on_color(selected))
            if not selected:
                pygame.draw.rect(screen, theme.TRACK, rect, width=2, border_radius=bh // 2)
            self.taps.append((rect, ("button", i)))
            bx = rect.right + gap
        if self.confirm:
            self.draw_confirm()

    def centered(self, text, font, y, color):
        ui.blit_hcenter(self.screen, font.render(text, True, color), y)

    def draw_confirm(self):
        screen, fonts = self.screen, self.fonts
        w, h = screen.get_size()
        ui.shade(screen, 140)
        box = pygame.Rect(int(w * 0.18), int(h * 0.26), int(w * 0.64), int(h * 0.48))
        theme.card(screen, box, theme.CARD)
        self.centered("Disconnect all computers?", fonts["big"], box.y + int(h * 0.05), theme.TEXT)
        for i, line in enumerate(("Every computer connected now stops sending its status.",
                                  "Connect each one again with a new code.")):
            self.centered(line, fonts["small"], box.y + int(h * (0.16 + 0.055 * i)), theme.DIM)
        bw, bh = int(w * 0.24), int(h * 0.09)
        by = box.bottom - bh - int(h * 0.04)
        cancel = pygame.Rect(box.centerx - bw - int(w * 0.01), by, bw, bh)
        go = pygame.Rect(box.centerx + int(w * 0.01), by, bw, bh)
        ui.pill_button(screen, cancel, "Cancel", fonts["mid"], fill=theme.TRACK, color=theme.TEXT)
        ui.pill_button(screen, go, "Disconnect", fonts["mid"], fill=theme.RED, color=WHITE)
        self.taps = [(cancel, ("confirm", "RED")), (go, ("confirm", "GREEN"))]
