"""Test runner: clear the cache before every test so per-IP throttle counters
(apps.core.throttling) never leak between tests. Throttling stays ON in tests.
Also swaps in a fast password hasher (test speed only)."""
from __future__ import annotations

import unittest

from django.core.cache import caches
from django.test.runner import DiscoverRunner


def _clear_caches() -> None:
    for cache in caches.all():
        cache.clear()


class _CacheResetResult(unittest.TextTestResult):
    def startTest(self, test):
        _clear_caches()
        super().startTest(test)


class MeelmateTestRunner(DiscoverRunner):
    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        from django.conf import settings

        # Tests only: PBKDF2 at production cost dominated suite runtime (~3.6 s/test).
        settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

    def get_resultclass(self):
        return super().get_resultclass() or _CacheResetResult
