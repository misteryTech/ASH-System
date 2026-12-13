"""Runs the installed Rubix System web server, with no window.

Started at Windows start-up by the "Rubix System Server" scheduled task:
    python\\pythonw.exe -I rubix_server.py

Reads its settings from the data folder's .env (C:\\ProgramData\\Rubix System),
serves the system with Waitress on every network address (0.0.0.0) and the
port in SERVER_PORT, and writes its log to <data>\\logs\\server.log.
"""

import logging
import logging.handlers
import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("RUBIX_DATA_DIR") or Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Rubix System")


def setup_logging():
    log_dir = DATA_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        log_dir / "server.log", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    # pythonw has no console: send stray prints and tracebacks to the log too.
    stream = open(log_dir / "server-output.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream


def main():
    os.environ["RUBIX_DATA_DIR"] = str(DATA_DIR)
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    sys.path.insert(0, str(APP_DIR))
    setup_logging()
    log = logging.getLogger("rubix")

    from dotenv import dotenv_values

    env = dotenv_values(DATA_DIR / ".env")
    port = int(env.get("SERVER_PORT") or 8000)
    threads = int(env.get("SERVER_THREADS") or 8)

    from waitress import serve

    from config.wsgi import application

    import time

    while True:
        log.info("Rubix System starting on port %s (%s threads)", port, threads)
        try:
            serve(application, host="0.0.0.0", port=port, threads=threads, ident="Rubix System")
        except Exception:
            log.exception("Server stopped with an error; restarting in 10 seconds")
        time.sleep(10)


if __name__ == "__main__":
    main()
