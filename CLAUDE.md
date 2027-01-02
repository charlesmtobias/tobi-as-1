# CLAUDE.md

This repo runs on a small desk device built around a Raspberry Pi. It is meant
to be a blank slate: a status display and notes tool out of the box, which its
owner extends with his own apps (games, tools, whatever he wants). When asked to
add a feature, build it as an app (see "Apps" below) rather than changing the
core files.

## Hardware (what is physically installed)

The case is closed and will not be opened, so this is everything the device has.
Do not propose features that need hardware that is not listed here.

- **Computer:** Raspberry Pi 4 Model B, 4GB RAM (about 3.7 GiB usable),
  Raspberry Pi OS 64-bit. Keep apps light and avoid heavy dependencies.
- **Screen:** official Raspberry Pi 5" Touch Display 2, capacitive multi-touch.
  Native resolution is 720x1280 (portrait), used in landscape (1280x720), so
  the OS display rotation is set to match. The screen is small and dense: use
  large fonts and big touch targets.
- **Audio:** audio HAT (WM8960 codec) with two built-in microphones and a small
  speaker. The speaker is small and quiet: good for chimes and short sounds,
  not music.
- **Controls:** a 5-way switch on the left (UP, DOWN, LEFT, RIGHT, and the
  center press, SELECT), a yellow button in the middle (YELLOW), and a green and a
  red button side by side on the right (GREEN, RED), plus the touchscreen. The
  SET and RST buttons on the switch module are not wired.

## What each control does

Every control has one job, and it means the same in every app. Keep new apps to
this, so the device stays easy to use:

| Control  | Job |
|----------|-----|
| Joystick | move (menus, lists, the ship in a game) |
| SELECT   | the joystick's center. A tap selects (reported when it is let go); `ui.run` hands it to apps as `"GREEN"`. Held 0.8 s it is `"EDIT"`: open the settings for what is on screen, if it has any. A press made while a direction is pushed is dropped (`clean_select`) |
| GREEN    | the main action (start, play, fire); also OK in menus, like SELECT |
| RED      | back, or the second action (cancel, close, delete, lap / reset), reported when let go. Held 1 s it goes home |
| YELLOW   | the Claude button: a tap (under 0.4 s) opens the Claude app from anywhere; held, it is talk (voice input). Apps may not give it other jobs |
| Touch    | tap to choose (it acts when the finger lifts), swipe to page; hold a finger still for 0.8 s to edit, the same as holding SELECT; swipe down from the top edge for the quick panel (volume, brightness, Wi-Fi) |

