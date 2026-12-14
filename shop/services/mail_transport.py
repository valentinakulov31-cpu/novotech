import json
import os
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage, get_connection
from django.core.mail.backends.smtp import EmailBackend
from django.core.validators import validate_email
from django.views.decorators.debug import sensitive_variables


class MailNotConfigured(Exception):
    pass


def _mailbox_path():
    if not settings.NOTIFICATION_MAIL_DIR:
        raise MailNotConfigured
    return Path(settings.NOTIFICATION_MAIL_DIR) / "mailru.json"


@sensitive_variables()
def _mailru_connection(address, password):
    if not isinstance(address, str) or not isinstance(password, str):
        raise MailNotConfigured
    validate_email(address)
    if not address.lower().endswith("@mail.ru") or not password:
        raise MailNotConfigured
    return EmailBackend(
        host="smtp.mail.ru", port=465, use_ssl=True, use_tls=False,
        username=address, password=password, timeout=settings.EMAIL_TIMEOUT,
    )


@sensitive_variables()
def notification_transport():
    if settings.NOTIFICATION_MAIL_DIR:
        path = _mailbox_path()
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            pass
        except OSError:
            raise MailNotConfigured from None
        else:
            try:
                data = json.loads(raw)
                return _mailru_connection(data["address"], data["password"]), data["address"]
            except (KeyError, TypeError, ValidationError, ValueError):
                raise MailNotConfigured from None

    # Console, dummy and file backends must never acknowledge a real delivery.
    if settings.EMAIL_BACKEND != "django.core.mail.backends.smtp.EmailBackend":
        raise MailNotConfigured
    if not settings.EMAIL_HOST or not settings.DEFAULT_FROM_EMAIL or (settings.EMAIL_USE_TLS and settings.EMAIL_USE_SSL):
        raise MailNotConfigured
    if settings.EMAIL_HOST_USER and (
        not settings.EMAIL_HOST_PASSWORD or not (settings.EMAIL_USE_TLS or settings.EMAIL_USE_SSL)
    ):
        raise MailNotConfigured
    return get_connection(), settings.DEFAULT_FROM_EMAIL


@sensitive_variables()
def configure_mailru(address, password):
    path = _mailbox_path()
    connection = _mailru_connection(address, password)
    # Never activate untested settings. Only the authenticated mailbox receives a test.
    test = EmailMessage(
        "НОВАТЕХ: проверка отправки",
        "Проверка отправки уведомлений о заказах и заявках с сайта НОВАТЕХ.",
        from_email=address, to=[address], connection=connection,
    )
    if test.send() != 1:
        raise MailNotConfigured
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    try:
        with temp:
            json.dump({"address": address, "password": password}, temp)
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)
