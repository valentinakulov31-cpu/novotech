import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections

from shop.services.mail_queue import deliver_next
from shop.services.mail_transport import MailNotConfigured, notification_transport


class Command(BaseCommand):
    help = "Отправка уведомлений о заказах и заявках"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Обработать одно письмо и завершить работу")

    def handle(self, *args, **options):
        waiting = False
        while True:
            close_old_connections()
            try:
                transport = notification_transport()
            except MailNotConfigured:
                warning = "Почта не настроена. Письма остаются в очереди."
                if options["once"]:
                    raise CommandError(warning)
                if not waiting:
                    self.stderr.write(warning)
                waiting = True
                time.sleep(10)
                continue
            waiting = False
            processed = deliver_next(*transport)
            if options["once"]:
                return
            if not processed:
                time.sleep(4)
