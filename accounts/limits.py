from datetime import timedelta
from ipaddress import ip_address

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import RequestWindow


def client_address(request):
    try:
        peer = ip_address(request.META.get("REMOTE_ADDR", ""))
    except ValueError:
        return ""
    trusted = settings.FILMOTEKA_TRUSTED_PROXIES
    if not any(peer in network for network in trusted):
        return str(peer)
    header = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if len(header) <= 1024:
        try:
            chain = [ip_address(value.strip()) for value in header.split(",")]
        except ValueError:
            return str(peer)
        for hop in reversed(chain):
            if not any(hop in network for network in trusted):
                return str(hop)
    return str(peer)


@transaction.atomic
def allowed(request, action, identity, *, mailing=False):
    now = timezone.now()
    address = client_address(request)
    identity = identity.casefold()
    if action == "profile-image":
        scopes = [("ip", address, 60), ("identity", identity, 12)]
    elif mailing:
        scopes = [("global", "", 120), ("ip", address, 25), ("identity", identity, 4)]
    else:
        # Avoid consuming a shared login quota across unrelated client addresses.
        scopes = [("ip", address, 120), ("identity-ip", f"{address}:{identity}", 12)]
    rows = []
    for scope, value, limit in scopes:
        key = salted_hmac("accounts.window", f"{action}:{scope}:{value}").hexdigest()
        row, _ = RequestWindow.objects.select_for_update().get_or_create(
            key=key, defaults={"expires": now + timedelta(minutes=15)}
        )
        if row.expires <= now:
            row.count = 0
            row.expires = now + timedelta(minutes=15)
        if row.count >= limit:
            transaction.set_rollback(True)
            return False
        rows.append(row)
    for row in rows:
        row.count += 1
    RequestWindow.objects.bulk_update(rows, ["count", "expires"])
    return True
