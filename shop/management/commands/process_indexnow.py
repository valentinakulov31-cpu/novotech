import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from shop.services.indexnow import deliver_changes, initialize, read_key
from shop.services.indexnow_catalog import ProductSnapshot


class Command(BaseCommand):
    help = "Send public product changes to Yandex via IndexNow."

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--baseline", action="store_true", help="Record existing pages once without submitting")
        mode.add_argument("--once", action="store_true", help="Process at most one batch")

    def handle(self, *args, **options):
        try:
            key = read_key()
            if options["baseline"]:
                self.stdout.write(f"IndexNow baseline: {initialize()} products; sent=0")
                return
        except (ValueError, OSError) as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write("IndexNow worker started")
        snapshot = ProductSnapshot()
        while True:
            close_old_connections()
            count, status = deliver_changes(key, pages=snapshot.read())
            if count:
                message = f"IndexNow products={count} HTTP={status or 'unreachable'}"
                if status == 200:
                    self.stdout.write(message)
                elif options["once"]:
                    raise CommandError(message + "; retry scheduled")
                else:
                    self.stderr.write(message + "; retry scheduled")
            elif options["once"]:
                self.stdout.write("IndexNow: no changes due")
            if options["once"]:
                return
            time.sleep(60)
