"""Notes: voice memos. Hold YELLOW and talk; let go to save.

Controls
    hold YELLOW    record a note (let go to save it)
    UP / DOWN      choose a note
    GREEN          play the chosen note, or stop it
    RED            stop playing, or delete the chosen note (asks first:
                   GREEN deletes, RED cancels)
Touch: tap a note to play or stop it, tap Delete on the chosen one, and tap
the record bar to start and again to stop.
On a laptop: hold T to record, arrows, SPACE / ENTER for GREEN, BACKSPACE for RED.

Notes are WAV files in the "notes" folder inside the project (DESK_NOTES_DIR
overrides it), named by the time they were made. Copy them to a computer with,
for example, scp 'user@host.local:desk/notes/*.wav' .
"""

NAME = "Notes"
ORDER = 7                       # place on the home screen
ICON = "notes"

import datetime
import math
import os
import re
import time
import wave

import pygame

import hardware
import theme
import timekeeping as tk
import ui

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NOTES_DIR = os.environ.get("DESK_NOTES_DIR", os.path.join(ROOT, "notes"))
MIN_SECONDS = 0.6               # anything shorter was a slip of the finger
MAX_SECONDS = 300               # a note stops by itself after five minutes
VISIBLE = 5                     # rows on screen at once
NAME_FORMAT = "note-%Y%m%d-%H%M%S.wav"
KEYS = ui.NAV_KEYS


def note_time(path):
    """When a note was made: from its name, or else the file's time."""
    match = re.search(r"note-(\d{8}-\d{6})", os.path.basename(path))
    if match:
        return datetime.datetime.strptime(match.group(1), "%Y%m%d-%H%M%S")
    return datetime.datetime.fromtimestamp(os.path.getmtime(path))


def wav_seconds(path):
    """How long a WAV file is. Falls back to its size, in case the recorder was
    stopped before it could finish the header."""
    try:
        with wave.open(path) as wav:
            if wav.getnframes() > 0:
                return wav.getnframes() / float(wav.getframerate())
    except (wave.Error, EOFError, OSError):
        pass
    try:
        size = os.path.getsize(path) - 44
    except OSError:
        return 0.0
    return max(0.0, size / float(hardware.RECORD_RATE * hardware.RECORD_CHANNELS * 2))


