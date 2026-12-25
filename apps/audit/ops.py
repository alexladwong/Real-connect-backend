"""Admin operations API: dashboard metrics, analytics, subscriptions, staff
roles and system health.

All endpoints are staff-only via HasRole; every mutation writes an AuditLog.
"""
import logging
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from rest_framework import serializers, status
from drf_spectacular.utils import extend_schema, inline_serializer

from apps.accounts.models import LoginEvent, User
from apps.audit.models import StaffRole, StaffRoleAssignment, SupportCase, SupportCaseStatus
from apps.common.api_view import ApiView
from apps.common.pagination import api_response
from apps.common.permissions import HasRole
from apps.common.schema import ok
from apps.matchmaking.models import Match
from apps.messaging.models import Message
from apps.moderation.models import AppealStatus, ModerationAction, ModerationAppeal
from apps.payments.models import Payment, PaymentStatus
from apps.profiles.models import Profile
from apps.safety.models import Report, ReportStatus
from apps.subscriptions.models import MembershipPlan, Subscription, SubscriptionStatus
from apps.verification.models import VerificationRequest, VerificationStatus
from apps.audit.views import ADMIN_ROLES, _audit
from apps.payments.views import FINANCE_ROLES

logger = logging.getLogger(__name__)

ANALYTICS_ROLES = ADMIN_ROLES + (StaffRole.ANALYTICS_VIEWER,)
STAFF_ADMIN_ROLES = (StaffRole.SUPER_ADMIN, StaffRole.ADMIN)

BILLING_CYCLE_MONTHS = {"weekly": 0.25, "monthly": 1, "quarterly": 3, "yearly": 12}


def _aware(d: date, t: time) -> datetime:
    return timezone.make_aware(datetime.combine(d, t))


def _parse_range(request):
    """Return (start_dt, end_dt, days, start_date, end_date)."""
    today = timezone.localdate()
    days_param = request.query_params.get("days")
    from_param = request.query_params.get("from")
    to_param = request.query_params.get("to")
    try:
        start_date = date.fromisoformat(from_param) if from_param else today - timedelta(days=29)
        end_date = date.fromisoformat(to_param) if to_param else today
    except ValueError:
        start_date, end_date = today - timedelta(days=29), today
    if end_date < start_date:
        start_date, end_date = end_date, start_date
    days = (end_date - start_date).days + 1
    if days_param and days_param.isdigit():
        days = min(max(int(days_param), 1), 365)
        start_date = today - timedelta(days=days - 1)
        end_date = today
    return _aware(start_date, time.min), _aware(end_date, time.max), days, start_date, end_date


def _daily_counts(qs, field="created_at"):
    rows = (
        qs.annotate(day=TruncDate(field))
        .values("day")
        .annotate(count=Count("id"))
        .order_by("day")
    )
    return [{"date": row["day"].isoformat(), "count": row["count"]} for row in rows]


def _daily_sums(qs, field="amount_cents", date_field="created_at"):
    rows = (
        qs.annotate(day=TruncDate(date_field))
        .values("day")
        .annotate(total=Sum(field))
        .order_by("day")
    )
    return [{"date": r["day"].isoformat(), "cents": r["total"] or 0} for r in rows]


def _active_user_series(start, end):
    rows = (
        LoginEvent.objects.filter(
            outcome=LoginEvent.Outcome.SUCCESS, created_at__gte=start, created_at__lte=end
        )
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(count=Count("user_id", distinct=True))
        .order_by("day")
    )
    return [{"date": r["day"].isoformat(), "count": r["count"]} for r in rows]


def _mrr_cents():
    total = 0
    subs = Subscription.objects.filter(
        status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING]
    ).select_related("plan")
    for sub in subs:
        months = BILLING_CYCLE_MONTHS.get(sub.plan.billing_cycle, 1)
        if months:
            total += round(sub.plan.price_cents / months)
    return total


def _recent_moderation(limit=5):
    actions = (
        ModerationAction.objects.select_related("actor", "target_user")
        .order_by("-created_at")[:limit]
    )
    return [
        {
            "id": str(a.id),
            "action": a.action,
            "reason": a.reason[:200],
            "target_user_id": str(a.target_user_id) if a.target_user_id else None,
            "actor_email": a.actor.email if a.actor else None,
            "created_at": a.created_at.isoformat(),
        }
        for a in actions
    ]


