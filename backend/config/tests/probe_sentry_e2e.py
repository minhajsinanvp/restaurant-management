"""Subprocess probe for config/tests/test_ops.py (needs the real sentry-sdk).

SENTRY_DSN is set by the caller, so config.settings initialises Sentry. A DRF view raises;
the envelope handler logs it, Sentry's logging + Django integrations build the event, the
transport is replaced so nothing leaves the process, and the captured event is printed.
"""
from __future__ import annotations

import json
import os
import sys


def main() -> None:
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    import django

    django.setup()
    import sentry_sdk
    from django.test import Client
    from django.test.utils import override_settings, setup_test_environment
    from django.urls import path
    from rest_framework.decorators import api_view, authentication_classes, permission_classes
    from rest_framework.permissions import AllowAny

    captured: list[dict] = []

    class _Transport(sentry_sdk.transport.Transport):
        def capture_envelope(self, envelope):
            for item in envelope.items:
                payload = item.get_event() or item.get_transaction_event()
                if payload:
                    captured.append(payload)

    client = sentry_sdk.get_client()
    assert client.is_active(), "sentry not initialised from settings"
    client.transport = _Transport(client.options)

    @api_view(["POST"])
    @authentication_classes([])
    @permission_classes([AllowAny])
    def boom(request):
        raise RuntimeError("kaboom")

    module = type(sys)("probe_urls")
    module.urlpatterns = [path("boom/", boom)]
    sys.modules["probe_urls"] = module

    setup_test_environment()
    with override_settings(ROOT_URLCONF="probe_urls", ALLOWED_HOSTS=["testserver"]):
        res = Client(raise_request_exception=False).post(
            "/boom/?token=qs-secret&page=1",
            data=json.dumps({"pin": "1234", "password": "pw", "qty": 3}),
            content_type="application/json",
            HTTP_AUTHORIZATION="Token 0123456789abcdef0123456789",
            HTTP_X_MANAGER_APPROVAL="approval-secret",
            HTTP_X_REQUEST_ID="rid-e2e",
        )
    sentry_sdk.flush(2)
    print(json.dumps({"status": res.status_code, "events": captured}, default=str))


if __name__ == "__main__":
    main()
