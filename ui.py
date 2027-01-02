"""ui.py - small pieces shared by the apps' screens and main loops.

    import ui

    # A main loop: buttons, then pygame events, then draw and flip, once per frame.
    ui.run(controls, on_control, on_event, frame, fps=10, done=lambda: app.quit)

    # Keys on a laptop keyboard, as button names.
    name = ui.NAV_KEYS.get(event.key)              # arrows, SPACE / ENTER = GREEN, ...

    # Touch: remember what was drawn where, then look up a tap.
    taps.append((rect, ("row", 3)))
    hit = ui.hit(taps, event.pos)                  # ("row", 3), or None

    # Drawing, in the current theme (colors are read from theme at draw time).
    ui.row(screen, rect, "Wi-Fi", font, selected)  # a card that turns ACCENT when selected
    ui.pill_button(screen, rect, "Done", font, theme.ACCENT, theme.TEXT_ON_ACCENT)
    ui.switch(screen, right, cy, on)
    ui.progress_bar(screen, rect, 0.4, fill=theme.ACCENT, track=theme.TRACK)
    ui.shade(screen, 85)                           # dim everything behind a dialog

Games are free to ignore all of this.
"""

import time

import pygame

import theme

# --------------------------------------------------------------------------
# Keys (for a laptop keyboard; on the device the buttons come from Controls)
# --------------------------------------------------------------------------
ARROWS = {pygame.K_UP: "UP", pygame.K_DOWN: "DOWN", pygame.K_LEFT: "LEFT", pygame.K_RIGHT: "RIGHT"}

# The usual mapping: arrows, SPACE or ENTER for GREEN, BACKSPACE or LEFT CTRL for RED.
NAV_KEYS = {**ARROWS, pygame.K_SPACE: "GREEN", pygame.K_RETURN: "GREEN",
            pygame.K_BACKSPACE: "RED", pygame.K_LCTRL: "RED", pygame.K_e: "EDIT"}


# --------------------------------------------------------------------------
# The main loop
# --------------------------------------------------------------------------
def run(controls, on_control, on_event, frame, fps, done=lambda: False, on_panel_request=None,
        screen=None, select_is_green=True):
    """Run an app's main loop until done() is true or the window is closed.

    Each frame: on_control(name, now) for every button press, then
    on_event(event, now) for every pygame event except QUIT, then frame(now)
    to update and draw, then the display is flipped. now is time.time() at the
    start of the frame. fps is a number, or a function called after each frame
    that returns one. Closing the window (QUIT) finishes the frame first.

    A press of the joystick's center ("SELECT") reaches on_control as "GREEN", so
    it chooses in every menu. Pass select_is_green=False to get "SELECT" itself.

    Pass screen (the surface hardware.open_screen() returned) to get the quick
    panel (quickpanel.py: swipe down from the top). Never fetch it again with
    pygame.display.get_surface(): on the Pi's SDL that replaces the window's
    surface, and the app's own copy then fails every blit ("Surfaces must not be
    locked during blit"). Without screen there is no panel. While it is open, the app gets no presses or events, and frame() still draws under
    it. Its Wi-Fi button leaves for Settings > Network, unless on_panel_request
    is given: then on_panel_request("wifi") is called instead.
    """
    import quickpanel
    clock = pygame.time.Clock()
    panel = quickpanel.QuickPanel(screen) if screen is not None else None
    closed = False
    while not (closed or done()):
        now = time.time()
        for name in controls.get_events():
            if panel and panel.act(name, now):
                continue
            on_control("GREEN" if name == "SELECT" and select_is_green else name, now)
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                closed = True
            elif not (panel and panel.event(event, now)):
                on_event(event, now)
        request = panel.take_request() if panel else None
        if request and on_panel_request:
            on_panel_request(request)
        elif request:
            quickpanel.switch_to_settings(controls, "network")
            return
        frame(now)
        if panel:
            panel.draw(now)
        pygame.display.flip()
        clock.tick(30 if panel and panel.open else (fps() if callable(fps) else fps))


def is_tap(event):
    """A left click or a finger touching the screen."""
    return event.type == pygame.MOUSEBUTTONDOWN and event.button == 1


HOLD_SECONDS = 0.8          # the same as holding the joystick's center (hardware.EDIT_HOLD_SECONDS)
HOLD_SLOP = 30              # pixels a held finger may drift and still count as held


