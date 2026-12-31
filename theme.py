"""theme.py - the shared look of the device.

The launcher, Settings, Status, and Hello all use this so they match. A new
app should use it too (import theme) unless it wants its own style, as games
usually do.

    import theme
    screen.blit(theme.background(screen.get_size()), (0, 0))
    theme.card(screen, rect)                       # white rounded card
    font = theme.font(36, bold=True)               # a clean system font
    icon = theme.make_icon(144, theme.GREEN, "status", "S")

Text on a card or background uses TEXT
and DIM; text on an ACCENT or colored fill uses TEXT_ON_ACCENT.

There is a light and a dark mode (Settings > Display). The neutral colors (BG_*,
CARD, TRACK, TEXT, DIM, ...) change with the mode, so ALWAYS write theme.TEXT,
theme.CARD and so on where you draw, and never copy them into your own
constants. An app picks up the current mode when it starts. The launcher and
Settings switch live by calling theme.reload(). The bright accent colors (GREEN,
ORANGE, ACCENT, ...) are the same in both modes. For testing, DESK_THEME=dark or
DESK_THEME=light forces a mode.

Icons are drawn in code by default. Built-in glyphs: status, settings, hello,
asteroids, clock, notes, photos, game. Anything else gets the app's first letter on a
colored tile. An app can instead supply its own picture as icon.png in its
folder (see make_image_icon).
"""

import json
import math
import os

import pygame

# --------------------------------------------------------------------------
# Colors
# --------------------------------------------------------------------------
# The colors that change with the mode. reload() copies the chosen set into this
# module, so theme.TEXT, theme.CARD, ... always hold the current mode's colors.
LIGHT = {
    "BG_TOP": (250, 250, 252), "BG_BOTTOM": (233, 235, 241),
    "CARD": (255, 255, 255), "CARD_BORDER": (226, 228, 234),
    "TRACK": (229, 229, 234),              # empty slider tracks, unselected buttons
    "TEXT": (28, 28, 30), "DIM": (110, 110, 118),
    "TEXT_GREEN": (36, 138, 61), "TEXT_ORANGE": (201, 110, 0), "TEXT_RED": (215, 0, 21),
    "GRAPHITE": (44, 44, 46),
    "IDLE_BG": (242, 242, 247),            # the Status screen when nothing is happening
    "DOT_INACTIVE": (190, 190, 196),       # page dots
}
DARK = {
    "BG_TOP": (30, 30, 33), "BG_BOTTOM": (12, 12, 14),
    "CARD": (44, 44, 48), "CARD_BORDER": (68, 68, 74),
    "TRACK": (62, 62, 66),
    "TEXT": (245, 245, 247), "DIM": (160, 160, 168),
    "TEXT_GREEN": (52, 199, 89), "TEXT_ORANGE": (255, 159, 10), "TEXT_RED": (255, 87, 76),
    "GRAPHITE": (74, 74, 80),
    "IDLE_BG": (18, 18, 20),
    "DOT_INACTIVE": (88, 88, 94),
}
globals().update(LIGHT)                    # defaults; the saved mode is applied at the bottom

TEXT_ON_ACCENT = (255, 255, 255)

# Bright colors, the same in both modes.
ACCENT = (27, 71, 147)
BLUE = ACCENT
GREEN = (14, 186, 72)                # candy apple green
ORANGE = (217, 119, 87)
RED = (193, 46, 31)
PURPLE = (175, 82, 222)
TEAL = (48, 176, 199)
INDIGO = (88, 86, 214)
PINK = (255, 45, 85)
YELLOW = (244, 238, 42)
GRAY = (142, 142, 147)
BLACK = (0, 0, 0)
PALETTE = [BLUE, GREEN, ORANGE, PURPLE, TEAL, PINK, INDIGO, RED]   # default tile colors

BLUR = 16                           # shadow softness in pixels


def _mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# --------------------------------------------------------------------------
# Fonts and background
# --------------------------------------------------------------------------
_font_cache = {}
FONT_NAMES = "helveticaneue,helvetica,arial,liberationsans,dejavusans,freesans"


def font(size, bold=False):
    """A clean sans-serif at the given pixel size (cached)."""
    key = (int(size), bool(bold))
    if key not in _font_cache:
        _font_cache[key] = pygame.font.SysFont(FONT_NAMES, int(size), bold=bold)
    return _font_cache[key]


