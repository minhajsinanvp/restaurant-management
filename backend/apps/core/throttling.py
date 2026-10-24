"""Per-IP throttles for anonymous auth / lead endpoints.

Rates live in ``settings.MEELMATE_THROTTLE_RATES`` and are read on every request (not
cached on the class like DRF's ``DEFAULT_THROTTLE_RATES``) so ``override_settings``
works in tests. A rate of ``None`` disables that scope. Counters use the default cache
(Redis in production — see ``local_settings.docker.server.example.py``).
Client IP comes from DRF ``get_ident`` (honours ``REST_FRAMEWORK['NUM_PROXIES']``).
"""
from __future__ import annotations

from django.conf import settings
from rest_framework.throttling import SimpleRateThrottle

DEFAULT_RATES = {
    "login": "10/min",
    "ops_login": "10/min",
    "enquiry": "5/min",
    "manager_pin": "10/min",
    "handoff_redeem": "20/min",
    # Shop landing page (shop-page.md). The caller is the web server (one IP for every
    # shop), which caches each shop for 60 s — so this budget is shared across shops.
    "shop_page": "600/min",
    # Biometric devices (biometric.md): each polls every ~30 s; several can share a shop's IP.
    "iclock": "240/min",
}


class _IpScopeThrottle(SimpleRateThrottle):
    scope = ""

    def get_rate(self):
        rates = {**DEFAULT_RATES, **(getattr(settings, "MEELMATE_THROTTLE_RATES", None) or {})}
        return rates.get(self.scope)

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class LoginRateThrottle(_IpScopeThrottle):
    scope = "login"


class OpsLoginRateThrottle(_IpScopeThrottle):
    scope = "ops_login"


class EnquiryRateThrottle(_IpScopeThrottle):
    scope = "enquiry"


class ManagerPinRateThrottle(_IpScopeThrottle):
    scope = "manager_pin"


class HandoffRedeemRateThrottle(_IpScopeThrottle):
    scope = "handoff_redeem"


class ShopPageRateThrottle(_IpScopeThrottle):
    scope = "shop_page"


class IclockRateThrottle(_IpScopeThrottle):
    scope = "iclock"
