from django.urls import path

from apps.wallet.views import (
    ActionCostsView,
    PointPackagesView,
    PurchaseStatusView,
    PurchaseView,
    SpendView,
    WalletBalanceView,
    WalletTransactionsView,
)

urlpatterns = [
    path("balance/", WalletBalanceView.as_view(), name="wallet-balance"),
    path("transactions/", WalletTransactionsView.as_view(), name="wallet-transactions"),
    path("packages/", PointPackagesView.as_view(), name="wallet-packages"),
    path("costs/", ActionCostsView.as_view(), name="wallet-costs"),
    path("spend/", SpendView.as_view(), name="wallet-spend"),
    path("purchase/", PurchaseView.as_view(), name="wallet-purchase"),
    path("purchase/<uuid:payment_id>/", PurchaseStatusView.as_view(), name="wallet-purchase-status"),
]
