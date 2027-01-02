"""Clock: a desk clock (with world clocks), stopwatch, timer, and pomodoro.

It always opens on the Clock tab. LEFT / RIGHT switch tabs. On each tab:
    Clock       UP / DOWN or GREEN change the design, or tap it: analog, digital,
                world clocks as analog faces, world clocks as digital cards.
                Hold the joystick's center (or a finger) for its settings: the
                cities, 24-hour time, seconds, and the date. RED closes them.
    Stopwatch   GREEN start / stop    RED lap (while running) or reset
    Timer       GREEN start / pause   RED reset    UP / DOWN set the minutes
    Pomodoro    GREEN start / pause   RED skip to the next phase
                UP reset the whole cycle (when paused)
Everything has an on-screen button too, so touch works for all of it.

The stopwatch, timer, and pomodoro keep running when you leave this app (their
end times are saved in state/clock.json). The home screen shows what is
running, and rings the alarm when a timer finishes. Inside this app, a
finished timer rings and switches to its tab. Press GREEN or RED to silence it.
"""

NAME = "Clock"
ORDER = 5                       # place on the home screen

import math
import time

import pygame

import hardware
import theme
import timekeeping as tk
import ui

TABS = ["Clock", "Stopwatch", "Timer", "Pomodoro"]
CLOCK, STOPWATCH, TIMER, POMODORO = range(len(TABS))
FACES = tk.CLOCK_FACES
# The Clock tab's settings (hold the joystick's center): (key, label).
EDIT_ROWS = [("cities", "Cities"), ("h24", "24-hour time"), ("seconds", "Seconds"), ("date", "Date")]
PRESETS = [1, 5, 10, 15, 30]            # minutes, for quick timer setup
MAX_CITIES = 5
KEYS = ui.NAV_KEYS


def draw_ring(surface, center, radius, width, fraction, color, track):
    """A circular progress ring that starts at the top and runs clockwise."""
    pygame.draw.circle(surface, track, center, radius, width)
    fraction = max(0.0, min(1.0, fraction))
    if fraction <= 0.0005:
        return
    if fraction >= 0.9995:
        pygame.draw.circle(surface, color, center, radius, width)
        return
    steps = max(3, int(140 * fraction))
    outer, inner = [], []
    for i in range(steps + 1):
        angle = -math.pi / 2 + 2 * math.pi * fraction * i / steps
        outer.append((center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)))
        inner.append((center[0] + (radius - width) * math.cos(angle),
                      center[1] + (radius - width) * math.sin(angle)))
    pygame.draw.polygon(surface, color, outer + inner[::-1])


