import smtplib
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command, CommandError
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from shop.models import EmailDelivery, Inquiry, OrderEmailRecipient, OrderEmailSettings, PUBLISH_STATUS_PUBLISHED
from shop.services.mail_queue import deliver_next, RETRY_MINUTES
from shop.services.mail_transport import notification_transport, MailNotConfigured

SENDER = "sender@example.com"
Status = EmailDelivery.Status


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", NOTIFICATION_MAIL_DIR="")
class DeliveryTests(TestCase):
    def setUp(self):
        self.recipient = OrderEmailRecipient.objects.create(email="sales@example.com")
        self.backend = mail.get_connection()

    def submit(self, **fields):
        data = {"name": "Иван", "message": "Цена <b>трубы</b>?", "email": "buyer@example.com", **fields}
        response = self.client.post(reverse("inquiry-create"), data, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        return response.json()["id"]

    def deliver(self):
        return deliver_next(self.backend, SENDER)

    def test_inquiry_html_plain_text_and_separate_recipients(self):
        OrderEmailRecipient.objects.create(email="sales2@example.com")
        OrderEmailRecipient.objects.create(email="Sales@example.com")
        OrderEmailRecipient.objects.create(email="disabled@example.com", is_active=False)
        OrderEmailSettings.objects.create(
            notification_type="inquiry", subject="Вопрос: {{name}}", body_html="<p>{{message}}</p>",
            status=PUBLISH_STATUS_PUBLISHED,
        )
        self.submit(name="Иван\r\nBcc: extra@example.org", consent=True)
        self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(self.deliver())
        self.assertTrue(self.deliver())
        self.assertFalse(self.deliver())
        self.assertCountEqual([m.to for m in mail.outbox], [["sales@example.com"], ["sales2@example.com"]])
        m = mail.outbox[0]
        self.assertNotIn("\n", m.subject)
        self.assertEqual(m.reply_to, ["buyer@example.com"])
        self.assertEqual(m.from_email, SENDER)
        self.assertIn("Цена <b>трубы</b>?", m.body)
        self.assertIn("&lt;b&gt;трубы&lt;/b&gt;", m.alternatives[0][0])

    def test_phone_only(self):
        self.submit(phone="+79991112233", email="")
        self.deliver()
        self.assertFalse(mail.outbox[0].reply_to)
        self.assertIn("+79991112233", mail.outbox[0].body)

    def test_queue_and_source_roll_back_together(self):
        with transaction.atomic():
            self.submit()
            self.assertTrue(EmailDelivery.objects.exists())
            transaction.set_rollback(True)
        self.assertFalse(EmailDelivery.objects.exists())
        self.assertFalse(Inquiry.objects.exists())

    def test_does_not_send_to_changed_or_disabled_recipient(self):
        self.submit()
        self.recipient.email = "someone@example.com"
        self.recipient.save()
        self.deliver()
        self.submit()
        self.recipient.is_active = False
        self.recipient.save()
        self.deliver()
        self.assertFalse(mail.outbox)
        self.assertEqual(EmailDelivery.objects.filter(status=Status.CANCELLED).count(), 2)

    def test_retry_is_per_recipient_and_errors_are_redacted(self):
        OrderEmailRecipient.objects.create(email="other@example.com")
        self.submit()
        with patch.object(self.backend, "send_messages", side_effect=smtplib.SMTPAuthenticationError(535, b"secret")):
            with self.assertLogs("shop.services.mail_queue", "WARNING") as logs:
                self.deliver()
        self.assertNotIn("secret", str(logs.output))
        retry = EmailDelivery.objects.get(status=Status.PENDING, attempts=1)
        self.assertNotIn("secret", retry.last_error)
        self.assertTrue(self.deliver())
        self.assertFalse(self.deliver())
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotEqual(mail.outbox[0].to, [retry.address])
        retry.next_attempt = timezone.now()
        retry.save()
        self.assertTrue(self.deliver())
        self.assertEqual(mail.outbox[1].to, [retry.address])
        self.assertFalse(self.deliver())

    def test_stalled_work_resumes_and_zero_sent_is_not_success(self):
        self.submit()
        EmailDelivery.objects.update(status=Status.SENDING, next_attempt=timezone.now() + timedelta(minutes=1))
        self.assertFalse(self.deliver())
        EmailDelivery.objects.update(next_attempt=timezone.now(), attempts=len(RETRY_MINUTES))
        with patch.object(self.backend, "send_messages", return_value=0):
            self.assertTrue(self.deliver())
        self.assertEqual(EmailDelivery.objects.get().status, Status.FAILED)
        self.assertFalse(self.deliver())

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend")
    def test_missing_smtp_does_not_consume_attempts_or_dump_personal_data(self):
        self.submit()
        with self.assertRaises(CommandError):
            call_command("process_mail", once=True)
        self.assertEqual(EmailDelivery.objects.get().attempts, 0)
        with patch("shop.management.commands.process_mail.notification_transport", return_value=(self.backend, SENDER)):
            call_command("process_mail", once=True)
        self.assertEqual(EmailDelivery.objects.get().status, Status.SENT)


class SenderAdminTests(TestCase):
    def setUp(self):
        self.url = reverse("admin:shop_emaildelivery_sender")
        self.journal = reverse("admin:shop_emaildelivery_changelist")
        self.account = get_user_model().objects.create_superuser(username="mail-admin", password="not-real")
        self.client.force_login(self.account)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.enable = self.settings(NOTIFICATION_MAIL_DIR=self.directory.name)
        self.enable.enable()
        self.addCleanup(self.enable.disable)
        self.payload = {"address": "test@mail.ru", "password": "app-password-placeholder"}

    def test_only_superusers_on_https(self):
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.account.is_superuser = False
        self.account.save()
        self.assertEqual(self.client.get(self.url, secure=True).status_code, 403)

    def test_invalid_saved_mailbox_pauses_delivery_and_admin_still_opens(self):
        path = Path(self.directory.name) / "mailru.json"
        for data in ('{', 'null', '{"address":"invalid","password":"test"}'):
            path.write_text(data, encoding="utf-8")
            with self.assertRaises(MailNotConfigured):
                notification_transport()
            self.assertContains(self.client.get(self.journal, secure=True), "Почта не подключена")

    def test_retry_action_does_not_repeat_sent_messages(self):
        inquiry = Inquiry.objects.create(name="Иван", phone="123")
        statuses = [Status.SENT, Status.FAILED, Status.CANCELLED, Status.SENDING, Status.PENDING]
        for status in statuses:
            EmailDelivery.objects.create(inquiry=inquiry, address=f"{status}@example.com", status=status)
        response = self.client.post(self.journal, {
            "action": "retry_failed", "_selected_action": list(EmailDelivery.objects.values_list("pk", flat=True)),
        }, secure=True)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(EmailDelivery.objects.order_by("pk").values_list("status", flat=True)),
                         [Status.SENT, Status.PENDING, Status.CANCELLED, Status.SENDING, Status.PENDING])

    @patch("shop.services.mail_transport.EmailBackend.send_messages", return_value=1)
    def test_test_mail_to_sender_only_and_atomic_update(self, send):
        self.assertContains(self.client.get(self.journal, secure=True), "Почта не подключена")
        response = self.client.post(self.url, self.payload, secure=True)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(send.call_args.args[0][0].to, ["test@mail.ru"])
        backend, address = notification_transport()
        self.assertTrue(backend.use_ssl)
        self.assertEqual((backend.host, backend.port, address), ("smtp.mail.ru", 465, "test@mail.ru"))
        send.side_effect = smtplib.SMTPAuthenticationError(535, b"wrong")
        response = self.client.post(self.url, {**self.payload, "password": "invalid-hidden-secret"}, secure=True)
        self.assertNotContains(response, "invalid-hidden-secret")
        self.assertEqual(notification_transport()[0].password, self.payload["password"])
        self.assertContains(self.client.get(self.journal, secure=True), "test@mail.ru")

    @patch("shop.services.mail_transport.EmailBackend.send_messages", return_value=0)
    def test_test_failure_does_not_activate_settings(self, send):
        response = self.client.post(self.url, self.payload, secure=True)
        self.assertContains(response, "Не удалось подключить")
        self.assertFalse(list(Path(self.directory.name).iterdir()))
        with self.assertRaises(MailNotConfigured):
            notification_transport()
