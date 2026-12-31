"""Hello: a minimal example app, and a quick hardware check.

Shows which controls are held, the last few presses, and the last touch. It also
tests the speaker (tap "Test speaker" or press SELECT: it plays a chime) and the
microphones (hold TALK, or hold "Hold to record", and let go: it shows how loud
the recording was and plays it back).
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
  * Holding SELECT (the joystick's center) for 1.5 seconds quits it (built into
    Controls). A short SELECT press reaches the app when it is let go of.
  * On a laptop (no GPIO), ESC quits, ENTER tests the speaker, and holding T
    records.
"""

NAME = "Hello"

import array
import math
import os
import shutil
import struct
import tempfile
import time
import wave

import pygame

import hardware
import theme
import ui

MAX_RECORD_SECONDS = 10

# The joystick, as a cross around SELECT: (column, row) steps from the middle.
JOYSTICK = {"UP": (0, -1), "DOWN": (0, 1), "LEFT": (-1, 0), "RIGHT": (1, 0), "SELECT": (0, 0)}
# The action buttons, left to right, with their colors (named, read from theme when drawn).
BUTTONS = [("TALK", "YELLOW"), ("A", "GREEN"), ("B", "RED")]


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


def peak_level(path):
    """The loudest moment of a 16-bit recording, from 0.0 (silence) to 1.0.

    Reads the samples after the "data" header itself, so a recording whose
    header was not finished (arecord stopped early) still works."""
    with open(path, "rb") as f:
        data = f.read()
    start = data.find(b"data")
    if start < 0:
        raise ValueError("not a WAV recording")
    samples = data[start + 8:]
    samples = array.array("h", samples[:len(samples) // 2 * 2])
    if not samples:
        return 0.0
    return min(1.0, max(max(samples), -min(samples)) / 32767)


def blend(color, other, amount):
    """color moved amount (0 to 1) of the way toward other."""
    return tuple(int(c + (o - c) * amount) for c, o in zip(color, other))


def draw_controls(screen, controls, font, w, h):
    """The device's controls, lit up while held: the joystick on the left, the
    B (red), A (green), and TALK (yellow) buttons on the right."""
    middle = (int(w * 0.19), int(h * 0.38))
    step, radius = int(h * 0.125), int(h * 0.055)
    for name, (dx, dy) in JOYSTICK.items():
        held = controls.is_down(name)
        center = (middle[0] + dx * step, middle[1] + dy * step)
        pygame.draw.circle(screen, theme.ACCENT if held else theme.TRACK, center, radius)
        mark = theme.TEXT_ON_ACCENT if held else theme.DIM
        if name == "SELECT":
            pygame.draw.circle(screen, mark, center, int(radius * 0.32))
        else:                               # an arrow pointing out from the middle
            size = radius * 0.5
            tip = (center[0] + dx * size, center[1] + dy * size)
            side = (-dy * size * 0.9, dx * size * 0.9)
            back = (center[0] - dx * size * 0.6, center[1] - dy * size * 0.6)
            pygame.draw.polygon(screen, mark, [tip, (back[0] + side[0], back[1] + side[1]),
                                               (back[0] - side[0], back[1] - side[1])])

    radius = int(h * 0.075)
    for i, (name, color_name) in enumerate(BUTTONS):
        held = controls.is_down(name)
        color = getattr(theme, color_name)
        center = (int(w * (0.50 + 0.16 * i)), middle[1])
        pygame.draw.circle(screen, color if held else blend(color, theme.TRACK, 0.7), center, radius)
        pygame.draw.circle(screen, color, center, radius, max(3, radius // 12))
        label = font.render(name, True, theme.TEXT if held else theme.DIM)
        screen.blit(label, (center[0] - label.get_width() // 2, center[1] + radius + int(h * 0.02)))


class SoundTest:
    """The speaker and microphone tests. state is "idle", "speaker" (playing the
    chime), "recording", or "playback" (playing the recording back)."""

    def __init__(self):
        self.folder = tempfile.mkdtemp(prefix="desk-hello-")
        self.chime = make_chime(os.path.join(self.folder, "chime.wav"))
        self.recording = os.path.join(self.folder, "recording.wav")
        self.state = "idle"
        self.proc = None
        self.started = 0.0
        self.held_by = None             # what is holding the recording open: "TALK", "key", "touch"
        self.level = 0.0                # loudest moment of the last recording
        self.message = ("Sound: tap Test speaker (or SELECT), or hold TALK to record", None)

    def _run(self, start, what):
        """Start aplay / arecord. If the tool itself is missing, say so on screen."""
        try:
            return start()
        except FileNotFoundError as error:
            self.state = "idle"
            self.message = ("%s: %s is not installed" % (what, error.filename), "bad")
            return None

    def test_speaker(self):
        if self.state == "recording":
            return
        self.stop_sound()
        self.proc = self._run(lambda: hardware.play_wav(self.chime), "Speaker")
        if self.proc:
            self.state = "speaker"
            self.message = ("Speaker: playing a chime...", None)

    def start_recording(self, now, held_by):
        if self.state == "recording":
            return
        self.stop_sound()
        if os.path.exists(self.recording):
            os.remove(self.recording)
        self.proc = self._run(lambda: hardware.start_recording(self.recording), "Mic")
        if self.proc:
            self.state, self.started, self.held_by = "recording", now, held_by

    def stop_recording(self, now):
        if self.state != "recording":
            return
        hardware.stop_recording(self.proc)
        self.state, self.proc, self.held_by = "idle", None, None
        if now - self.started < 0.5:
            self.message = ("Mic: hold it a little longer, then let go", None)
            return
        if not os.path.exists(self.recording):
            self.message = ("Mic: nothing recorded. Check AUDIO_CARD in hardware.py", "bad")
            return
        self.level = peak_level(self.recording)
        self.message = ("Mic: loudest sound %d%%. Playing it back..." % round(self.level * 100), None)
        self.proc = self._run(lambda: hardware.play_wav(self.recording), "Speaker")
        if self.proc:
            self.state = "playback"

    def update(self, now):
        """Notice when a sound has finished, or the recorder has stopped by itself."""
        if self.state == "recording":
            if self.proc.poll() is not None:                # arecord gave up
                code = self.proc.returncode
                self.state, self.proc, self.held_by = "idle", None, None
                self.message = ("Mic: arecord failed (code %s). Check AUDIO_CARD in hardware.py"
                                % code, "bad")
            elif now - self.started >= MAX_RECORD_SECONDS:
                self.stop_recording(now)
        elif self.state in ("speaker", "playback") and self.proc.poll() is not None:
            code, was = self.proc.returncode, self.state
            self.state, self.proc = "idle", None
            if code != 0:
                self.message = ("Speaker: aplay failed (code %s). Check AUDIO_CARD in hardware.py"
                                % code, "bad")
            elif was == "speaker":
                self.message = ("Speaker: done. Did you hear a chime?", "ok")
            else:
                self.message = ("Mic: loudest sound %d%%. Did you hear yourself?"
                                % round(self.level * 100), "ok")

    def status(self, now):
        if self.state == "recording":
            return ("Mic: recording... %.1f s (let go to hear it)" % (now - self.started), None)
        return self.message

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
    screen = hardware.open_screen("Hello")
    controls = hardware.Controls()
    clock = pygame.time.Clock()

    w, h = screen.get_size()
    background = theme.background((w, h))
    big = theme.font(int(h * 0.10), bold=True)
    small = theme.font(int(h * 0.050))
    speaker_button = pygame.Rect(int(w * 0.50), int(h * 0.05), int(w * 0.215), int(h * 0.12))
    record_button = pygame.Rect(int(w * 0.735), int(h * 0.05), int(w * 0.215), int(h * 0.12))

    history = []
    last_touch = None
    sound = SoundTest()

    running = True
    try:
        while running:
            now = time.time()
            for name in controls.get_events():
                history = (history + [name])[-6:]
                if name == "SELECT":
                    sound.test_speaker()
                elif name == "TALK":
                    sound.start_recording(now, "TALK")
            if sound.held_by == "TALK" and not controls.is_down("TALK"):
                sound.stop_recording(now)

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE:
                    running = False
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_RETURN:
                    sound.test_speaker()
                elif event.type == pygame.KEYDOWN and event.key == pygame.K_t:
                    sound.start_recording(now, "key")
                elif event.type == pygame.KEYUP and event.key == pygame.K_t and sound.held_by == "key":
                    sound.stop_recording(now)
                elif event.type == pygame.MOUSEBUTTONDOWN:
                    last_touch = event.pos
                    if speaker_button.collidepoint(event.pos):
                        sound.test_speaker()
                    elif record_button.collidepoint(event.pos):
                        sound.start_recording(now, "touch")
                elif event.type == pygame.MOUSEBUTTONUP and sound.held_by == "touch":
                    sound.stop_recording(now)
            sound.update(now)

            screen.blit(background, (0, 0))
            screen.blit(big.render("Hello", True, theme.TEXT), (int(w * 0.05), int(h * 0.05)))

            ui.pill_button(screen, speaker_button, "Test speaker", small,
                           theme.GREEN if sound.state == "speaker" else theme.ACCENT, theme.TEXT_ON_ACCENT)
            recording = sound.state == "recording"
            ui.pill_button(screen, record_button, "Recording..." if recording else "Hold to record", small,
                           theme.RED if recording else theme.ACCENT, theme.TEXT_ON_ACCENT)

            draw_controls(screen, controls, small, w, h)       # each control lights up while held

            text = "Recent: " + "  ".join(history) if history else "Press a button..."
            screen.blit(small.render(text, True, theme.TEXT), (int(w * 0.05), int(h * 0.58)))
            touch = "Touch: %d, %d" % last_touch if last_touch else "Touch: tap the screen"
            screen.blit(small.render(touch, True, theme.DIM), (int(w * 0.05), int(h * 0.68)))
            message, tone = sound.status(now)
            color = {"bad": theme.RED, "ok": theme.GREEN}.get(tone, theme.TEXT)
            screen.blit(small.render(message, True, color), (int(w * 0.05), int(h * 0.78)))
            hint = "Hold SELECT for 1.5 seconds to return to the menu"
            screen.blit(small.render(hint, True, theme.DIM), (int(w * 0.05), int(h * 0.88)))

            pygame.display.flip()
            clock.tick(30)
    finally:
        sound.close()
        controls.close()
        pygame.quit()


if __name__ == "__main__":
    main()
