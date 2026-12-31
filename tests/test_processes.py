"""Every app starts as its own process, the way the launcher runs it:
python3 apps/<name>/app.py from the app's folder, with the project folder on
PYTHONPATH. Each one must still be running a few seconds later (none of them
exits on its own), which catches import errors and crashes at start-up."""

import os
import subprocess
import sys
import time

import pytest

from conftest import ROOT
from support import APPS

APP_NAMES = sorted(n for n in os.listdir(APPS) if os.path.isfile(os.path.join(APPS, n, "app.py")))


def hide_gpio(tmp_path):
    """A folder with a gpiozero that cannot be imported. On the Pi every app
    would otherwise claim the real buttons, and only one process can hold them
    at a time (the boot launcher may already have them), so all but one would
    fail with "GPIO busy". Without gpiozero, hardware.Controls stays silent, as
    it does on a laptop."""
    folder = tmp_path / "no_gpio"
    folder.mkdir(exist_ok=True)
    (folder / "gpiozero.py").write_text('raise ImportError("gpiozero is hidden by the tests")\n')
    return str(folder)


def start(path, cwd, tmp_path):
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([hide_gpio(tmp_path), ROOT, env.get("PYTHONPATH", "")])
    env["DESK_STATE_DIR"] = str(tmp_path / "state")
    err = open(tmp_path / ("%s.err" % os.path.basename(cwd)), "w+")
    process = subprocess.Popen([sys.executable, path], cwd=cwd, env=env,
                               stdout=subprocess.DEVNULL, stderr=err)
    return process, err


def test_every_app_starts(tmp_path):
    assert APP_NAMES == ["asteroids", "clock", "hello", "notes", "picture_frame", "settings", "status"]
    running = {name: start(os.path.join(APPS, name, "app.py"), os.path.join(APPS, name), tmp_path)
               for name in APP_NAMES}
    running["launcher"] = start(os.path.join(ROOT, "launcher.py"), ROOT, tmp_path)
    time.sleep(5)
    problems = []
    for name, (process, err) in running.items():
        code = process.poll()
        if code is None:
            process.kill()
        process.wait(5)
        err.seek(0)
        text = err.read()
        err.close()
        if code is not None:
            problems.append("%s exited with %s:\n%s" % (name, code, text[-2000:]))
        elif "Traceback" in text:
            problems.append("%s printed an error:\n%s" % (name, text[-2000:]))
    assert not problems, "\n\n".join(problems)


def test_started_apps_cannot_see_gpiozero(tmp_path):
    """The stand-in gpiozero must win over a real one, so the apps above never
    touch the real buttons. A fake 'real' gpiozero stands in for the Pi's."""
    real = tmp_path / "real"
    real.mkdir()
    (real / "gpiozero.py").write_text("class InputDevice: pass\n")
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([hide_gpio(tmp_path), ROOT, str(real)])
    out = subprocess.run([sys.executable, "-c", "import hardware; print(hardware.HAVE_GPIO)"],
                         cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=30)
    assert out.stdout.strip().splitlines()[-1] == "False", out.stderr
    env["PYTHONPATH"] = os.pathsep.join([ROOT, str(real)])        # and the check itself works
    out = subprocess.run([sys.executable, "-c", "import hardware; print(hardware.HAVE_GPIO)"],
                         cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=30)
    assert out.stdout.strip().splitlines()[-1] == "True", out.stderr
