import pytest


@pytest.fixture(autouse=True)
def _disable_throttling(settings):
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
    # Staff MFA enforcement is covered by dedicated tests; keep it off here so
    # role-based admin tests can authenticate without a TOTP device.
    settings.REQUIRE_MFA_FOR_STAFF = False
