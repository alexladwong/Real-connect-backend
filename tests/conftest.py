import pytest


def _reseed_reference_data():
    """Re-create migration-seeded reference rows wiped by TransactionTestCase
    flushes (transaction=True tests truncate every table, including seeds)."""
    from apps.subscriptions.models import MembershipPlan, PlanEntitlement
    from apps.subscriptions.services import seed_default_plans
    from apps.wallet.models import ActionCost, PointPackage, WalletConfig

    seed_default_plans()
    for tier in ("premium", "elite"):
        plan = MembershipPlan.objects.filter(tier=tier).first()
        if plan:
            PlanEntitlement.objects.get_or_create(
                plan=plan, key="audio_calls", defaults={"value": {}},
            )

    WalletConfig.objects.update_or_create(
        singleton_key="default",
        defaults={"welcome_points": 100, "call_min_coins": 10},
    )
    for key, label, cost, desc in (
        ("message_send", "Send a message", 1, "One point per message for free members"),
        ("audio_call_minute", "Audio call minute", 10, "Ten points per started minute for free members"),
        ("profile_boost", "Profile boost", 50, "Elite profile boost for 30 minutes; 24-hour cooldown"),
    ):
        ActionCost.objects.update_or_create(
            key=key,
            defaults={"label": label, "cost_points": cost, "is_active": True, "description": desc},
        )
    PointPackage.objects.get_or_create(
        name="Starter Pack",
        defaults={
            "description": "500 Real-Connect coins",
            "coins": 500,
            "price_ugx": 70000,
            "price_usd_cents": 1900,
            "bonus_coins": 0,
            "is_active": True,
            "sort_order": 1,
        },
    )


@pytest.fixture(autouse=True)
def _ensure_reference_seeds(request):
    """Guarantee migration-seeded reference data exists before each DB test.

    ``transaction=True`` tests flush all tables on teardown, which deletes
    seeded plans/costs/packages. Re-seeding here keeps later tests independent
    of execution order.
    """
    is_db_test = (
        request.node.get_closest_marker("django_db") is not None
        or "db" in request.fixturenames
        or "transactional_db" in request.fixturenames
    )
    if not is_db_test:
        return
    request.getfixturevalue("db")  # ensure the test DB exists and access is unblocked
    from apps.wallet.models import ActionCost

    try:
        if ActionCost.objects.exists():
            return
    except Exception:
        return
    _reseed_reference_data()


@pytest.fixture(autouse=True)
def _disable_throttling(settings, monkeypatch):
    """Lift DRF throttle rates during tests; rate-limit behaviour is tested explicitly."""
    rf = settings.REST_FRAMEWORK
    rf["DEFAULT_THROTTLE_RATES"] = {
        "anon": "10000/minute",
        "user": "10000/minute",
        "auth": "10000/minute",
        "location": "10000/minute",
        "messaging": "10000/minute",
        "ai": "10000/minute",
    }
    rf["DEFAULT_THROTTLE_CLASSES"] = []
    # APIView and concrete views capture throttle classes at import time.
    # Load URL modules, then disable throttles on every APIView subclass so
    # request tests are deterministic. Dedicated throttle tests can override
    # the specific view class inside their own test.
    from django.urls import get_resolver
    from rest_framework.views import APIView

    def disable_view_throttles(patterns):
        for pattern in patterns:
            nested_patterns = getattr(pattern, "url_patterns", None)
            if nested_patterns is not None:
                disable_view_throttles(nested_patterns)
                continue
            callback = pattern.callback
            view_class = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
            if view_class and issubclass(view_class, APIView):
                monkeypatch.setattr(view_class, "throttle_classes", [], raising=False)

    monkeypatch.setattr(APIView, "throttle_classes", [])
    disable_view_throttles(get_resolver().url_patterns)
    # Staff MFA enforcement is covered by dedicated tests; keep it off here so
    # role-based admin tests can authenticate without a TOTP device.
    settings.REQUIRE_MFA_FOR_STAFF = False
    # Avoid requiring collectstatic manifest entries while rendering admin pages in tests.
    storages = dict(settings.STORAGES)
    storages["staticfiles"] = {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}
    settings.STORAGES = storages
