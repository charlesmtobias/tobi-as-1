#!/bin/sh
# Undoes install_splash.sh: puts back the original boot splash and boot settings.
#
#     sh ~/desk/tools/uninstall_splash.sh
#
# For testing: DESK_SPLASH_DRY_RUN=1 DESK_SPLASH_PREFIX=/some/folder (see install_splash.sh).

DRY="${DESK_SPLASH_DRY_RUN:-}"
PREFIX="${DESK_SPLASH_PREFIX:-}"
if [ -z "$DRY" ] && [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user, without sudo." >&2
    exit 1
fi

DESK="$(cd "$(dirname "$0")/.." && pwd)"
SUDO=sudo
[ -n "$DRY" ] && SUDO=""
THEMES="$PREFIX/usr/share/plymouth/themes"
BOOT="$PREFIX/boot/firmware"
[ -d "$BOOT" ] || BOOT="$PREFIX/boot"

PREVIOUS=pix
[ -f "$THEMES/desk/previous-theme" ] && PREVIOUS="$(cat "$THEMES/desk/previous-theme")"

$SUDO python3 "$DESK/tools/splash_boot_config.py" restore --boot-dir "$BOOT"

if [ -z "$DRY" ] && command -v plymouth-set-default-theme > /dev/null 2>&1; then
    echo "Switching back to the $PREVIOUS splash (this takes a minute)..."
    sudo plymouth-set-default-theme -R "$PREVIOUS" || echo "(could not switch; try: sudo plymouth-set-default-theme -R pix)"
fi
$SUDO rm -rf "$THEMES/desk"
echo "Done. The original splash comes back after the next restart."