class AdminDashboardView(ApiView):
    permission_classes = [HasRole]
    required_roles = ANALYTICS_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer("DashboardData", {"dashboard": serializers.DictField()}),
            "DashboardResponse",
        )
    )
    def get(self, request):
        start, end, days, start_date, end_date = _parse_range(request)
        in_range = {"created_at__gte": start, "created_at__lte": end}

        payments_qs = Payment.objects.filter(status=PaymentStatus.SUCCEEDED, **in_range)

        metrics = {
            "users_total": User.objects.count(),
            "users_new": User.objects.filter(**in_range).count(),
            "active_users": LoginEvent.objects.filter(
                outcome=LoginEvent.Outcome.SUCCESS, **in_range
            ).values("user_id").distinct().count(),
            "verified_users": VerificationRequest.objects.filter(
                status=VerificationStatus.APPROVED
            ).values("user_id").distinct().count(),
            "pending_verifications": VerificationRequest.objects.filter(
                status__in=[VerificationStatus.PENDING, VerificationStatus.IN_REVIEW]
            ).count(),
            "suspended_users": User.objects.filter(status="suspended").count(),
            "active_subscriptions": Subscription.objects.filter(
                status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING]
            ).count(),
            "mrr_cents": _mrr_cents(),
            "payments_succeeded_count": payments_qs.count(),
            "payments_succeeded_cents": payments_qs.aggregate(total=Sum("amount_cents"))["total"] or 0,
            "pending_reports": Report.objects.filter(
                status__in=[ReportStatus.OPEN, ReportStatus.IN_REVIEW]
            ).count(),
            "open_support_cases": SupportCase.objects.filter(
                status__in=[SupportCaseStatus.OPEN, SupportCaseStatus.IN_PROGRESS]
            ).count(),
            "pending_appeals": ModerationAppeal.objects.filter(status=AppealStatus.PENDING).count(),
        }

        trends = {
            "registrations": _daily_counts(User.objects.filter(**in_range)),
            "matches": _daily_counts(
                Match.objects.filter(matched_at__gte=start, matched_at__lte=end),
                field="matched_at",
            ),
            "messages": _daily_counts(Message.objects.filter(**in_range)),
            "payments": _daily_counts(payments_qs),
            "subscriptions": _daily_counts(
                Subscription.objects.filter(**in_range, status=SubscriptionStatus.ACTIVE)
            ),
        }

        return api_response({
            "range": {
                "from": start_date.isoformat(),
                "to": end_date.isoformat(),
                "days": days,
            },
            "metrics": metrics,
            "trends": trends,
            "recent_moderation": _recent_moderation(),
        })


class AdminAnalyticsView(ApiView):
    permission_classes = [HasRole]
    required_roles = ANALYTICS_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer("AnalyticsData", {"analytics": serializers.DictField()}),
            "AnalyticsResponse",
        )
    )
    def get(self, request):
        start, end, days, start_date, end_date = _parse_range(request)
        in_range = {"created_at__gte": start, "created_at__lte": end}

        geography = list(
            Profile.objects.exclude(country_code="")
            .values("country_code")
            .annotate(count=Count("id"))
            .order_by("-count")[:25]
        )

        return api_response({
            "range": {"from": start_date.isoformat(), "to": end_date.isoformat(), "days": days},
            "series": {
                "registrations": _daily_counts(User.objects.filter(**in_range)),
                "active_users": _active_user_series(start, end),
                "matches": _daily_counts(
                    Match.objects.filter(matched_at__gte=start, matched_at__lte=end),
                    field="matched_at",
                ),
                "messages": _daily_counts(Message.objects.filter(**in_range)),
                "payments_cents": _daily_sums(
                    Payment.objects.filter(status=PaymentStatus.SUCCEEDED, **in_range)
                ),
            },
            "breakdowns": {
                "geography": geography,
                "account_status": dict(
                    User.objects.values("status").annotate(count=Count("id")).values_list("status", "count")
                ),
                "subscription_status": dict(
                    Subscription.objects.values("status").annotate(count=Count("id")).values_list("status", "count")
                ),
                "verification_status": dict(
                    VerificationRequest.objects.values("status").annotate(count=Count("id")).values_list("status", "count")
                ),
                "report_categories": dict(
                    Report.objects.values("category").annotate(count=Count("id")).values_list("category", "count")
                ),
                "login_outcomes": dict(
                    LoginEvent.objects.filter(**in_range)
                    .values("outcome").annotate(count=Count("id")).values_list("outcome", "count")
                ),
            },
        })


class AdminSubscriptionSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)
    plan_tier = serializers.CharField(source="plan.tier", read_only=True)
    plan_name = serializers.CharField(source="plan.name", read_only=True)

    class Meta:
        model = Subscription
        fields = (
            "id", "user_email", "plan_tier", "plan_name", "status",
            "current_period_start", "current_period_end", "cancel_at_period_end",
            "provider", "created_at",
        )
        read_only_fields = fields


