"""Opens the installed Rubix System in the browser (desktop / Start menu
shortcuts):  pythonw.exe -I rubix_open.py [login|queue]

Reads the port from the data folder's .env each time, so the shortcuts keep
working if the port changes.
"""

import os
import sys
import webbrowser
from pathlib import Path

DATA_DIR = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Rubix System"
PAGES = {"login": "login/", "queue": "queue/", "shop": ""}


def server_port():
    try:
        for line in (DATA_DIR / ".env").read_text(encoding="utf-8").splitlines():
            if line.startswith("SERVER_PORT="):
                return line.split("=", 1)[1].strip().strip('"') or "8080"
    except OSError:
        pass
    return "8080"


page = PAGES.get(sys.argv[1] if len(sys.argv) > 1 else "login", "login/")
webbrowser.open(f"http://127.0.0.1:{server_port()}/{page}")