_background_cache = {}


def background(size):
    """A soft light gradient the size of the screen (cached)."""
    size = tuple(size)
    if size not in _background_cache:
        w, h = size
        surface = pygame.Surface(size)
        for y in range(h):
            pygame.draw.line(surface, _mix(BG_TOP, BG_BOTTOM, y / max(1, h - 1)), (0, y), (w, y))
        _background_cache[size] = surface
    return _background_cache[size]


# --------------------------------------------------------------------------
# Cards and shadows
# --------------------------------------------------------------------------
_shadow_cache = {}


def shadow(width, height, radius=18, alpha=40):
    """A soft drop shadow for a rounded rectangle, BLUR pixels bigger on each side."""
    key = (width, height, radius, alpha)
    if key not in _shadow_cache:
        surface = pygame.Surface((width + 2 * BLUR, height + 2 * BLUR), pygame.SRCALPHA)
        for i in range(BLUR, 0, -1):                 # faintest, outermost first
            a = int(alpha * (1 - i / BLUR) ** 2)
            rect = pygame.Rect(BLUR - i, BLUR - i, width + 2 * i, height + 2 * i)
            pygame.draw.rect(surface, (0, 0, 0, a), rect, border_radius=radius + i)
        pygame.draw.rect(surface, (0, 0, 0, alpha),
                         pygame.Rect(BLUR, BLUR, width, height), border_radius=radius)
        _shadow_cache[key] = surface
    return _shadow_cache[key]


def card(surface, rect, color=CARD, radius=18, shadow_on=False, border=True):
    """Draw a rounded card, with a soft shadow and a hairline border."""
    if shadow_on:
        surface.blit(shadow(rect.width, rect.height, radius), (rect.x - BLUR, rect.y - BLUR + 6))
    pygame.draw.rect(surface, color, rect, border_radius=radius)
    if border:
        pygame.draw.rect(surface, CARD_BORDER, rect, width=1, border_radius=radius)


# --------------------------------------------------------------------------
# App icons
# --------------------------------------------------------------------------
def _gradient_tile(S, base):
    """A square of S pixels with the soft top-to-bottom gradient icons sit on."""
    tile = pygame.Surface((S, S), pygame.SRCALPHA)
    top, bottom = _mix(base, (255, 255, 255), 0), _mix(base, (0, 0, 0), 0)
    for y in range(S):
        pygame.draw.line(tile, _mix(top, bottom, y / (S - 1)), (0, y), (S, y))
    return tile


def _round_and_shrink(tile, size):
    """Cut the corners of a double-size tile and shrink it, for smooth edges."""
    S = tile.get_width()
    mask = pygame.Surface((S, S), pygame.SRCALPHA)
    pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=int(S * 0.225))
    tile.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    return pygame.transform.smoothscale(tile, (size, size))


def make_icon(size, base, glyph, letter="?"):
    """A rounded-square app icon with a gradient and a glyph. It is drawn at four
    times the size and shrunk, which smooths the edges (pygame draws without
    anti-aliasing)."""
    tile = _gradient_tile(size * 4, base)
    draw_glyph(tile, glyph, base, letter)
    return _round_and_shrink(tile, size)


MAX_ICON_FILE_BYTES = 10 * 1024 * 1024


