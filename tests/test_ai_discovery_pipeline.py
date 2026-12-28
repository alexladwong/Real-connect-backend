"""Focused regression coverage for AI discovery candidate eligibility and ranking."""

import pytest
from django.http import QueryDict
from django.utils import timezone

from apps.accounts.models import AccountStatus, User
from apps.discovery import scoring, selectors
from apps.interests.models import Interest
from apps.profiles.models import Profile, ProfileLanguage, ProfileVisibility

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def _member(email):
    user = User.objects.create_user(
        email=email,
        password=PASSWORD,
        status=AccountStatus.ACTIVE,
        email_verified_at=timezone.now(),
    )
    Profile.objects.create(
        user=user,
        is_discoverable=True,
        is_incognito=False,
        visibility=ProfileVisibility.PUBLIC,
        relationship_intentions=["serious"],
    )
    return user


def test_ai_discovery_pipeline_keeps_verified_shared_profile():
    viewer = _member("pipeline-viewer@example.com")
    candidate = _member("pipeline-candidate@example.com")

    interest, _ = Interest.objects.get_or_create(
        name="Pipeline Travel",
        defaults={"slug": "pipeline-travel", "category": "travel", "is_active": True},
    )
    if not interest.is_active:
        interest.is_active = True
        interest.save(update_fields=["is_active"])
    language, _ = ProfileLanguage.objects.get_or_create(
        code="PIPE",
        defaults={"name": "Pipeline Language"},
    )

    for member in (viewer, candidate):
        member.profile.interests.add(interest)
        member.profile.languages.add(language)

    base = selectors.base_candidate_queryset(viewer)
    assert base.filter(pk=candidate.pk).exists(), (
        "Candidate was removed by base discovery eligibility; inspect status, "
        "verification, visibility, discoverability, incognito, block, swipe, and match filters."
    )

    params = QueryDict("", mutable=True)
    params.appendlist("intentions", "serious")
    params.appendlist("interests", str(interest.pk))
    filtered = selectors.apply_filters(base, viewer, params)
    assert filtered.filter(pk=candidate.pk).exists(), (
        "Candidate passed base eligibility but was removed by intention/interest filters."
    )

    score, factors = scoring.score_pair(viewer, candidate)
    assert score > 0, f"Candidate passed discovery filters but scored zero: {factors}"
