from django.contrib import admin

from apps.wallet.models import (
    ActionCost,
    PointPackage,
    Wallet,
    WalletConfig,
    WalletTransaction,
)


class WalletTransactionInline(admin.TabularInline):
    model = WalletTransaction
    extra = 0
    readonly_fields = ("tx_type", "amount", "balance_after", "reference", "description", "status", "idempotency_key", "created_at")
    can_delete = False
    ordering = ["-created_at"]

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
    list_display = ("user", "balance", "created_at")
    search_fields = ("user__email",)
    inlines = [WalletTransactionInline]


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
        # Ledger is append-only; corrections happen via reversal entries.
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
