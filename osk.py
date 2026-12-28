"""osk.py - an on-screen keyboard that works with touch, the joystick, and a real keyboard.

Any app can use it to ask for some text (a Wi-Fi password, a note, a name):

    import osk
    kb = osk.Keyboard("Wi-Fi password", prompt="Network: Home", secret=True, min_len=8)

    # each frame:
    kb.draw(screen)                      # draws the whole screen, in the current theme
    # input:
    kb.act("UP" / "DOWN" / "LEFT" / "RIGHT" / "A" / "SELECT" / "B")   # buttons
    kb.tap(position)                     # touch
    kb.key(event)                        # a pygame KEYDOWN, for a real keyboard

    if kb.result:                        # None while still typing
        kind, text = kb.result           # ("done", "what was typed") or ("cancel", None)

Joystick: move over the keys, A or SELECT types the highlighted key, and B is
backspace. Shift is one letter, press it twice for caps lock. "?123" switches to
symbols. With secret=True the text shows as stars until Show is pressed.
"""

import time

import pygame

import theme

# Each key is (label, token, width). A token that is one character types that
# character; the all-capital tokens are actions. A token of None is empty space.
LETTERS = [
    [(c, c, 1) for c in "1234567890"],
    [(c, c, 1) for c in "qwertyuiop"],
    [(None, None, 0.5)] + [(c, c, 1) for c in "asdfghjkl"] + [(None, None, 0.5)],
    [("Shift", "SHIFT", 1.5)] + [(c, c, 1) for c in "zxcvbnm"] + [("Delete", "BACK", 1.5)],
]
SYMBOLS = [
    [(c, c, 1) for c in "!@#$%^&*()"],
    [(c, c, 1) for c in "-_=+[]{}\\|"],
    [(None, None, 0.5)] + [(c, c, 1) for c in ";:'\",.?/~"] + [(None, None, 0.5)],
    [("abc", "SYM", 1.5)] + [(c, c, 1) for c in "`<>"] + [(None, None, 4), ("Delete", "BACK", 1.5)],
]
ACTIONS = {"SHIFT", "SYM", "BACK", "SPACE", "SHOW", "CANCEL", "DONE"}


def _selectable(row):
    return [i for i, key in enumerate(row) if key[1] is not None]


def _center(row, index):
    """Where the middle of a key is along its row, from 0 to 1."""
    total = sum(k[2] for k in row)
    return (sum(k[2] for k in row[:index]) + row[index][2] / 2) / total


