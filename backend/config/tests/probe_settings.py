"""Subprocess probe for config/tests/test_ops.py (not a test module itself).

Loads ``config.settings`` in a fresh interpreter with a stub ``local_settings`` so the
PRODUCTION branch can be exercised without touching the real local_settings.py, then prints
the requested settings as JSON. Optional ``--fake-sentry`` installs a stub ``sentry_sdk``
that records ``init`` kwargs.
"""
from __future__ import annotations

import json
import os
import sys
import types


def _stub_local_settings() -> None:
    mod = types.ModuleType("config.local_settings")
    mod.DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": "probe",
            "USER": "probe",
            "PASSWORD": "probe-not-the-default-password",
            "HOST": "127.0.0.1",
            "PORT": "5432",
        }
    }
    sys.modules["config.local_settings"] = mod


def _fake_sentry(calls: dict) -> None:
    sdk = types.ModuleType("sentry_sdk")
    sdk.init = lambda **kw: calls.update(kw)
    sdk.set_tag = lambda *a, **k: None
    integrations = types.ModuleType("sentry_sdk.integrations")
    celery = types.ModuleType("sentry_sdk.integrations.celery")
    celery.CeleryIntegration = lambda **kw: ("celery", kw)
    django_i = types.ModuleType("sentry_sdk.integrations.django")
    django_i.DjangoIntegration = lambda **kw: ("django", kw)
    logging_i = types.ModuleType("sentry_sdk.integrations.logging")
    logging_i.ignore_logger = lambda name: calls.setdefault("ignored", []).append(name)
    sys.modules.update(
        {
            "sentry_sdk": sdk,
            "sentry_sdk.integrations": integrations,
            "sentry_sdk.integrations.celery": celery,
            "sentry_sdk.integrations.django": django_i,
            "sentry_sdk.integrations.logging": logging_i,
        }
    )


def main(argv: list[str]) -> None:
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    names = [a for a in argv if not a.startswith("--")]
    calls: dict = {}
    if "--stub-local" in argv:
        _stub_local_settings()
    if "--fake-sentry" in argv:
        _fake_sentry(calls)
    import config.settings as s

    out = {n: getattr(s, n, None) for n in names}
    if "--fake-sentry" in argv:
        out["_sentry_init"] = {
            k: (v.__name__ if callable(v) else v)
            for k, v in calls.items()
            if k != "integrations"
        }
        out["_sentry_integrations"] = [i[0] for i in calls.get("integrations", [])]
    print(json.dumps(out, default=str))


if __name__ == "__main__":
    main(sys.argv[1:])