class ClockApp:
    def __init__(self, screen):
        self.screen = screen
        h = screen.get_height()
        self.fonts = {
            "huge": theme.font(int(h * 0.22), bold=True),
            "digits": theme.font(int(h * 0.34), bold=True),
            "seconds": theme.font(int(h * 0.24), bold=True),
            "ampm": theme.font(int(h * 0.07), bold=True),
            "time": theme.font(int(h * 0.13), bold=True),
            "big": theme.font(int(h * 0.075), bold=True),
            "mid": theme.font(int(h * 0.050)),
            "small": theme.font(int(h * 0.038)),
            "tab": theme.font(int(h * 0.040), bold=True),
            "btn": theme.font(int(h * 0.036), bold=True),
        }
        self.data = tk.load_clock()
        self.tab = CLOCK                # always opens on the clock
        self.mode = "main"              # or "edit" (the Clock tab's settings), or "pick" (choosing cities)
        self.pick_sel = 0
        self.edit_sel = 0
        self.message = ""
        self.taps = []                  # [(rect, (kind, value))] rebuilt every frame
        self.quit = False
        self.hold = {}
        self.last_repeat = {}
        self.last_chime = 0.0
        self.was_ringing = set()
        self.local_zone = tk.current_timezone()

    def save(self):
        tk.save_clock(self.data)

    # ---- actions ------------------------------------------------------------
    def act(self, name):
        """name is UP, DOWN, LEFT, RIGHT, GREEN, RED, or EDIT."""
        now = time.time()
        self.message = ""
        if self.mode == "pick":
            return self.act_pick(name)
        if self.mode == "edit":
            return self.act_edit(name)
        if name == "EDIT":
            if self.tab == CLOCK:
                self.mode, self.edit_sel = "edit", 0
            return
        ring = tk.ringing(self.data, now)
        if ring and name in ("GREEN", "RED"):             # silence the alarm first
            tk.dismiss(self.data, ring[0])
            self.save()
            return
        if name == "LEFT":
            self.tab = (self.tab - 1) % len(TABS)
            self.save()
        elif name == "RIGHT":
            self.tab = (self.tab + 1) % len(TABS)
            self.save()
        elif self.tab == CLOCK:
            self.act_clock(name)
        elif self.tab == STOPWATCH:
            self.act_stopwatch(name, now)
        elif self.tab == TIMER:
            self.act_timer(name, now)
        elif self.tab == POMODORO:
            self.act_pomodoro(name, now)

    def act_clock(self, name):
        """UP / DOWN (or GREEN) change the design."""
        step = {"UP": -1, "DOWN": 1, "GREEN": 1}.get(name)
        if step:
            self.data["face"] = FACES[(FACES.index(self.data["face"]) + step) % len(FACES)]
            self.save()

    def act_edit(self, name):
        """The Clock tab's settings: UP / DOWN choose, GREEN changes, RED closes."""
        if name == "UP":
            self.edit_sel = (self.edit_sel - 1) % len(EDIT_ROWS)
        elif name == "DOWN":
            self.edit_sel = (self.edit_sel + 1) % len(EDIT_ROWS)
        elif name == "RED":
            self.mode = "main"
        elif name == "GREEN":
            key = EDIT_ROWS[self.edit_sel][0]
            if key == "cities":
                self.mode, self.pick_sel = "pick", 0
            elif key == "h24":
                tk.set_setting("clock_24h", not tk.use_24h())
            else:
                self.data[key] = not self.data[key]
                self.save()

    def act_stopwatch(self, name, now):
        sw = self.data["stopwatch"]
        if name == "GREEN":
            (tk.sw_stop if sw["running"] else tk.sw_start)(sw, now)
        elif name == "RED":
            if sw["running"]:
                tk.sw_lap(sw, now)
            else:
                tk.sw_reset(sw)
        else:
            return
        self.save()

    def act_timer(self, name, now):
        cd = self.data["timer"]
        if name == "GREEN":
            if tk.cd_state(cd, now) == "running":
                tk.cd_pause(cd, now)
            else:
                tk.cd_start(cd, now)
        elif name == "RED":
            tk.cd_reset(cd)
        elif name in ("UP", "DOWN"):
            self.adjust_timer(1 if name == "UP" else -1)
            return
        else:
            return
        self.save()

    def adjust_timer(self, minutes):
        cd = self.data["timer"]
        if tk.cd_state(cd, time.time()) != "idle":
            return
        tk.cd_set_length(cd, min(180 * 60, max(60, cd["length"] + minutes * 60)))
        self.save()

    def set_timer_minutes(self, minutes):
        cd = self.data["timer"]
        if tk.cd_state(cd, time.time()) == "idle":
            tk.cd_set_length(cd, minutes * 60)
            self.save()

    def act_pomodoro(self, name, now):
        pomo = self.data["pomodoro"]
        cd = pomo["cd"]
        if name == "GREEN":
            if tk.cd_state(cd, now) == "running":
                tk.cd_pause(cd, now)
            else:
                tk.cd_start(cd, now)
        elif name == "RED":
            tk.pomo_advance(pomo)
        elif name == "UP":
            if tk.cd_state(cd, now) == "running":
                self.message = "Pause first to reset"
                return
            self.data["pomodoro"] = tk.pomo_new()
        else:
            return
        self.save()

    def act_pick(self, name):
        zones = tk.ZONES
        if name == "UP":
            self.pick_sel = (self.pick_sel - 1) % len(zones)
        elif name == "DOWN":
            self.pick_sel = (self.pick_sel + 1) % len(zones)
        elif name == "RED":
            self.mode = "edit"                  # back to the settings it came from
        elif name == "GREEN":
            zone = zones[self.pick_sel][1]
            world = self.data["world"]
            if zone in world:
                world.remove(zone)
            elif len(world) >= MAX_CITIES:
                self.message = "Up to %d cities" % MAX_CITIES
                return
            else:
                world.append(zone)
            self.save()

    def tap(self, pos):
        found = ui.hit(self.taps, pos)
        if found is None:
            return
        kind, value = found
        if kind == "tab":
            self.tab, self.mode = value, "main"
            self.save()
        elif kind == "act":
            self.act(value)
        elif kind == "preset":
            self.set_timer_minutes(value)
        elif kind == "step":
            self.adjust_timer(value)
        elif kind == "face":
            self.data["face"] = value
            self.save()
        elif kind == "pick":
            self.pick_sel = value
            self.act_pick("GREEN")
        elif kind == "edit":
            self.edit_sel = value
            self.act_edit("GREEN")

    def update(self, controls, now):
        """Hold-to-repeat for the timer's UP / DOWN, and the alarm."""
        if self.mode == "main" and self.tab == TIMER:
            for name, sign in (("UP", 1), ("DOWN", -1)):
                if controls.is_down(name):
                    held = now - self.hold.setdefault(name, now)
                    if held > 0.5 and now - self.last_repeat.get(name, 0.0) > 0.12:
                        self.last_repeat[name] = now
                        self.adjust_timer(sign * (5 if held > 2.0 else 1))
                else:
                    self.hold.pop(name, None)
        else:
            self.hold.clear()
        ring = tk.ringing(self.data, now)
        for name in ring:
            if name not in self.was_ringing:        # newly ringing: jump to its tab
                self.tab, self.mode = (TIMER if name == "timer" else POMODORO), "main"
        self.was_ringing = set(ring)
        if ring and now - self.last_chime > 3.0:
            self.last_chime = now
            tk.play_alarm()

    # ---- drawing helpers ------------------------------------------------------
    def text(self, string, font, color, cx, y):
        image = self.fonts[font].render(string, True, color)
        self.screen.blit(image, (cx - image.get_width() // 2, y))

    def button(self, cx, cy, label, fill, color, action):
        r = int(self.screen.get_height() * 0.085)
        pygame.draw.circle(self.screen, fill, (cx, cy), r)
        ui.blit_center(self.screen, self.fonts["btn"].render(label, True, color), (cx, cy))
        self.taps.append((pygame.Rect(cx - r, cy - r, 2 * r, 2 * r), ("act", action)))

    def hint(self, w, h, string):
        if self.message:
            self.text(self.message, "small", theme.TEXT_RED, w // 2, int(h * 0.93))
        else:
            self.text(string, "small", theme.DIM, w // 2, int(h * 0.93))

    def draw_tabs(self, w, h):
        total, height = int(w * 0.84), int(h * 0.085)
        x0, y = (w - total) // 2, int(h * 0.035)
        pygame.draw.rect(self.screen, theme.TRACK, pygame.Rect(x0, y, total, height),
                         border_radius=height // 2)
        seg = total // len(TABS)
        for i, name in enumerate(TABS):
            rect = pygame.Rect(x0 + i * seg + 4, y + 4, seg - 8, height - 8)
            selected = i == self.tab and self.mode == "main"
            if selected:
                theme.card(self.screen, rect, theme.CARD, radius=rect.height // 2, border=False)
            ui.blit_center(self.screen, self.fonts["tab"].render(name, True, theme.TEXT if selected else theme.DIM),
                           rect.center)
            self.taps.append((rect, ("tab", i)))

    # ---- the tabs ---------------------------------------------------------------
    def draw(self, now):
        w, h = self.screen.get_size()
        self.taps = []
        self.screen.blit(theme.background((w, h)), (0, 0))
        self.draw_tabs(w, h)
        if self.mode == "pick":
            self.draw_pick(w, h)
        elif self.mode == "edit":
            self.draw_edit(w, h)
        elif self.tab == CLOCK:
            self.draw_clock(w, h)
        elif self.tab == STOPWATCH:
            self.draw_stopwatch(w, h, now)
        elif self.tab == TIMER:
            self.draw_timer(w, h, now)
        elif self.tab == POMODORO:
            self.draw_pomodoro(w, h, now)

    def draw_clock(self, w, h):
        """The desk clock, in the chosen design. Tapping it shows the next one;
        the dots below show which design this is."""
        dt = tk.now_local()
        face = self.data["face"]
        area = pygame.Rect(0, int(h * 0.15), w, int(h * 0.70))
        if face == "analog":
            self.draw_analog(dt, (w // 2, area.centery), int(h * 0.32))
        elif face == "digital":
            self.draw_digital(dt, w, area)
        elif face == "world_analog":
            self.draw_world_analog(w, h, area)
        else:
            self.draw_world_digital(w, h)
        self.taps.append((area, ("face", FACES[(FACES.index(face) + 1) % len(FACES)])))
        gap, r = int(h * 0.04), int(h * 0.010)
        x0 = w // 2 - gap * (len(FACES) - 1) // 2
        for i, name in enumerate(FACES):
            center = (x0 + i * gap, int(h * 0.885))
            pygame.draw.circle(self.screen, theme.ACCENT if name == face else theme.DIM, center, r)
            self.taps.insert(0, (pygame.Rect(center[0] - gap // 2, center[1] - gap // 2, gap, gap), ("face", name)))
        if self.message:
            self.hint(w, h, "")

    def draw_analog(self, dt, center, radius):
        """A round clock with a second hand. Drawn at twice the size and shrunk,
        for smooth hands."""
        S = radius * 4 + 8
        big = pygame.Surface((S, S), pygame.SRCALPHA)
        c, R = S // 2, radius * 2
        pygame.draw.circle(big, theme.CARD, (c, c), R)
        pygame.draw.circle(big, theme.CARD_BORDER, (c, c), R, 3)
        for i in range(60):
            a = math.radians(i * 6)
            hour = i % 5 == 0
            inner = R * (0.80 if hour else 0.86)
            pygame.draw.line(big, theme.TEXT if hour else theme.DIM,
                             (c + inner * math.sin(a), c - inner * math.cos(a)),
                             (c + R * 0.91 * math.sin(a), c - R * 0.91 * math.cos(a)),
                             max(2, int(R * (0.03 if hour else 0.008))))

        def hand(degrees, length, width, color, tail=0.0):
            a = math.radians(degrees)
            dx, dy = math.sin(a), -math.cos(a)
            start = (c - dx * R * tail, c - dy * R * tail)
            end = (c + dx * R * length, c + dy * R * length)
            pygame.draw.line(big, color, start, end, width)
            for point in (start, end):
                pygame.draw.circle(big, color, (int(point[0]), int(point[1])), width // 2)

        minutes = dt.minute + dt.second / 60
        hand((dt.hour % 12 + minutes / 60) * 30, 0.50, int(R * 0.055), theme.TEXT)
        hand(minutes * 6, 0.74, int(R * 0.040), theme.TEXT)
        if self.data["seconds"]:
            hand(dt.second * 6, 0.82, max(2, int(R * 0.014)), theme.ORANGE, tail=0.16)
            pygame.draw.circle(big, theme.ORANGE, (c, c), int(R * 0.035))
            pygame.draw.circle(big, theme.CARD, (c, c), int(R * 0.014))
        else:
            pygame.draw.circle(big, theme.TEXT, (c, c), int(R * 0.035))
        small = pygame.transform.smoothscale(big, (S // 2, S // 2))
        self.screen.blit(small, (center[0] - S // 4, center[1] - S // 4))

    def draw_digital(self, dt, w, area):
        """The time in big digits, with the seconds a little smaller beside it,
        and the date underneath."""
        h = self.screen.get_height()
        h24 = tk.use_24h()
        main = ("%02d:%02d" if h24 else "%d:%02d") % (dt.hour if h24 else dt.hour % 12 or 12, dt.minute)
        big, small, tiny = self.fonts["digits"], self.fonts["seconds"], self.fonts["ampm"]
        images, fonts = [big.render(main, True, theme.TEXT)], [big]
        if self.data["seconds"]:
            images.append(small.render(":%02d" % dt.second, True, theme.DIM))
            fonts.append(small)
        if not h24:
            images.append(tiny.render("AM" if dt.hour < 12 else "PM", True, theme.DIM))
            fonts.append(tiny)
        space = int(w * 0.012)
        total = sum(i.get_width() for i in images) + space * (len(images) - 1)
        date_font = self.fonts["mid"]
        gap = int(h * 0.04)
        block = big.get_ascent() - big.get_descent()                # descent is negative
        if self.data["date"]:
            block += gap + date_font.get_height()
        baseline = area.centery - block // 2 + big.get_ascent()
        x = (w - total) // 2
        for image, font in zip(images, fonts):
            self.screen.blit(image, (x, baseline - font.get_ascent()))
            x += image.get_width() + space
        if self.data["date"]:
            date = "%s, %s %d" % (dt.strftime("%A"), dt.strftime("%B"), dt.day)
            self.text(date, "mid", theme.DIM, w // 2, baseline - big.get_descent() + gap)

    def world_entries(self):
        """[(label, time or None, note)] for your own time and each chosen city.
        The note says how a city's day compares ("+5h", "Tomorrow, +9h")."""
        local = tk.now_local()
        here = tk.zone_label(self.local_zone) if self.local_zone else "Your time"
        entries = [("Local", local, here)]
        for zone in self.data["world"]:
            dt = tk.zone_now(zone)
            entries.append((tk.zone_label(zone), dt, "unavailable" if dt is None else tk.relative_label(dt, local)))
        if len(entries) > 1 and all(dt is None for _, dt, _ in entries[1:]):
            self.message = "Time zones are not available on this system"
        return entries

    def draw_world_analog(self, w, h, area):
        """A small analog clock for each city, in rows of up to three."""
        entries = self.world_entries()[:6]
        cols = min(3, len(entries))
        rows = (len(entries) + cols - 1) // cols
        cell_w, cell_h = int(w * 0.90) // cols, area.height // rows
        labels = int(h * 0.022) + self.fonts["tab"].get_height() + self.fonts["small"].get_height()
        radius = int(min(cell_w * 0.36, (cell_h - labels - h * 0.02) * 0.5))
        block = 2 * radius + labels                                         # one clock with its labels
        y0 = area.centery - (rows * block + (rows - 1) * int(h * 0.03)) // 2
        for i, (label, dt, note) in enumerate(entries):
            row, col = divmod(i, cols)
            in_row = min(cols, len(entries) - row * cols)                   # center a short last row
            x0 = (w - in_row * cell_w) // 2
            cx = x0 + col * cell_w + cell_w // 2
            top = y0 + row * (block + int(h * 0.03))
            center = (cx, top + radius)
            if dt is None:
                pygame.draw.circle(self.screen, theme.CARD, center, radius)
                pygame.draw.circle(self.screen, theme.CARD_BORDER, center, radius, 2)
            else:
                self.draw_analog(dt, center, radius)
            y = center[1] + radius + int(h * 0.012)
            self.text(label, "tab", theme.TEXT, cx, y)
            self.text(note, "small", theme.DIM, cx, y + self.fonts["tab"].get_height())

    def draw_world_digital(self, w, h):
        """A card with the time for each city, in rows of three."""
        h24 = tk.use_24h()
        entries = self.world_entries()[:6]
        cols, gap = 3, int(w * 0.025)
        card_w = (int(w * 0.88) - gap * (cols - 1)) // cols
        card_h = int(h * 0.25)
        rows = (len(entries) + cols - 1) // cols
        y0 = int(h * 0.50) - (rows * card_h + (rows - 1) * gap) // 2
        for i, (label, dt, note) in enumerate(entries):
            row, col = divmod(i, cols)
            in_row = min(cols, len(entries) - row * cols)
            x0 = (w - (card_w * in_row + gap * (in_row - 1))) // 2
            rect = pygame.Rect(x0 + col * (card_w + gap), y0 + row * (card_h + gap), card_w, card_h)
            theme.card(self.screen, rect, theme.CARD, radius=22)
            self.screen.blit(self.fonts["small"].render(label, True, theme.DIM), (rect.x + 24, rect.y + int(h * 0.03)))
            time_text = "--:--" if dt is None else tk.format_time(dt, h24, seconds=self.data["seconds"])
            self.screen.blit(self.fonts["big"].render(time_text, True, theme.TEXT), (rect.x + 24, rect.y + int(h * 0.09)))
            self.screen.blit(self.fonts["small"].render(note, True, theme.DIM), (rect.x + 24, rect.y + int(h * 0.175)))

    def draw_edit(self, w, h):
        """The Clock tab's settings."""
        self.text("Clock settings", "mid", theme.TEXT, w // 2, int(h * 0.15))
        margin, row_h, gap = int(w * 0.12), int(h * 0.105), int(h * 0.02)
        top = int(h * 0.24)
        for i, (key, label) in enumerate(EDIT_ROWS):
            rect = pygame.Rect(margin, top + i * (row_h + gap), w - 2 * margin, row_h)
            selected = i == self.edit_sel
            ui.row(self.screen, rect, label, self.fonts["mid"], selected, radius=16, pad=28)
            if key == "cities":
                count = len(self.data["world"])
                value = "%d %s  >" % (count, "city" if count == 1 else "cities")
                ui.blit_right(self.screen, self.fonts["small"].render(value, True, theme.TEXT_ON_ACCENT if selected else theme.DIM),
                              rect, 28)
            else:
                on = tk.use_24h() if key == "h24" else self.data[key]
                ui.switch(self.screen, rect.right - 24, rect.centery, on)
            self.taps.append((rect, ("edit", i)))
        done = pygame.Rect(0, 0, int(w * 0.20), int(h * 0.075))
        done.center = (w // 2, int(h * 0.86))
        ui.pill_button(self.screen, done, "Done", self.fonts["btn"], theme.ACCENT, theme.TEXT_ON_ACCENT)
        self.taps.append((done, ("act", "RED")))

    def draw_stopwatch(self, w, h, now):
        sw = self.data["stopwatch"]
        elapsed = tk.sw_elapsed(sw, now)
        self.text(tk.format_duration(elapsed, hundredths=True), "huge", theme.TEXT, w // 2, int(h * 0.19))
        laps = sw["laps"]
        y = int(h * 0.50)
        for n in range(len(laps), max(0, len(laps) - 3), -1):      # newest three, newest first
            total = laps[n - 1]
            split = total - (laps[n - 2] if n > 1 else 0.0)
            line = "Lap %d      %s      %s" % (n, tk.format_duration(split, True), tk.format_duration(total, True))
            self.text(line, "mid", theme.TEXT if n == len(laps) else theme.DIM, w // 2, y)
            y += int(h * 0.065)
        running = sw["running"]
        enabled = running or elapsed > 0
        cy = int(h * 0.80)
        self.button(int(w * 0.38), cy, "Lap" if running else "Reset", theme.TRACK,
                    theme.TEXT if enabled else theme.DIM, "RED")
        self.button(int(w * 0.62), cy, "Stop" if running else "Start",
                    theme.RED if running else theme.GREEN, theme.TEXT_ON_ACCENT, "GREEN")
        self.hint(w, h, "GREEN start / stop   |   RED lap / reset   |   LEFT / RIGHT change tab")

    def draw_timer(self, w, h, now):
        cd = self.data["timer"]
        state = tk.cd_state(cd, now)
        remaining = tk.cd_remaining(cd, now)
        if state == "ringing":
            blink = int(now * 2) % 2 == 0
            self.text("00:00", "huge", theme.ORANGE if blink else theme.TEXT, w // 2, int(h * 0.19))
            self.text(tk.alarm_text(self.data, "timer")[1], "big", theme.TEXT, w // 2, int(h * 0.48))
        else:
            self.text(tk.format_countdown(remaining), "huge", theme.TEXT, w // 2, int(h * 0.19))
        if state == "idle":
            r, cy = int(h * 0.06), int(h * 0.33)
            for sign, cx, label in ((-1, int(w * 0.16), "-"), (1, int(w * 0.84), "+")):
                pygame.draw.circle(self.screen, theme.TRACK, (cx, cy), r)
                ui.blit_center(self.screen, self.fonts["big"].render(label, True, theme.TEXT), (cx, cy))
                self.taps.append((pygame.Rect(cx - r, cy - r, 2 * r, 2 * r), ("step", sign)))
            chip_w, chip_h, gap = int(w * 0.105), int(h * 0.07), int(w * 0.015)
            x = (w - (len(PRESETS) * chip_w + (len(PRESETS) - 1) * gap)) // 2
            for minutes in PRESETS:
                rect = pygame.Rect(x, int(h * 0.55), chip_w, chip_h)
                selected = cd["length"] == minutes * 60
                theme.card(self.screen, rect, theme.ACCENT if selected else theme.CARD,
                           radius=chip_h // 2, shadow_on=False)
                ui.blit_center(self.screen, self.fonts["small"].render("%d min" % minutes, True, ui.on_color(selected)),
                               rect.center)
                self.taps.append((rect, ("preset", minutes)))
                x += chip_w + gap
        elif state in ("running", "paused"):
            bar = pygame.Rect(int(w * 0.22), int(h * 0.55), int(w * 0.56), int(h * 0.02))
            ui.progress_bar(self.screen, bar, remaining, cd["length"], fill=theme.ACCENT, track=theme.TRACK)
            if state == "paused":
                self.text("Paused", "mid", theme.DIM, w // 2, int(h * 0.42))
        labels = {"idle": ("Start", theme.GREEN), "running": ("Pause", theme.ORANGE),
                  "paused": ("Resume", theme.GREEN), "ringing": ("Dismiss", theme.ACCENT)}
        label, fill_color = labels[state]
        cy = int(h * 0.80)
        self.button(int(w * 0.38), cy, "Reset", theme.TRACK,
                    theme.TEXT if state in ("running", "paused") else theme.DIM, "RED")
        self.button(int(w * 0.62), cy, label, fill_color, theme.TEXT_ON_ACCENT, "GREEN")
        self.hint(w, h, "UP / DOWN set minutes   |   GREEN start / pause   |   RED reset")

    def draw_pomodoro(self, w, h, now):
        pomo = self.data["pomodoro"]
        cd = pomo["cd"]
        state = tk.cd_state(cd, now)
        phase = pomo["phase"]
        color = theme.RED if phase == "focus" else theme.GREEN
        remaining = tk.cd_remaining(cd, now)
        center, radius, width = (w // 2, int(h * 0.42)), int(h * 0.27), int(h * 0.035)
        draw_ring(self.screen, center, radius, width, remaining / cd["length"], color, theme.TRACK)
        if state == "ringing":
            blink = int(now * 2) % 2 == 0
            self.text(tk.alarm_text(self.data, "pomodoro")[0], "mid", theme.DIM, w // 2, center[1] - int(h * 0.13))
            self.text("00:00", "time", color if blink else theme.TEXT, w // 2, center[1] - int(h * 0.07))
        else:
            self.text(tk.POMO_LABELS[phase] + (" (paused)" if state == "paused" else ""), "mid",
                      theme.DIM, w // 2, center[1] - int(h * 0.13))
            self.text(tk.format_countdown(remaining), "time", theme.TEXT, w // 2, center[1] - int(h * 0.07))
        done = 4 if phase == "long" else pomo["done"] % 4
        dot_r, spacing = int(h * 0.013), int(h * 0.04)
        x0 = w // 2 - spacing * 3 // 2
        for i in range(4):
            position = (x0 + i * spacing, center[1] + int(h * 0.12))
            if i < done:
                pygame.draw.circle(self.screen, color, position, dot_r)
            else:
                pygame.draw.circle(self.screen, color if (i == done and phase == "focus") else theme.TRACK,
                                   position, dot_r, max(2, dot_r // 3))
        cy = int(h * 0.82)
        pomo_fresh = pomo["done"] == 0 and phase == "focus" and state == "idle"
        self.button(int(w * 0.30), cy, "Reset", theme.TRACK, theme.DIM if pomo_fresh else theme.TEXT, "UP")
        self.button(int(w * 0.50), cy, "Skip", theme.TRACK, theme.TEXT, "RED")
        labels = {"idle": ("Start", theme.GREEN), "running": ("Pause", theme.ORANGE),
                  "paused": ("Resume", theme.GREEN), "ringing": ("Next", theme.ACCENT)}
        label, fill_color = labels[state]
        self.button(int(w * 0.70), cy, label, fill_color, theme.TEXT_ON_ACCENT, "GREEN")
        self.hint(w, h, "GREEN start / pause   |   RED skip   |   UP reset the cycle")

    def draw_pick(self, w, h):
        world = self.data["world"]
        self.text("Choose up to %d cities  (%d selected)" % (MAX_CITIES, len(world)), "mid",
                  theme.TEXT, w // 2, int(h * 0.15))
        visible, row_h = 5, int(h * 0.105)
        first = max(0, min(self.pick_sel - 2, len(tk.ZONES) - visible))
        margin = int(w * 0.12)
        for k in range(visible):
            index = first + k
            if index >= len(tk.ZONES):
                break
            name, zone = tk.ZONES[index]
            rect = pygame.Rect(margin, int(h * 0.23) + k * row_h, w - 2 * margin, row_h - 10)
            focused = index == self.pick_sel
            theme.card(self.screen, rect, theme.CARD, radius=16, shadow_on=focused)
            if focused:
                pygame.draw.rect(self.screen, theme.ACCENT, rect, width=3, border_radius=16)
            self.screen.blit(self.fonts["mid"].render(name, True, theme.TEXT),
                             (rect.x + 28, rect.centery - self.fonts["mid"].get_height() // 2))
            ui.blit_right(self.screen, self.fonts["small"].render(zone, True, theme.DIM), rect, 110)
            cx, cy = rect.right - 50, rect.centery
            if zone in world:
                pygame.draw.circle(self.screen, theme.ACCENT, (cx, cy), 19)
                pygame.draw.lines(self.screen, theme.TEXT_ON_ACCENT, False, [(cx - 8, cy), (cx - 2, cy + 7), (cx + 9, cy - 7)], 4)
            else:
                pygame.draw.circle(self.screen, theme.TRACK, (cx, cy), 19, 3)
            self.taps.append((rect, ("pick", index)))
        done = pygame.Rect(0, 0, int(w * 0.20), int(h * 0.075))
        done.center = (w // 2, int(h * 0.835))
        ui.pill_button(self.screen, done, "Done", self.fonts["btn"], theme.ACCENT, theme.TEXT_ON_ACCENT)
        self.taps.append((done, ("act", "RED")))
        self.hint(w, h, "UP / DOWN move   |   GREEN add or remove   |   RED done")


def main():
    screen = hardware.open_screen("Clock")
    controls = hardware.Controls()
    pygame.key.set_repeat(400, 120)             # laptop: hold UP / DOWN to repeat
    app = ClockApp(screen)
    held_keys = set()
    touch = ui.Touch()                          # taps act when the finger lifts; holding opens the settings

    def on_event(event, now):
        if event.type == pygame.KEYUP:
            held_keys.discard(event.key)
        elif event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                app.quit = True
            elif event.key in KEYS:
                repeated = event.key in held_keys
                held_keys.add(event.key)
                if not repeated or event.key in (pygame.K_UP, pygame.K_DOWN):
                    app.act(KEYS[event.key])
        else:
            tapped = touch.event(event, now)
            if tapped:
                app.tap(tapped)

    def frame(now):
        if touch.held(now):
            app.act("EDIT")
        app.update(controls, now)
        app.draw(now)

    def fps():
        stopwatch_running = app.tab == STOPWATCH and app.data["stopwatch"]["running"]
        return 30 if stopwatch_running else 10

    ui.run(controls, lambda name, now: app.act(name), on_event, frame, fps,
           done=lambda: app.quit,
           screen=screen)
    controls.close()
    pygame.quit()


if __name__ == "__main__":
    main()
