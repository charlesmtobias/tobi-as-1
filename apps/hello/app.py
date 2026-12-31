"""Hello: a minimal example app, and a quick hardware check.

Lights up each control while it is held, laid out like the device: the joystick
on the left, the yellow button in the middle, green and red on the right. Shows
where the screen was last touched. The two buttons at the bottom test the
speaker (it plays a chime) and the microphones (it records three seconds and
plays them back). They work by touch only, so testing a button never sets off a
sound test.
Copy this folder to start a new app. The launcher finds it automatically.

Conventions an app follows:
  * Lives in apps/<folder>/app.py and is run as its own process.
  * Sets NAME near the top (this is the label under its icon). It can also set
    ICON and ICON_COLOR to choose its icon; see launcher.py.
  * Gets the screen from hardware.open_screen() and the buttons from
    hardware.Controls(). Never touches GPIO directly.
  * Plays and records sound through hardware.play_wav() and
    hardware.start_recording() / stop_recording().
  * Uses theme.py for the shared light look (games are free to ignore it).
  * Double-tapping the joystick (HOME) quits it (built into Controls). Apps
    never see HOME pressed.
  * On a laptop (no GPIO), ESC quits.
"""

NAME = "Hello World"
ORDER = 1                       # place on the home screen

import math
import os
import shutil
import struct
import tempfile
import time
import wave

import pygame

import hardware
import quickpanel
import theme
import ui

MIC_SECONDS = 3                 # how long Test mic records before playing it back

# The joystick, as a cross around its center press (HOME): (column, row) steps from the middle.
JOYSTICK = {"UP": (0, -1), "DOWN": (0, 1), "LEFT": (-1, 0), "RIGHT": (1, 0), "HOME": (0, 0)}
# The buttons, left to right. The control names are their theme colors.
BUTTONS = ["YELLOW", "GREEN", "RED"]


def make_chime(path):
    """Write a short rising three-note chime as a WAV file."""
    rate = 22050
    frames = bytearray()
    for freq, secs in [(660, 0.15), (880, 0.15), (1320, 0.30)]:
        count = int(rate * secs)
        for i in range(count):
            fade = min(1.0, i / (rate * 0.01), (count - i) / (rate * 0.03))
            value = int(16000 * fade * math.sin(2 * math.pi * freq * i / rate))
            frames += struct.pack("<hh", value, value)
    with wave.open(path, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(frames))
    return path


def blend(color, other, amount):
    """color moved amount (0 to 1) of the way toward other."""
    return tuple(int(c + (o - c) * amount) for c, o in zip(color, other))


