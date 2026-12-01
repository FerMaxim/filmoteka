from ipaddress import ip_address

from django.conf import settings

from catalog.kinopoisk import POSTER_HOSTS


class IngressSecurity:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        meta = request.META
        try:
            peer = ip_address(meta.get("REMOTE_ADDR", ""))
        except ValueError:
            peer = None
        trusted_peer = peer is not None and any(
            peer in network for network in settings.FILMOTEKA_TRUSTED_PROXIES
        )
        if not trusted_peer or meta.get("HTTP_X_FORWARDED_PROTO") not in {
            "https",
            "http",
        }:
            meta.pop("HTTP_X_FORWARDED_PROTO", None)
        response = self.get_response(request)
        response.headers.setdefault(
            "Content-Security-Policy",
            "base-uri 'self'; frame-ancestors 'none'; object-src 'none'; "
            "img-src 'self' data: "
            + " ".join(f"https://{host}" for host in POSTER_HOSTS),
        )
        return response