class AdminSubscriptionListView(ApiView):
    permission_classes = [HasRole]
    required_roles = FINANCE_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer(
                "AdminSubscriptionListData",
                {"subscriptions": AdminSubscriptionSerializer(many=True)},
            ),
            "AdminSubscriptionListResponse",
        )
    )
    def get(self, request):
        qs = Subscription.objects.select_related("user", "plan").order_by("-created_at")
        status_filter = request.query_params.get("status")
        email = request.query_params.get("email")
        if status_filter:
            qs = qs.filter(status=status_filter)
        if email:
            qs = qs.filter(user__email__icontains=email)
        return api_response({
            "subscriptions": AdminSubscriptionSerializer(qs[:200], many=True).data,
        })


class AdminPlanSerializer(serializers.ModelSerializer):
    entitlements = serializers.SerializerMethodField()

    class Meta:
        model = MembershipPlan
        fields = (
            "id", "tier", "name", "description", "price_cents", "currency",
            "billing_cycle", "is_active", "sort_order", "entitlements",
        )
        read_only_fields = fields

    def get_entitlements(self, obj):
        return list(obj.entitlements.values_list("key", flat=True))


class AdminPlanListView(ApiView):
    permission_classes = [HasRole]
    required_roles = FINANCE_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer("AdminPlanListData", {"plans": AdminPlanSerializer(many=True)}),
            "AdminPlanListResponse",
        )
    )
    def get(self, request):
        plans = MembershipPlan.objects.prefetch_related("entitlements").order_by("sort_order", "price_cents")
        return api_response({"plans": AdminPlanSerializer(plans, many=True).data})


# ---------------------------------------------------------------------------
# Staff / role management
# ---------------------------------------------------------------------------

class StaffMemberSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id", "email", "status", "is_staff_user", "mfa_enabled",
            "email_verified_at", "created_at", "roles",
        )
        read_only_fields = fields

    def get_roles(self, obj):
        return [
            {"role": r.role, "is_active": r.is_active, "granted_at": r.created_at.isoformat()}
            for r in obj.staff_roles.all()
        ]


class AdminStaffListView(ApiView):
    permission_classes = [HasRole]
    required_roles = STAFF_ADMIN_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer("AdminStaffListData", {"staff": StaffMemberSerializer(many=True)}),
            "AdminStaffListResponse",
        )
    )
    def get(self, request):
        users = (
            User.objects.filter(is_staff_user=True)
            .prefetch_related("staff_roles")
            .order_by("email")[:200]
        )
        return api_response({"staff": StaffMemberSerializer(users, many=True).data})


class StaffRoleSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=StaffRole.choices)
    action = serializers.ChoiceField(choices=["grant", "revoke"])
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


PRIVILEGED_ROLES = {StaffRole.SUPER_ADMIN, StaffRole.ADMIN}


