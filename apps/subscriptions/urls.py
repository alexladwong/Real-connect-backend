from django.urls import path

from apps.subscriptions.views import (
    CancelSubscriptionView,
    CheckoutView,
    CurrentSubscriptionView,
    EntitlementsView,
    PlanListView,
)

urlpatterns = [
    path("plans/", PlanListView.as_view(), name="plan-list"),
    path("current/", CurrentSubscriptionView.as_view(), name="subscription-current"),
    path("entitlements/", EntitlementsView.as_view(), name="subscription-entitlements"),
    path("checkout/", CheckoutView.as_view(), name="subscription-checkout"),
    path("cancel/", CancelSubscriptionView.as_view(), name="subscription-cancel"),
]
