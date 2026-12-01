"""Run via manage.py shell with the approved release environment; counts only."""

import json
from django.db.models import Count, Min, Q
from django.utils import timezone
from accounts.models import MailRequest

now = timezone.now()
result = MailRequest.objects.aggregate(
    pending=Count("pk"),
    retrying=Count("pk", filter=Q(attempts__gt=0)),
    eligible=Count(
        "pk", filter=Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=now)
    ),
    oldest=Min("created_at"),
)
oldest = result.pop("oldest")
result["oldest_age_seconds"] = (
    max(0, int((now - oldest).total_seconds())) if oldest else 0
)
print(json.dumps(result, sort_keys=True))
