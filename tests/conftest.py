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
        ("profile_boost", "Profile boost", 50, "Boost your profile in discovery for 24 hours"),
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
def _disable_throttling(settings):
    """Lift DRF throttle rates during tests; rate-limit behaviour is tested explicitly."""
    # Replace the setting rather than mutating its nested dictionary in
    # place. DRF caches API settings and listens for Django's setting_changed
    # signal; assignment makes the disabled test throttles take effect even
    # when API modules were imported before this fixture ran.
    settings.REST_FRAMEWORK = {
        **settings.REST_FRAMEWORK,
        "DEFAULT_THROTTLE_RATES": {
            "anon": "10000/minute",
            "user": "10000/minute",
            "auth": "10000/minute",
            "location": "10000/minute",
            "messaging": "10000/minute",
            "ai": "10000/minute",
        },
        "DEFAULT_THROTTLE_CLASSES": [],
    }
    # Staff MFA enforcement is covered by dedicated tests; keep it off here so
    # role-based admin tests can authenticate without a TOTP device.
    settings.REQUIRE_MFA_FOR_STAFF = False

    # APIView captures DEFAULT_THROTTLE_CLASSES when the class is imported.
    # Updating REST_FRAMEWORK later therefore does not clear throttles already
    # attached to APIView subclasses. Bypass them at the shared test boundary;
    # production throttle configuration remains unchanged.
    from rest_framework.views import APIView

    request.getfixturevalue("monkeypatch").setattr(
        APIView, "get_throttles", lambda self: []
    )
