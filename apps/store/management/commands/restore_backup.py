"""Restore a Rubix System backup made in Administration > Backup.

    manage.py restore_backup "C:\ProgramData\Rubix System\backups\rubix-backup-20261213-180000.zip"

THIS REPLACES EVERYTHING in the database (sales, stock, users, ...) with the
contents of the backup, and puts back the backed-up pictures. Stop the
server first, and make a fresh backup if the current data might be needed.
The database tables must exist (the installer or `manage.py migrate` makes
them); the backup must come from the same or an older version.
"""

import shutil
import tempfile
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Replace all data with the contents of a backup .zip (stop the server first)."

    def add_arguments(self, parser):
        parser.add_argument("backup", help="Path to the rubix-backup-....zip file")
        parser.add_argument("--yes", action="store_true", help="Don't ask for confirmation")

    def handle(self, *args, **options):
        path = Path(options["backup"])
        if not path.is_file():
            raise CommandError(f"File not found: {path}")
        try:
            zf = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise CommandError("That file is not a backup .zip.")
        with zf:
            if "data.json" not in zf.namelist():
                raise CommandError("That .zip has no data.json, so it is not a Rubix System backup.")
            if not options["yes"]:
                answer = input(
                    "This REPLACES ALL DATA in the database with the backup. Type RESTORE to continue: "
                )
                if answer.strip() != "RESTORE":
                    raise CommandError("Cancelled. Nothing was changed.")
            with tempfile.TemporaryDirectory() as tmp:
                data = Path(tmp) / "data.json"
                with zf.open("data.json") as src, open(data, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                self.stdout.write("Replacing the data...")
                with transaction.atomic():
                    call_command("flush", interactive=False, verbosity=0)
                    call_command("loaddata", str(data), verbosity=0)
            media_root = Path(settings.MEDIA_ROOT).resolve()
            restored = 0
            for member in zf.infolist():
                if member.is_dir() or not member.filename.startswith("media/"):
                    continue
                target = (media_root / member.filename[len("media/"):]).resolve()
                if media_root not in target.parents:
                    continue  # never write outside the media folder
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                restored += 1
        self.stdout.write(self.style.SUCCESS(f"Restored {path.name} ({restored} picture files). "
                                             "Start the server again."))
