import json
import logging
import traceback
from pathlib import Path

from rest_framework.views import exception_handler as drf_exception_handler

LOG = Path("/tmp/meelmate_api_exc.log")


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is None:
        request = context.get("request")
        data = None
        try:
            data = getattr(request, "data", None)
        except Exception:
            data = None
        try:
            prev = LOG.read_text(encoding="utf-8") if LOG.exists() else ""
            blob = json.dumps(
                {
                    "exc": repr(exc),
                    "tb": traceback.format_exc(),
                    "view": str(context.get("view")),
                    "path": getattr(request, "path", None),
                    "user": getattr(getattr(request, "user", None), "username", None),
                    "data": data,
                },
                default=str,
            )
            LOG.write_text((prev + "\n\n" + blob)[-50000:], encoding="utf-8")
        except Exception:
            logging.exception("failed to write meelmate_api_exc.log")
    return response
