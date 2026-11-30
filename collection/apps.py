from django.apps import AppConfig, apps as registry
from django.db.models.signals import post_migrate

from .rating import EMOTIONS


def seed_emotions(sender, using, apps=None, **kwargs):
    try:
        emotion = (apps or registry).get_model("collection", "Emotion")
    except LookupError:
        return
    emotion.objects.using(using).bulk_create(
        [emotion(code=code) for code in EMOTIONS], ignore_conflicts=True
    )


class CollectionConfig(AppConfig):
    name = "collection"

    def ready(self):
        post_migrate.connect(seed_emotions, sender=self)
