from django.contrib import admin

from apps.payments.models import Payment, PaymentEvent, Refund


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    """Payments are provider-verified records; never hand-edit state here."""

    list_display = ("id", "user", "amount_cents", "currency", "status", "provider", "paid_at", "created_at")
    list_filter = ("status", "provider", "currency")
    search_fields = ("user__email", "provider_payment_id", "provider_checkout_id")


@admin.register(PaymentEvent)
class PaymentEventAdmin(ReadOnlyAdmin):
    list_display = ("event_id", "event_type", "processed", "created_at", "processed_at")
    list_filter = ("processed", "event_type")
    search_fields = ("event_id", "event_type")


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):
    list_display = ("payment", "amount_cents", "currency", "status", "processed_by", "created_at_payment")
    list_filter = ("status",)
    search_fields = ("payment__user__email", "provider_refund_id")
    readonly_fields = ("created_at", "updated_at")
