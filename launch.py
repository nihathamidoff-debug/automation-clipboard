"""Keep existing desktop shortcuts working after the scripts moved."""

from pathlib import Path
import ctypes
import json
import runpy
import subprocess
import sys
import time
from urllib.request import urlopen


def desktop():
    url = "http://127.0.0.1:5000/"

    def ready():
        try:
            with urlopen(url, timeout=0.5) as response:
                status = json.load(response)
                if status.get("message") == "Launcher running":
                    raise RuntimeError("Old Clipboard launcher is running. Close its terminal, then open clipboard2.bat again.")
                if status.get("launcher") != "Clipboard2":
                    raise RuntimeError("Another application is using port 5000.")
                return True
        except (OSError, ValueError, AttributeError):
            return False

    try:
        if not ready():
            subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve())])
            deadline = time.monotonic() + 15
            while not ready():
                if time.monotonic() >= deadline:
                    raise RuntimeError("Launcher did not start. Check port 5000 or run python launch.py.")
                time.sleep(0.25)
        subprocess.Popen([
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "--remote-debugging-port=9222",
            r"--user-data-dir=C:\chrome-debug",
            url + "index.html",
        ])
    except (OSError, RuntimeError) as exc:
        ctypes.windll.user32.MessageBoxW(0, str(exc), "Automation Clipboard", 16)


if __name__ == "__main__":
    if "--desktop" in sys.argv:
        desktop()
    else:
        launcher = Path(__file__).resolve().parent / "script" / "launch.py"
        runpy.run_path(str(launcher), run_name="__main__")
