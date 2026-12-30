"""Database backups (Administration > Backup).

A backup is one .zip file in settings.BACKUP_DIR:

    data.json   every record in the database (Django dumpdata, natural keys)
    media/...   uploaded pictures (product photos, logos, IDs, receipts).
                Waiting-area videos are left out: they are large and can be
                uploaded again.

The zip comment holds a short JSON summary (when, who, version, counts) so
the backup list can be shown without opening each file.

Restore with:  manage.py restore_backup <file.zip>  (see that command).
"""

import io
import json
import logging
import re
import shutil
import threading
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

log = logging.getLogger(__name__)

NAME_RE = re.compile(r"^rubix-backup-\d{8}-\d{6}(-auto)?\.zip$")
EXCLUDE = ["contenttypes", "auth.permission", "sessions"]
SKIP_MEDIA = ("shop/videos/",)
_lock = threading.Lock()


class BackupError(Exception):
    pass


def backup_dir():
    path = Path(settings.BACKUP_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _counts():
    from apps.accounts.models import User
    from apps.inventory.models import Product
    from apps.sales.models import Customer, Sale

    return {
        "users": User.objects.count(),
        "products": Product.all_objects.count(),
        "customers": Customer.objects.count(),
        "sales": Sale.objects.count(),
    }


def _media_files():
    root = Path(settings.MEDIA_ROOT)
    if not root.exists():
        return []
    files = []
    for path in root.rglob("*"):
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            if not rel.startswith(SKIP_MEDIA):
                files.append((path, rel))
    return files


def create_backup(user=None, automatic=False, now=None):
    """Make a backup and return its Path. Raises BackupError."""
    from config.version import VERSION

    if not _lock.acquire(blocking=False):
        raise BackupError("A backup is already being made. Try again in a moment.")
    try:
        now = now or timezone.localtime()
        name = f"rubix-backup-{now:%Y%m%d-%H%M%S}{'-auto' if automatic else ''}.zip"
        folder = backup_dir()
        final = folder / name
        partial = folder / (name + ".part")
        info = {
            "created": now.isoformat(timespec="seconds"),
            "by": (user.get_full_name() or user.username) if user else "Automatic",
            "automatic": automatic,
            "version": VERSION,
            "counts": _counts(),
        }
        try:
            with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
                with zf.open("data.json", "w", force_zip64=True) as raw:
                    text = io.TextIOWrapper(raw, encoding="utf-8")
                    call_command("dumpdata", natural_foreign=True, exclude=EXCLUDE, indent=None, stdout=text)
                    text.flush()
                    text.detach()
                media = _media_files()
                for path, rel in media:
                    zf.write(path, f"media/{rel}")
                info["media_files"] = len(media)
                zf.comment = json.dumps(info).encode("utf-8")[:65000]
            partial.replace(final)
        except Exception as exc:
            partial.unlink(missing_ok=True)
            log.exception("Backup failed")
            raise BackupError(f"The backup could not be made: {exc}")
        _copy_and_prune(final)
        return final
    finally:
        _lock.release()


def _copy_and_prune(path):
    from .models import StoreSettings

    s = StoreSettings.load()
    if s.backup_copy_dir:
        try:
            target = Path(s.backup_copy_dir)
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target / path.name)
            cache.delete("backup:copy_error")
        except OSError as exc:
            log.warning("Backup copy to %s failed: %s", s.backup_copy_dir, exc)
            cache.set("backup:copy_error", f"Couldn't copy to {s.backup_copy_dir}: {exc}", None)
    backups = list_backups()
    for old in backups[s.backup_keep:]:
        old["path"].unlink(missing_ok=True)


def read_info(path):
    try:
        with zipfile.ZipFile(path) as zf:
            return json.loads(zf.comment.decode("utf-8") or "{}")
    except (OSError, zipfile.BadZipFile, ValueError):
        return {}


def list_backups():
    """Newest first: [{"name", "path", "size", "modified", "info"}]."""
    folder = backup_dir()
    rows = []
    for path in folder.iterdir():
        if path.is_file() and NAME_RE.match(path.name):
            stat = path.stat()
            rows.append({
                "name": path.name,
                "path": path,
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.get_current_timezone()),
                "info": read_info(path),
            })
    rows.sort(key=lambda r: r["name"], reverse=True)
    return rows


def backup_path(name):
    """The Path of a backup by file name, or None (never outside the folder)."""
    if not NAME_RE.match(name or ""):
        return None
    path = backup_dir() / name
    return path if path.is_file() else None


# ---------- automatic daily backup ----------

def auto_backup_due():
    from .models import StoreSettings

    if not StoreSettings.load().backup_auto:
        return False
    backups = list_backups()
    return not backups or timezone.now() - backups[0]["modified"] >= timedelta(hours=24)


def _run_auto():
    try:
        create_backup(automatic=True)
    except BackupError as exc:
        log.warning("Automatic backup skipped: %s", exc)
    finally:
        connection.close()


def maybe_start_auto_backup():
    """Called on requests; checks at most every 10 minutes and, when a daily
    backup is due, makes it in the background."""
    if not cache.add("backup:checked", True, 600):
        return False
    try:
        due = auto_backup_due()
    except Exception:
        log.exception("Couldn't check whether a backup is due")
        return False
    if due:
        threading.Thread(target=_run_auto, name="rubix-auto-backup", daemon=True).start()
    return due
