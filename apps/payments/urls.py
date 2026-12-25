from django.urls import path

from apps.payments.views import (
    AdminPaymentListView,
    GosenteStatusView,
    GosenteWebhookView,
    PaymentHistoryView,
    PaymentMethodsView,
    RefundCreateView,
    StripeWebhookView,
)

urlpatterns = [
    path("webhook/", StripeWebhookView.as_view(), name="payment-webhook"),
    path("methods/", PaymentMethodsView.as_view(), name="payment-methods"),
    path("gosente/webhook/", GosenteWebhookView.as_view(), name="payment-gosente-webhook"),
    path("gosente/status/<str:ref>/", GosenteStatusView.as_view(), name="payment-gosente-status"),
    path("history/", PaymentHistoryView.as_view(), name="payment-history"),
    path("admin/", AdminPaymentListView.as_view(), name="payment-admin-list"),
    path("refunds/", RefundCreateView.as_view(), name="payment-refund"),
]