class Touch:
    """Tells a tap from a hold. A finger that lifts before HOLD_SECONDS is a tap,
    reported when it lifts, at the place it went down. A finger held still for
    HOLD_SECONDS is a hold ("EDIT", like holding the joystick's center), reported while it is still
    down; its lift is then ignored. A finger that slides is neither (a swipe).

        touch = ui.Touch()
        # for each pygame event:  pos = touch.event(event, now)   -> a tap's position, or None
        # once per frame:         if touch.held(now): app.act("EDIT")
    """

    def __init__(self, seconds=HOLD_SECONDS):
        self.seconds = seconds
        self.down = None            # (pos, time) while a finger is down
        self.fired = False

    def event(self, event, now):
        if is_tap(event):
            self.down, self.fired = (event.pos, now), False
        elif event.type == pygame.MOUSEMOTION and self.down:
            (x, y), _ = self.down
            if not self.fired and (abs(event.pos[0] - x) > HOLD_SLOP or abs(event.pos[1] - y) > HOLD_SLOP):
                self.down = None                        # sliding: neither a tap nor a hold
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            down, fired = self.down, self.fired
            self.down, self.fired = None, False
            if down and not fired:
                pos = down[0]
                if abs(event.pos[0] - pos[0]) <= HOLD_SLOP and abs(event.pos[1] - pos[1]) <= HOLD_SLOP:
                    return pos
        return None

    def held(self, now):
        """True once, when the finger has been held for HOLD_SECONDS."""
        if self.down and not self.fired and now - self.down[1] >= self.seconds:
            self.fired = True
            return True
        return False


# --------------------------------------------------------------------------
# Touch
# --------------------------------------------------------------------------
def hit(taps, pos):
    """taps is a list of (rect, value) built while drawing. Returns the value of
    the first rect that contains pos, or None."""
    for rect, value in taps:
        if rect.collidepoint(pos):
            return value
    return None


# --------------------------------------------------------------------------
# Drawing
# --------------------------------------------------------------------------
def blit_center(surface, image, center):
    """Blit image with its middle at center."""
    surface.blit(image, (center[0] - image.get_width() // 2, center[1] - image.get_height() // 2))


def blit_hcenter(surface, image, y):
    """Blit image centered across the whole width of surface, top at y."""
    surface.blit(image, ((surface.get_width() - image.get_width()) // 2, y))


def blit_left(surface, image, rect, pad):
    """Blit image pad pixels in from the left of rect, centered vertically."""
    surface.blit(image, (rect.x + pad, rect.centery - image.get_height() // 2))


def blit_right(surface, image, rect, pad):
    """Blit image pad pixels in from the right of rect, centered vertically."""
    surface.blit(image, (rect.right - pad - image.get_width(), rect.centery - image.get_height() // 2))


def on_color(selected):
    """Text color on a row: white on the ACCENT fill when selected."""
    return theme.TEXT_ON_ACCENT if selected else theme.TEXT


def row(surface, rect, label, font, selected, radius=18, pad=30, shadow_on=False):
    """A list row: a card that turns ACCENT when selected, with its label on the left."""
    theme.card(surface, rect, theme.ACCENT if selected else theme.CARD, radius=radius, shadow_on=shadow_on)
    blit_left(surface, font.render(label, True, on_color(selected)), rect, pad)


def pill_button(surface, rect, label, font, fill, color, radius=None):
    """A filled button with its label in the middle (fully rounded by default)."""
    pygame.draw.rect(surface, fill, rect, border_radius=rect.height // 2 if radius is None else radius)
    blit_center(surface, font.render(label, True, color), rect.center)


def switch(surface, right, cy, on):
    """An on / off switch whose right edge is at `right`."""
    track = pygame.Rect(right - 100, cy - 28, 100, 56)
    pygame.draw.rect(surface, theme.GREEN if on else theme.TRACK, track, border_radius=28)
    knob = (track.right - 28 if on else track.x + 28, track.centery)
    pygame.draw.circle(surface, theme.TEXT_ON_ACCENT, knob, 23)
    pygame.draw.circle(surface, theme.CARD_BORDER, knob, 23, 2)


def progress_bar(surface, rect, amount, total=1, fill=None, track=None):
    """A rounded bar filled amount / total of the way (never less than a dot)."""
    pygame.draw.rect(surface, track, rect, border_radius=rect.height // 2)
    filled = rect.copy()
    filled.width = max(rect.height, int(rect.width * amount / total))
    pygame.draw.rect(surface, fill, filled, border_radius=rect.height // 2)


def shade(surface, alpha):
    """Dim the whole surface, to put a dialog on top."""
    veil = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    veil.fill((0, 0, 0, alpha))
    surface.blit(veil, (0, 0))
