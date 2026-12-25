from django.db import models

from apps.common.models import TimeStampedModel


class InterestCategory(models.TextChoices):
    HOBBY = "hobby", "Hobby"
    LIFESTYLE = "lifestyle", "Lifestyle"
    TRAVEL = "travel", "Travel"
    FOOD = "food", "Food & drink"
    SPORTS = "sports", "Sports & fitness"
    ARTS = "arts", "Arts & culture"
    TECHNOLOGY = "technology", "Technology"
    VALUES = "values", "Values"
    OTHER = "other", "Other"


class Interest(TimeStampedModel):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=80, unique=True)
    category = models.CharField(max_length=20, choices=InterestCategory.choices, default=InterestCategory.OTHER)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["category", "is_active"])]

    def __str__(self):
        return self.name
