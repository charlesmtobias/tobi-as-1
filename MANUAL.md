# Your desk device

A little desk computer with a touchscreen, a joystick, and three buttons. Out of
the box it shows what Claude Code is doing on your computer, keeps time, records
voice notes, and shows your photos. It is also a blank slate: you can add your own
apps and games (see "Making it yours" at the end).

The examples below use the device's name, `tobi-as-1`. If it has been renamed,
use the new name: Settings > Claude status setup shows it.

## The controls

Every control does the same job in every app.

| Control | What it does |
|---|---|
| **Joystick** | Move: through menus, lists, or the ship in a game |
| **Joystick press** | Select: open, choose, OK |
| **Joystick press, held for a moment** | Edit or change settings for what's on screen (if it has any) |
| **GREEN** | The main action: start, play, fire. Also OK, like a joystick press |
| **RED** | Back, or the second action: close, cancel, delete, reset |
| **RED, held for a second** | Go back to the home screen, from any app |
| **YELLOW** | The Claude button: tap it to open the Claude app, from anywhere. Hold it to talk (Notes) |
| **Touch** | Tap to choose, swipe to page. Holding a finger still does the same as holding the joystick |
| **Swipe down from the top edge** | Volume, brightness, and Wi-Fi, from any app |

A joystick press made while the stick is being pushed in a direction is ignored,
so bumping the middle while steering doesn't choose anything. In a game the
joystick press does nothing at all; GREEN is the fire button.

## Volume, brightness, and Wi-Fi

Put a finger on the very top edge of the screen and slide it down, in any app or
on the home screen. A panel drops down with sliders for the volume and the
brightness, and the Wi-Fi network you're on. Drag a slider, or use UP / DOWN to
pick a row and LEFT / RIGHT to change it; a soft tick plays at the new volume.
Wi-Fi settings takes you to Settings > Network. RED, a swipe back up, or a tap
below the panel closes it. A game pauses while it's open.

## The home screen

The home screen shows your apps as icons, with the time at the top left and the
Claude status at the top right.

- **Open an app:** move to it and press GREEN, or tap it.
- **Rearrange icons:** hold the joystick's center, or hold a finger on an icon. The icon lifts and
  bobs. Move it with the joystick, or tap where it should go. Press GREEN or RED
  to put it down.
- **Tap the time** to open the Clock.
- A running timer or stopwatch shows as a small pill at the top, and a finished
  timer rings here.

## The apps

**Claude** shows what Claude Code is doing on your computer: blue while it works,
orange when it needs you, green when it's done. With several sessions open, each
gets its own tile. Below that are your plan's 5-hour and weekly limits. When
Claude asks permission to do something, a card appears: GREEN allows it, RED
denies it. (A joystick press never allows anything, so a slip can't run a command
on your computer.) The Chime button turns the sound on and off. Hold the
joystick's center to connect a computer (see the next section).

**Clock** has four tabs (LEFT / RIGHT): Clock, Stopwatch, Timer, and Pomodoro. On
the Clock tab, UP / DOWN switch between an analog clock, a digital clock, and
world clocks; hold the joystick's center to choose cities, 24-hour time, seconds, and the date.
Timers keep running while you use other apps.

**Notes** records voice memos. Hold YELLOW and talk; let go to save. UP / DOWN
choose a note, GREEN plays it, RED deletes it (it asks first). Each note can be up
to five minutes.

**Picture Frame** shows a slideshow of your photos (see "Adding photos"). LEFT /
RIGHT go back and forward, GREEN pauses on one photo, and holding the joystick's center opens its
settings: how often to change, shuffle, fit or fill the screen, fade, and a clock.

**Settings** has Network (Wi-Fi), Claude status setup, Display & sound
(brightness, dark mode, and volume), Time & clock (12 or 24 hours, time zone), System (temperature,
memory, storage), and Power (restart or shut down).

**Asteroids:** LEFT / RIGHT turn, UP thrusts, GREEN fires, RED jumps to
hyperspace, and a tap on the screen pauses.

**Hello World** checks the hardware: it lights up each button as you press it,
shows where you touch, and has buttons to test the speaker and microphones.

## Connecting your computer to Claude

The Claude app shows what Claude Code is doing on a computer once that computer
is connected. You need:

- Claude Code on the computer, and Python 3.
- The computer and the device on the same network.

To connect:

1. On the device, open **Claude** (tap YELLOW) and hold the joystick's center (or
   hold a finger on the screen).
   A *Connect a computer* page shows a 6-digit code and a command.
2. On the computer, open a terminal and type the command shown, for example:

   Mac or Linux:
   ```
   curl -s http://tobi-as-1.local:8765/connect.py | python3 - 482913
   ```
   Windows (PowerShell):
   ```
   curl.exe -s http://tobi-as-1.local:8765/connect.py | python - 482913
   ```
3. The device says **Connected!** Restart Claude Code on the computer.

The code works once, for ten minutes. Connect as many computers as you like, each
with a new code. The setup keeps a backup of Claude Code's settings and keeps any
status line you already had.

Good to know:

- **Plan limits** (the 5-hour and weekly bars) appear for Pro and Max plans, once
  Claude Code has replied in a terminal session. The Claude desktop app does not
  send them.
- **Allow and deny:** a permission request waits 30 seconds for GREEN or RED on
  the device, then goes back to the usual prompt on the computer. To change the
  wait, set `"approve_seconds"` in `~/.desk_status.json` on the computer (0 turns
  it off).
- **Disconnect one computer:** run the same command with `--remove` instead of a
  code.
- **Disconnect every computer:** on the Connect page, choose *Disconnect all
  computers*. The device gets a new password, so no computer connected so far can
  send any more.

## Adding photos

Copy JPG or PNG photos into the `pictures` folder on the device. From a Mac or
Linux computer:

```
scp *.jpg mike@tobi-as-1.local:desk/pictures/
```

On Windows, the same command works in PowerShell. Photos appear within a minute.
iPhone photos in HEIC format don't work; export them as JPEG first.

## Wi-Fi

Settings > Network > Join a Wi-Fi network lists the networks nearby. Pick one
and type its password on the on-screen keyboard. Saved networks can be forgotten
under Settings > Network > Saved networks.

## Getting in from a computer (SSH)

```
ssh mike@tobi-as-1.local
```

Settings > Claude status setup and Settings > Network show the device's name and
address if `.local` doesn't work on your network.

## When something goes wrong

- **An app is stuck:** hold RED for a second to go home. It works even when the
  app has frozen.
- **The home screen is stuck:** over SSH, run `pkill -9 -f launcher.py`. It
  restarts by itself within a few seconds.
- **The regular Raspberry Pi desktop appears:** the home screen gave up after
  crashing several times. Restart the device (Settings > Power, or
  `sudo reboot`), and check `~/desk/state/launcher.log` for the error.
- **Claude shows nothing:** check that the computer is connected (the Connect
  page), that Claude Code was restarted after connecting, and that both are on the
  same network. On the device, `sudo systemctl restart desk-status` restarts the
  part that receives the status.
- **Brightness can't be changed:** the screen's brightness control needs a
  permission setting (a udev rule; the Settings section of `CLAUDE.md` explains).

## Making it yours

The device runs a Python project in `~/desk`. Each app is a folder under
`~/desk/apps/`, and new folders appear on the home screen by themselves. The
easiest way to make one is to open the project in Claude Code and describe what
you want: `CLAUDE.md` in the project tells Claude how the device works, what
hardware it has, and the rules apps follow. `apps/hello/` is a small example to
copy.

### You can't break it for good

Experiment freely. There is always a way back:

- **An app you're writing crashes:** the home screen shows the last line of the
  error and carries on. The full error is in `~/desk/state/launcher.log`.
- **You break the home screen itself:** after it crashes a few times in a row,
  the device gives up and shows the regular Raspberry Pi desktop instead, so you
  are never locked out. Fix the code over SSH and restart.
- **Undo your code changes:** the project is a git repository. `cd ~/desk && git
  status` shows what you changed, and `git stash` puts it all aside (it can be
  brought back with `git stash pop`), returning the code to the last commit.
- **Start over with a clean slate:** `sh ~/desk/tools/reset_device.sh` clears
  notes, photos, Claude connections, and settings. It asks about each one first.
- **Use it as a normal Raspberry Pi:** `sh ~/desk/tools/uninstall_boot.sh` boots
  to the regular desktop instead of the home screen, and
  `sh ~/desk/tools/install_boot.sh` switches back.

### Ideas to try

None of these are built. Each one is a good first project:

- **Voice notes to text.** Turn Notes' recordings into text on the device, with a
  small offline speech model (one of 40 to 75 MB suits the SD card). Recordings
  come out fairly quiet. The microphone gain may need turning up first, with
  `amixer -c wm8960soundcard` (the `Capture` and `Input Boost Mixer` controls).
- **Sync notes to your computer.** Copy new recordings (or their text) to your
  computer automatically.
- **Talk to Claude.** YELLOW is already the Claude button: a tap opens the Claude
  app. Make holding it send a spoken message to Claude Code. A good first step is
  spoken replies to a permission request: when the device denies one, it can send
  a message with the answer ("No, edit the other file instead"), and Claude reads
  it.
- **Photos from a USB drive.** The device doesn't open USB drives by itself
  (there is no desktop running to do it). Mount them automatically and let
  Picture Frame show the photos on them.
- **Upload photos from your phone.** A small web page served by the device for
  adding photos to Picture Frame from a phone's browser.
- **Picture Frame as a screensaver.** Start the slideshow by itself after the
  home screen sits idle for a while.
- **Alarms that ring in any app.** Today a timer that finishes while another app
  is open waits until you're back on the home screen.
- **Games.** Asteroids shows how a game reads the joystick and buttons. The
  screen is 1280 x 720 and responds to touch, and the speaker is good for short
  sounds.

## Passing it on

To clear your notes, photos, Claude connections, and settings before giving the
device to someone else:

```
sh ~/desk/tools/reset_device.sh
```

It asks about each kind of data, and lists what else you may want to change
(Wi-Fi networks, the login password, the device's name).