def make_image_icon(size, path, base):
    """An app icon from a picture file (usually icon.png in the app's folder).

    The picture is scaled to fill the rounded square and cropped to fit, so a
    wide picture loses its sides. Transparent parts show the app's color.
    Returns None if the file is missing, too big, or not a readable picture,
    so the caller can fall back to a drawn icon.
    """
    try:
        if os.path.getsize(path) > MAX_ICON_FILE_BYTES:
            return None
        image = pygame.image.load(path).convert_alpha()
    except (pygame.error, OSError):
        return None
    iw, ih = image.get_size()
    if iw < 1 or ih < 1:
        return None
    S = size * 2
    scale = max(S / iw, S / ih)                      # cover the whole tile
    fitted = pygame.transform.smoothscale(image, (max(S, round(iw * scale)), max(S, round(ih * scale))))
    tile = _gradient_tile(S, base)
    tile.blit(fitted, ((S - fitted.get_width()) // 2, (S - fitted.get_height()) // 2))
    return _round_and_shrink(tile, size)


def make_ring(size, color=ACCENT, width=5, pad=10):
    """A selection ring that goes around an icon of the given size."""
    total = size + 2 * pad
    big = pygame.Surface((total * 2, total * 2), pygame.SRCALPHA)
    pygame.draw.rect(big, color, big.get_rect(), width=width * 2,
                     border_radius=int(size * 2 * 0.225 + pad * 2))
    return pygame.transform.smoothscale(big, (total, total))


def _masked_circle(surface, center, radius, draw):
    """Run draw(layer) on a clear layer, keep only what falls inside the circle,
    and put it on surface (for a globe whose continents stop at its edge)."""
    layer = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    draw(layer)
    mask = pygame.Surface(surface.get_size(), pygame.SRCALPHA)
    pygame.draw.circle(mask, (255, 255, 255, 255), center, radius)
    layer.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
    surface.blit(layer, (0, 0))


def _outline(surface, color, points, width):
    """A closed outline with rounded corners (pygame's thick lines have gaps at joins)."""
    pygame.draw.lines(surface, color, True, points, width)
    for point in points:
        pygame.draw.circle(surface, color, point, max(1, width // 2))


# Rough coastlines as (longitude, latitude), for the globe icon. They are seen
# from over the Atlantic (GLOBE_VIEW) and rounded into curves by _smooth().
GLOBE_VIEW = (-35, 22)
CONTINENTS = [
    # North America
    [(-168, 66), (-156, 71), (-140, 70), (-125, 70), (-110, 68), (-95, 68), (-90, 64), (-94, 60),
     (-92, 57), (-85, 55), (-80, 52), (-78, 58), (-77, 62), (-70, 61), (-64, 60), (-61, 55), (-56, 52),
     (-60, 47), (-66, 45), (-70, 42), (-74, 40), (-76, 35), (-81, 31), (-80, 26), (-82, 27), (-84, 30),
     (-89, 30), (-94, 29), (-97, 26), (-97, 22), (-94, 18), (-90, 21), (-87, 21), (-88, 16), (-84, 15),
     (-83, 10), (-79, 9), (-80, 7), (-83, 8), (-86, 12), (-92, 15), (-96, 16), (-105, 20), (-110, 24),
     (-112, 30), (-117, 32), (-121, 35), (-124, 40), (-124, 46), (-125, 49), (-130, 54), (-135, 58),
     (-140, 60), (-150, 61), (-155, 58), (-160, 58), (-165, 62)],
    # Greenland
    [(-73, 78), (-60, 82), (-35, 83), (-20, 80), (-20, 72), (-25, 68), (-40, 65), (-43, 60), (-50, 64),
     (-54, 68), (-58, 75), (-68, 77)],
    # South America
    [(-77, 8), (-72, 12), (-63, 11), (-60, 8), (-52, 5), (-50, 0), (-44, -2), (-35, -5), (-35, -9),
     (-39, -15), (-40, -22), (-48, -26), (-53, -34), (-58, -38), (-62, -40), (-65, -45), (-68, -50),
     (-69, -55), (-73, -53), (-74, -45), (-73, -38), (-71, -30), (-70, -20), (-75, -15), (-81, -5),
     (-80, 0), (-78, 3)],
    # Europe and western Asia
    [(-10, 36), (-9, 43), (-2, 44), (-5, 48), (0, 49), (2, 51), (5, 53), (8, 54), (8, 57), (5, 58),
     (5, 62), (14, 68), (20, 70), (28, 71), (40, 68), (60, 68), (75, 70), (75, 45), (50, 45), (40, 41),
     (30, 41), (27, 37), (23, 36), (20, 40), (19, 42), (13, 45), (16, 41), (18, 40), (16, 38), (12, 38),
     (8, 44), (3, 43), (0, 39), (-2, 37), (-6, 36)],
    # Great Britain
    [(-5, 50), (1, 51), (2, 53), (-2, 56), (-3, 58.5), (-6, 58), (-5, 55), (-3, 54), (-4, 52)],
    # Africa
    [(-17, 21), (-10, 30), (-6, 36), (10, 37), (11, 33), (20, 31), (32, 31), (34, 28), (38, 20),
     (43, 12), (51, 12), (51, 10), (48, 5), (42, -1), (40, -10), (40, -15), (35, -24), (33, -27),
     (28, -33), (20, -35), (18, -32), (14, -23), (12, -13), (13, -6), (9, -1), (9, 4), (5, 5), (-4, 5),
     (-8, 4), (-13, 8), (-17, 14)],
    # Arabia
    [(34, 28), (39, 21), (43, 13), (45, 13), (52, 16), (57, 19), (59, 22), (56, 26), (51, 25),
     (48, 30), (36, 33)],
]


def _globe_point(lon, lat):
    """Where a place appears on the globe icon, as (x, y) from -1 to 1 (y down).
    Places on the far side are pulled onto the rim, which hides them."""
    lon0, lat0 = map(math.radians, GLOBE_VIEW)
    lon, lat = math.radians(lon), math.radians(lat)
    x = math.cos(lat) * math.sin(lon - lon0)
    y = math.cos(lat0) * math.sin(lat) - math.sin(lat0) * math.cos(lat) * math.cos(lon - lon0)
    if math.sin(lat0) * math.sin(lat) + math.cos(lat0) * math.cos(lat) * math.cos(lon - lon0) < 0:
        length = math.hypot(x, y) or 1
        x, y = x / length, y / length
    return x, -y


def _smooth(points, steps=6):
    """A closed Catmull-Rom curve through points, as a list of many points."""
    out = []
    n = len(points)
    for i in range(n):
        p0, p1, p2, p3 = (points[(i + k) % n] for k in (-1, 0, 1, 2))
        for j in range(steps):
            t = j / steps
            t2, t3 = t * t, t * t * t
            out.append(tuple(0.5 * (2 * p1[k] + (-p0[k] + p2[k]) * t + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
                                    + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3) for k in (0, 1)))
    return out


def draw_glyph(surface, name, bg, letter="?"):
    """Draw an app symbol centered on a square surface, in a 100 x 100 grid of
    units (u). bg is the tile color, used for the 'holes' in some symbols."""
    S = surface.get_width()
    u = S / 100.0
    cx = cy = S // 2
    white = (255, 255, 255)
    hole = _mix(bg, white, 0.06)
    line = max(2, int(2.6 * u))                     # the thin line used across the icons

    def P(x, y):
        return (int(x * u), int(y * u))

    if name in ("claude", "status"):                # the Claude spark
        lengths = (33, 25, 30, 27, 34, 24, 31, 28, 33, 26, 30, 25)
        for i, length in enumerate(lengths):
            a = math.radians(i * 30 - 90 + (4 if i % 2 else 0))
            side = a + math.pi / 2
            base_w, tip_w = 4.2 * u, 2.4 * u
            tip = (cx + length * u * math.cos(a), cy + length * u * math.sin(a))
            root = (cx + 3 * u * math.cos(a), cy + 3 * u * math.sin(a))
            pts = [(root[0] + base_w * math.cos(side), root[1] + base_w * math.sin(side)),
                   (tip[0] + tip_w * math.cos(side), tip[1] + tip_w * math.sin(side)),
                   (tip[0] - tip_w * math.cos(side), tip[1] - tip_w * math.sin(side)),
                   (root[0] - base_w * math.cos(side), root[1] - base_w * math.sin(side))]
            pygame.draw.polygon(surface, white, pts)
            pygame.draw.circle(surface, white, (int(tip[0]), int(tip[1])), int(tip_w))
        pygame.draw.circle(surface, white, (cx, cy), int(7 * u))
    elif name == "settings":                        # a gear with even teeth and a hole
        teeth, outer, root = 8, 33, 25
        pts = []
        for i in range(teeth):
            a = i * 360 / teeth
            for angle, radius in ((a - 15, root), (a - 9, outer), (a + 9, outer), (a + 15, root)):
                r = math.radians(angle)
                pts.append((cx + radius * u * math.cos(r), cy + radius * u * math.sin(r)))
        pygame.draw.polygon(surface, white, pts)
        pygame.draw.circle(surface, white, (cx, cy), int(root * u))
        pygame.draw.circle(surface, hole, (cx, cy), int(10 * u))
    elif name in ("globe", "hello"):                # the Atlantic side of the Earth, in white
        radius = int(33 * u)

        def paint(layer):
            for shape in CONTINENTS:
                points = [_globe_point(lon, lat) for lon, lat in shape]
                pygame.draw.polygon(layer, white, [(cx + x * radius, cy + y * radius) for x, y in _smooth(points, 3)])
        _masked_circle(surface, (cx, cy), radius, paint)
        pygame.draw.circle(surface, white, (cx, cy), radius, line)
    elif name == "asteroids":                       # thin white vector lines on black
        _outline(surface, white, [P(32, 30), P(21, 60), P(32, 53), P(43, 60)], line)
        rock = [(66, 47), (75, 51), (83, 49), (86, 60), (81, 70), (84, 78), (72, 84), (62, 80), (54, 74), (57, 62), (54, 54)]
        _outline(surface, white, [P(x, y) for x, y in rock], line)
        small = [(66, 18), (73, 17), (78, 23), (76, 30), (69, 33), (63, 28)]
        _outline(surface, white, [P(x, y) for x, y in small], line)
        for x, y in ((32, 21), (32, 13)):
            pygame.draw.circle(surface, white, P(x, y), max(2, int(1.8 * u)))
    elif name == "clock":                           # a white ring, four ticks, two hands
        pygame.draw.circle(surface, white, (cx, cy), int(33 * u), line)
        for i in range(4):
            a = math.radians(i * 90)
            pygame.draw.line(surface, white, (cx + 24 * u * math.sin(a), cy - 24 * u * math.cos(a)),
                             (cx + 28 * u * math.sin(a), cy - 28 * u * math.cos(a)), line)
        for angle, length in ((-60, 14), (60, 21)):                           # 10:10
            a = math.radians(angle)
            tip = (cx + length * u * math.sin(a), cy - length * u * math.cos(a))
            pygame.draw.line(surface, white, (cx, cy), tip, line)
            pygame.draw.circle(surface, white, (int(tip[0]), int(tip[1])), line // 2)
        pygame.draw.circle(surface, white, (cx, cy), int(3 * u))
    elif name == "notes":
        page = pygame.Rect(int(24 * u), int(16 * u), int(52 * u), int(68 * u))
        pygame.draw.rect(surface, white, page, border_radius=int(8 * u))
        for y in (36, 50, 64):
            pygame.draw.line(surface, hole, P(34, y), P(66, y), line)
    elif name == "photos":                          # a white frame with a sun and mountains
        frame = pygame.Rect(int(17 * u), int(24 * u), int(66 * u), int(52 * u))
        pygame.draw.rect(surface, white, frame, width=line, border_radius=int(7 * u))
        pygame.draw.circle(surface, white, P(64, 39), int(5.5 * u))
        pygame.draw.polygon(surface, white, [P(25, 68), P(41, 47), P(51, 59), P(60, 51), P(75, 68)])
    elif name == "game":
        body = pygame.Rect(int(12 * u), int(30 * u), int(76 * u), int(42 * u))
        pygame.draw.rect(surface, white, body, border_radius=int(21 * u))
        pygame.draw.rect(surface, hole, pygame.Rect(int(24 * u), int(45 * u), int(20 * u), int(8 * u)),
                         border_radius=int(3 * u))
        pygame.draw.rect(surface, hole, pygame.Rect(int(30 * u), int(39 * u), int(8 * u), int(20 * u)),
                         border_radius=int(3 * u))
        for x, y in ((62, 52), (74, 44)):
            pygame.draw.circle(surface, hole, P(x, y), int(5 * u))
    else:                                            # the app's first letter
        image = font(int(S * 0.58), bold=True).render(letter, True, white)
        surface.blit(image, (cx - image.get_width() // 2, cy - image.get_height() // 2))


# --------------------------------------------------------------------------
# Light and dark mode
# --------------------------------------------------------------------------
STATE_DIR = os.environ.get("DESK_STATE_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "state"))
_dark = False


def _wanted_dark():
    """The mode the owner chose (Settings > Display), or the DESK_THEME override."""
    forced = os.environ.get("DESK_THEME", "").strip().lower()
    if forced in ("dark", "light"):
        return forced == "dark"
    try:
        with open(os.path.join(STATE_DIR, "settings.json"), encoding="utf-8") as f:
            return bool(json.load(f).get("dark_mode", False))
    except (OSError, ValueError, AttributeError):
        return False


def is_dark():
    return _dark


def apply(dark):
    """Switch this module's neutral colors to the dark or light set."""
    global _dark
    _dark = bool(dark)
    globals().update(DARK if _dark else LIGHT)
    _background_cache.clear()


def reload():
    """Re-read the saved mode. Returns True if it changed."""
    wanted = _wanted_dark()
    if wanted == _dark:
        return False
    apply(wanted)
    return True


apply(_wanted_dark())
