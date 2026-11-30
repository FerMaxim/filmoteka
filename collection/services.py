from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Entry, Rating, Recommendation
from .rating import CRITERIA, total_score


class VersionConflict(Exception):
    def __init__(self, version):
        self.version = version


def lock_entry(owner, work):
    entry, _ = Entry.objects.get_or_create(owner=owner, work=work)
    return Entry.objects.select_for_update().get(pk=entry.pk)


@transaction.atomic
def add_to_library(*, owner, work):
    entry = lock_entry(owner, work)
    if not entry.added:
        entry.added = True
        entry.added_at = timezone.now()
        entry.version += 1
        entry.save(update_fields=["added", "added_at", "version"])
    return entry


def library_for(owner, selected=""):
    filters = {
        "rated": Q(rating__isnull=False),
        "favorite": Q(favorite=True),
        "want_to_watch": Q(want_to_watch=True),
        "watched": Q(watched=True),
        "recommendations": Q(recommendation__isnull=False),
    }
    included = Q(added=True)
    for condition in filters.values():
        included |= condition
    return (
        Entry.objects.filter(owner=owner)
        .filter(filters.get(selected, included))
        .select_related("work", "rating", "recommendation")
        .order_by("work__title", "pk")
    )


def check_version(entry, version):
    if entry.version != version:
        raise VersionConflict(entry.version)


@transaction.atomic
def set_mark(*, owner, work, version, mark, value):
    entry = lock_entry(owner, work)
    check_version(entry, version)
    if getattr(entry, mark) != value:
        setattr(entry, mark, value)
        entry.version += 1
        entry.save(update_fields=[mark, "version"])
    return entry


@transaction.atomic
def save_rating(*, owner, work, version, scores, comment, emotions):
    entry = lock_entry(owner, work)
    check_version(entry, version)
    total = total_score(scores["impression"], (scores[name] for name in CRITERIA))
    values = {**scores, "total": total, "comment": comment}
    rating, created = Rating.objects.get_or_create(entry=entry, defaults=values)
    previous_emotions = set(rating.emotions.values_list("pk", flat=True))
    fields = [name for name, value in values.items() if getattr(rating, name) != value]
    if fields:
        for name in fields:
            setattr(rating, name, values[name])
        rating.save(update_fields=fields)
    if previous_emotions != set(emotions):
        rating.emotions.set(emotions)
    if fields or created or previous_emotions != set(emotions):
        entry.version += 1
        entry.save(update_fields=["version"])
    return entry, rating


@transaction.atomic
def set_recommendation(*, owner, work, version, description):
    if description is None:
        entry = Entry.objects.select_for_update().filter(owner=owner, work=work).first()
        if entry is None:
            if version != 1:
                raise VersionConflict(1)
            return
    else:
        entry = lock_entry(owner, work)
    check_version(entry, version)
    current = getattr(entry, "recommendation", None)
    if description is None:
        if current is None:
            return
        current.delete()
    elif current is None:
        Recommendation.objects.create(entry=entry, description=description)
    elif description != current.description:
        current.description = description
        current.save(update_fields=["description"])
    else:
        return
    entry.version += 1
    entry.save(update_fields=["version"])