def draw_house(screen, color, door_color, center, size):
    """A small house: a roof over a box, with a door cut out in door_color."""
    cx, cy = center
    half = size // 2
    roof = [(cx, cy - half), (cx + half, cy - size // 12), (cx - half, cy - size // 12)]
    pygame.draw.polygon(screen, color, roof)
    body = pygame.Rect(0, 0, int(size * 0.7), int(size * 0.5))
    body.midtop = (cx, cy - size // 12)
    pygame.draw.rect(screen, color, body)
    door = pygame.Rect(0, 0, max(2, size // 5), max(3, size // 4))
    door.midbottom = body.midbottom
    pygame.draw.rect(screen, door_color, door)


def control_layout(w, h):
    """Where each control is drawn: {name: (center, radius)}. The joystick sits at
    the left margin, YELLOW in the middle, and RED at the right margin with GREEN
    beside it, as on the device."""
    margin = int(w * 0.05)
    middle_y = int(h * 0.42)
    step, small = int(h * 0.125), int(h * 0.055)
    joystick_x = margin + small + step
    layout = {name: ((joystick_x + dx * step, middle_y + dy * step), small) for name, (dx, dy) in JOYSTICK.items()}
    big = int(h * 0.075)
    red_x = w - margin - big
    xs = {"YELLOW": w // 2, "GREEN": red_x - int(w * 0.16), "RED": red_x}
    for name in BUTTONS:
        layout[name] = ((xs[name], middle_y), big)
    return layout


def draw_controls(screen, controls, font, w, h):
    """The device's controls, lit up while held."""
    layout = control_layout(w, h)
    for name, (dx, dy) in JOYSTICK.items():
        held = controls.is_down(name)
        center, radius = layout[name]
        pygame.draw.circle(screen, theme.ACCENT if held else theme.TRACK, center, radius)
        mark = theme.TEXT_ON_ACCENT if held else theme.DIM
        if name == "HOME":
            draw_house(screen, mark, theme.ACCENT if held else theme.TRACK, center, int(radius * 0.95))
        else:                               # an arrow pointing out from the middle
            size = radius * 0.5
            tip = (center[0] + dx * size, center[1] + dy * size)
            side = (-dy * size * 0.9, dx * size * 0.9)
            back = (center[0] - dx * size * 0.6, center[1] - dy * size * 0.6)
            pygame.draw.polygon(screen, mark, [tip, (back[0] + side[0], back[1] + side[1]),
                                               (back[0] - side[0], back[1] - side[1])])
    for name in BUTTONS:
        held = controls.is_down(name)
        color = getattr(theme, name)
        center, radius = layout[name]
        pygame.draw.circle(screen, color if held else blend(color, theme.TRACK, 0.7), center, radius)
        pygame.draw.circle(screen, color, center, radius, max(3, radius // 12))
        label = font.render(name, True, theme.TEXT if held else theme.DIM)
        screen.blit(label, (center[0] - label.get_width() // 2, center[1] + radius + int(h * 0.02)))


class SoundTest:
    """The speaker and microphone tests. state is "idle", "speaker" (playing the
    chime), "recording", or "playback" (playing the recording back). error is a
    short message when aplay or arecord failed, otherwise None."""

    def __init__(self):
        self.folder = tempfile.mkdtemp(prefix="desk-hello-")
        self.chime = make_chime(os.path.join(self.folder, "chime.wav"))
        self.recording = os.path.join(self.folder, "recording.wav")
        self.state = "idle"
        self.proc = None
        self.started = 0.0
        self.error = None

    def _run(self, start, what):
        """Start aplay / arecord. If the tool itself is missing, say so."""
        try:
            return start()
        except FileNotFoundError as error:
            self.state = "idle"
            self.error = "%s: %s is not installed" % (what, error.filename)
            return None

    def test_speaker(self):
        if self.state == "recording":
            return
        self.stop_sound()
        self.error = None
        self.proc = self._run(lambda: hardware.play_wav(self.chime), "Speaker")
        if self.proc:
            self.state = "speaker"

    def test_mic(self, now):
        if self.state == "recording":
            return
        self.stop_sound()
        self.error = None
        if os.path.exists(self.recording):
            os.remove(self.recording)
        self.proc = self._run(lambda: hardware.start_recording(self.recording), "Mic")
        if self.proc:
            self.state, self.started = "recording", now

    def _finish_recording(self):
        hardware.stop_recording(self.proc)
        self.state, self.proc = "idle", None
        if not os.path.exists(self.recording):
            self.error = "Mic: nothing recorded. Check AUDIO_CARD in hardware.py"
            return
        self.proc = self._run(lambda: hardware.play_wav(self.recording), "Speaker")
        if self.proc:
            self.state = "playback"

    def update(self, now):
        """Stop recording after MIC_SECONDS, and notice when a sound has finished."""
        if self.state == "recording":
            if self.proc.poll() is not None:                # arecord gave up
                code = self.proc.returncode
                self.state, self.proc = "idle", None
                self.error = "Mic: arecord failed (code %s). Check AUDIO_CARD in hardware.py" % code
            elif now - self.started >= MIC_SECONDS:
                self._finish_recording()
        elif self.state in ("speaker", "playback") and self.proc.poll() is not None:
            code = self.proc.returncode
            self.state, self.proc = "idle", None
            if code != 0:
                self.error = "Speaker: aplay failed (code %s). Check AUDIO_CARD in hardware.py" % code

    def speaker_label(self):
        return "Playing..." if self.state == "speaker" else "Test speaker"

    def mic_label(self, now):
        if self.state == "recording":
            return "Recording %d" % max(1, math.ceil(MIC_SECONDS - (now - self.started)))
        if self.state == "playback":
            return "Playing back..."
        return "Test mic"

    def stop_sound(self):
        if self.proc and self.state in ("speaker", "playback") and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=2)
        if self.state in ("speaker", "playback"):
            self.state, self.proc = "idle", None

    def close(self):
        if self.state == "recording":
            hardware.stop_recording(self.proc)
        self.stop_sound()
        shutil.rmtree(self.folder, ignore_errors=True)


def main():
    screen = hardware.open_screen("Hello World")
    controls = hardware.Controls()
    clock = pygame.time.Clock()

    w, h = screen.get_size()
    background = theme.background((w, h))
    big = theme.font(int(h * 0.10), bold=True)
    small = theme.font(int(h * 0.050))
    gap = int(w * 0.03)
    speaker_button = pygame.Rect(0, 0, int(w * 0.27), int(h * 0.12))
    mic_button = speaker_button.copy()
    speaker_button.bottomright = (w // 2 - gap // 2, int(h * 0.93))
    mic_button.bottomleft = (w // 2 + gap // 2, int(h * 0.93))

    last_touch = None
    sound = SoundTest()
    panel = quickpanel.QuickPanel(screen)   # swipe down from the top: volume, brightness, Wi-Fi

    running = True
    try:
        while running:
            now = time.time()
            for name in controls.get_events():  # presses only light up the controls (see is_down)
                panel.act(name, now)            # ...unless the quick panel is open
            for event in pygame.event.get():
                if event.type != pygame.QUIT and panel.event(event, now):
                    continue                    # the panel took it
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    running = False
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    last_touch = event.pos
                    if speaker_button.collidepoint(event.pos):
                        sound.test_speaker()
                    elif mic_button.collidepoint(event.pos):
                        sound.test_mic(now)
            sound.update(now)
            if panel.take_request():            # its Wi-Fi settings button
                sound.close()
                quickpanel.switch_to_settings(controls, "network")

            screen.blit(background, (0, 0))
            screen.blit(big.render("Hello World", True, theme.TEXT), (int(w * 0.05), int(h * 0.05)))
            touch = "Touch: %d, %d" % last_touch if last_touch else "Touch: tap the screen"
            touch_image = small.render(touch, True, theme.DIM)
            screen.blit(touch_image, (int(w * 0.95) - touch_image.get_width(),
                                      int(h * 0.05) + (big.get_height() - touch_image.get_height()) // 2))

            draw_controls(screen, controls, small, w, h)       # each control lights up while held

            if sound.error:
                ui.blit_hcenter(screen, small.render(sound.error, True, theme.RED), int(h * 0.66))
            ui.pill_button(screen, speaker_button, sound.speaker_label(), small,
                           theme.GREEN if sound.state == "speaker" else theme.ACCENT, theme.TEXT_ON_ACCENT)
            busy = sound.state in ("recording", "playback")
            ui.pill_button(screen, mic_button, sound.mic_label(now), small,
                           theme.RED if sound.state == "recording" else
                           theme.GREEN if busy else theme.ACCENT, theme.TEXT_ON_ACCENT)

            panel.draw(now)                     # last, so it covers the screen when open
            pygame.display.flip()
            clock.tick(30)
    finally:
        sound.close()
        controls.close()
        pygame.quit()


if __name__ == "__main__":
    main()
