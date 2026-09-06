from __future__ import annotations

import logging


class RequestIdFilter(logging.Filter):
    """Inject request_id into log records when available."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "request_id"):
            record.request_id = "-"
        return True
