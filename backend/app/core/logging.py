import json
import logging
import re
import sys
from datetime import datetime, timezone
from typing import Any

# Scrub PostgreSQL URIs, passwords, bearer tokens, and API keys from logs
_SECRET_PATTERNS = [
    re.compile(r"postgres(?:ql)?://[^\s'\"<>]+", re.IGNORECASE),
    re.compile(r"(password\s*[=:]\s*)([^\s&;,'\"]+)", re.IGNORECASE),
    re.compile(r"((?:nb|sk)_live_[A-Za-z0-9_\-]{10,})"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-_\.]+", re.IGNORECASE),
    re.compile(r"(api[_-]?key\s*[=:]\s*)([^\s&;,'\"]+)", re.IGNORECASE),
]


def scrub_secrets(text: str) -> str:
    if not text:
        return text
    result = _SECRET_PATTERNS[0].sub("postgresql://***:***@***", text)
    result = _SECRET_PATTERNS[1].sub(r"\1***", result)
    result = _SECRET_PATTERNS[2].sub("***REDACTED_API_KEY***", result)
    result = _SECRET_PATTERNS[3].sub(r"\1***REDACTED***", result)
    result = _SECRET_PATTERNS[4].sub(r"\1***", result)
    return result


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": scrub_secrets(record.getMessage()),
        }
        if hasattr(record, "request_id"):
            payload["request_id"] = record.request_id
        if hasattr(record, "user_id"):
            payload["user_id"] = record.user_id
        if record.exc_info:
            payload["exception"] = scrub_secrets(self.formatException(record.exc_info))
        return json.dumps(payload)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    # Reduce noisy third-party loggers
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


logger = logging.getLogger("neonbridge")