The code and the on-screen hints use these names (`"GREEN"`, `"RED"`,
`"YELLOW"`, `"SELECT"`, `"EDIT"`, `"UP"`, ...). Settings opened by EDIT close with
RED, the usual back button. The holds (SELECT to edit, RED for home) and YELLOW's
tap are not explained on screen: they work the same everywhere, so they belong in
the manual, not in hints. Games get SELECT as its own name and usually ignore it:
the center is easy to click while steering, so GREEN is the fire button. Only
GREEN may confirm something risky (the Claude app's Allow), never SELECT.
- **Cooling:** heatsink and a small fan, powered directly from the header (no
  software control).
- **Not installed:** no keyboard, no IR, no LEDs, no sensors, no camera. Text
  entry means an on-screen keyboard or voice.

## Wiring

All inputs connect between a GPIO pin and ground, with the Pi's internal
pull-ups enabled. Pin numbers are BCM (GPIO) numbers.

| Control | GPIO | Physical pin |
|---------|------|--------------|
| UP      | 5    | 29 |
| DOWN    | 6    | 31 |
| LEFT    | 13   | 33 |
| RIGHT   | 23   | 16 |
| SELECT  | 24   | 18 |
| GREEN   | 16   | 36 |
| RED     | 12   | 32 |
| YELLOW  | 22   | 15 |

Other connections, none of which are available to apps:

- Display power: header pins 2, 4, and 6 (5V and ground).
- Fan: 3.3V on pin 1, ground on pin 9.
- Audio HAT: uses GPIO 2, 3 (I2C) and 18, 19, 20, 21 (I2S). **Never use these
  for anything else.** Free GPIO pins for any future wiring: 4, 7, 8, 9, 10, 11,
  14, 15, 17, 25, 27.
- **GPIO26 (physical pin 37) is damaged. Never use it.**

## Rules

1. **All hardware access goes through `hardware.py`.** Import `Controls`,
   `PINS`, `open_screen`, `play_wav`, `start_recording`, and so on from it.
   Never hardcode a GPIO number or open a pin directly in an app. If a pin has
   to change, edit `hardware.py` and nothing else.
2. **Never use the reserved audio pins** (2, 3, 18, 19, 20, 21).
3. **Do not edit `/boot/firmware/config.txt`, audio config, or display
   rotation** without asking first, and tell the owner what you changed. A bad
   edit can make the device hard to recover.
4. **Create one `Controls()` per process.** Only one process can hold the
   buttons at a time. The launcher releases them while an app runs, so an app
   should create its own `Controls()` at startup and call `close()` on exit.
5. **Do not remove the way home.** Holding RED for a second (`HOME_HOLD_SECONDS`)
   ends the running app and returns to the launcher. It lives in `Controls`, on
   the polling thread, so it works even if an app's loop has frozen; a RED that
   was held is never reported as RED, so it cannot also mean "back". The launcher
   passes `home=False` and gets `"HOME"` instead. A tap of YELLOW likewise ends the
   app with `OPEN_CLAUDE_EXIT`, and the launcher opens the Claude app. An app that
   must tidy up first (Notes stops a recording) passes `claude=False`, gets
   `"CLAUDE"`, and calls `hardware.leave_for_claude()` itself. Holding the
   joystick's center for 0.8 seconds (`EDIT_HOLD_SECONDS`) is `"EDIT"`: an app with
   settings opens them; one without ignores it.
6. **Let errors surface.** It is fine for an app to crash: the launcher shows the
   last line of the error and returns to the menu. Do not silently swallow
   exceptions.
7. **Keep apps self-contained.** One folder per app under `apps/`, with its own
   assets. Do not modify another app to add a feature to yours.
8. **Test controls with `python3 hardware.py`** (add `--once` to exit after the
   first press) before debugging an app. If nothing prints when a button is
   pressed, the problem is wiring, not the app.
9. **Never read buttons with gpiozero callbacks** (`Button`, `when_pressed`, and
   so on) anywhere. `Controls` polls the pins on purpose. gpiozero's callbacks
   run on one shared thread that dies for good if a late event arrives while
   pins are being released, and after that no button works in that process.
   Use `Controls.get_events()`, `is_down()`, or `on()` instead.

## Apps

```
hardware.py         hardware layer: pins, controls, screen, audio
launcher.py         the home screen the device boots into: a grid of app icons
theme.py            the shared light, Apple-style look (colors, fonts, cards, icons)
ui.py               shared main loop, key map, tap hit-testing, rows, buttons, switches
apps/<name>/app.py  one folder per app; run as its own process
apps/hello/         a minimal example to copy; also a button, touch, speaker, and mic check
apps/status/        the Claude status display
apps/settings/      device info, brightness, time and clock, restart and shut down
apps/clock/         stopwatch, timer, pomodoro, world clock
apps/picture_frame/ photo slideshow or a single full-screen photo
apps/notes/         voice memos: hold YELLOW to record, GREEN to play, RED to delete
pictures/           the photos the Picture Frame shows (not in git)
notes/              the voice memos Notes records (not in git)
status_server.py    background receiver for status messages (see below)
timekeeping.py      shared clock settings, time formats, timers, alarms
osk.py              on-screen keyboard for touch, joystick, and a real keyboard
quickpanel.py       the swipe-down panel in every app: volume, brightness, Wi-Fi
wifi.py             find, join, and forget Wi-Fi networks (NetworkManager)
tools/              claude_status_hook.py and connect_computer.py run on the owner's
                    computer; the *_boot.sh, start_launcher.sh, and reset_device.sh
                    scripts run on this device
MANUAL.md           the owner's guide: controls, apps, connecting a computer. Keep it
                    in step when controls or apps change
state/              runtime data (status, password); not in git
tests/              the pytest suite (see "Tests" below)
```

To add an app: make `apps/<name>/app.py` and put `NAME = "Label"` near the top
of it (this is the text in the menu). The launcher finds it on its next start,
and again each time an app exits. Apps are started with the project folder on
`PYTHONPATH`, so `import hardware` works from inside an app.

A typical app:

```python
NAME = "My App"

import pygame
import hardware

def main():
    screen = hardware.open_screen("My App")   # full screen on the device
    controls = hardware.Controls()            # hold RED for home, tap YELLOW for Claude: built in
    clock = pygame.time.Clock()
    while True:
        for name in controls.get_events():    # "UP", "SELECT", "GREEN", "RED", "EDIT", ...
            ...
        if controls.is_down("GREEN"):         # held state
            ...
        for event in pygame.event.get():      # touch arrives as mouse clicks
            ...
        # draw, then:
        pygame.display.flip()
        clock.tick(30)

if __name__ == "__main__":
    main()
```

To use pygame key events instead, call `hardware.post_pygame_events(controls)`
once per frame before `pygame.event.get()`. UP/DOWN/LEFT/RIGHT map to the arrow
keys, SELECT to ENTER, GREEN to SPACE, RED to LEFT CTRL, YELLOW to T, EDIT to E,
and HOME and CLAUDE (which only the launcher receives) to the Home key and C.

Voice input (push-to-talk):

```python
from hardware import start_recording, stop_recording
proc = start_recording("/tmp/note.wav")   # when YELLOW is pressed
...
stop_recording(proc)                      # when YELLOW is released
```

Pass `max_seconds` to `start_recording` (Notes uses 300): arecord then stops by
itself, so a recording cannot run on after the app is ended by holding RED,
which skips the app's clean-up.

## Notes

`apps/notes/app.py` records voice memos as WAV files in `notes/` (override with
`DESK_NOTES_DIR`), named `note-YYYYMMDD-HHMMSS.wav`. Hold YELLOW to record (a
live level shows it hearing you; under 0.6 seconds is discarded as a slip; five
minutes at most). UP / DOWN choose a note, GREEN plays or stops it, RED stops
playing or asks to delete it (GREEN deletes, RED cancels). Touch: tap a note to
play it, tap Delete on the chosen one, and tap the record bar to start and stop. A
minute of recording is about 4 MB (16 kHz, 2 channels, uncompressed). Not built
yet: turning the speech into text, and syncing notes to the owner's computer.

## Look and feel

The device uses an Apple-style theme with a light and a dark mode, defined once
in `theme.py`. The launcher, Settings, Clock, Claude, Notes, and Hello all use it. The
owner picks the mode in Settings > Display (saved as `dark_mode` in
`state/settings.json`). New utility apps should use the theme too:

```python
import theme
screen.blit(theme.background(screen.get_size()), (0, 0))   # soft light gradient
theme.card(screen, rect)                                    # white rounded card
font = theme.font(36, bold=True)                            # clean system font
# colors: theme.TEXT, theme.DIM, theme.ACCENT, theme.GREEN, theme.ORANGE, ...
```

Always write `theme.TEXT`, `theme.CARD`, and so on at the moment you draw. Never
copy theme colors into your own module-level constants: the neutral colors change
with the mode, and a copy would stay stuck in the old mode. An app reads the mode
when it starts. Only the launcher and Settings switch live, by calling
`theme.reload()`. The bright colors (`theme.ACCENT`, `GREEN`, `ORANGE`, ...) are
the same in both modes. To test a mode, run with `DESK_THEME=dark` or
`DESK_THEME=light`.

`ui.py` has the pieces the utility apps share, so a new app need not copy them:
`ui.run(..., screen=screen)` (the per-frame loop: buttons, events, draw, the quick panel, flip), `ui.NAV_KEYS`
(arrows, SPACE / ENTER as GREEN, BACKSPACE / LEFT CTRL as RED, E as EDIT),
`ui.Touch` (tells a tap, reported when the finger lifts, from a held finger, which
should open the same settings as EDIT), `ui.hit(taps, pos)` for touch, and `ui.row`, `ui.pill_button`, `ui.switch`, `ui.progress_bar`, `ui.shade`
for drawing in the theme. Hello deliberately keeps a plain loop, as the example.

Games and full-screen visuals may use their own style (Asteroids is black with
white vector lines on purpose). Keep text large and touch targets big.

The launcher shows each app as a rounded icon with its name underneath. An app
chooses its icon with two optional lines near the top of its `app.py`:

```python
NAME = "My Game"
ICON = "game"              # claude, globe, settings, asteroids, clock, notes, photos, game
ICON_COLOR = "#FF9500"     # optional
ORDER = 7                  # optional: its place on the home screen
```

Apps with an `ORDER` come first, lowest number first (Hello World 1, Claude 2,
Asteroids 3, Picture Frame 4, Clock 5, Settings 6, Notes 7); apps without one follow,
sorted by name. The owner can rearrange the icons on the device, which saves
`app_order` (a list of folder names) in `state/settings.json`; that order wins over
`ORDER`, and apps not in it (new ones) follow at the end. Icons are flat: one tile
color and a white symbol.

With no `ICON`, the app gets a colored tile with the first letter of its name,
and a color is chosen for it automatically. Icons are drawn in code by default.
To add a new built-in symbol, add it to `draw_glyph()` in `theme.py`.

An app can use its own picture instead: put a file named `icon.png` in the
app's folder (`apps/my_game/icon.png`). It replaces the drawn icon. Use a
square picture of at least 300 x 300 pixels. A wide or tall picture is cropped
to fill the rounded tile, a transparent picture shows the app's color behind
it, and the launcher rounds the corners itself. A file over 10 MB, or one that
is not a readable picture, is ignored and the drawn icon is used.

In the launcher the joystick moves between icons, GREEN opens one, and tapping
an icon opens it. Holding the joystick's center (or a finger on an icon) picks the icon up to
rearrange: it rises and bobs, the joystick moves it, a tap on another icon moves it
there, and GREEN or RED puts it down and saves the order. Nothing opens meanwhile. The top right shows the current
Claude status.

## Developing on a laptop

`DESK_WINDOWED=1 python3 launcher.py` runs the launcher in a window, and the same
variable works for any single app. With no GPIO available, `Controls` stays
silent, so use the keyboard: arrow keys, SPACE or ENTER to open or act, ESC to
quit the launcher or an app.

## Claude status feature

Shows what Claude Code is doing on the owner's computer. Three parts:

```
tools/claude_status_hook.py   runs on the OWNER'S COMPUTER, called by Claude Code hooks
status_server.py              runs on this device, receives the messages
apps/status/app.py            the Status app: status color (a grid of tiles for several
                              sessions) + chime, plan usage, allow / deny
```

- The hook script sends `{"session", "project", "state"}` to the receiver with
  an HTTP POST to `/event` on port 8765. State is `idle`, `working`,
  `needs_you`, `done`, or `ended`. The `X-Desk-Token` header must match the
  password in `state/token.txt`.
- The receiver keeps the latest state of each session in `state/status.json`.
  Apps read it with `status_server.read_sessions()`. Do not write that file
  from an app; go through the receiver.
- `tools/claude-hooks-example.json` maps Claude Code events to states
  (UserPromptSubmit and PostToolUse to working, PermissionRequest (as
  `permission`, below) and StopFailure to needs_you, Stop to done, SessionEnd to
  ended). The Notification
  event is deliberately not used: Claude Code also sends it as an idle reminder,
  which made the screen turn orange when nothing needed attention. It goes into
  `~/.claude/settings.json` on the owner's computer, and the script reads its
  device address and password from `~/.desk_status.json` there.
- The hook script is built never to slow Claude Code down: it prints nothing,
  always exits 0, gives up after about a second, and backs off for a minute
  when the device is unreachable. Keep it that way. The one exception is a
  permission request, which waits for the device's answer (see below).
- Sessions that go silent expire on their own (`EXPIRY_SECONDS` in
  `status_server.py`), so a closed or crashed Claude Code window cannot leave a
  stale status on the screen. Apps should read sessions with
  `read_active_sessions()`, not `read_sessions()`.
- **Allow or deny from the device.** Run as the PermissionRequest hook
  (`claude_status_hook.py permission`), the script marks the session needs_you and
  opens a request on the receiver (POST `/permission`), which the Claude app shows
  as a card: GREEN or the Allow button allows, RED or Deny denies. The script
  polls (GET `/permission/<id>`) for up to `approve_seconds` (in
  `~/.desk_status.json`, default 30, 0 turns it off) and prints Claude Code's
  allow / deny decision. With no answer, or an unreachable device, it prints
  nothing and the computer's usual prompt decides. Answering on the computer
  moves the session on (PostToolUse sends working), which withdraws the request.
  Only the device itself (127.0.0.1) can answer: the app posts to
  `/permission/<id>/answer` through `status_server.answer_permission()`, and reads
  open requests with `read_permissions()`. A deny rule in Claude Code still
  cannot be overridden by the device. The hook's `timeout` in the example settings
  (120 s) must stay above `approve_seconds`.
- **Connecting a computer (pairing).** Hold the joystick's center in the Claude app for its
  *Connect a computer* page (`apps/status/connect_page.py`): a 6-digit code and one
  command to type on the computer, `curl -s http://<name>.local:8765/connect.py |
  python3 - <code>`. The receiver serves `tools/connect_computer.py` with its own
  address filled in (from the request's Host header); that script trades the code
  for the password (POST `/pair`), downloads the hook script, writes
  `~/.desk_status.json`, and merges the hooks and status line into
  `~/.claude/settings.json` (backup beside it, the owner's own status line kept as
  `statusline_command`). `--remove` undoes it. A code works once for ten minutes;
  five wrong codes lock pairing until a new code. Starting a code, reading its
  state, and making a new password ("Disconnect all computers") are device-only
  (127.0.0.1): `status_server.start_pairing_code()`, `pairing_info()`,
  `disconnect_all_computers()`. `connect_computer.py` must stay plain ASCII
  (Windows PowerShell pipes ASCII), and its `HOOKS` must match
  `claude-hooks-example.json` (a test checks).
- **Plan usage.** The same script, run as Claude Code's status line
  (`claude_status_hook.py statusline`, in the example settings), sends the 5-hour
  and weekly limits (used percentage and reset time) as a POST to `/usage`, and
  shows them in Claude Code as "5h 23% | week 41%". It sends only when the figures
  change, or every five minutes. The receiver keeps them in `state/usage.json`;
  apps read them with `status_server.read_usage()`. Claude Code only reports these
  for Pro, Max, and Ultra plans, so other accounts show "No plan usage yet". Only
  the terminal runs the status line (not the desktop app), so the figures can be
  old: past half an hour (`STALE_SECONDS`) the Claude app greys them and says
  "as of 2 h ago". An
  owner's own status line keeps working: put its command in `~/.desk_status.json`
  as `"statusline_command"`.
- The receiver runs at boot as the `desk-status` service (set up by
  `tools/install_boot.sh`). To run it by hand instead: `python3 status_server.py`.
- Preview the Status screen without any hooks:
  `DESK_STATUS_DEMO=1 python3 apps/status/app.py` (cycles through the states).
- Claude Code sessions that run in the cloud do not read the owner's local
  settings, so they will not report status.

## Settings app

The app is split over a few files in `apps/settings/`: `app.py` (moving between
pages, input, `main()`), `settings_pages.py` (Display, Time, Power, info pages),
`settings_wifi.py` (Network and Wi-Fi), `settings_system.py` (reading device info),
and `settings_device.py` (brightness, power, time zone).

`apps/settings/app.py` shows the Wi-Fi name and signal, IP address, the SSH
command to log in, the status receiver's host, port, and password, system
health (temperature, memory, disk, uptime, under-voltage check), and has
brightness and restart or shut down.

- Brightness is written to `/sys/class/backlight/*/brightness`, never below
  10%, and saved in `state/settings.json`. The launcher re-applies the saved
  value each time it starts, since the screen resets to full brightness at boot.
- Writing the backlight needs permission. If the Display page says "No
  permission to change brightness", the fix is a udev rule that makes the file
  writable by the `video` group. Ask the owner before adding it.
- Restart and shut down run `systemctl reboot` and `systemctl poweroff`, with a
  confirmation step that defaults to Cancel.
- Test mode: `DESK_SETTINGS_DRY_RUN=1` simulates brightness and only prints what
  restart and shut down would do. Use it when developing on a laptop.
- The Time & clock page switches between a 12 and 24-hour clock and changes the
  device's time zone from a short list (`timekeeping.ZONES`). The time zone is
  changed with `sudo -n timedatectl set-timezone`, which only works when the
  user has passwordless sudo (the Raspberry Pi OS default). If it says it needs
  admin rights, run `sudo timedatectl set-timezone <Zone>` over SSH instead.
- **Wi-Fi.** Network > Join a Wi-Fi network scans (in the background), lists nearby
  networks with signal bars and a lock for secured ones, and joins one. A secured
  network asks for its password on the on-screen keyboard (8+ characters, hidden
  until Show is pressed). A saved network rejoins with its stored password, and
  "Other network..." handles hidden networks. A join that fails removes the
  half-made entry and returns to the previous network, then reports which network
  the device is on. A wrong password offers Try again. A new password for a saved
  network is tried with the old entry set aside (renamed, not joining by itself),
  which is put back if the new one fails. Network > Saved networks
  forgets remembered networks (asks first, defaulting to Cancel). All of this goes
  through `wifi.py`, which uses `nmcli`, retrying with `sudo -n` if it is not allowed.
  Joining a network can drop an SSH session that runs over Wi-Fi.
- Test Wi-Fi without a Pi: `DESK_SETTINGS_DRY_RUN=1` (or `DESK_WIFI_FAKE=1`) swaps in
  pretend networks; any password starting with "wrong" is rejected.
- Display & sound also has the speaker volume (saved as `volume`), the same as
  the quick panel. `DESK_SETTINGS_PAGE=<page>` opens Settings on a page (the quick
  panel's Wi-Fi button uses `network`).

## Picture Frame

`apps/picture_frame/app.py` shows photos from the `pictures/` folder (the project
folder, including sub-folders; override with `DESK_PICTURES_DIR`). JPG, PNG, BMP,
GIF, and WebP work. iPhone HEIC does not (it counts them and tells the owner to
export JPEGs). The folder is rescanned every minute, so photos copied in appear on
their own. Copy photos over with, for example,
`scp *.jpg user@host.local:desk/pictures/`.

- Controls: LEFT / RIGHT previous and next, GREEN pause or resume, hold the joystick's center for
  the settings, DOWN show or hide the on-screen controls, RED hide them. Touch: swipe
  for previous and next, tap for the controls, hold a finger for the settings. A paused frame is a lasting single full-screen photo: it reopens paused
  on the same picture.
- Settings (saved as `frame` in `state/settings.json`): how often to change, shuffle
  or in order, fit the whole photo or fill the screen, fade, and a clock on the photo.
- Photos are prepared on a background thread, one ahead, at screen size. With
  Pillow (`python3-pil`) JPEGs decode at reduced size, the camera's rotation is
  honored, and portrait photos get blurred sides instead of black bars. Without it
  everything still works but phone photos can appear sideways.
- An unreadable photo is skipped and remembered until the file changes.
- Not built: albums, a way to choose a photo from a grid, uploading from a phone
  browser, or starting the frame automatically after the screen sits idle.

## Quick panel (volume, brightness, Wi-Fi)

A swipe down from the very top edge of the screen opens `quickpanel.py`'s panel in
any app: volume and brightness sliders and the Wi-Fi network, with a Wi-Fi
settings button. While it is open it takes every press and touch (a game pauses):
UP / DOWN choose a row, LEFT / RIGHT change it (a tick plays at the new volume),
GREEN on Wi-Fi opens Settings > Network, and RED, a swipe up, or a tap below it
closes it. Apps get it by passing `screen=screen` to `ui.run()`; the launcher,
Asteroids, and Hello add it to their own loops (see the module's docstring). Never
call `pygame.display.get_surface()` for it: on the Pi's SDL that swaps the window's
surface, and the app's own `screen` then fails every blit ("Surfaces must not be
locked during blit"). The
Wi-Fi button replaces the app's process with Settings on the Network page, so
closing Settings returns home.

Volume and brightness live in `hardware.py` (`read_volume`, `write_volume`,
`read_brightness`, `write_brightness`, 0 to 1). Volume is the HAT's `Speaker`
control on card `wm8960soundcard`, set with `amixer` (`MIXER_CARD`,
`MIXER_CONTROL`). Both are saved in `state/settings.json`, and the launcher
re-applies them each time it starts. `DESK_SETTINGS_DRY_RUN=1` only pretends.

## On-screen keyboard

`osk.py` is a reusable text-entry screen. Apps that need text (a note, a name) should
use it, not write their own:

```python
import osk
kb = osk.Keyboard("Note title", prompt="Optional hint", secret=False, min_len=0, max_len=63)
# every frame:  kb.draw(screen)
# input:        kb.act("UP"|"DOWN"|"LEFT"|"RIGHT"|"GREEN"|"RED"),  kb.tap(pos),  kb.key(pygame_keydown_event)
# when finished: kb.result == ("done", text) or ("cancel", None)   (None while typing)
```

On the joystick, GREEN types the highlighted key and RED is backspace. Shift is
one letter, twice is caps lock, and "?123" switches to symbols. `secret=True` shows
stars until Show is pressed.

## Clock app and timers

`apps/clock/app.py` has four tabs: Clock, Stopwatch, Timer, and Pomodoro, and always
opens on Clock (unless a timer is ringing, which jumps to its tab). LEFT / RIGHT
change tabs. The Clock tab is a desk clock with four designs: analog (with a second
hand), digital (smaller seconds, and the date), the world clocks as analog faces,
and the world clocks as digital cards. UP / DOWN, GREEN, or a tap switch between
them. Holding the joystick's center (or a finger) opens its settings: the cities, 24-hour time (the
same setting as in Settings), seconds, and the date; RED closes them. The design
and these choices are saved in `state/clock.json` (`face`, `seconds`, `date`,
`world`). On the other tabs GREEN is the main action (start, stop, pause, dismiss),
RED the secondary one (lap, reset, skip). Everything also has an on-screen button.
The pomodoro runs 25 minutes of focus, a 5 minute break, and a 15 minute break
after every fourth focus session (`POMO_LENGTHS` in `timekeeping.py`).

All of the clock logic is in `timekeeping.py`, shared by the launcher, the Clock
app, and Settings. Reuse it instead of writing new timer code:

```python
import timekeeping as tk
tk.format_time(tk.now_local())          # "9:41 PM" or "21:41", honoring the setting
tk.use_24h()                            # the 12 / 24-hour setting
tk.get_setting("x", default); tk.set_setting("x", value)   # state/settings.json
clock = tk.load_clock(); tk.save_clock(clock)              # state/clock.json
```

The stopwatch and the countdowns are saved as absolute wall-clock times in
`state/clock.json`, so they keep running while another app is open. The home
screen shows what is running as a small pill and rings when a timer finishes
(with `tk.play_alarm()`). Limit: an alarm that goes off while a different app
is open waits, and rings when the owner returns to the home screen. Tapping the
time at the top of the home screen opens the Clock app.

## Starting at boot

The device is meant to boot straight into the launcher, with no desktop visible.

- `tools/install_boot.sh` (run once on the Pi, as the normal user) edits the
  desktop session's autostart (`~/.config/labwc/autostart`) so it runs
  `tools/start_launcher.sh` instead of the panel and desktop background, adds a
  systemd service (`desk-status.service`) that keeps `status_server.py` running,
  and makes sure desktop auto-login is on and screen blanking is off.
- Raspberry Pi OS runs the system's labwc autostart as well as the user's, and
  the system one starts the desktop's wallpaper (`pcmanfm-pi`) and taskbar
  (`wf-panel-pi`) under `lwrespawn`. So `start_launcher.sh` closes them (their
  respawners too) for its first ten seconds, or they show for a moment at boot.
- labwc shows its mouse pointer in the middle of the screen at boot until the
  screen is first touched, so `install_boot.sh` also installs an empty cursor
  theme (`tools/make_invisible_cursor.py`, into `~/.icons/desk-invisible`) and sets
  `XCURSOR_THEME=desk-invisible` in `~/.config/labwc/environment`. A USB mouse
  still works, without a visible pointer. `uninstall_boot.sh` removes both.
- `tools/start_launcher.sh` restarts the launcher if it crashes. If the launcher
  exits normally (ESC on a keyboard) or keeps crashing right after starting, it
  brings the regular desktop back, so there is always a way in. The launcher's
  output goes to `state/launcher.log`.
- `tools/uninstall_boot.sh` puts everything back to the normal desktop.
- `tools/reset_device.sh` clears the owner's data before the device is passed on:
  Claude sessions, usage and password; notes; photos; settings and app data. It asks
  about each (`--yes` for all), restarts the receiver and launcher, and lists what it
  leaves alone (Wi-Fi, login password, device name, SSH keys).
- Over SSH the receiver can be controlled with `sudo systemctl status|restart
  desk-status`. Restart the launcher with `pkill -9 -f launcher.py` (close any
  open app first): the wrapper sees a crash and starts it again. A plain `pkill`
  does not work: SDL turns it into a normal quit, so the desktop comes back instead.
- The launcher re-applies the saved brightness each time it starts, because the
  screen resets to full brightness at boot.
- Switching apps is seamless: the launcher keeps its own window up behind an app
  (the app's window opens on top and covers it), so the desktop is never seen, and a
  small spinner shows on the icon while the app loads. If that ever misbehaves
  (for example the launcher appears on top of an app), `DESK_RELEASE_SCREEN=1` in
  the launcher's environment goes back to closing its window while an app runs.
- Two SDL details keep that working, so do not undo them. The launcher sets
  `SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS=0`, because SDL otherwise minimizes the
  launcher as soon as the app's window takes focus, and it is gone when the app
  closes. And a tap opens an app when the finger lifts, not when it touches: if
  the lift reached the app's window instead, the launcher's SDL would keep waiting
  for that finger and ignore all touches after it.
- After returning from an app the launcher ignores presses for half a second, and
  `Controls` does not report a button that was already held when it started. Together
  these stop the RED hold that left an app from doing anything in the launcher. A
  tap of YELLOW that left an app opens the Claude app at once, with no stop at home.
- When changing the launcher, test it with `DESK_WINDOWED=1 python3 launcher.py`
  first. A launcher that crashes at boot falls back to the desktop after a few
  tries, so a mistake will not lock anyone out.

## Tests

`python3 -m pytest` runs the suite headless on any computer (SDL's dummy driver,
`DESK_WINDOWED`, `DESK_SETTINGS_DRY_RUN`, and a temporary `DESK_STATE_DIR`). It
covers the shared modules, hardware `Controls` with a pretend GPIO, each app's
logic and main loop, and starts every app as its own process. Run it before and
after any change.

`tests/test_screens.py` compares every screen pixel for pixel (by hash) with
recorded pictures, so a refactor that changes what is drawn fails. The pictures
are kept per pygame, SDL, and SDL_ttf version and platform (the Pi draws text
slightly differently from a laptop with the same pygame); on a new machine they are
skipped until
recorded with `DESK_UPDATE_GOLDEN=1 python3 -m pytest tests/test_screens.py` on a
known-good commit. `DESK_SAVE_SCREENS=<folder>` saves them all as PNGs to look at.

## Planned (not yet written)

1. **Notes:** turn voice memos into text (offline, with a small model to suit the
   SD card), and sync them to the owner's main computer.

## Known unknowns (update this file when verified)

- [x] The audio card for playback. `aplay -l` shows the HAT as card 1,
      `wm8960soundcard` (the volume uses it by name). `AUDIO_CARD` stays None:
      the system default already plays through the HAT's speaker (verified with
      the quick panel's volume tick). Hello's Test speaker and Test mic buttons
      show whether playing and recording work (a failure shows in red).
- [ ] Whether the microphones need 2-channel recording (`RECORD_CHANNELS` in
      `hardware.py`). Recording works (Notes, Hello), but it is quiet. The
      mic gain is the driver's default, untouched (`Capture` and the `Input
      Boost Mixer` controls on card `wm8960soundcard`). Tune it before relying on
      speech-to-text, and ask before saving any change to it.
- [ ] Whether the audio HAT has an onboard button, and which GPIO it uses. If it
      collides with a pin in the table above, fix the table.
- [ ] Display rotation: confirm 1280x720 landscape matches the case.
- [ ] Whether the launcher's full-screen mode behaves on the real display (it
      has only been tested headless).
