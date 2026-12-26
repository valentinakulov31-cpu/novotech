import time
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from shop.services.yandex_webmaster import sync_webmaster


class Command(BaseCommand):
    help = "Refresh search and recrawl reports from Yandex Webmaster (read-only)."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true")

    def handle(self, *args, **options):
        while True:
            try:
                token = Path("/run/webmaster/token").read_text(encoding="ascii").strip()
                if not token or not token.isprintable():
                    raise ValueError("Invalid Webmaster token")
                close_old_connections()
                pages, tasks = sync_webmaster(token)
                self.stdout.write(f"Webmaster: products in search={pages}, recrawl tasks={tasks}")
            except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
                reason = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
                message = f"Webmaster sync failed ({reason}); previous reports retained"
                if not options["loop"]:
                    raise CommandError(message) from None
                self.stderr.write(message)
                time.sleep(3600)
                continue
            if not options["loop"]:
                return
            time.sleep(21600)
