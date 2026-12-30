#!/usr/bin/env python3
"""make_splash.py - turn a picture into a Plymouth boot-splash theme.

Plymouth is what draws the splash screen while the Pi starts up. This writes a small
theme called "desk" into a folder:

    desk.plymouth, desk.script    the theme itself
    splash-landscape.png          the picture for a wide screen (an HDMI monitor)
    splash-portrait.png           the same picture turned on its side, for a tall screen

The 5 inch touch display is a tall (portrait) panel that the desktop rotates to
landscape later, so during boot it needs the sideways picture. The theme looks at the
screen it finds at boot and picks the right one, scales it to fit, and centers it on a
background of the picture's own corner color. Nothing is cropped.

    python3 tools/make_splash.py --out DIR [--image assets/splash.png] [--turn ccw|cw]

--turn says which way to turn the picture for the tall screen. If the splash shows up
upside down on the touch display, use the other one.
"""

import argparse
import os
import sys

from PIL import Image

THEME_DIR = "/usr/share/plymouth/themes/desk"

PLYMOUTH = """[Plymouth Theme]
Name=Desk
Description=Boot splash picture
ModuleName=script

[script]
ImageDir=%(dir)s
ScriptFile=%(dir)s/desk.script
"""

SCRIPT = """// One picture, centered and scaled to fit the screen. A tall (portrait) screen gets the
// sideways version of the picture, because the desktop rotates the display only later.
Window.SetBackgroundTopColor(%(r).4f, %(g).4f, %(b).4f);
Window.SetBackgroundBottomColor(%(r).4f, %(g).4f, %(b).4f);

landscape = Image("splash-landscape.png");
portrait = Image("splash-portrait.png");

screen_width = Window.GetWidth();
screen_height = Window.GetHeight();
if (screen_height > screen_width) {
    logo = portrait;
} else {
    logo = landscape;
}

scale_x = screen_width / logo.GetWidth();
scale_y = screen_height / logo.GetHeight();
if (scale_x < scale_y) {
    scale = scale_x;
} else {
    scale = scale_y;
}
logo = logo.Scale(logo.GetWidth() * scale, logo.GetHeight() * scale);

sprite = Sprite(logo);
sprite.SetX((screen_width - logo.GetWidth()) / 2);
sprite.SetY((screen_height - logo.GetHeight()) / 2);
sprite.SetZ(10);
"""


def turned(image, direction):
    """Turn a picture a quarter turn, clockwise ("cw") or counter-clockwise ("ccw")."""
    return image.rotate(-90 if direction == "cw" else 90, expand=True)


def build(image_path, out_dir, turn="ccw"):
    """Write the theme into out_dir. Returns the background color as (r, g, b)."""
    picture = Image.open(image_path).convert("RGB")
    background = picture.getpixel((0, 0))
    wide = picture.width >= picture.height
    # Whatever shape the source is, make one wide and one tall version of it.
    if wide:
        landscape, portrait = picture, turned(picture, turn)
    else:
        portrait = picture
        landscape = turned(picture, "ccw" if turn == "cw" else "cw")
    os.makedirs(out_dir, exist_ok=True)
    landscape.save(os.path.join(out_dir, "splash-landscape.png"))
    portrait.save(os.path.join(out_dir, "splash-portrait.png"))
    with open(os.path.join(out_dir, "desk.plymouth"), "w", encoding="utf-8") as f:
        f.write(PLYMOUTH % {"dir": THEME_DIR})
    r, g, b = (c / 255.0 for c in background)
    with open(os.path.join(out_dir, "desk.script"), "w", encoding="utf-8") as f:
        f.write(SCRIPT % {"r": r, "g": g, "b": b})
    return background


def main():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parser = argparse.ArgumentParser(description="Build the boot splash theme from a picture.")
    parser.add_argument("--image", default=os.path.join(here, "assets", "splash.png"))
    parser.add_argument("--turn", choices=("cw", "ccw"), default="ccw")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        background = build(args.image, args.out, args.turn)
    except (OSError, ValueError) as error:
        sys.exit("Could not use %s: %s" % (args.image, error))
    print("Built the splash theme in %s (background color %s)" % (args.out, background))


if __name__ == "__main__":
    main()
