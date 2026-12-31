"""tools/install_boot.sh and uninstall_boot.sh, run in test mode (no system parts)
against temporary folders, and the invisible cursor theme they install."""

import os
import shutil
import struct
import subprocess

import pytest

from conftest import ROOT

SH = shutil.which("sh")
pytestmark = pytest.mark.skipif(SH is None, reason="needs a POSIX shell")


def run(script, tmp_path):
    env = dict(os.environ, DESK_BOOT_DRY_RUN="1", LABWC_USER_DIR=str(tmp_path / "labwc"),
               LABWC_SYSTEM_AUTOSTART=str(tmp_path / "system_autostart"), DESK_ICON_DIR=str(tmp_path / "icons"))
    done = subprocess.run([SH, os.path.join(ROOT, "tools", script)], env=env, capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode()
    return done.stdout.decode()


def test_install_and_uninstall(tmp_path):
    (tmp_path / "system_autostart").write_text(
        "/usr/bin/lwrespawn /usr/bin/pcmanfm-pi &\n/usr/bin/lwrespawn /usr/bin/wf-panel-pi &\n/usr/bin/kanshi &\n")
    labwc = tmp_path / "labwc"
    labwc.mkdir()
    (labwc / "environment").write_text("XKB_DEFAULT_LAYOUT=us\n")
    for _ in range(2):                                            # running it again changes nothing
        run("install_boot.sh", tmp_path)
    autostart = (labwc / "autostart").read_text()
    assert "# desk: /usr/bin/lwrespawn /usr/bin/pcmanfm-pi &" in autostart
    assert "\n/usr/bin/kanshi &" in autostart and autostart.count("start_launcher.sh") == 1
    assert (labwc / "environment").read_text() == "XKB_DEFAULT_LAYOUT=us\nXCURSOR_THEME=desk-invisible\n"
    cursor = tmp_path / "icons" / "desk-invisible" / "cursors" / "default"
    assert cursor.read_bytes()[:4] == b"Xcur"
    run("uninstall_boot.sh", tmp_path)
    assert not (labwc / "autostart").exists()
    assert (labwc / "environment").read_text() == "XKB_DEFAULT_LAYOUT=us\n"
    assert not (tmp_path / "icons" / "desk-invisible").exists()


def test_uninstall_removes_an_environment_file_it_alone_made(tmp_path):
    run("install_boot.sh", tmp_path)
    run("uninstall_boot.sh", tmp_path)
    assert not (tmp_path / "labwc" / "environment").exists()


def test_invisible_cursor_file_is_valid_and_empty():
    import importlib.util
    spec = importlib.util.spec_from_file_location("cursor", os.path.join(ROOT, "tools", "make_invisible_cursor.py"))
    cursor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cursor)
    data = cursor.xcursor()
    magic, header, version, count = struct.unpack_from("<4sIII", data)
    assert (magic, header, version, count) == (b"Xcur", 16, 0x10000, 3)
    for i in range(count):
        kind, size, position = struct.unpack_from("<III", data, 16 + 12 * i)
        fields = struct.unpack_from("<IIIIIIIIII", data, position)
        assert kind == fields[1] == cursor.IMAGE_TYPE and fields[2] == size
        assert fields[0] == 36 and fields[4:6] == (1, 1) and fields[9] == 0      # 1 x 1, fully transparent
    assert "default" in cursor.NAMES and "left_ptr" in cursor.NAMES
