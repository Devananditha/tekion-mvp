"""Structured JSON logging with PII redaction filter."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any

_VIN_PATTERN = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")
_PHONE_PATTERN = re.compile(r"\b\+?[0-9]{10,15}\b")
_EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def tokenize_pii(tenant_id: str, raw_value: str, hmac_key: str) -> str:
    msg = f"{tenant_id}:{raw_value.strip().upper()}".encode()
    digest = hmac.new(hmac_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"tok_{digest[:24]}"


def redact_text(value: str) -> str:
    out = _VIN_PATTERN.sub("[REDACTED_VIN]", value)
    out = _EMAIL_PATTERN.sub("[REDACTED_EMAIL]", out)
    out = _PHONE_PATTERN.sub("[REDACTED_PHONE]", out)
    return out


class RedactingJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact_text(record.getMessage()),
        }
        correlation_id = getattr(record, "correlation_id", None)
        if correlation_id:
            payload["correlation_id"] = str(correlation_id)
        return json.dumps(payload, sort_keys=True)


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    logger = logging.getLogger("pravex")
    logger.setLevel(level)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(RedactingJsonFormatter())
        logger.addHandler(handler)
    return logger