def length_text(seconds):
    seconds = int(round(seconds))
    return "%d:%02d" % (seconds // 60, seconds % 60)


def peak_level(path, tail=3200):
    """How loud the last moment of a recording is, from 0 to 1 (read from the
    end of the file while it is being written)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            if size <= 44:
                return 0.0
            f.seek(max(44, size - tail))
            data = f.read()
    except OSError:
        return 0.0
    data = data[:len(data) // 2 * 2]
    if not data:
        return 0.0
    peak = max(abs(int.from_bytes(data[i:i + 2], "little", signed=True)) for i in range(0, len(data), 2))
    return min(1.0, peak / 32768.0)


class NotesApp:
    def __init__(self, screen):
        self.screen = screen
        h = screen.get_height()
        self.fonts = {
            "title": theme.font(int(h * 0.075), bold=True),
            "row": theme.font(int(h * 0.050)),
            "small": theme.font(int(h * 0.038)),
            "btn": theme.font(int(h * 0.040), bold=True),
            "big": theme.font(int(h * 0.060), bold=True),
        }
        self.notes = []                 # [{"path", "when", "seconds"}], newest first
        self.sel = 0
        self.state = "idle"             # or "recording" or "playing"
        self.proc = None
        self.source = None              # what started the recording: "YELLOW", "key", or "touch"
        self.started = 0.0
        self.rec_path = None
        self.playing = None             # path of the note being played
        self.level = 0.0
        self.confirm = False            # asking whether to delete the chosen note
        self.message = None             # (text, good?)
        self.taps = []
        self.quit = False
        self.leaving = False            # a tap of YELLOW: leave for the Claude app
        self.scan()

    # ---- the notes on disk ------------------------------------------------------
    def scan(self):
        try:
            names = [n for n in os.listdir(NOTES_DIR) if n.lower().endswith(".wav")]
        except OSError:
            names = []
        notes = []
        for name in names:
            path = os.path.join(NOTES_DIR, name)
            if path == self.rec_path:
                continue
            notes.append({"path": path, "when": note_time(path), "seconds": wav_seconds(path)})
        notes.sort(key=lambda n: (n["when"], n["path"]), reverse=True)
        self.notes = notes
        self.sel = min(self.sel, max(0, len(notes) - 1))

    # ---- recording ----------------------------------------------------------------
    def start_recording(self, source, now):
        if self.state == "recording" or self.confirm:
            return
        self.stop_playing()
        os.makedirs(NOTES_DIR, exist_ok=True)
        path = os.path.join(NOTES_DIR, tk.now_local().strftime(NAME_FORMAT))
        if os.path.exists(path):                    # two in the same second
            path = path[:-4] + "-%d.wav" % int(now * 1000 % 1000)
        try:
            self.proc = hardware.start_recording(path, max_seconds=MAX_SECONDS)
        except FileNotFoundError as error:
            self.message = ("Can't record: %s is not installed" % error.filename, False)
            return
        self.state, self.source, self.started, self.rec_path = "recording", source, now, path
        self.level, self.message = 0.0, None

    def stop_recording(self, now):
        if self.state != "recording":
            return
        hardware.stop_recording(self.proc)
        path, length = self.rec_path, now - self.started
        self.state, self.proc, self.source, self.rec_path = "idle", None, None, None
        if length < MIN_SECONDS or not os.path.exists(path):
            if os.path.exists(path):
                os.remove(path)
            self.message = ("Too short. Hold YELLOW the whole time you talk", False)
        else:
            self.message = ("Saved", True)
        self.scan()
        self.sel = next((i for i, n in enumerate(self.notes) if n["path"] == path), self.sel)

    def release(self, source, now):
        """The button or key that started the recording was let go."""
        if self.state == "recording" and self.source == source:
            self.stop_recording(now)

    # ---- playing ---------------------------------------------------------------------
    def play(self, index, now):
        if not self.notes or self.state == "recording":
            return
        note = self.notes[index]
        if self.state == "playing" and self.playing == note["path"]:
            return self.stop_playing()                 # the same one again: stop
        self.stop_playing()
        try:
            self.proc = hardware.play_wav(note["path"])
        except FileNotFoundError as error:
            self.message = ("Can't play: %s is not installed" % error.filename, False)
            return
        self.state, self.playing, self.started, self.sel = "playing", note["path"], now, index
        self.message = None

    def stop_playing(self):
        if self.state != "playing":
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=2)
        self.state, self.proc, self.playing = "idle", None, None

    # ---- deleting --------------------------------------------------------------------
    def delete_chosen(self):
        self.confirm = False
        if not self.notes:
            return
        path = self.notes[self.sel]["path"]
        if self.playing == path:
            self.stop_playing()
        try:
            os.remove(path)
            self.message = ("Deleted", True)
        except OSError:
            self.message = ("Couldn't delete that note", False)
        self.scan()

    # ---- input ---------------------------------------------------------------------------
    def act(self, name, now):
        if self.confirm:
            if name == "GREEN":
                self.delete_chosen()
            elif name == "RED":
                self.confirm = False
            return
        if name == "CLAUDE":                           # a tap of YELLOW: tidy up, then go to Claude
            self.leaving = True
            return
        if name == "YELLOW":
            self.start_recording("YELLOW", now)
        elif self.state == "recording":
            return                                     # nothing else while recording
        elif name in ("UP", "DOWN") and self.notes:
            self.sel = (self.sel + (1 if name == "DOWN" else -1)) % len(self.notes)
        elif name == "GREEN":
            self.play(self.sel, now)
        elif name == "RED":
            if self.state == "playing":
                self.stop_playing()
            elif self.notes:
                self.confirm = True

    def tap(self, pos, now):
        found = ui.hit(self.taps, pos)
        if found is None:
            return
        kind, value = found
        if kind == "record":
            if self.state == "recording":
                self.stop_recording(now)
            else:
                self.start_recording("touch", now)
        elif kind == "note":
            self.play(value, now)
        elif kind == "delete":
            self.sel, self.confirm = value, True
        elif kind == "confirm":
            self.act(value, now)

    # ---- time passing ----------------------------------------------------------------------
    def update(self, now, yellow_held):
        if self.state == "recording":
            if self.source == "YELLOW" and not yellow_held:
                self.stop_recording(now)
            elif self.proc.poll() is not None and now - self.started < MAX_SECONDS - 0.5:
                code = self.proc.returncode
                self.state, self.proc, self.source = "idle", None, None
                if self.rec_path and os.path.exists(self.rec_path):
                    os.remove(self.rec_path)
                self.rec_path = None
                self.message = ("Recording failed (arecord code %s). Check AUDIO_CARD in hardware.py" % code, False)
            elif now - self.started >= MAX_SECONDS:
                self.stop_recording(now)
            else:
                heard = peak_level(self.rec_path)
                self.level = max(heard, self.level * 0.85)     # rise at once, fall gently
        elif self.state == "playing" and self.proc.poll() is not None:
            code = self.proc.returncode
            self.state, self.proc, self.playing = "idle", None, None
            if code:
                self.message = ("Playing failed (aplay code %s). Check AUDIO_CARD in hardware.py" % code, False)

    def close(self, now):
        if self.state == "recording":
            self.stop_recording(now)
        self.stop_playing()

    # ---- drawing ---------------------------------------------------------------------------
    def draw(self, now):
        w, h = self.screen.get_size()
        self.taps = []
        self.screen.blit(theme.background((w, h)), (0, 0))
        margin = int(w * 0.05)
        top = int(h * 0.045)
        title = self.fonts["title"].render("Notes", True, theme.TEXT)
        self.screen.blit(title, (margin, top))
        if self.notes:
            total = sum(n["seconds"] for n in self.notes)
            count = "%d %s  ·  %s" % (len(self.notes), "note" if len(self.notes) == 1 else "notes", length_text(total))
            image = self.fonts["small"].render(count, True, theme.DIM)
            self.screen.blit(image, (w - margin - image.get_width(), top + (title.get_height() - image.get_height()) // 2))
        self.draw_list(w, h, now)
        self.draw_record_bar(w, h, now)
        if self.message:
            text, good = self.message
            ui.blit_hcenter(self.screen, self.fonts["small"].render(text, True, theme.TEXT_GREEN if good else theme.TEXT_RED),
                            int(h * 0.935))
        if self.confirm:
            self.draw_confirm(w, h)

    def draw_list(self, w, h, now):
        margin = int(w * 0.05)
        list_top, row_h, gap = int(h * 0.17), int(h * 0.105), int(h * 0.015)
        if not self.notes:
            ui.blit_hcenter(self.screen, self.fonts["big"].render("No notes yet", True, theme.TEXT), int(h * 0.36))
            ui.blit_hcenter(self.screen, self.fonts["row"].render("Your voice memos appear here", True, theme.DIM), int(h * 0.47))
            return
        first = max(0, min(self.sel - VISIBLE // 2, len(self.notes) - VISIBLE))
        for k in range(min(VISIBLE, len(self.notes) - first)):
            index = first + k
            note = self.notes[index]
            rect = pygame.Rect(margin, list_top + k * (row_h + gap), w - 2 * margin, row_h)
            selected = index == self.sel
            playing = self.state == "playing" and self.playing == note["path"]
            ui.row(self.screen, rect, "", self.fonts["row"], selected, radius=16)
            color = ui.on_color(selected)
            dim = theme.TEXT_ON_ACCENT if selected else theme.DIM
            # a play / stop mark, the time it was made, and its length
            mark = (rect.x + int(h * 0.05), rect.centery)
            size = int(h * 0.018)
            if playing:
                pygame.draw.rect(self.screen, color, pygame.Rect(mark[0] - size, mark[1] - size, 2 * size, 2 * size),
                                 border_radius=3)
            else:
                pygame.draw.polygon(self.screen, color, [(mark[0] - size, mark[1] - size - 2),
                                                         (mark[0] - size, mark[1] + size + 2),
                                                         (mark[0] + size + 4, mark[1])])
            when = note["when"]
            label = "%s %d, %s" % (when.strftime("%a %b"), when.day, tk.format_time(when))
            self.screen.blit(self.fonts["row"].render(label, True, color),
                             (rect.x + int(h * 0.10), rect.centery - self.fonts["row"].get_height() // 2))
            right = rect.right - 28
            if selected:
                button = pygame.Rect(0, 0, int(w * 0.11), int(row_h * 0.62))
                button.midright = (right, rect.centery)
                pygame.draw.rect(self.screen, theme.TEXT_ON_ACCENT, button, border_radius=button.height // 2)
                ui.blit_center(self.screen, self.fonts["small"].render("Delete", True, theme.RED), button.center)
                self.taps.append((button, ("delete", index)))
                right = button.x - 24
            image = self.fonts["small"].render(length_text(note["seconds"]), True, dim)
            self.screen.blit(image, (right - image.get_width(), rect.centery - image.get_height() // 2))
            if playing and note["seconds"] > 0:
                bar = pygame.Rect(rect.x + int(h * 0.10), rect.bottom - int(row_h * 0.16), int(w * 0.45), 6)
                ui.progress_bar(self.screen, bar, min(now - self.started, note["seconds"]), note["seconds"],
                                fill=theme.TEXT_ON_ACCENT if selected else theme.ACCENT,
                                track=tuple((a + t) // 2 for a, t in zip(theme.ACCENT, theme.TEXT_ON_ACCENT))
                                if selected else theme.TRACK)
            self.taps.append((rect, ("note", index)))
        if len(self.notes) > VISIBLE:                     # a hint that there are more
            more = "%d-%d of %d" % (first + 1, first + min(VISIBLE, len(self.notes) - first), len(self.notes))
            ui.blit_hcenter(self.screen, self.fonts["small"].render(more, True, theme.DIM),
                            list_top + VISIBLE * (row_h + gap) - int(h * 0.005))

    def draw_record_bar(self, w, h, now):
        """The bar along the bottom: how to record, or the recording in progress."""
        margin = int(w * 0.05)
        rect = pygame.Rect(margin, int(h * 0.80), w - 2 * margin, int(h * 0.11))
        recording = self.state == "recording"
        if recording:
            pygame.draw.rect(self.screen, theme.RED, rect, border_radius=rect.height // 2)
            ink = theme.TEXT_ON_ACCENT
        else:
            theme.card(self.screen, rect, theme.CARD, radius=rect.height // 2)
            ink = theme.TEXT
        dot = (rect.x + rect.height // 2 + 6, rect.centery)
        pulse = 0.75 + 0.25 * math.sin(now * 6) if recording else 1.0
        pygame.draw.circle(self.screen, theme.TEXT_ON_ACCENT if recording else theme.RED, dot,
                           int(rect.height * 0.18 * pulse))
        if recording:
            text = "Recording  %s" % length_text(now - self.started)
        else:
            text = "Hold YELLOW to talk"
        image = self.fonts["btn"].render(text, True, ink)
        self.screen.blit(image, (dot[0] + rect.height // 2, rect.centery - image.get_height() // 2))
        if recording:                                   # how loud it hears you
            bar = pygame.Rect(0, 0, int(rect.width * 0.40), int(rect.height * 0.22))
            bar.midright = (rect.right - rect.height // 2, rect.centery)
            ui.progress_bar(self.screen, bar, self.level, 1, fill=theme.TEXT_ON_ACCENT,
                            track=tuple((c + t) // 2 for c, t in zip(theme.RED, theme.TEXT_ON_ACCENT)))
        self.taps.append((rect, ("record", None)))

    def draw_confirm(self, w, h):
        ui.shade(self.screen, 110)
        box = pygame.Rect(0, 0, int(w * 0.50), int(h * 0.36))
        box.center = (w // 2, h // 2)
        theme.card(self.screen, box, theme.CARD, radius=24, shadow_on=True)
        ui.blit_hcenter(self.screen, self.fonts["big"].render("Delete this note?", True, theme.TEXT), box.y + int(h * 0.05))
        bw, bh = int(box.width * 0.36), int(h * 0.085)
        cancel = pygame.Rect(0, 0, bw, bh)
        delete = pygame.Rect(0, 0, bw, bh)
        cancel.midbottom = (box.centerx - bw // 2 - 12, box.bottom - int(h * 0.05))
        delete.midbottom = (box.centerx + bw // 2 + 12, box.bottom - int(h * 0.05))
        ui.pill_button(self.screen, cancel, "RED  Cancel", self.fonts["btn"], theme.TRACK, theme.TEXT)
        ui.pill_button(self.screen, delete, "GREEN  Delete", self.fonts["btn"], theme.RED, theme.TEXT_ON_ACCENT)
        self.taps = [(cancel, ("confirm", "RED")), (delete, ("confirm", "GREEN"))]


def main():
    screen = hardware.open_screen("Notes")
    controls = hardware.Controls(claude=False)      # a tap of YELLOW arrives as "CLAUDE" (see act)
    app = NotesApp(screen)
    touch = ui.Touch()

    def on_event(event, now):
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                app.quit = True
            elif event.key == pygame.K_t:              # laptop: hold T to record
                app.start_recording("key", now)
            elif event.key in KEYS:
                app.act(KEYS[event.key], now)
        elif event.type == pygame.KEYUP and event.key == pygame.K_t:
            app.release("key", now)
        else:
            tapped = touch.event(event, now)
            if tapped:
                app.tap(tapped, now)

    def frame(now):
        touch.held(now)                                 # no settings here: a held finger does nothing
        app.update(now, controls.is_down("YELLOW"))
        app.draw(now)

    try:
        ui.run(controls, app.act, on_event, frame,
               fps=lambda: 30 if app.state != "idle" else 10, done=lambda: app.quit or app.leaving,
               screen=screen)
    finally:
        app.close(time.time())             # stops a recording (a tap is too short to keep)
        controls.close()
        pygame.quit()
    if app.leaving:
        hardware.leave_for_claude()


if __name__ == "__main__":
    main()
