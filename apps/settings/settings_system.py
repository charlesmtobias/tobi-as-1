"""Settings: reading information about the device (network, Claude status
receiver, system health). Nothing here changes anything.

Each *_rows() function returns [(label, value, tone)], where tone is "ok",
"warn", "bad", or None, for the information pages.
"""

import getpass
import os
import shutil
import socket
import subprocess
import urllib.request

import status_server


def run(cmd, timeout=3):
    """Run a command and return its output, or "" on any failure."""
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return result.stdout.strip() if result.returncode == 0 else ""
    except Exception:
        return ""


def read_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


# --------------------------------------------------------------------------
# Network and Claude status
# --------------------------------------------------------------------------
def wifi_info():
    """Return (ssid, signal_percent_text); either may be None."""
    out = run(["nmcli", "-t", "-f", "active,signal,ssid", "dev", "wifi"])
    for line in out.splitlines():
        parts = line.split(":", 2)
        if len(parts) == 3 and parts[0] == "yes":
            return parts[2].replace("\\:", ":"), parts[1]
    return (run(["iwgetid", "-r"]) or None), None


def ip_address():
    for token in run(["hostname", "-I"]).split():
        if token.count(".") == 3:        # first IPv4 address
            return token
    return None


def network_rows():
    ssid, signal = wifi_info()
    ip = ip_address()
    host = socket.gethostname()
    user = getpass.getuser()
    if ssid:
        wifi, tone = ssid, "ok"
    elif ip:
        wifi, tone = "not on Wi-Fi", None
    else:
        wifi, tone = "not connected", "bad"
    return [
        ("Wi-Fi", wifi, tone),
        ("Signal", ("%s%%" % signal) if signal else "-", None),
        ("IP address", ip or "none", "ok" if ip else "bad"),
        ("Name", host + ".local", None),
        ("Log in with", "ssh %s@%s" % (user, ip or host + ".local"), None),
    ]


def receiver_running():
    try:
        url = "http://127.0.0.1:%d/health" % status_server.PORT
        with urllib.request.urlopen(url, timeout=0.5) as response:
            return response.status == 200
    except Exception:
        return False


def read_token():
    return os.environ.get("DESK_STATUS_TOKEN") or read_text(status_server.TOKEN_FILE) or None


def status_rows():
    running = receiver_running()
    try:
        sessions = len(status_server.read_active_sessions())
    except Exception:
        sessions = 0
    return [
        ("Receiver", "running" if running else "NOT running", "ok" if running else "bad"),
        ("Host", socket.gethostname() + ".local", None),
        ("IP address", ip_address() or "none", None),
        ("Port", str(status_server.PORT), None),
        ("Password", read_token() or "created when the receiver first starts", None),
        ("Sessions", str(sessions), None),
    ]


# --------------------------------------------------------------------------
# System health
# --------------------------------------------------------------------------
def cpu_temp():
    try:
        return int(read_text("/sys/class/thermal/thermal_zone0/temp")) / 1000.0
    except ValueError:
        return None


def memory_text():
    info = {}
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                key, _, rest = line.partition(":")
                info[key] = int(rest.split()[0])          # kB
    except (OSError, ValueError, IndexError):
        return None
    total, available = info.get("MemTotal"), info.get("MemAvailable")
    if not total or available is None:
        return None
    return "%.1f of %.1f GB free" % (available / 1048576, total / 1048576)


def uptime_text():
    try:
        seconds = int(float(read_text("/proc/uptime").split()[0]))
    except (ValueError, IndexError):
        return None
    if seconds < 3600:
        return "%d min" % (seconds // 60)
    if seconds < 86400:
        return "%d h %d min" % (seconds // 3600, (seconds % 3600) // 60)
    return "%d days %d h" % (seconds // 86400, (seconds % 86400) // 3600)


def power_health():
    """Decode the Pi's own under-voltage / throttling flags."""
    out = run(["vcgencmd", "get_throttled"])           # e.g. "throttled=0x50005"
    try:
        value = int(out.split("=")[1], 16)
    except (IndexError, ValueError):
        return None
    if value & 0x1:
        return "Under-voltage right now", "bad"
    if value & 0xE:
        return "Throttled right now", "bad"
    if value & 0xF0000:
        return "Dipped since boot", "warn"
    return "OK", "ok"


def system_rows():
    rows = []
    temp = cpu_temp()
    if temp is not None:
        rows.append(("Temperature", "%.1f C" % temp,
                     "bad" if temp >= 80 else "warn" if temp >= 70 else "ok"))
    memory = memory_text()
    if memory:
        rows.append(("Memory", memory, None))
    try:
        rows.append(("Disk", "%.1f GB free" % (shutil.disk_usage("/").free / 1e9), None))
    except OSError:
        pass
    uptime = uptime_text()
    if uptime:
        rows.append(("Uptime", uptime, None))
    health = power_health()
    if health:
        rows.append(("Power", health[0], health[1]))
    model = read_text("/proc/device-tree/model").strip("\x00")
    if model:
        rows.append(("Model", model, None))
    return rows or [("System", "no information available here", None)]
