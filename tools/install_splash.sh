#!/bin/sh
# Replaces the Raspberry Pi boot splash with the project's splash picture
# (assets/splash.png). Run it once, on the Pi:
#
#     sh ~/desk/tools/install_splash.sh [--turn ccw|cw] [--image FILE]
#
# Restart afterwards to see it:   sudo reboot
#
# --turn  The 5 inch touch display is a tall panel that the desktop turns sideways
#         only after boot, so the splash has to be turned for it. The default (ccw)
#         is a guess at your mounting. If the picture is upside down or on its side
#         on the touch display, run this again with --turn cw.
# --image A different picture to use.
#
# Undo it with:  sh ~/desk/tools/uninstall_splash.sh
#
# Run it as your normal user, not with sudo; it asks for your password where needed.
# For testing: DESK_SPLASH_DRY_RUN=1 DESK_SPLASH_PREFIX=/some/folder works on a copy
# of the files in that folder, with no sudo and no rebuild.

set -e

DRY="${DESK_SPLASH_DRY_RUN:-}"
PREFIX="${DESK_SPLASH_PREFIX:-}"
if [ -z "$DRY" ] && [ "$(id -u)" -eq 0 ]; then
    echo "Run this as your normal user, without sudo." >&2
    exit 1
fi

DESK="$(cd "$(dirname "$0")/.." && pwd)"
TURN=ccw
IMAGE="$DESK/assets/splash.png"
while [ $# -gt 0 ]; do
    case "$1" in
        --turn)  TURN="$2"; shift 2 ;;
        --image) IMAGE="$2"; shift 2 ;;
        *) echo "Unknown option: $1" >&2; exit 1 ;;
    esac
done
case "$TURN" in
    cw|ccw) ;;
    *) echo "--turn must be cw or ccw" >&2; exit 1 ;;
esac
[ -f "$IMAGE" ] || { echo "Picture not found: $IMAGE" >&2; exit 1; }
python3 -c "import PIL" 2> /dev/null || { echo "This needs Pillow: sudo apt install python3-pil" >&2; exit 1; }

SUDO=sudo
[ -n "$DRY" ] && SUDO=""
THEMES="$PREFIX/usr/share/plymouth/themes"
BOOT="$PREFIX/boot/firmware"
[ -d "$BOOT" ] || BOOT="$PREFIX/boot"

if [ -z "$DRY" ] && ! command -v plymouth-set-default-theme > /dev/null 2>&1; then
    echo "Plymouth (the boot splash program) is not installed." >&2
    echo "Run:  sudo apt install plymouth plymouth-themes   and then try again." >&2
    exit 1
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
python3 "$DESK/tools/make_splash.py" --image "$IMAGE" --turn "$TURN" --out "$STAGE/desk"

# Remember which splash theme is in use now, so uninstall can put it back.
PREVIOUS=pix
if [ -f "$THEMES/desk/previous-theme" ]; then
    PREVIOUS="$(cat "$THEMES/desk/previous-theme")"
elif [ -z "$DRY" ]; then
    CURRENT="$(plymouth-set-default-theme 2> /dev/null || true)"
    if [ -n "$CURRENT" ] && [ "$CURRENT" != "desk" ]; then PREVIOUS="$CURRENT"; fi
fi
echo "$PREVIOUS" > "$STAGE/desk/previous-theme"

$SUDO mkdir -p "$THEMES"
$SUDO rm -rf "$THEMES/desk"
$SUDO cp -r "$STAGE/desk" "$THEMES/desk"
echo "Installed the splash theme."

$SUDO python3 "$DESK/tools/splash_boot_config.py" apply --boot-dir "$BOOT"

if [ -z "$DRY" ]; then
    echo "Rebuilding the boot image (this takes a minute)..."
    sudo plymouth-set-default-theme -R desk
fi

echo
echo "Done. Restart to see it:   sudo reboot"
echo "If it is upside down on the touch display:   sh $DESK/tools/install_splash.sh --turn cw"
echo "To go back to the original:   sh $DESK/tools/uninstall_splash.sh"
