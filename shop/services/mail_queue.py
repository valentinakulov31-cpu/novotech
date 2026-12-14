import logging
import smtplib
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from shop.models import EmailDelivery, OrderEmailRecipient
from shop.services.order_email import delivery_message

log = logging.getLogger(__name__)
Status = EmailDelivery.Status
RETRY_MINUTES = (1, 5, 15, 60, 180, 360)


def enqueue_notifications(*, order=None, inquiry=None):
    recipients = OrderEmailRecipient.objects.filter(is_active=True).exclude(email="").order_by("id")
    seen = set()
    deliveries = []
    for recipient in recipients:
        address = recipient.email.strip()
        if not address or address.casefold() in seen:
            continue
        seen.add(address.casefold())
        deliveries.append(EmailDelivery(
            order=order, inquiry=inquiry, recipient=recipient, address=address,
        ))
    if not deliveries:
        log.warning("No active notification recipients for order=%s inquiry=%s",
                    getattr(order, "pk", None), getattr(inquiry, "pk", None))
        return
    EmailDelivery.objects.bulk_create(deliveries)


@transaction.atomic
def _claim():
    # A short DB lock, then a lease: SMTP must not hold any database locks.
    now = timezone.now()
    item = (
        EmailDelivery.objects.select_for_update(skip_locked=True)
        .filter(status__in=[Status.PENDING, Status.SENDING], next_attempt__lte=now)
        .order_by("next_attempt", "id").first()
    )
    if item:
        item.status = Status.SENDING
        item.attempts += 1
        item.next_attempt = now + timedelta(minutes=10)
        item.save(update_fields=["status", "attempts", "next_attempt"])
    return item


def _reason(exc):
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "Почтовый сервер отклонил логин или пароль приложения."
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "Почтовый сервер отклонил адрес получателя."
    if isinstance(exc, OSError):
        return "Ошибка соединения с почтовым сервером или отказ SMTP."
    return "Не удалось сформировать или отправить письмо."


def deliver_next(connection, sender):
    item = _claim()
    if item is None:
        return False
    current = EmailDelivery.objects.filter(pk=item.pk, status=Status.SENDING, attempts=item.attempts)
    if not OrderEmailRecipient.objects.filter(
        pk=item.recipient_id, is_active=True, email=item.address,
    ).exists():
        current.update(status=Status.CANCELLED, last_error="Получатель отключён, удалён или изменён.")
        return True
    try:
        if delivery_message(item, connection, sender).send() != 1:
            raise smtplib.SMTPException("No message accepted")
    except Exception as exc:
        # SMTP exceptions may contain credentials, addresses or the original message.
        log.warning("Notification id=%s attempt=%s error=%s", item.pk, item.attempts, type(exc).__name__)
        if item.attempts > len(RETRY_MINUTES):
            current.update(status=Status.FAILED, last_error=_reason(exc))
        else:
            retry = timezone.now() + timedelta(minutes=RETRY_MINUTES[item.attempts - 1])
            current.update(status=Status.PENDING, last_error=_reason(exc), next_attempt=retry)
    else:
        current.update(status=Status.SENT, sent_at=timezone.now(), last_error="")
    return True
