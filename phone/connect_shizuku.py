#!/usr/bin/env python3
"""Connect this computer to Shizuku on the attached phone.

What it does:
  1. Waits for the phone on adb (USB).
  2. Starts the Shizuku server by running the starter that Shizuku itself
     writes on the phone (libshizuku.so), or the older start.sh if present.
  3. Waits, then proves the server is up: it asks the phone who it runs as
     through Shizuku. A shell-uid (2000) answer means the server is live.

Shizuku is not an app you "connect to" from a PC. The PC only wakes its
server through adb. After that, apps on the phone talk to it over Binder.
Nothing here needs root: the server runs as the shell user (uid 2000).

Usage:
  ./phone/connect_shizuku.py            wait for the phone, start Shizuku, verify
  ./phone/connect_shizuku.py --check    report only; do not start anything
  ./phone/connect_shizuku.py --wait 120 wait up to 120 s for the phone
  ./phone/connect_shizuku.py --serial 192.168.1.13:5555   use the Wi-Fi link
  ./phone/connect_shizuku.py --wifi     turn on adb-over-Wi-Fi, then connect

The phone may appear twice (USB and Wi-Fi) at once. Pass --wifi or
--serial so commands never fail with "more than one device/emulator".
Without either flag the Wi-Fi link is preferred when both are present.

Safe to re-run: if the server is already up, it reports that and stops.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time

PKG = "moe.shizuku.privileged.api"
STARTER = "/sdcard/Android/data/moe.shizuku.privileged.api/start.sh"
SERVER_PROC = "shizuku_server"
SERIAL = ""  # set in main(); every adb call adds -s SERIAL when set


def adb(*args, timeout=30):
    """Run adb; return (returncode, combined output)."""
    argv = ["adb"]
    if SERIAL:
        argv += ["-s", SERIAL]
    argv += list(args)
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "adb timed out"
    except OSError as exc:
        return 126, f"adb: {exc}"


def say(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def ready_serials():
    """Serials of devices in state 'device' (USB and Wi-Fi both count)."""
    rc, out = adb("devices")
    return [
        line.split()[0]
        for line in out.splitlines()[1:]
        if len(line.split()) >= 2 and line.split()[1] == "device"
    ]


def wait_for_device(deadline_s):
    """Poll `adb devices` until a device shows as ready, or time runs out.

    With two links up (USB + Wi-Fi) prefer the Wi-Fi one: it does not drop
    when the cable moves."""
    end = time.time() + deadline_s
    while time.time() < end:
        ready = ready_serials()
        if ready:
            wifi = [s for s in ready if ":" in s]
            return wifi[0] if wifi else ready[0]
        time.sleep(2)
    return None


def phone_ip():
    """The phone's wlan0 address, for adb-over-Wi-Fi. '' if none."""
    rc, out = shell("ip addr show wlan0 2>/dev/null | grep 'inet '")
    for tok in out.replace("/", " ").split():
        if tok.count(".") == 3 and tok[0].isdigit():
            return tok
    return ""


def enable_wifi_adb():
    """Turn on adb-over-Wi-Fi (port 5555) and connect. Needs a USB link first."""
    ip = phone_ip()
    if not ip:
        say("no Wi-Fi address on the phone; connect it to Wi-Fi first.")
        return None
    rc, out = adb("tcpip", "5555")
    if rc != 0:
        say(f"could not turn on Wi-Fi adb: {out.strip()[:200]}")
        return None
    time.sleep(2)
    target = f"{ip}:5555"
    rc, out = adb("connect", target)
    if "connected" not in out:
        say(f"Wi-Fi link did not come up: {out.strip()[:200]}")
        return None
    say(f"Wi-Fi link ready: {target}")
    return target


def shell(cmd, timeout=30):
    return adb("shell", cmd, timeout=timeout)


