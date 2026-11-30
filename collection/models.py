from django.conf import settings
from django.db import models

from .rating import CRITERIA


class Entry(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    work = models.ForeignKey("catalog.Work", on_delete=models.PROTECT)
    added = models.BooleanField(default=False)
    added_at = models.DateTimeField(null=True, blank=True)
    watched = models.BooleanField(default=False)
    want_to_watch = models.BooleanField(default=False)
    favorite = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "work"], name="entry_owner_work_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1), name="entry_version_positive"
            ),
        ]


def score_field(*, optional=False):
    return models.DecimalField(
        max_digits=3, decimal_places=1, null=optional, blank=optional
    )


class Emotion(models.Model):
    code = models.CharField(max_length=24, primary_key=True)


class Rating(models.Model):
    entry = models.OneToOneField(Entry, on_delete=models.CASCADE, primary_key=True)
    impression = score_field()
    plot = score_field(optional=True)
    characters = score_field(optional=True)
    visuals = score_field(optional=True)
    sound = score_field(optional=True)
    atmosphere = score_field(optional=True)
    engagement = score_field(optional=True)
    aftertaste = score_field(optional=True)
    total = score_field()
    comment = models.CharField(max_length=4000, blank=True)
    emotions = models.ManyToManyField(Emotion, through="RatingEmotion")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(**{f"{field}__gte": 0, f"{field}__lte": 10}),
                name=f"rating_{field}_range",
            )
            for field in ("impression", *CRITERIA, "total")
        ]


class RatingEmotion(models.Model):
    rating = models.ForeignKey(Rating, on_delete=models.CASCADE)
    emotion = models.ForeignKey(Emotion, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["rating", "emotion"], name="rating_emotion_unique"
            )
        ]


class Recommendation(models.Model):
    entry = models.OneToOneField(Entry, on_delete=models.CASCADE, primary_key=True)
    description = models.CharField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
