#!/usr/bin/env python3
"""splash_boot_config.py - change the Pi's boot settings so only our splash shows.

    python3 tools/splash_boot_config.py apply   --boot-dir /boot/firmware
    python3 tools/splash_boot_config.py restore --boot-dir /boot/firmware

(Run with sudo: these files belong to root.)

What "apply" changes, and why:
  config.txt   adds  disable_splash=1  (turns off the colored rainbow square that the
               Pi's firmware shows first, before anything else can draw)
  cmdline.txt  makes sure these words are present: quiet, splash (so Plymouth, the
               splash screen, runs and boot messages stay hidden), logo.nologo (no
               Raspberry Pi logos in the corner) and vt.global_cursor_default=0 (no
               blinking cursor)

cmdline.txt is ONE line, and the Pi will not boot if it is damaged, so this only ever
adds missing words to the end of that single line. The first time, the originals are
copied to config.txt.before-desk-splash and cmdline.txt.before-desk-splash, and
"restore" puts them back exactly as they were.
"""

import argparse
import os
import shutil
import sys

CONFIG_BLOCK = "\n[all]\ndisable_splash=1\n"
CMDLINE_WORDS = ["quiet", "splash", "plymouth.ignore-serial-consoles", "logo.nologo",
                 "vt.global_cursor_default=0"]
SUFFIX = ".before-desk-splash"


def _backup(path):
    """Copy a file aside once, so the very first (original) version is what we keep."""
    if os.path.isfile(path) and not os.path.exists(path + SUFFIX):
        shutil.copy2(path, path + SUFFIX)


def apply(boot_dir):
    config = os.path.join(boot_dir, "config.txt")
    cmdline = os.path.join(boot_dir, "cmdline.txt")
    changed = []

    if os.path.isfile(config):
        _backup(config)
        with open(config, encoding="utf-8") as f:
            text = f.read()
        active = [ln.strip() for ln in text.splitlines() if not ln.strip().startswith("#")]
        if "disable_splash=1" not in active:
            if text and not text.endswith("\n"):
                text += "\n"
            with open(config, "w", encoding="utf-8") as f:
                f.write(text + CONFIG_BLOCK)       # a fresh [all] section applies to every Pi model
            changed.append("config.txt: added disable_splash=1")
    else:
        print("note: %s not found; skipped" % config)

    if os.path.isfile(cmdline):
        _backup(cmdline)
        with open(cmdline, encoding="utf-8") as f:
            words = f.read().split()               # splitting on any whitespace also flattens it to one line
        if not words:
            sys.exit("cmdline.txt is empty; refusing to touch it")
        missing = [w for w in CMDLINE_WORDS if w not in words]
        if missing:
            with open(cmdline, "w", encoding="utf-8") as f:
                f.write(" ".join(words + missing) + "\n")
            changed.append("cmdline.txt: added " + " ".join(missing))
    else:
        print("note: %s not found; skipped" % cmdline)

    print("\n".join(changed) if changed else "boot settings were already set")


def restore(boot_dir):
    restored = []
    for name in ("config.txt", "cmdline.txt"):
        path = os.path.join(boot_dir, name)
        if os.path.isfile(path + SUFFIX):
            shutil.copy2(path + SUFFIX, path)
            os.remove(path + SUFFIX)
            restored.append(name)
    print("restored " + ", ".join(restored) if restored else "nothing to restore")


def main():
    parser = argparse.ArgumentParser(description="Edit the Pi's boot settings for the splash.")
    parser.add_argument("action", choices=("apply", "restore"))
    parser.add_argument("--boot-dir", required=True)
    args = parser.parse_args()
    (apply if args.action == "apply" else restore)(args.boot_dir)


if __name__ == "__main__":
    main()
