#!/usr/bin/env python3
"""make_invisible_cursor.py - writes a mouse cursor theme that draws nothing.

The device is used by touch, but the desktop (labwc) shows its mouse pointer in
the middle of the screen at boot, until the screen is first touched. A theme of
fully transparent cursors hides it for good. install_boot.sh runs this and tells
labwc to use the theme (XCURSOR_THEME in ~/.config/labwc/environment);
uninstall_boot.sh removes both. A USB mouse still works, just without a pointer.

    python3 tools/make_invisible_cursor.py [folder]    (default ~/.icons)
"""

import os
import struct
import sys

THEME = "desk-invisible"
# The names programs ask for. Every one is the same empty picture.
NAMES = (
    "default", "left_ptr", "arrow", "top_left_arrow", "pointer", "hand1", "hand2",
    "text", "xterm", "ibeam", "wait", "watch", "progress", "left_ptr_watch",
    "crosshair", "cross", "move", "fleur", "grab", "grabbing", "all-scroll",
    "not-allowed", "help", "question_arrow", "context-menu", "cell", "copy", "alias",
    "col-resize", "row-resize", "n-resize", "s-resize", "e-resize", "w-resize",
    "ne-resize", "nw-resize", "se-resize", "sw-resize", "ew-resize", "ns-resize",
    "nesw-resize", "nwse-resize", "sb_h_double_arrow", "sb_v_double_arrow",
    "top_side", "bottom_side", "left_side", "right_side", "top_left_corner",
    "top_right_corner", "bottom_left_corner", "bottom_right_corner",
)
IMAGE_TYPE = 0xFFFD0002


def xcursor(sizes=(24, 32, 48)):
    """An Xcursor file holding one transparent 1 x 1 image for each nominal size."""
    header = 16
    toc = 12 * len(sizes)
    chunk = 36 + 4                        # image header plus one ARGB pixel
    out = [struct.pack("<4sIII", b"Xcur", header, 0x10000, len(sizes))]
    for i, size in enumerate(sizes):
        out.append(struct.pack("<III", IMAGE_TYPE, size, header + toc + i * chunk))
    for size in sizes:
        out.append(struct.pack("<IIIIIIIIII", 36, IMAGE_TYPE, size, 1, 1, 1, 0, 0, 0, 0))
    return b"".join(out)


def install(folder):
    """Write the theme into folder/desk-invisible. Returns the theme's folder."""
    theme = os.path.join(folder, THEME)
    cursors = os.path.join(theme, "cursors")
    os.makedirs(cursors, exist_ok=True)
    with open(os.path.join(theme, "index.theme"), "w", encoding="utf-8") as f:
        f.write("[Icon Theme]\nName=%s\nComment=No visible mouse pointer (desk device)\n" % THEME)
    data = xcursor()
    for name in NAMES:
        with open(os.path.join(cursors, name), "wb") as f:
            f.write(data)
    return theme


if __name__ == "__main__":
    print(install(sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/.icons")))
