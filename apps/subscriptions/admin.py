from django.contrib import admin

from apps.subscriptions.models import MembershipPlan, PlanEntitlement, Subscription


@admin.register(MembershipPlan)
class MembershipPlanAdmin(admin.ModelAdmin):
    list_display = ("tier", "name", "price_cents", "currency", "billing_cycle", "is_active", "sort_order")
    list_filter = ("tier", "billing_cycle", "is_active")
    readonly_fields = ("created_at", "updated_at")


class EntitlementInline(admin.TabularInline):
    model = PlanEntitlement
    extra = 0


MembershipPlanAdmin.inlines = [EntitlementInline]


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "plan", "status", "current_period_end", "cancel_at_period_end", "provider", "created_at")
    list_filter = ("status", "plan", "provider")
    search_fields = ("user__email", "provider_subscription_id")
    readonly_fields = ("created_at", "updated_at")
