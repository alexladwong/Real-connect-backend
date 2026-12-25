"""Persistence for the AI matchmaker: conversations, memory, usage, recommendations."""
from django.conf import settings
from django.db import models

from apps.common.models import TimeStampedModel


class AIConversation(TimeStampedModel):
    """A chat thread between a member and an AI feature (assistant, coach, ...)."""

    class Feature(models.TextChoices):
        ASSISTANT = "assistant", "AI Matchmaker assistant"
        COMPANION = "companion", "Relationship companion"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_conversations"
    )
    feature = models.CharField(max_length=30, choices=Feature.choices, default=Feature.ASSISTANT)
    title = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["user", "feature", "-updated_at"])]


class AIMessageRole(models.TextChoices):
    USER = "user", "User"
    ASSISTANT = "assistant", "Assistant"


class AIMessage(TimeStampedModel):
    """One turn in an AI conversation. ``payload`` carries structured UI data
    (e.g. recommendation cards) alongside the text reply."""

    conversation = models.ForeignKey(
        AIConversation, on_delete=models.CASCADE, related_name="messages"
    )
    role = models.CharField(max_length=10, choices=AIMessageRole.choices)
    content = models.TextField()
    payload = models.JSONField(default=dict, blank=True)
    provider = models.CharField(max_length=40, blank=True)
    model = models.CharField(max_length=80, blank=True)
    prompt_tokens = models.PositiveIntegerField(null=True, blank=True)
    completion_tokens = models.PositiveIntegerField(null=True, blank=True)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["conversation", "created_at"])]


class AIPreferenceSource(models.TextChoices):
    USER = "user", "Set by user"
    ASSISTANT = "assistant", "Suggested by assistant"


class AIPreference(TimeStampedModel):
    """A single remembered AI preference. Users can view, correct or delete
    each entry; nothing here is a sensitive psychological profile."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_preferences"
    )
    key = models.SlugField(max_length=60)
    value = models.JSONField(default=dict)
    source = models.CharField(
        max_length=20, choices=AIPreferenceSource.choices, default=AIPreferenceSource.USER
    )
    enabled = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "key"], name="unique_ai_preference_key")
        ]
        ordering = ["key"]


class AIUserSettings(TimeStampedModel):
    """Per-user AI privacy controls."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_settings"
    )
    personalization_enabled = models.BooleanField(default=True)
    memory_enabled = models.BooleanField(default=True)


class AIUsageStatus(models.TextChoices):
    OK = "ok", "OK"
    ERROR = "error", "Error"


class AIUsageEvent(TimeStampedModel):
    """Token/cost/latency record for every provider call. Feeds rate limits and
    future admin analytics; never stores prompt or completion content."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="ai_usage_events",
    )
    feature = models.CharField(max_length=40)
    provider = models.CharField(max_length=40, blank=True)
    model = models.CharField(max_length=80, blank=True)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)
    estimated_cost_usd = models.FloatField(default=0.0)
    status = models.CharField(max_length=10, choices=AIUsageStatus.choices, default=AIUsageStatus.OK)
    error = models.CharField(max_length=300, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["feature", "-created_at"]),
        ]


class AIRecommendationStatus(models.TextChoices):
    SHOWN = "shown", "Shown"
    LIKED = "liked", "Liked"
    PASSED = "passed", "Passed"
    DISMISSED = "dismissed", "Dismissed"


class AIRecommendationExplanationKind(models.TextChoices):
    AI = "ai", "AI-generated"
    RULE = "rule", "Rule-based"


class AIRecommendation(TimeStampedModel):
    """A profile the AI matchmaker surfaced to a user, with its explanation and
    the user's response. Distinct from discovery's RecommendationEvent so AI
    feedback loops stay attributable."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ai_recommendations"
    )
    candidate = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="ai_recommended_to",
    )
    message = models.ForeignKey(
        AIMessage, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="recommendations",
    )
    rank = models.PositiveSmallIntegerField(default=0)
    score = models.FloatField(default=0.0)
    factors = models.JSONField(default=dict, blank=True)
    explanation = models.TextField(blank=True)
    explanation_kind = models.CharField(
        max_length=10, choices=AIRecommendationExplanationKind.choices,
        default=AIRecommendationExplanationKind.RULE,
    )
    status = models.CharField(
        max_length=15, choices=AIRecommendationStatus.choices,
        default=AIRecommendationStatus.SHOWN,
    )
    feedback_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["user", "candidate"]),
        ]


