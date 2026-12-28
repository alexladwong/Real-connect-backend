"""Audited wallet administration.

Wallet balances are never edited directly in Django admin. Staff corrections
must be posted through the append-only wallet ledger.
"""
import uuid

from django import forms
from django.contrib import admin, messages
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import path, reverse

from apps.wallet import services
from apps.wallet.models import (
    ActionCost,
    PointPackage,
    Wallet,
    WalletConfig,
    WalletTransaction,
)


class WalletAdjustmentForm(forms.Form):
    idempotency_key = forms.CharField(widget=forms.HiddenInput, max_length=160)
    amount = forms.IntegerField(
        label="Coin adjustment",
        help_text="Use a positive number to credit coins or a negative number to debit coins.",
    )
    reason = forms.CharField(
        max_length=300,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Required. Explain the payment, refund, grant, or transaction issue being corrected.",
    )


class WalletTransactionInline(admin.TabularInline):
    model = WalletTransaction
    extra = 0
    readonly_fields = (
        "tx_type", "amount", "balance_after", "reference", "description",
        "status", "idempotency_key", "actor", "created_at",
    )
    can_delete = False
    ordering = ["-created_at"]

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
    list_display = ("user", "balance", "created_at")
    search_fields = ("user__email",)
    inlines = [WalletTransactionInline]
    change_form_template = "admin/wallet/wallet/change_form.html"
    readonly_fields = ("balance", "created_at", "updated_at")
    fields = ("user", "balance", "created_at", "updated_at")

    def get_urls(self):
        custom = [
            path(
                "<path:object_id>/adjust/",
                self.admin_site.admin_view(self.adjust_view),
                name="wallet_wallet_adjust",
            ),
        ]
        return custom + super().get_urls()

    def change_view(self, request, object_id, form_url="", extra_context=None):
        extra_context = extra_context or {}
        extra_context["wallet_adjust_url"] = reverse(
            "admin:wallet_wallet_adjust", args=[object_id]
        )
        return super().change_view(request, object_id, form_url, extra_context)

    def adjust_view(self, request, object_id):
        wallet = get_object_or_404(Wallet.objects.select_related("user"), pk=object_id)
        if not self.has_change_permission(request, wallet):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied

        if request.method == "POST":
            form = WalletAdjustmentForm(request.POST)
            if form.is_valid():
                try:
                    tx = services.adjust(
                        user=wallet.user,
                        amount=form.cleaned_data["amount"],
                        reason=form.cleaned_data["reason"],
                        actor=request.user,
                        idempotency_key=form.cleaned_data["idempotency_key"],
                    )
                except services.InsufficientBalance as exc:
                    form.add_error("amount", f"Cannot debit below zero. Current balance: {exc.balance} coins.")
                except ValueError as exc:
                    form.add_error(None, str(exc))
                else:
                    messages.success(
                        request,
                        f"Wallet adjustment recorded: {tx.amount:+d} coins. New balance: {tx.balance_after} coins.",
                    )
                    return HttpResponseRedirect(
                        reverse("admin:wallet_wallet_change", args=[wallet.pk])
                    )
        else:
            form = WalletAdjustmentForm(initial={"idempotency_key": uuid.uuid4().hex})

        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": f"Adjust wallet — {wallet.user}",
            "wallet": wallet,
            "form": form,
            "original": wallet,
            "has_view_permission": self.has_view_permission(request, wallet),
            "has_change_permission": True,
        }
        return render(request, "admin/wallet/wallet/adjust.html", context)


@admin.register(WalletTransaction)
class WalletTransactionAdmin(admin.ModelAdmin):
    list_display = ("user", "tx_type", "amount", "balance_after", "status", "reference", "created_at")
    list_filter = ("tx_type", "status")
    search_fields = ("user__email", "reference", "idempotency_key")
    readonly_fields = (
        "wallet", "user", "tx_type", "amount", "balance_after", "reference",
        "description", "status", "idempotency_key", "actor", "metadata_safe", "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PointPackage)
class PointPackageAdmin(admin.ModelAdmin):
    list_display = ("name", "coins", "bonus_coins", "total_coins", "price_ugx", "price_usd_cents", "is_active", "sort_order")
    list_editable = ("is_active", "sort_order")
    list_filter = ("is_active",)


@admin.register(ActionCost)
class ActionCostAdmin(admin.ModelAdmin):
    list_display = ("key", "label", "cost_points", "is_active")
    list_editable = ("cost_points", "is_active")
    list_filter = ("is_active",)


@admin.register(WalletConfig)
class WalletConfigAdmin(admin.ModelAdmin):
    list_display = ("singleton_key", "welcome_points", "low_balance_threshold")
