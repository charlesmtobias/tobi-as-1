"""Settings: the Network pages. Join a Wi-Fi network (scan, type a password on
the on-screen keyboard, connect), forget saved networks.

WifiPages is a mixin for the App in app.py. Scanning and joining are slow, so
they run as a Job on a background thread; App.update() collects the result.
All the Wi-Fi work itself is in wifi.py.
"""

import math
import threading
import time

import pygame

import osk
import theme
import ui
import wifi
from settings_pages import tone
from settings_system import ip_address, wifi_info


def connect_job(ssid, password, hidden, use_saved):
    """Join a network, then report which network the device ended up on."""
    ok, message = wifi.connect(ssid, password, hidden, use_saved)
    return ok, message, wifi.active_connection()


class Job:
    """Runs a slow function on a background thread, so the screen keeps moving."""

    def __init__(self, func, *args):
        self.done, self.result, self.error = False, None, None
        threading.Thread(target=self._run, args=(func, args), daemon=True).start()

    def _run(self, func, args):
        try:
            self.result = func(*args)
        except Exception as error:
            self.error = str(error) or error.__class__.__name__
        self.done = True


class WifiPages:
    # ---- input ------------------------------------------------------------------
    def act_network(self, name):
        if name in ("UP", "DOWN"):
            self.net_sel = (self.net_sel + (1 if name == "DOWN" else -1)) % 3
        elif name == "GREEN":
            self.go(("wifi_scan", "saved", "netinfo")[self.net_sel])
        elif name == "RED":
            self.go("menu")

    def act_wifi_scan(self, name):
        rows = self.wifi_rows()
        if name in ("UP", "DOWN"):
            self.wifi_sel = (self.wifi_sel + (1 if name == "DOWN" else -1)) % len(rows)
        elif name == "GREEN":
            self.choose_network(rows[self.wifi_sel])
        elif name == "RED":
            self.go("network")

    def act_wifi_connecting(self, name):
        pass                                    # wait for the result

    def act_wifi_result(self, name):
        if name == "GREEN":
            self.result_primary()
        elif name == "RED":
            self.go("network")

    def act_saved(self, name):
        if name in ("UP", "DOWN") and self.saved:
            self.saved_sel = (self.saved_sel + (1 if name == "DOWN" else -1)) % len(self.saved)
        elif name == "GREEN" and self.saved:
            self.ask_forget(self.saved[self.saved_sel])
        elif name == "RED":
            self.go("network")

    # ---- logic --------------------------------------------------------------------
    def wifi_rows(self):
        return [("net", n) for n in self.wifi] + [("other", None), ("rescan", None)]

    def start_scan(self):
        self.wifi, self.wifi_sel = [], 0
        self.job, self.job_kind = Job(wifi.scan), "scan"

    def load_saved(self):
        try:
            self.saved = wifi.saved_networks()
            self.active_name = wifi.active_connection()
        except Exception:
            self.saved, self.active_name = [], None

    def begin_name(self):
        self.keyboard = osk.Keyboard("Network name", prompt="Type the name exactly as it appears", max_len=32)
        self.typing = ("name",)

    def begin_password(self, ssid, hidden=False):
        prompt = "Network: %s" % ssid + ("   (leave empty for an open network)" if hidden else "")
        self.keyboard = osk.Keyboard("Wi-Fi password", prompt=prompt, secret=True, min_len=0 if hidden else 8)
        self.typing = ("password", ssid, hidden)

    def after_keyboard(self):
        """Called after every key: act on the result once the keyboard is finished."""
        keyboard = self.keyboard
        if keyboard is None or keyboard.result is None:
            return
        kind, text = keyboard.result
        typing = self.typing
        self.keyboard, self.typing = None, None
        if kind != "done":
            return
        if typing[0] == "name":
            if text.strip():
                self.begin_password(text.strip(), hidden=True)
        else:
            _, ssid, hidden = typing
            self.start_connect(ssid, password=text or None, hidden=hidden)

    def keyboard_key(self, event):
        if self.keyboard:
            self.keyboard.key(event)
            self.after_keyboard()

    def start_connect(self, ssid, password=None, hidden=False, use_saved=False):
        self.last_connect = {"ssid": ssid, "hidden": hidden, "saved": use_saved}
        self.job, self.job_kind = Job(connect_job, ssid, password, hidden, use_saved), "connect"
        self.connect_started = time.time()
        self.message = ""
        self.page = "wifi_connecting"

    def choose_network(self, entry):
        kind, net = entry
        if kind == "rescan":
            if not self.job:
                self.start_scan()
        elif kind == "other":
            self.begin_name()
        elif net["in_use"]:
            self.message = "Already connected to %s" % net["ssid"]
        elif net["saved"]:
            self.start_connect(net["ssid"], use_saved=True)
        elif net["secured"]:
            self.begin_password(net["ssid"])
        else:
            self.start_connect(net["ssid"])

    def can_retry(self):
        ok, message = self.wifi_result
        return (not ok) and (message == "Wrong password" or bool(self.last_connect.get("saved")))

    def result_primary(self):
        if self.can_retry():                # ask for the password again
            self.begin_password(self.last_connect["ssid"], self.last_connect.get("hidden", False))
        else:
            self.go("network")

    def ask_forget(self, name):
        try:
            active = wifi.active_connection()
        except Exception:
            active = None
        self.confirm_note = "You will be disconnected from it." if active == name else ""
        self.confirm, self.confirm_sel = "forget:" + name, 0

    def do_forget(self, name):
        ok, message = wifi.forget(name)
        self.load_saved()
        self.saved_sel = min(self.saved_sel, max(0, len(self.saved) - 1))
        self.message, self.message_ok = message, ok

    def update(self):
        """Called every frame: collect the result of a background task."""
        job = self.job
        if not job or not job.done:
            return
        self.job = None
        if self.job_kind == "scan":
            self.wifi, self.message = ([], job.error) if job.error else (job.result, "")
            self.wifi_sel = 0
        elif self.job_kind == "connect":
            if job.error or not job.result:
                self.wifi_result, self.wifi_after = (False, job.error or "Couldn't connect"), None
            else:
                ok, message, self.wifi_after = job.result
                self.wifi_result = (ok, message)
            self.page = "wifi_result"
            self.rows_time = 0.0

    # ---- drawing ---------------------------------------------------------------------
    def chevron_row(self, rect, label, selected, kind, index):
        ui.row(self.screen, rect, label, self.fonts["item"], selected)
        arrow = self.fonts["item"].render(">", True, theme.TEXT_ON_ACCENT if selected else theme.DIM)
        ui.blit_right(self.screen, arrow, rect, 30)
        self.taps.append((rect, (kind, index)))

    def draw_network(self):
        w, h = self.screen.get_size()
        self.header("Network", "< Back")
        if time.time() - self.rows_time > 2.0:
            ssid, signal = wifi_info()
            self.summary, self.rows_time = (ssid, signal, ip_address()), time.time()
        ssid, signal, ip = self.summary
        margin = int(w * 0.04)
        card = pygame.Rect(margin, int(h * 0.20), w - 2 * margin, int(h * 0.17))
        theme.card(self.screen, card, theme.CARD, radius=18, shadow_on=False)
        first, second = (card.x + 30, card.y + int(h * 0.03)), (card.x + 30, card.y + int(h * 0.105))
        if ssid:
            self.screen.blit(self.fonts["item"].render("Connected to %s" % ssid[:30], True, theme.TEXT), first)
            detail = "%s   %s" % (("%s%% signal" % signal) if signal else "", ip or "no address yet")
            self.screen.blit(self.fonts["small"].render(detail.strip(), True, theme.DIM), second)
        else:
            self.screen.blit(self.fonts["item"].render("Not connected", True, tone("bad")), first)
            self.screen.blit(self.fonts["small"].render("Choose Join a Wi-Fi network below", True, theme.DIM), second)
        row_h, gap, top = int(h * 0.10), int(h * 0.018), int(h * 0.41)
        for i, label in enumerate(("Join a Wi-Fi network", "Saved networks", "Connection details")):
            rect = pygame.Rect(margin, top + i * (row_h + gap), w - 2 * margin, row_h)
            self.chevron_row(rect, label, i == self.net_sel, "net_row", i)
        self.hint("UP / DOWN choose  |  GREEN opens  |  RED goes back")

    def signal_bars(self, right, cy, signal, on, off):
        count = 4 if signal >= 75 else 3 if signal >= 50 else 2 if signal >= 25 else 1
        for i in range(4):
            height = 10 + i * 8
            bar = pygame.Rect(right - (4 - i) * 14, cy + 16 - height, 9, height)
            pygame.draw.rect(self.screen, on if i < count else off, bar, border_radius=2)

    def padlock(self, x, cy, color):
        pygame.draw.rect(self.screen, color, pygame.Rect(x, cy - 2, 22, 17), border_radius=4)
        pygame.draw.arc(self.screen, color, pygame.Rect(x + 3, cy - 15, 16, 16), 0, 3.14159, 3)
        pygame.draw.line(self.screen, color, (x + 4, cy - 8), (x + 4, cy - 1), 3)
        pygame.draw.line(self.screen, color, (x + 18, cy - 8), (x + 18, cy - 1), 3)

    def two_lines(self, rect, title, note, color):
        """A row's title with a small note under it."""
        self.screen.blit(title, (rect.x + 28, rect.y + 4))
        self.screen.blit(self.fonts["tiny"].render(note, True, color), (rect.x + 28, rect.y + 4 + title.get_height() - 2))

    def draw_wifi_scan(self):
        w, h = self.screen.get_size()
        self.header("Join a network", "< Back")
        if self.job and self.job_kind == "scan":
            self.text("Scanning...", "small", theme.DIM, int(w * 0.62), int(h * 0.075))
        rows = self.wifi_rows()
        visible, row_h, margin, top = 5, int(h * 0.115), int(w * 0.04), int(h * 0.20)
        first = max(0, min(self.wifi_sel - 2, len(rows) - visible))
        for k in range(visible):
            i = first + k
            if i >= len(rows):
                break
            kind, net = rows[i]
            rect = pygame.Rect(margin, top + k * row_h, w - 2 * margin, row_h - 10)
            selected = i == self.wifi_sel
            theme.card(self.screen, rect, theme.ACCENT if selected else theme.CARD, radius=16, shadow_on=selected)
            fg = ui.on_color(selected)
            dim = theme.TEXT_ON_ACCENT if selected else theme.DIM
            if kind == "net":
                name = net["ssid"]
                while len(name) > 3 and self.fonts["item"].size(name)[0] > rect.width - 330:
                    name = name[:-1]
                tag = "Connected" if net["in_use"] else "Saved" if net["saved"] else "Open network" if not net["secured"] else ""
                title = self.fonts["item"].render(name, True, fg)
                if tag:
                    self.two_lines(rect, title, tag, dim)
                else:
                    ui.blit_left(self.screen, title, rect, 28)
                self.signal_bars(rect.right - 28, rect.centery, net["signal"], fg,
                                 (200, 215, 255) if selected else theme.TRACK)
                if net["secured"]:
                    self.padlock(rect.right - 140, rect.centery, fg)
            else:
                label = "Other network..." if kind == "other" else "Scan again"
                title = self.fonts["item"].render(label, True, fg)
                if kind == "other":
                    self.two_lines(rect, title, "For a hidden network", dim)
                else:
                    ui.blit_left(self.screen, title, rect, 28)
            self.taps.append((rect, ("wifi_row", i)))
        if self.message:
            bad = not self.message.startswith("Already")
            self.center(self.message, "small", tone("bad") if bad else tone("ok"), int(h * 0.86))
        self.hint("UP / DOWN choose  |  GREEN joins  |  RED goes back")

    def draw_wifi_connecting(self):
        w, h = self.screen.get_size()
        self.center("Connecting to %s" % self.last_connect.get("ssid", "")[:28], "title", theme.TEXT, int(h * 0.20))
        cx, cy, radius = w // 2, int(h * 0.50), int(h * 0.08)
        elapsed = time.time() - self.connect_started
        head = int(elapsed * 10) % 12
        track, accent = theme.TRACK, theme.ACCENT
        for i in range(12):
            angle = i * 6.28318 / 12 - 1.5708
            t = 1 - ((head - i) % 12) / 12
            color = tuple(int(track[c] + (accent[c] - track[c]) * t) for c in range(3))
            pygame.draw.circle(self.screen, color, (cx + int(radius * math.cos(angle)),
                                                    cy + int(radius * math.sin(angle))), int(h * 0.013))
        self.center("%d seconds. This can take up to 40." % elapsed, "small", theme.DIM, int(h * 0.70))

    def draw_wifi_result(self):
        w, h = self.screen.get_size()
        ok, message = self.wifi_result
        white = theme.TEXT_ON_ACCENT
        cx, cy, r = w // 2, int(h * 0.27), int(h * 0.10)
        pygame.draw.circle(self.screen, theme.GREEN if ok else theme.RED, (cx, cy), r)
        if ok:
            pygame.draw.lines(self.screen, white, False,
                              [(cx - r // 2, cy), (cx - r // 8, cy + r // 3), (cx + r // 2, cy - r // 3)], 10)
        else:
            for a, b in (((-1, -1), (1, 1)), ((-1, 1), (1, -1))):
                pygame.draw.line(self.screen, white, (cx + a[0] * r // 3, cy + a[1] * r // 3),
                                 (cx + b[0] * r // 3, cy + b[1] * r // 3), 10)
        ssid = self.last_connect.get("ssid", "")
        self.center("Connected" if ok else message, "title", theme.TEXT, int(h * 0.42))
        self.center(ssid[:34] if ok else "Could not join %s" % ssid[:26], "item", theme.DIM, int(h * 0.53))
        if not ok:
            note = ("Still connected to %s." % self.wifi_after[:30]) if self.wifi_after else "Not connected to any network."
            self.center(note, "small", theme.DIM, int(h * 0.62))
        labels = ["Try again", "Back"] if self.can_retry() else ["Done" if ok else "Back"]
        for i, label in enumerate(labels):
            rect = pygame.Rect(0, 0, int(w * 0.24), int(h * 0.09))
            rect.center = (w // 2 + (i - (len(labels) - 1) / 2) * int(w * 0.28), int(h * 0.80))
            ui.pill_button(self.screen, rect, label, self.fonts["item"],
                           theme.ACCENT if i == 0 else theme.TRACK, ui.on_color(i == 0))
            self.taps.append((rect, ("result", i)))

    def draw_saved(self):
        w, h = self.screen.get_size()
        self.header("Saved networks", "< Back")
        margin, row_h, top, visible = int(w * 0.04), int(h * 0.105), int(h * 0.20), 5
        if not self.saved:
            self.center("No saved networks", "item", theme.DIM, int(h * 0.40))
        first = max(0, min(self.saved_sel - 2, len(self.saved) - visible))
        for k in range(visible):
            i = first + k
            if i >= len(self.saved):
                break
            name = self.saved[i]
            rect = pygame.Rect(margin, top + k * row_h, w - 2 * margin, row_h - 10)
            selected = i == self.saved_sel
            ui.row(self.screen, rect, name[:36], self.fonts["item"], selected, radius=16, pad=28, shadow_on=selected)
            if name == self.active_name:
                tag = self.fonts["small"].render("connected", True, theme.TEXT_ON_ACCENT if selected else tone("ok"))
                ui.blit_right(self.screen, tag, rect, 28)
            self.taps.append((rect, ("saved_row", i)))
        if self.message:
            self.center(self.message, "small", tone("ok") if self.message_ok else tone("bad"), int(h * 0.86))
        self.hint("UP / DOWN choose  |  GREEN forgets the network  |  RED goes back")