class DateSuggestionKind(models.TextChoices):
    IDEA = "idea", "Date idea"
    VENUE = "venue", "Venue suggestion"


class DateSuggestionStatus(models.TextChoices):
    OPEN = "open", "Open"
    CHOSEN = "chosen", "Chosen"
    DISCARDED = "discarded", "Discarded"


class DateSuggestion(TimeStampedModel):
    """An AI-proposed date idea or provider-verified venue for a match.

    ``venue`` is only populated from a real Places-provider response; idea
    suggestions have ``venue=None`` and must never be presented as bookable
    venues.
    """

    match = models.ForeignKey(
        "matchmaking.Match", on_delete=models.CASCADE, related_name="date_suggestions"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="date_suggestions"
    )
    kind = models.CharField(max_length=10, choices=DateSuggestionKind.choices)
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    venue = models.JSONField(null=True, blank=True)
    status = models.CharField(
        max_length=15, choices=DateSuggestionStatus.choices, default=DateSuggestionStatus.OPEN
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["match", "-created_at"])]


class DatePlanStatus(models.TextChoices):
    PROPOSED = "proposed", "Proposed"
    ACCEPTED = "accepted", "Accepted"
    DECLINED = "declined", "Declined"
    CANCELLED = "cancelled", "Cancelled"
    CONFIRMED = "confirmed", "Confirmed"


class DatePlan(TimeStampedModel):
    """A date invitation between matched users.

    Lifecycle: proposed → accepted → confirmed (both participants consented),
    or declined/cancelled at any pre-confirmation stage. ``venue`` and
    ``location_label`` describe a public place only — never precise user
    coordinates.
    """

    match = models.ForeignKey(
        "matchmaking.Match", on_delete=models.CASCADE, related_name="date_plans"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="date_plans_created"
    )
    title = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    venue = models.JSONField(null=True, blank=True)
    location_label = models.CharField(max_length=160, blank=True)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=15, choices=DatePlanStatus.choices, default=DatePlanStatus.PROPOSED
    )
    responded_at = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["match", "-created_at"])]

    def participant_ids(self):
        return {self.match.user_a_id, self.match.user_b_id}

    def other_user(self, user):
        return self.match.user_b if self.match.user_a_id == user.id else self.match.user_a


class DateFeedback(TimeStampedModel):
    plan = models.ForeignKey(DatePlan, on_delete=models.CASCADE, related_name="feedback")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="date_feedback"
    )
    rating = models.PositiveSmallIntegerField()
    note = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["plan", "user"], name="unique_date_feedback")
        ]


class AIConfig(TimeStampedModel):
    """Singleton runtime configuration for AI features (staff-editable).

    Missing row → code falls back to Django settings defaults.
    """

    assistant_enabled = models.BooleanField(default=True)
    match_discovery_enabled = models.BooleanField(default=True)
    conversation_coach_enabled = models.BooleanField(default=True)
    companion_enabled = models.BooleanField(default=True)
    date_planning_enabled = models.BooleanField(default=True)
    daily_message_limit = models.PositiveIntegerField(null=True, blank=True)
    max_recommendations = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        verbose_name = "AI configuration"

    @classmethod
    def get(cls) -> "AIConfig":
        obj = cls.objects.first()
        if obj is None:
            obj = cls.objects.create()
        return obj
