"""One JSON line for each log message. No names, letters or policy numbers go into the logs."""

import json
import logging
import re
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from fastapi import Request, Response

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
logger = logging.getLogger("claims_copilot.requests")


def path_without_policy_number(path: str) -> str:
    return re.sub(r"(/policies/)[^/]+", r"\1{policy_number}", path)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {
            "at": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": request_id.get(),
            **getattr(record, "details", {}),
        }
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        return json.dumps(line)


def set_up_logs() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    app_logger = logging.getLogger("claims_copilot")
    app_logger.handlers = [handler]
    app_logger.setLevel(logging.INFO)


async def log_request(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Give every request an id, so its log lines and its answer can be matched."""
    token = request_id.set(uuid4().hex)
    started = perf_counter()
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id.get() or ""
        details = {
            "method": request.method,
            "path": path_without_policy_number(request.url.path),
            "status": response.status_code,
            "duration_ms": round((perf_counter() - started) * 1000),
        }
        logger.info("request", extra={"details": details})
        return response
    finally:
        request_id.reset(token)