class AdminStaffRoleView(ApiView):
    serializer_class = StaffRoleSerializer
    permission_classes = [HasRole]
    required_roles = STAFF_ADMIN_ROLES

    @extend_schema(
        request=StaffRoleSerializer,
        responses=ok(inline_serializer("AdminStaffData", {"staff": StaffMemberSerializer()}), "AdminStaffResponse"),
    )
    def post(self, request, user_id):
        target = User.objects.filter(id=user_id).first()
        if not target:
            return api_response(
                {"error": {"code": "not_found", "message": "User not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = StaffRoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        role, action = data["role"], data["action"]
        actor_roles = set(
            request.user.staff_roles.filter(is_active=True).values_list("role", flat=True)
        )

        if role in PRIVILEGED_ROLES and StaffRole.SUPER_ADMIN not in actor_roles:
            return api_response(
                {"error": {"code": "forbidden", "message": "Only a super administrator can manage admin roles."}},
                status=status.HTTP_403_FORBIDDEN,
            )
        if target.id == request.user.id:
            return api_response(
                {"error": {"code": "forbidden", "message": "You cannot modify your own roles."}},
                status=status.HTTP_403_FORBIDDEN,
            )

        assignment, _ = StaffRoleAssignment.objects.get_or_create(
            user=target, role=role,
            defaults={"granted_by": request.user},
        )
        if action == "grant":
            assignment.is_active = True
            assignment.granted_by = request.user
            assignment.save(update_fields=["is_active", "granted_by", "updated_at"])
            if not target.is_staff_user:
                target.is_staff_user = True
                target.save(update_fields=["is_staff_user", "updated_at"])
        else:
            assignment.is_active = False
            assignment.save(update_fields=["is_active", "updated_at"])

        _audit(request, f"admin.staff_role_{action}", "user", target.id, {
            "role": role, "reason": data.get("reason", "")[:200],
        })
        target = User.objects.prefetch_related("staff_roles").get(id=target.id)
        return api_response({"staff": StaffMemberSerializer(target).data})


class AdminStaffAccessSerializer(serializers.Serializer):
    is_staff_user = serializers.BooleanField()
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class AdminStaffAccessView(ApiView):
    serializer_class = AdminStaffAccessSerializer
    permission_classes = [HasRole]
    required_roles = (StaffRole.SUPER_ADMIN,)

    @extend_schema(
        request=AdminStaffAccessSerializer,
        responses=ok(inline_serializer("AdminStaffData", {"staff": StaffMemberSerializer()}), "AdminStaffAccessResponse"),
    )
    def post(self, request, user_id):
        target = User.objects.filter(id=user_id).first()
        if not target:
            return api_response(
                {"error": {"code": "not_found", "message": "User not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        serializer = AdminStaffAccessSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if target.id == request.user.id and not data["is_staff_user"]:
            return api_response(
                {"error": {"code": "forbidden", "message": "You cannot remove your own staff access."}},
                status=status.HTTP_403_FORBIDDEN,
            )
        target.is_staff_user = data["is_staff_user"]
        target.save(update_fields=["is_staff_user", "updated_at"])
        _audit(request, "admin.staff_access", "user", target.id, {
            "is_staff_user": data["is_staff_user"], "reason": data.get("reason", "")[:200],
        })
        target = User.objects.prefetch_related("staff_roles").get(id=target.id)
        return api_response({"staff": StaffMemberSerializer(target).data})


# ---------------------------------------------------------------------------
# System health
# ---------------------------------------------------------------------------

def _check_database():
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return {"status": "operational", "detail": "PostgreSQL reachable"}
    except Exception as exc:
        logger.warning("DB health check failed: %s", exc)
        return {"status": "unavailable", "detail": "Database unreachable"}


def _check_redis():
    try:
        cache.set("health:ping", "1", timeout=5)
        if cache.get("health:ping") == "1":
            return {"status": "operational", "detail": "Redis reachable"}
        return {"status": "degraded", "detail": "Cache backend did not round-trip"}
    except Exception as exc:
        logger.warning("Redis health check failed: %s", exc)
        return {"status": "unavailable", "detail": "Redis unreachable"}


def _check_celery():
    try:
        from config.celery import app as celery_app
        replies = celery_app.control.inspect(timeout=1.5).ping()
        if replies:
            return {"status": "operational", "detail": f"{len(replies)} worker(s) responding"}
        return {"status": "degraded", "detail": "No Celery workers responding to ping"}
    except Exception as exc:
        logger.warning("Celery health check failed: %s", exc)
        return {"status": "unavailable", "detail": "Celery broker unreachable"}


def _configured(present: bool, detail: str = ""):
    return {
        "status": "configured" if present else "unavailable",
        "detail": detail or ("Credentials configured" if present else "Not configured"),
    }


class AdminSystemHealthView(ApiView):
    permission_classes = [HasRole]
    required_roles = STAFF_ADMIN_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer("SystemHealthData", {"health": serializers.DictField()}),
            "SystemHealthResponse",
        )
    )
    def get(self, request):
        installed = " ".join(str(a) for a in settings.INSTALLED_APPS)
        checks = {
            "database": _check_database(),
            "redis": _check_redis(),
            "celery": _check_celery(),
            "email": _configured(
                bool(settings.EMAIL_HOST_USER) or "console" in settings.EMAIL_BACKEND,
                f"backend={settings.EMAIL_BACKEND.rsplit('.', 1)[-1]}",
            ),
            "stripe": _configured(
                bool(settings.STRIPE_SECRET_KEY and settings.STRIPE_WEBHOOK_SECRET),
                "Stripe API + webhook secret",
            ),
            "gosente": _configured(
                bool(settings.GOSENTE_API_KEY and settings.GOSENTE_SECRET_KEY),
                "GosentePay API + secret key",
            ),
            "identity_verification": _configured(
                bool(
                    (settings.IDENTITY_VERIFICATION_PROVIDER == "persona" and settings.PERSONA_API_KEY)
                    or (settings.IDENTITY_VERIFICATION_PROVIDER == "sumsub"
                        and settings.SUMSUB_APP_TOKEN and settings.SUMSUB_SECRET_KEY)
                ),
                f"provider={settings.IDENTITY_VERIFICATION_PROVIDER}",
            ),
            "geocoding": _configured(
                settings.GEOCODING_PROVIDER == "nominatim" or bool(settings.GEOCODING_API_KEY),
                f"provider={settings.GEOCODING_PROVIDER}",
            ),
            "storage": {
                "status": "configured",
                "detail": settings.STORAGES["default"]["BACKEND"].rsplit(".", 1)[-1],
            },
            "axes": {
                "status": "operational" if "axes" in installed else "unavailable",
                "detail": "django-axes" if "axes" in installed else "not installed",
            },
        }
        statuses = {c["status"] for c in checks.values()}
        overall = "operational" if statuses <= {"operational", "configured"} else "degraded"
        return api_response({
            "overall": overall,
            "checked_at": timezone.now().isoformat(),
            "checks": checks,
        })
