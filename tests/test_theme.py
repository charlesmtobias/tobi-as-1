import json
import os

import pygame
import pytest

import theme


def test_light_and_dark_switch_neutral_colors_only():
    theme.apply(False)
    assert theme.TEXT == theme.LIGHT["TEXT"] and theme.CARD == theme.LIGHT["CARD"]
    accent, green = theme.ACCENT, theme.GREEN
    theme.apply(True)
    assert theme.is_dark()
    for name, value in theme.DARK.items():
        assert getattr(theme, name) == value
    assert (theme.ACCENT, theme.GREEN) == (accent, green)
    theme.apply(False)
    for name, value in theme.LIGHT.items():
        assert getattr(theme, name) == value


def test_reload_reads_saved_mode(monkeypatch):
    with open(os.path.join(theme.STATE_DIR, "settings.json"), "w") as f:
        json.dump({"dark_mode": True}, f)
    assert theme.reload() is True
    assert theme.is_dark()
    assert theme.reload() is False
    monkeypatch.setenv("DESK_THEME", "light")
    assert theme.reload() is True
    assert not theme.is_dark()


def test_reload_with_damaged_settings():
    with open(os.path.join(theme.STATE_DIR, "settings.json"), "w") as f:
        f.write("[1, 2]")
    assert theme.reload() is False
    assert not theme.is_dark()


def test_background_is_cached_and_follows_mode():
    first = theme.background((40, 30))
    assert theme.background((40, 30)) is first
    assert first.get_at((0, 0))[:3] == theme.LIGHT["BG_TOP"]
    assert first.get_at((0, 29))[:3] == theme.LIGHT["BG_BOTTOM"]
    theme.apply(True)
    dark = theme.background((40, 30))
    assert dark is not first
    assert dark.get_at((0, 0))[:3] == theme.DARK["BG_TOP"]


def test_font_cache():
    assert theme.font(20) is theme.font(20.7)
    assert theme.font(20, bold=True) is not theme.font(20)


def test_card_draws_fill_and_border():
    surface = pygame.Surface((100, 60))
    surface.fill((1, 2, 3))
    theme.card(surface, pygame.Rect(10, 10, 80, 40), (200, 100, 50), radius=8)
    assert surface.get_at((50, 30))[:3] == (200, 100, 50)
    assert surface.get_at((50, 10))[:3] == theme.CARD_BORDER
    assert surface.get_at((5, 5))[:3] == (1, 2, 3)
    theme.card(surface, pygame.Rect(10, 10, 80, 40), (9, 9, 9), radius=8, border=False)
    assert surface.get_at((50, 10))[:3] == (9, 9, 9)


def test_shadow_size_and_cache():
    s = theme.shadow(50, 40, 10)
    assert s.get_size() == (50 + 2 * theme.BLUR, 40 + 2 * theme.BLUR)
    assert theme.shadow(50, 40, 10) is s


@pytest.mark.parametrize("glyph", ["claude", "status", "globe", "settings", "hello", "asteroids", "clock", "notes",
                                   "photos", "game", "letter"])
def test_make_icon(glyph):
    icon = theme.make_icon(64, theme.BLUE, glyph, "Q")
    assert icon.get_size() == (64, 64)
    assert icon.get_at((0, 0)).a == 0                  # rounded corner
    assert icon.get_at((32, 32)).a == 255


def test_make_image_icon(tmp_path, monkeypatch):
    good = tmp_path / "icon.png"
    picture = pygame.Surface((30, 10))
    picture.fill((255, 0, 0))
    pygame.image.save(picture, str(good))
    icon = theme.make_image_icon(40, str(good), theme.BLUE)
    assert icon.get_size() == (40, 40)
    assert icon.get_at((20, 20))[:3] == (255, 0, 0)
    assert theme.make_image_icon(40, str(tmp_path / "missing.png"), theme.BLUE) is None
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not a picture")
    assert theme.make_image_icon(40, str(bad), theme.BLUE) is None
    monkeypatch.setattr(theme, "MAX_ICON_FILE_BYTES", 10)
    assert theme.make_image_icon(40, str(good), theme.BLUE) is None


def test_make_ring():
    ring = theme.make_ring(100, theme.ACCENT, 5, 10)
    assert ring.get_size() == (120, 120)