class Keyboard:
    def __init__(self, title, prompt="", initial="", secret=False, max_len=63, min_len=0):
        self.title, self.prompt = title, prompt
        self.text = initial[:max_len]
        self.secret, self.max_len, self.min_len = secret, max_len, min_len
        self.shown = not secret
        self.symbols = False
        self.shift = 0                      # 0 off, 1 next letter is a capital, 2 caps lock
        self.row, self.col = 1, 0           # the highlighted key (starts on "q")
        self.result = None
        self.message = ""
        self.keys = []                      # [(rect, token)] from the last draw, for touch

    # ---- the layout ---------------------------------------------------------
    def bottom_row(self):
        sym = ("abc" if self.symbols else "?123", "SYM", 1.5)
        if self.secret:
            return [sym, ("Hide" if self.shown else "Show", "SHOW", 1.5), ("space", "SPACE", 3),
                    ("Cancel", "CANCEL", 2), ("Done", "DONE", 2)]
        return [sym, (",", ",", 1), ("space", "SPACE", 3.5), (".", ".", 1),
                ("Cancel", "CANCEL", 1.5), ("Done", "DONE", 1.5)]

    def rows(self):
        return (SYMBOLS if self.symbols else LETTERS) + [self.bottom_row()]

    def snap(self):
        """Put the highlight on a real key after the layout changed."""
        rows = self.rows()
        self.row = min(self.row, len(rows) - 1)
        row = rows[self.row]
        if self.col >= len(row) or row[self.col][1] is None:
            here = self.col / max(1, len(row))
            self.col = min(_selectable(row), key=lambda i: abs(_center(row, i) - here))

    # ---- typing -----------------------------------------------------------------
    def type_char(self, ch, shifted=True):
        if len(self.text) >= self.max_len:
            return
        if shifted and ch.isalpha() and self.shift:
            ch = ch.upper()
            if self.shift == 1:
                self.shift = 0
        self.text += ch
        self.message = ""

    def finish(self):
        if len(self.text) < self.min_len:
            self.message = "Needs at least %d characters" % self.min_len
        else:
            self.result = ("done", self.text)

    def press(self, token):
        if token == "SHIFT":
            self.shift = (self.shift + 1) % 3
        elif token == "SYM":
            self.symbols, self.shift = not self.symbols, 0
            self.snap()
        elif token == "BACK":
            self.text = self.text[:-1]
        elif token == "SPACE":
            self.type_char(" ", shifted=False)
        elif token == "SHOW":
            self.shown = not self.shown
        elif token == "CANCEL":
            self.result = ("cancel", None)
        elif token == "DONE":
            self.finish()
        else:
            self.type_char(token)

    # ---- input ----------------------------------------------------------------
    def act(self, name):
        rows = self.rows()
        if name in ("LEFT", "RIGHT"):
            ids = _selectable(rows[self.row])
            pos = ids.index(self.col) if self.col in ids else 0
            self.col = ids[(pos + (1 if name == "RIGHT" else -1)) % len(ids)]
        elif name in ("UP", "DOWN"):
            here = _center(rows[self.row], self.col)
            self.row = (self.row + (1 if name == "DOWN" else -1)) % len(rows)
            row = rows[self.row]
            self.col = min(_selectable(row), key=lambda i: abs(_center(row, i) - here))
        elif name in ("A", "SELECT"):
            self.press(rows[self.row][self.col][1])
        elif name == "B":
            self.text = self.text[:-1]

    def tap(self, pos):
        for rect, token, row, col in self.keys:
            if rect.collidepoint(pos):
                self.row, self.col = row, col
                self.press(token)
                return True
        return False

    def key(self, event):
        """A key on a real keyboard (a pygame KEYDOWN event)."""
        if event.key == pygame.K_RETURN:
            self.finish()
        elif event.key == pygame.K_ESCAPE:
            self.result = ("cancel", None)
        elif event.key == pygame.K_BACKSPACE:
            self.text = self.text[:-1]
        elif event.unicode and event.unicode.isprintable():
            self.type_char(event.unicode, shifted=False)

    # ---- drawing --------------------------------------------------------------
    def draw(self, screen):
        w, h = screen.get_size()
        margin = int(w * 0.04)
        screen.blit(theme.background((w, h)), (0, 0))
        screen.blit(theme.font(int(h * 0.065), bold=True).render(self.title, True, theme.TEXT), (margin, int(h * 0.035)))
        if self.prompt:
            screen.blit(theme.font(int(h * 0.036)).render(self.prompt, True, theme.DIM), (margin, int(h * 0.115)))

        field = pygame.Rect(margin, int(h * 0.17), w - 2 * margin, int(h * 0.10))
        theme.card(screen, field, theme.CARD, radius=18, shadow_on=False)
        font = theme.font(int(h * 0.055))
        shown = self.text if self.shown else "*" * len(self.text)
        while shown and font.size(shown)[0] > field.width - 60:      # keep the end in view
            shown = shown[1:]
        image = font.render(shown, True, theme.TEXT)
        screen.blit(image, (field.x + 28, field.centery - image.get_height() // 2))
        if int(time.time() * 2) % 2 == 0:
            x = field.x + 30 + image.get_width()
            pygame.draw.line(screen, theme.ACCENT, (x, field.y + 20), (x, field.bottom - 20), 3)
        if self.message:
            note = theme.font(int(h * 0.036)).render(self.message, True, theme.TEXT_RED)
            screen.blit(note, (margin, int(h * 0.285)))
        elif self.secret and self.min_len:
            note = theme.font(int(h * 0.036)).render("%d characters so far" % len(self.text), True, theme.DIM)
            screen.blit(note, (margin, int(h * 0.285)))

        self.keys = []
        gap = 8
        top, row_h = int(h * 0.34), int(h * 0.105)
        key_font, small_font = theme.font(int(h * 0.050)), theme.font(int(h * 0.034), bold=True)
        for r, row in enumerate(self.rows()):
            usable = w - 2 * margin - gap * (len(row) - 1)
            unit = usable / sum(k[2] for k in row)
            x = float(margin)
            for c, (label, token, width) in enumerate(row):
                rect = pygame.Rect(round(x), top + r * (row_h + gap), round(width * unit), row_h)
                x += width * unit + gap
                if token is None:
                    continue
                selected = (r, c) == (self.row, self.col)
                is_action = token in ACTIONS
                if token == "SHIFT":
                    label = "CAPS" if self.shift == 2 else "Shift"
                elif not is_action and label.isalpha() and self.shift:
                    label = label.upper()
                if selected:
                    fill, color = theme.ACCENT, theme.TEXT_ON_ACCENT
                elif token == "DONE":
                    fill, color = theme.GREEN, theme.TEXT_ON_ACCENT
                elif token == "SHIFT" and self.shift:
                    fill, color = theme.TEXT, theme.CARD
                elif is_action:
                    fill, color = theme.TRACK, theme.TEXT
                else:
                    fill, color = theme.CARD, theme.TEXT
                pygame.draw.rect(screen, fill, rect, border_radius=14)
                if not selected and fill == theme.CARD:
                    pygame.draw.rect(screen, theme.CARD_BORDER, rect, width=1, border_radius=14)
                image = (small_font if is_action else key_font).render(label, True, color)
                screen.blit(image, (rect.centerx - image.get_width() // 2, rect.centery - image.get_height() // 2))
                self.keys.append((rect, token, r, c))
