import os
import signal
import socket
import subprocess
import time
from pathlib import Path

CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/opt/google/chrome/chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
]

LOCK_FILES = ("SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile")


def chrome_path():
    for path in CHROME_PATHS:
        if Path(path).exists():
            return path
    return None


def port_open(port):
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _clear_locks(profile_dir):
    for name in LOCK_FILES:
        target = Path(profile_dir) / name
        try:
            if target.exists() or target.is_symlink():
                target.unlink()
        except OSError:
            pass


def launch(profile_dir, port, url="https://accounts.google.com/", proxy=None):
    exe = chrome_path()
    if not exe:
        raise RuntimeError("Chrome nahi mila - normal Chrome install karo.")
    Path(profile_dir).mkdir(parents=True, exist_ok=True)
    _clear_locks(profile_dir)

    args = [
        exe,
        f"--remote-debugging-port={port}",
        "--remote-debugging-address=127.0.0.1",
        "--remote-allow-origins=*",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-session-crashed-bubble",
        "--ignore-certificate-errors",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--password-store=basic",
    ]
    if proxy is not None:
        server = f"{proxy.protocol}://{proxy.host}:{proxy.port}"
        args.append(f"--proxy-server={server}")
        args.append("--proxy-bypass-list=<-loopback>")

    args.append(url)

    log = Path(profile_dir) / "chrome.log"
    handle = open(log, "wb")
    return subprocess.Popen(
        args, stdout=handle, stderr=handle, start_new_session=(os.name != "nt")
    )


def wait_port(port, timeout=35):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if port_open(port):
            return True
        time.sleep(0.5)
    return False


def log_text(profile_dir, limit=600):
    try:
        return (Path(profile_dir) / "chrome.log").read_text(errors="ignore")[-limit:]
    except OSError:
        return ""


def kill(proc):
    if proc is None:
        return
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=20)
            return
        except Exception:
            pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            time.sleep(1.5)
            if proc.poll() is None:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            return
        except Exception:
            pass
    try:
        proc.terminate()
    except Exception:
        pass



def profile_pids(profile_dir):
    if os.name == "nt":
        return []
    try:
        out = subprocess.run(
            ["pgrep", "-f", f"user-data-dir={profile_dir}"],
            capture_output=True, text=True, timeout=15,
        ).stdout
        return [int(x) for x in out.split() if x.isdigit()]
    except Exception:
        return []


def kill_profile(profile_dir):
    pids = profile_pids(profile_dir)
    if not pids:
        return 0
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + 6
    while time.time() < deadline and profile_pids(profile_dir):
        time.sleep(0.4)
    for pid in profile_pids(profile_dir):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return len(pids)
