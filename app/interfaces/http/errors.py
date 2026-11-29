"""Exception handlers that answer with application/problem+json (RFC 9457)."""

import json
import logging
import math
from typing import Any

from app.shared.base_error import BaseError
from app.shared.ids import new_id

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

PROBLEM_JSON = "application/problem+json"
MAX_PARAM_TEXT = 200
EMIS_RETRY_AFTER = 30
_SCALARS = (str, int, float, bool, type(None))
# Structured conflict payloads the web reads (`getConflictTheirs`,
# `getConflictList`, the attendance sheet): built server-side from view models
# for the authorised caller, so they pass through as they are.
PAYLOAD_KEYS = frozenset({"theirs", "current", "conflicts"})

log = structlog.get_logger(__name__)


def safe_params(params: dict[str, Any]) -> dict[str, Any]:
    """Keep only short scalar values (or lists of them) of an error's `params`.

    The client needs them to fill the localized message; anything else (nested
    objects, upstream exception text, long strings) is dropped, not echoed.
    Only the `PAYLOAD_KEYS` conflict payloads keep their structure.
    """
    kept: dict[str, Any] = {}
    for key, value in params.items():
        if key in PAYLOAD_KEYS and isinstance(value, dict | list):
            kept[key] = value
        elif isinstance(value, list) and all(_safe_scalar(v) for v in value):
            kept[key] = value
        elif _safe_scalar(value):
            kept[key] = value
    return kept


def _safe_scalar(value: object) -> bool:
    if not isinstance(value, _SCALARS):
        return False
    return not isinstance(value, str) or len(value) <= MAX_PARAM_TEXT


def problem_response(status: int, body: dict[str, Any]) -> JSONResponse:
    """Build a problem+json response."""
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON)


def _title(request: Request, key: str, params: dict[str, Any]) -> str:
    """English message for the problem title; falls back to the message key."""
    container = getattr(request.app.state, "container", None)
    if container is None:
        return key
    title: str = container.i18n.t("en", key, **params)
    return title


def _internal_body(error_id: str) -> dict[str, Any]:
    return {
        "type": "common/internal",
        "title": "Internal Server Error",
        "status": 500,
        "message_key": "error-internal",
        "params": {},
        "error_id": error_id,
    }


def problem_body(request: Request, exc: BaseError) -> dict[str, Any]:
    """The problem+json body of a domain error (no `error_id`, no logging)."""
    params = safe_params(exc.params)
    return {
        "type": exc.code,
        "title": _title(request, exc.message_key, params),
        "status": exc.status,
        "message_key": exc.message_key,
        "params": params,
    }


def _log_domain_error(request: Request, exc: BaseError, error_id: object) -> None:
    """Upstream EMIS trouble is a warning, other 5xx an error, the rest info.

    A failure relayed from the identity-process gateway was already logged there
    (``emis_request_failed``, ``domain_error``): here it is info, one event per failure.
    """
    relayed = (exc.support_details or "").startswith("gateway answered")
    if exc.code.startswith("emis/") and exc.status >= 500:
        emit = log.info if relayed else log.warning
    elif exc.status >= 500:
        emit = log.error
    else:
        emit = log.info
    emit(
        "domain_error",
        error_id=error_id,
        code=exc.code,
        support_details=exc.support_details,
        path=request.url.path,
    )


def _retry_after(exc: BaseError) -> str:
    """Seconds EMIS asked for (paused), else a default."""
    retry = getattr(exc, "retry_after", None)
    return str(max(1, math.ceil(retry)) if retry else EMIS_RETRY_AFTER)


def _retry_after_header(exc: BaseError) -> str | None:
    """Retry-After for EMIS outages and for 429/503 errors carrying a wait."""
    if exc.code.startswith("emis/") and exc.status >= 500:
        return _retry_after(exc)
    if exc.status in (429, 503) and exc.params.get("retry_after"):
        return str(max(1, math.ceil(exc.params["retry_after"])))
    return None


def install_error_handlers(app: FastAPI) -> None:
    """Register handlers for domain errors, HTTP errors, validation and crashes."""

    @app.exception_handler(BaseError)
    async def handle_base_error(request: Request, exc: BaseError) -> JSONResponse:
        """Map a BaseError to its status and stable type."""
        body = problem_body(request, exc)
        if exc.status >= 500:
            body["error_id"] = str(new_id())
        _log_domain_error(request, exc, body.get("error_id"))
        response = problem_response(exc.status, body)
        retry_after = _retry_after_header(exc)
        if retry_after is not None:
            response.headers["Retry-After"] = retry_after
        return response

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        """Router-level 404/405 and other HTTP exceptions."""
        body = {
            "type": "about:blank",
            "title": str(exc.detail),
            "status": exc.status_code,
        }
        response = problem_response(exc.status_code, body)
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Request body, query or path does not match the schema."""
        # Whitelist keys: errors() holds `input` (may contain secrets).
        errors = [
            {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]}
            for e in exc.errors()
        ]
        body = {
            "type": "common/request-validation",
            "title": "Request validation failed",
            "status": 422,
            "message_key": "error-validation",
            "params": {},
            "errors": errors,
        }
        return problem_response(422, body)

    @app.exception_handler(Exception)
    async def handle_unhandled(request: Request, exc: Exception) -> JSONResponse:
        """Last resort when CatchAllMiddleware did not see the crash."""
        error_id = str(new_id())
        log.error(
            "unhandled_exception",
            error_id=error_id,
            path=request.url.path,
            exc_info=exc,
        )
        return problem_response(500, _internal_body(error_id))


class CatchAllMiddleware:
    """Turn a crash into problem+json inside the CORS layer, so the 500 has CORS."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap the next ASGI app."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Run the app; answer 500 problem+json if it crashes before responding."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:  # noqa: BLE001 - last line of defence, logged below
            error_id = str(new_id())
            logging.getLogger(__name__).exception(
                "unhandled_exception error_id=%s path=%s", error_id, scope.get("path")
            )
            if started:
                raise
            del exc
            body = json.dumps(_internal_body(error_id)).encode()
            headers = [
                (b"content-type", PROBLEM_JSON.encode()),
                (b"content-length", str(len(body)).encode()),
            ]
            await send(
                {"type": "http.response.start", "status": 500, "headers": headers}
            )
            await send({"type": "http.response.body", "body": body})
