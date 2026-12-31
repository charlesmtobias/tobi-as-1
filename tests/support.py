"""Helpers shared by the tests: loading apps, scripted controls, a fake clock,
fake commands and files, and screen snapshots."""

import builtins
import datetime
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys

import pygame

from conftest import ROOT, TESTS

APPS = os.path.join(ROOT, "apps")


# --------------------------------------------------------------------------
# Loading apps (each is apps/<name>/app.py, normally run as its own process)
# --------------------------------------------------------------------------
def app_modules(name):
    """Every loaded module that lives in apps/<name>/ (app.py and its helpers)."""
    folder = os.path.normcase(os.path.join(APPS, name))
    found = []
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if path and os.path.normcase(os.path.dirname(os.path.abspath(path))) == folder:
            found.append(module)
    return found


def load_app(name):
    """Import apps/<name>/app.py afresh, as if the app had just started.

    Its folder goes first on sys.path, as it does when the app runs as a script,
    and any helper modules from that folder are re-imported too, so module-level
    state (and the theme mode it starts in) is new each time.
    """
    folder = os.path.join(APPS, name)
    for module in app_modules(name):
        for key, value in list(sys.modules.items()):
            if value is module:
                del sys.modules[key]
    if folder in sys.path:
        sys.path.remove(folder)
    sys.path.insert(0, folder)
    module_name = "desk_app_" + name
    spec = importlib.util.spec_from_file_location(module_name, os.path.join(folder, "app.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def app_attr(name, attr):
    """Find attr in apps/<name>/app.py or one of its helper modules."""
    for module in app_modules(name):
        if hasattr(module, attr):
            return getattr(module, attr)
    raise AttributeError("no module of app %r has %r" % (name, attr))


def patch_app(monkeypatch, name, attr, value):
    """Replace attr in every module of an app that has it."""
    hits = [m for m in app_modules(name) if attr in vars(m)]
    assert hits, "no module of app %r has %r" % (name, attr)
    for module in hits:
        monkeypatch.setattr(module, attr, value)


# --------------------------------------------------------------------------
# Time
# --------------------------------------------------------------------------
FIXED_EPOCH = 1_781_000_000.0          # a Tuesday afternoon in June 2026 (UTC)
LOCAL_TZ = datetime.timezone(datetime.timedelta(hours=-5))


class FakeTime:
    """A wall clock that only moves when told to."""

    def __init__(self, start=FIXED_EPOCH):
        self.now = float(start)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def freeze_time(monkeypatch, start=FIXED_EPOCH):
    """Stop time.time() and timekeeping.now_local() at a fixed moment."""
    import time
    import timekeeping as tk
    clock = FakeTime(start)
    monkeypatch.setattr(time, "time", clock)
    monkeypatch.setattr(tk, "now_local",
                        lambda: datetime.datetime.fromtimestamp(clock.now, LOCAL_TZ))
    return clock


class FakePygameClock:
    """Stands in for pygame.time.Clock: no waiting, records the frame rates asked
    for, and moves a FakeTime on by one frame each tick."""

    instances = []

    def __init__(self, fake_time=None):
        self.ticks = []
        self.fake_time = fake_time
        FakePygameClock.instances.append(self)

    def tick(self, fps=0):
        self.ticks.append(fps)
        if self.fake_time is not None:
            self.fake_time.advance(1.0 / fps if fps else 0.0)
        return int(1000 / fps) if fps else 0


# --------------------------------------------------------------------------
# Controls
# --------------------------------------------------------------------------
def key(k, **extra):
    extra.setdefault("unicode", "")
    extra.setdefault("mod", 0)
    return pygame.event.Event(pygame.KEYDOWN, key=k, **extra)


def keyup(k):
    return pygame.event.Event(pygame.KEYUP, key=k, mod=0)


def click(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=button)


def release(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=button)


class ScriptedControls:
    """Stands in for hardware.Controls in a main loop.

    script is a list of frames; each frame is (control names, pygame events). On
    each get_events() call the frame's pygame events are posted (so the app's
    pygame.event.get() sees them) and its control names are returned. When the
    script runs out a QUIT event is posted every frame; after a few more frames
    the test fails, so an app that ignores QUIT cannot hang the suite.
    """

    made = []

    def __init__(self, script=(), held=(), **kwargs):
        self.script = list(script)
        self.held = set(held)
        self.kwargs = kwargs
        self.closed = False
        self.calls = 0
        self.extra = 0
        ScriptedControls.made.append(self)

    def get_events(self):
        self.calls += 1
        if self.script:
            names, events = self.script.pop(0)
            for event in events:
                pygame.event.post(event)
            return list(names)
        self.extra += 1
        if self.extra > 50:
            raise AssertionError("the app did not stop after QUIT")
        pygame.event.post(pygame.event.Event(pygame.QUIT))
        return []

    def is_down(self, name):
        return name in self.held

    def on(self, name, callback):
        pass

    def close(self):
        self.closed = True


def run_main(monkeypatch, module, script=(), held=(), fake_time=None, controls_list=None):
    """Run module.main() with scripted controls and no real waiting.

    Returns the ScriptedControls the app created (the first one), and the
    FakePygameClock it ticked.
    """
    import hardware
    ScriptedControls.made = []
    FakePygameClock.instances = []
    scripts = [list(script)] + list(controls_list or [])

    def make_controls(*args, **kwargs):
        frames = scripts.pop(0) if scripts else []
        return ScriptedControls(frames, held=held, **kwargs)

    monkeypatch.setattr(hardware, "Controls", make_controls)
    monkeypatch.setattr(pygame.time, "Clock", lambda: FakePygameClock(fake_time))
    monkeypatch.setattr(pygame, "quit", lambda: None)
    pygame.event.clear()
    module.main()
    return ScriptedControls.made, FakePygameClock.instances[0] if FakePygameClock.instances else None


def recorder(monkeypatch, cls, method):
    """Wrap cls.method so every call's arguments are recorded (and still run)."""
    calls = []
    original = getattr(cls, method)

    def wrapper(self, *args):
        calls.append(args[0] if len(args) == 1 else args)
        return original(self, *args)

    monkeypatch.setattr(cls, method, wrapper)
    return calls


# --------------------------------------------------------------------------
# Commands and files
# --------------------------------------------------------------------------
class FakeRun:
    """Stands in for subprocess.run. replies maps a command prefix (a tuple of
    words) to (returncode, stdout, stderr), or to an exception to raise. Commands
    with no reply fail with FileNotFoundError, like a missing program."""

    def __init__(self, replies=None):
        self.replies = dict(replies or {})
        self.calls = []

    def __call__(self, cmd, *args, **kwargs):
        self.calls.append(list(cmd))
        best = None
        for prefix, reply in self.replies.items():
            if tuple(cmd[:len(prefix)]) == prefix and (best is None or len(prefix) > len(best[0])):
                best = (prefix, reply)
        if best is None:
            raise FileNotFoundError(cmd[0])
        reply = best[1]
        if isinstance(reply, BaseException):
            raise reply
        code, out, err = reply
        return subprocess.CompletedProcess(cmd, code, out, err)


def fake_files(monkeypatch, files):
    """Make open() return the given text for these exact paths (e.g. /proc/uptime).
    Other paths open normally."""
    real_open = builtins.open

    def fake_open(path, mode="r", *args, **kwargs):
        if isinstance(path, str) and path in files:
            if "w" in mode or "a" in mode:
                raise PermissionError(path)
            content = files[path]
            if isinstance(content, BaseException):
                raise content
            return io.StringIO(content)
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", fake_open)


# --------------------------------------------------------------------------
# Screen snapshots
# --------------------------------------------------------------------------
GOLDEN_DIR = os.path.join(TESTS, "golden")

def _render_key():
    """What decides the exact pixels: pygame, the SDL and SDL_ttf it is built
    with, and the platform. The same pygame version draws text differently with
    another SDL_ttf (the Pi's pygame uses Debian's libraries, not the wheel's)."""
    import pygame.font
    dotted = lambda version: ".".join(str(part) for part in version)
    return "pygame-%s-sdl-%s-ttf-%s-%s" % (pygame.version.ver, dotted(pygame.get_sdl_version()),
                                           dotted(pygame.font.get_sdl_ttf_version()), sys.platform)


RENDER_KEY = _render_key()
GOLDEN_FILE = os.path.join(GOLDEN_DIR, "screens-%s.json" % RENDER_KEY)
FAILURES_DIR = os.path.join(GOLDEN_DIR, "_failures")
UPDATE = bool(os.environ.get("DESK_UPDATE_GOLDEN"))


class Golden:
    """Compares rendered screens with recorded fingerprints.

    The fingerprints are SHA-256 hashes of the pixels, kept per RENDER_KEY
    (drawing differs slightly between pygame, SDL and SDL_ttf builds). Record them on a known-good
    commit with DESK_UPDATE_GOLDEN=1. A mismatch saves the new picture in
    tests/golden/_failures/ so it can be looked at. DESK_SAVE_SCREENS=<folder>
    saves every screen there as a PNG.
    """

    def __init__(self):
        self.recorded = {}
        if os.path.exists(GOLDEN_FILE):
            with open(GOLDEN_FILE, encoding="utf-8") as f:
                self.recorded = json.load(f)
        self.updated = {}

    def check(self, name, surface):
        import pytest
        data = pygame.image.tobytes(surface, "RGB")
        digest = hashlib.sha256(data).hexdigest()
        if os.environ.get("DESK_SAVE_SCREENS"):
            os.makedirs(os.environ["DESK_SAVE_SCREENS"], exist_ok=True)
            pygame.image.save(surface, os.path.join(os.environ["DESK_SAVE_SCREENS"], name + ".png"))
        if UPDATE:
            self.updated[name] = digest
            return
        if name not in self.recorded:
            pytest.skip("no recorded screen %r for %s (record with DESK_UPDATE_GOLDEN=1)"
                        % (name, RENDER_KEY))
        if self.recorded[name] != digest:
            os.makedirs(FAILURES_DIR, exist_ok=True)
            path = os.path.join(FAILURES_DIR, name + ".png")
            pygame.image.save(surface, path)
            raise AssertionError("screen %r changed; the new picture is in %s" % (name, path))

    def save(self):
        if UPDATE and self.updated:
            os.makedirs(GOLDEN_DIR, exist_ok=True)
            merged = dict(self.recorded)
            merged.update(self.updated)
            with open(GOLDEN_FILE, "w", encoding="utf-8") as f:
                json.dump(dict(sorted(merged.items())), f, indent=1)
                f.write("\n")
