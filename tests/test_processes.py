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


def start(path, cwd, tmp_path):
    env = dict(os.environ)
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    env["DESK_STATE_DIR"] = str(tmp_path / "state")
    err = open(tmp_path / ("%s.err" % os.path.basename(cwd)), "w+")
    process = subprocess.Popen([sys.executable, path], cwd=cwd, env=env,
                               stdout=subprocess.DEVNULL, stderr=err)
    return process, err


def test_every_app_starts(tmp_path):
    assert APP_NAMES == ["asteroids", "clock", "hello", "picture_frame", "settings", "status"]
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
