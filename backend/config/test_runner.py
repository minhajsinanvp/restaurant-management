"""Test runner: clear the cache before every test so per-IP throttle counters
(apps.core.throttling) never leak between tests. Throttling stays ON in tests."""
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
    def get_resultclass(self):
        return super().get_resultclass() or _CacheResetResult
