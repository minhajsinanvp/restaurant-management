"""Test runner: clear the cache before every test so per-IP throttle counters
(apps.core.throttling) never leak between tests. Throttling stays ON in tests.
Also swaps in a fast password hasher (test speed only) and a throw-away MEDIA_ROOT
(upload tests must not fill backend/media)."""
from __future__ import annotations

import shutil
import tempfile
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
        # Uploaded files go to a temp dir removed after the run (they used to pile up in
        # backend/media: tens of GB of test images on a dev machine).
        self._media_root = tempfile.mkdtemp(prefix="mm-test-media-")
        settings.MEDIA_ROOT = self._media_root

    def teardown_test_environment(self, **kwargs):
        super().teardown_test_environment(**kwargs)
        media_root = getattr(self, "_media_root", None)
        if media_root:
            shutil.rmtree(media_root, ignore_errors=True)

    def get_resultclass(self):
        return super().get_resultclass() or _CacheResetResult
