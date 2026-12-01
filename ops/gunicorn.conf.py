"""Django IngressSecurity alone decides whether forwarded scheme is trusted."""

# Do not pre-populate wsgi.url_scheme=https before Django checks REMOTE_ADDR.
secure_scheme_headers = {}
forwarded_allow_ips = ""
