"""In-process request counters for monitoring (release 3.4).

The API runs as ONE uvicorn worker (see deploy/ovh-vps/systemd/fieldtrack-backend.service), so a process-local,
bounded ring buffer is enough to answer "how many 5xx / failed photo uploads in the last N minutes?". Counters
reset on restart; the monitoring job turns a threshold breach into a persisted SystemAlert, so an incident is not
lost with the process. Nothing here stores request bodies, query strings or personal data: only time, status,
a normalised path label and (for uploads) the user id, so repeated failures by one phone are visible.
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from dataclasses import dataclass

_MAX_EVENTS = 5000
_lock = threading.Lock()

# Photo/file upload endpoints (method POST). Kept as regexes on the path so ids never land in the label.
_UPLOAD_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^/api/v1/customers/outlet-proofs/?$"), "outlet_proof"),
    (re.compile(r"^/api/v1/visits/[^/]+/media/?$"), "visit_media"),
    (re.compile(r"^/api/v1/payments/[^/]+/proof/?$"), "payment_proof"),
    (re.compile(r"^/api/v1/visits/[^/]+/signatures(/[^/]+/replace)?/?$"), "signature"),
)


@dataclass(frozen=True)
class RequestEvent:
    at: float           # time.time()
    status: int
    kind: str           # "5xx" | "upload_failure"
    label: str          # endpoint group, e.g. "outlet_proof"
    user_id: str | None
    duration_ms: float


_events: deque[RequestEvent] = deque(maxlen=_MAX_EVENTS)
_started_at = time.time()


def upload_label(method: str, path: str) -> str | None:
    if method.upper() != "POST":
        return None
    for pattern, label in _UPLOAD_PATTERNS:
        if pattern.match(path):
            return label
    return None


def is_upload_failure(status: int) -> bool:
    """A failed upload attempt from the phone's point of view. 401 (token refresh) is routine, not a failure."""
    return status >= 400 and status != 401


def record(method: str, path: str, status: int, duration_ms: float, user_id: str | None) -> None:
    """Called once per request by the logging middleware. Never raises."""
    try:
        now = time.time()
        label = upload_label(method, path)
        with _lock:
            if status >= 500:
                _events.append(RequestEvent(now, status, "5xx", label or _path_group(path), None, duration_ms))
            if label is not None and is_upload_failure(status):
                _events.append(RequestEvent(now, status, "upload_failure", label, user_id or None, duration_ms))
    except Exception:  # pragma: no cover - metrics must never break a request
        pass


def _path_group(path: str) -> str:
    parts = [p for p in path.split("/") if p][:4]
    return "/".join("{id}" if re.fullmatch(r"[0-9a-fA-F-]{16,}", p) else p for p in parts) or "/"


def events_since(kind: str, seconds: float, now: float | None = None) -> list[RequestEvent]:
    cutoff = (now or time.time()) - seconds
    with _lock:
        return [e for e in _events if e.kind == kind and e.at >= cutoff]


def process_started_at() -> float:
    return _started_at


def reset_for_tests() -> None:
    with _lock:
        _events.clear()
