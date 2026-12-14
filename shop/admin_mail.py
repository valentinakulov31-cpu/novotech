import logging
import smtplib

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters

from shop.models import EmailDelivery, OrderEmailRecipient
from shop.services.mail_transport import MailNotConfigured, configure_mailru, notification_transport

logger = logging.getLogger(__name__)


class SenderForm(forms.Form):
    address = forms.EmailField(label="Ящик отправителя Mail.ru", max_length=254)
    password = forms.CharField(
        label="Пароль приложения", strip=False, max_length=256,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        help_text="Используйте отдельный пароль приложения для отправки писем, не пароль от почты.",
    )

    def clean_address(self):
        address = self.cleaned_data["address"].lower()
        if not address.endswith("@mail.ru"):
            raise forms.ValidationError("Укажите адрес с окончанием @mail.ru.")
        return address


@admin.register(EmailDelivery)
class EmailDeliveryAdmin(admin.ModelAdmin):
    change_list_template = "admin/shop/emaildelivery/list.html"
    list_display = ("source", "address", "status", "attempts", "created_at", "retry_time", "sent_at", "last_error")
    list_filter = ("status", "created_at")
    search_fields = ("address", "=order__id", "=inquiry__id")
    ordering = ("-created_at",)
    list_display_links = None
    actions = ("retry_failed",)

    @admin.display(description="Источник")
    def source(self, obj):
        return str(obj)

    @admin.display(description="Следующая попытка")
    def retry_time(self, obj):
        return obj.next_attempt if obj.status == EmailDelivery.Status.PENDING else None

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_retry_permission(self, request):
        return request.user.has_perm("shop.change_emaildelivery")

    @admin.action(description="Повторить отправку неудачных писем", permissions=["retry"])
    def retry_failed(self, request, queryset):
        count = queryset.filter(status=EmailDelivery.Status.FAILED).update(
            status=EmailDelivery.Status.PENDING, attempts=0, next_attempt=timezone.now(), last_error="",
        )
        self.message_user(request, f"Возвращено в очередь: {count}.")

    def get_urls(self):
        return [
            path("sender/", self.admin_site.admin_view(self.sender_view), name="shop_emaildelivery_sender"),
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        context = dict(extra_context or {})
        try:
            _, context["sender"] = notification_transport()
        except MailNotConfigured:
            context["sender"] = None
        context["recipient_count"] = OrderEmailRecipient.objects.filter(is_active=True).count()
        context["can_configure"] = request.user.is_superuser and bool(settings.NOTIFICATION_MAIL_DIR)
        return super().changelist_view(request, context)

    @method_decorator(sensitive_post_parameters("password"))
    def sender_view(self, request):
        if not request.user.is_superuser or not settings.NOTIFICATION_MAIL_DIR or not request.is_secure():
            raise PermissionDenied
        form = SenderForm(request.POST if request.method == "POST" else None)
        if form.is_valid():
            try:
                configure_mailru(**form.cleaned_data)
            except smtplib.SMTPAuthenticationError:
                form.add_error(None, "Mail.ru отклонил вход. Проверьте ящик и пароль приложения.")
            except (OSError, MailNotConfigured, ValueError) as exc:
                logger.warning("Cannot enable sender: %s", type(exc).__name__)
                form.add_error(None, "Не удалось подключить почту. Прежние настройки сохранены.")
            else:
                messages.success(request, "Mail.ru принял проверочное письмо. Отправитель подключён.")
                return redirect("admin:shop_emaildelivery_changelist")
        return TemplateResponse(request, "admin/shop/emaildelivery/sender.html", {
            **self.admin_site.each_context(request), "title": "Подключить почту Mail.ru", "form": form,
        })
