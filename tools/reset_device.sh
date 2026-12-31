#!/bin/sh
# Clears this device's personal data, ready to hand it to someone else. Run it on
# the Pi, as the normal user:
#
#     sh ~/desk/tools/reset_device.sh          asks about each kind of data
#     sh ~/desk/tools/reset_device.sh --yes    clears all of it without asking
#
# It clears only what the desk apps keep. Wi-Fi networks, the login password, the
# device's name, and SSH keys are left alone; it lists how to change those at the
# end. DESK_RESET_NO_SYSTEM=1 skips restarting the receiver and launcher (for
# testing), and DESK_STATE_DIR / DESK_NOTES_DIR / DESK_PICTURES_DIR are honored.

DESK="$(cd "$(dirname "$0")/.." && pwd)"
STATE="${DESK_STATE_DIR:-$DESK/state}"
NOTES="${DESK_NOTES_DIR:-$DESK/notes}"
PICTURES="${DESK_PICTURES_DIR:-$DESK/pictures}"
ALL=""
[ "$1" = "--yes" ] && ALL=1

ask() {
    if [ -n "$ALL" ]; then
        echo "$1 yes"
        return 0
    fi
    printf "%s [y/N] " "$1"
    read -r answer || answer=""
    case "$answer" in
        y|Y|yes|YES|Yes) return 0 ;;
        *) return 1 ;;
    esac
}

empty_folder() {
    if [ -d "$1" ]; then
        find "$1" -mindepth 1 -delete
    fi
}

echo "Reset the desk device's data ($DESK)"
echo

new_password=""
if ask "Claude: forget the sessions and plan usage, and make a new password (every connected computer is disconnected)?"; then
    rm -f "$STATE/status.json" "$STATE/usage.json" "$STATE/permissions.json" "$STATE/token.txt"
    new_password=1
fi
if ask "Delete all voice notes ($NOTES)?"; then
    empty_folder "$NOTES"
fi
if ask "Delete all photos ($PICTURES)?"; then
    empty_folder "$PICTURES"
fi
if ask "Reset settings and app data (brightness, dark mode, clock, world cities, timers, icon order, high score)?"; then
    rm -f "$STATE/settings.json" "$STATE/clock.json" "$STATE/asteroids.json"
fi

if [ -z "$DESK_RESET_NO_SYSTEM" ]; then
    if [ -n "$new_password" ]; then
        echo "Restarting the status receiver, so it makes the new password..."
        sudo systemctl restart desk-status || echo "(could not restart it: run  sudo systemctl restart desk-status)"
    fi
    if pgrep -f launcher.py > /dev/null 2>&1; then
        echo "Restarting the launcher..."
        pkill -f "$DESK/apps/" 2> /dev/null
        pkill -9 -f launcher.py 2> /dev/null     # -9: the wrapper sees a crash and starts it again
    fi
fi

echo
echo "Done. Not changed by this script, if you want to change them too:"
echo "  Wi-Fi networks    Settings > Network > Saved networks (forget the ones that are yours)"
echo "  Login password    passwd"
echo "  Device name       sudo raspi-config nonint do_hostname <new-name>   then  sudo reboot"
echo "  SSH keys          ~/.ssh/authorized_keys"
echo "  Your computer     to disconnect it:  curl -s http://$(hostname).local:8765/connect.py | python3 - --remove"
