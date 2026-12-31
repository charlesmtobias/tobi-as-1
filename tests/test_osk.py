import pygame
import pytest

import osk
import theme
from support import key


def highlighted(kb):
    return kb.rows()[kb.row][kb.col][1]


def test_starts_on_q():
    kb = osk.Keyboard("Title")
    assert highlighted(kb) == "q"
    assert kb.result is None and kb.text == ""


def test_left_right_wrap_and_skip_gaps():
    kb = osk.Keyboard("T")
    kb.act("LEFT")
    assert highlighted(kb) == "p"
    kb.act("RIGHT")
    assert highlighted(kb) == "q"
    kb.act("DOWN")
    assert highlighted(kb) == "a"
    kb.act("LEFT")
    assert highlighted(kb) == "l"                  # the half-width spacers are skipped


def test_up_down_choose_nearest_key():
    kb = osk.Keyboard("T")
    kb.act("UP")
    assert highlighted(kb) == "1"
    kb.act("UP")                                   # wraps to the bottom row
    assert highlighted(kb) == "SYM"
    kb.act("DOWN")
    assert highlighted(kb) == "1"
    for _ in range(4):
        kb.act("RIGHT")
    for _ in range(3):
        kb.act("DOWN")
    assert highlighted(kb) == "c"
    kb.act("DOWN")
    assert highlighted(kb) == "SPACE"


def test_typing_shift_and_caps_lock():
    kb = osk.Keyboard("T")
    kb.act("GREEN")                                    # q
    kb.press("SHIFT")
    kb.press("w")
    kb.press("e")
    kb.press("SHIFT")
    kb.press("SHIFT")                              # caps lock
    kb.press("r")
    kb.press("t")
    kb.press("1")
    kb.press("SHIFT")                              # off
    kb.press("y")
    kb.press("SPACE")
    kb.act("GREEN")                                # GREEN types the highlighted key
    assert kb.text == "qWeRT1y q"
    kb.act("RED")
    kb.press("BACK")
    assert kb.text == "qWeRT1y"


def test_space_is_not_shifted_and_shift_survives_it():
    kb = osk.Keyboard("T")
    kb.press("SHIFT")
    kb.press("SPACE")
    kb.press("a")
    assert kb.text == " A" and kb.shift == 0


def test_symbols_switch_and_snap():
    kb = osk.Keyboard("T")
    kb.row, kb.col = 3, 8                          # "m"
    kb.press("SHIFT")
    kb.press("SYM")
    assert kb.symbols and kb.shift == 0
    assert kb.rows()[kb.row][kb.col][1] is not None
    assert highlighted(kb) == "BACK"
    kb.press("SYM")
    assert not kb.symbols


def test_max_and_min_length():
    kb = osk.Keyboard("T", initial="abcdef", max_len=4, min_len=6)
    assert kb.text == "abcd"
    kb.press("x")
    assert kb.text == "abcd"
    kb.press("DONE")
    assert kb.result is None and kb.message == "Needs at least 6 characters"
    kb.press("BACK")
    kb.press("e")
    assert kb.message == ""


def test_done_and_cancel():
    kb = osk.Keyboard("T", initial="hi")
    kb.press("DONE")
    assert kb.result == ("done", "hi")
    kb = osk.Keyboard("T")
    kb.press("CANCEL")
    assert kb.result == ("cancel", None)


def test_secret_show_hide_and_bottom_rows():
    kb = osk.Keyboard("T", secret=True)
    assert not kb.shown
    assert [k[1] for k in kb.bottom_row()] == ["SYM", "SHOW", "SPACE", "CANCEL", "DONE"]
    kb.press("SHOW")
    assert kb.shown and kb.bottom_row()[1][0] == "Hide"
    plain = osk.Keyboard("T")
    assert [k[1] for k in plain.bottom_row()] == ["SYM", ",", "SPACE", ".", "CANCEL", "DONE"]


def test_real_keyboard():
    kb = osk.Keyboard("T")
    kb.key(key(pygame.K_a, unicode="A"))
    kb.key(key(pygame.K_TAB, unicode="\t"))        # not printable: ignored
    kb.key(key(pygame.K_b, unicode="b"))
    kb.key(key(pygame.K_BACKSPACE))
    kb.key(key(pygame.K_c, unicode="c"))
    assert kb.text == "Ac"
    kb.key(key(pygame.K_RETURN))
    assert kb.result == ("done", "Ac")
    kb = osk.Keyboard("T")
    kb.key(key(pygame.K_ESCAPE))
    assert kb.result == ("cancel", None)


def test_real_keyboard_does_not_apply_shift():
    kb = osk.Keyboard("T")
    kb.press("SHIFT")
    kb.key(key(pygame.K_a, unicode="a"))
    assert kb.text == "a" and kb.shift == 1


@pytest.mark.parametrize("dark", [False, True])
def test_tap_after_draw(screen, dark):
    theme.apply(dark)
    kb = osk.Keyboard("Title", prompt="hint", secret=True, min_len=8)
    kb.draw(screen)
    rects = {token: rect for rect, token, r, c in kb.keys}
    assert set(rects) >= {"q", "SHIFT", "BACK", "DONE", "CANCEL", "SHOW", "SPACE"}
    assert kb.tap(rects["z"].center) is True
    assert kb.text == "z" and highlighted(kb) == "z"
    assert kb.tap((1, 1)) is False
    kb.tap(rects["DONE"].center)
    assert kb.message == "Needs at least 8 characters"
    kb.draw(screen)                               # draws the message


def test_key_rects_cover_the_width(screen):
    kb = osk.Keyboard("T")
    kb.draw(screen)
    w = screen.get_width()
    for r in range(len(kb.rows())):
        row = [rect for rect, token, rr, c in kb.keys if rr == r]
        assert min(x.left for x in row) >= int(w * 0.04) - 1
        assert max(x.right for x in row) <= w - int(w * 0.04) + 1