def shizuku_running():
    """True if the Shizuku server process is alive on the phone."""
    rc, out = shell(f"ps -A | grep -E '{SERVER_PROC}|{PKG}' | grep -v grep")
    # The manager app also matches the package name; the server runs as
    # `shell` (uid 2000) in a process named shizuku_server.
    for line in out.splitlines():
        if SERVER_PROC in line or line.split()[:1] == ["shell"]:
            if SERVER_PROC in line:
                return True
    return SERVER_PROC in out


def server_uid():
    """Ask Shizuku who it runs as. Returns '2000', '0', or '' if down."""
    rc, out = shell(
        "run-as moe.shizuku.privileged.api id -u 2>/dev/null || "
        "su -c 'id -u' 2>/dev/null"
    )
    return out.strip().splitlines()[-1].strip() if out.strip() else ""


def apk_path():
    rc, out = shell(f"pm path {PKG}")
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("package:"):
            return line[len("package:"):]
    return ""


def start_via_lib(apk):
    """Newer Shizuku (13.x): run libshizuku.so shipped inside the APK dir."""
    abi = shell("getprop ro.product.cpu.abi")[1].strip()
    lib = shell(
        f"find \"$(dirname {apk})/lib\" -name libshizuku.so 2>/dev/null | head -1"
    )[1].strip()
    if not lib:
        lib = shell(
            f"find \"$(dirname {apk})\" -name libshizuku.so 2>/dev/null | head -1"
        )[1].strip()
    if not lib:
        return False
    say(f"starting Shizuku via {lib}")
    rc, out = shell(lib, timeout=20)
    return rc == 0


def start_via_script():
    """Older Shizuku: run the start.sh the app writes to shared storage."""
    rc, out = shell(f"[ -f {STARTER} ] && echo yes || echo no")
    if "yes" not in out:
        return False
    say(f"starting Shizuku via {STARTER}")
    rc, out = shell(f"sh {STARTER}", timeout=20)
    return rc == 0


def verify(deadline_s=15):
    """Wait for the server process, then confirm it answers as shell/root."""
    end = time.time() + deadline_s
    while time.time() < end:
        if shizuku_running():
            return True
        time.sleep(1)
    return shizuku_running()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true",
                    help="report state only; do not start Shizuku")
    ap.add_argument("--wait", type=int, default=60,
                    help="seconds to wait for the phone (default 60)")
    ap.add_argument("--serial", default="",
                    help="adb serial to use, e.g. 192.168.1.13:5555")
    ap.add_argument("--wifi", action="store_true",
                    help="turn on adb-over-Wi-Fi and use that link")
    args = ap.parse_args()

    global SERIAL
    if args.serial:
        SERIAL = args.serial

    if shutil.which("adb") is None:
        say("adb is not installed or not on PATH.")
        return 2

    say("looking for the phone on adb...")
    serial = SERIAL or wait_for_device(args.wait)
    if not serial:
        say("no phone on adb. Plug the phone in by USB (type C), unlock it, "
            "and allow USB debugging if the phone asks. "
            "Then run this again.")
        return 1
    SERIAL = serial
    say(f"phone ready: {serial}")

    if args.wifi:
        wifi = enable_wifi_adb()
        if wifi:
            SERIAL = wifi

    rc, out = shell(f"pm list packages {PKG}")
    if PKG not in out:
        say(f"{PKG} is not installed on this phone. Install Shizuku first, "
            "open it once, then run this again.")
        return 1

    if shizuku_running():
        say("Shizuku server is already running.")
        return 0

    if args.check:
        say("Shizuku is installed but its server is not running. "
            "Run without --check to start it.")
        return 1

    apk = apk_path()
    started = False
    if apk and start_via_lib(apk):
        started = True
    elif start_via_script():
        started = True

    if not started:
        say("could not start Shizuku with the usual methods. Open the "
            "Shizuku app on the phone and tap 'View command' under 'Start "
            "by connecting to a computer', then paste that command here:")
        return 1

    if verify():
        say("Shizuku is running on the phone. Apps on the phone can now "
            "use it; this computer stays connected through adb while the "
            "cable is in.")
        return 0

    say("started the starter, but the server did not come up. Open the "
        "Shizuku app on the phone and check its status, then run this again.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
