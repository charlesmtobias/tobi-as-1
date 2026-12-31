"""Shared setup for the test suite.

The tests run headless on any computer: SDL's dummy video driver, a 960 x 540
window (DESK_WINDOWED), Settings in test mode (DESK_SETTINGS_DRY_RUN, which also
fakes Wi-Fi), and a temporary state folder. These must be set before any project
module is imported, because several of them read the environment at import time.

Run:  python3 -m pytest
"""

import os
import sys
import tempfile

_STATE_DIR = tempfile.mkdtemp(prefix="desk-test-state-")
_PICTURES_DIR = tempfile.mkdtemp(prefix="desk-test-pictures-")

sys.dont_write_bytecode = True       # some .pyc files are tracked in git; leave them alone
os.environ.update({
    "PYTHONDONTWRITEBYTECODE": "1",
    "SDL_VIDEODRIVER": "dummy",
    "SDL_AUDIODRIVER": "dummy",
    "PYGAME_HIDE_SUPPORT_PROMPT": "1",
    "DESK_WINDOWED": "1",
    "DESK_SETTINGS_DRY_RUN": "1",
    "DESK_STATE_DIR": _STATE_DIR,
    "DESK_PICTURES_DIR": _PICTURES_DIR,
})
for _name in ("DESK_THEME", "DESK_STATUS_TOKEN", "DESK_STATUS_DEMO", "DESK_RELEASE_SCREEN",
              "DESK_WIFI_FAKE", "DESK_STATUS_PORT"):
    os.environ.pop(_name, None)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.dirname(os.path.abspath(__file__))
for _path in (TESTS, ROOT):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import shutil  # noqa: E402

import pygame  # noqa: E402
import pytest  # noqa: E402

import hardware  # noqa: E402
import theme  # noqa: E402
import wifi  # noqa: E402

STATE_DIR = _STATE_DIR
PICTURES_DIR = _PICTURES_DIR


def _empty(folder):
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            os.remove(path)


@pytest.fixture(scope="session")
def screen():
    """The display surface (960 x 540), opened once for the whole run."""
    return hardware.open_screen("tests")


@pytest.fixture(autouse=True)
def clean_slate(screen):
    """Each test starts with empty state and picture folders, light mode, the
    pretend Wi-Fi networks in their starting state, and no queued events."""
    _empty(STATE_DIR)
    _empty(PICTURES_DIR)
    theme.apply(False)
    fake = {"active": wifi._fake["active"], "saved": list(wifi._fake["saved"])}
    pygame.event.clear()
    yield
    wifi._fake.clear()
    wifi._fake.update(fake)
    theme.apply(False)
