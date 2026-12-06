"""Signed, best-effort callbacks into Django.

Django owns the business session record; FastAPI owns the samples and the
streaming runtime. When a simulator run finishes, the recording has to become
``completed`` in Django with its real end time, duration and sampling rate. The
compute service cannot write Django's database, so it calls one small internal
endpoint.

The request is signed with HMAC-SHA256 using the key both services already
share (``JWT_SIGNING_KEY``); the key itself is never sent. A failed callback is
logged and ignored: the simulator must not fail because Django is briefly down,
and the operator can still stop the recording manually.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import urllib.error
import urllib.request
import uuid
from datetime import datetime

from app.core.config import (
    DJANGO_BASE_URL,
    DJANGO_CALLBACK_TIMEOUT_SECONDS,
    JWT_SIGNING_KEY,
)

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-Telemetry-Signature"


def sign(body: bytes, key: str = JWT_SIGNING_KEY) -> str:
    """Hex HMAC-SHA256 of the exact request body."""
    return hmac.new(key.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _post(url: str, body: bytes, signature: str) -> int:
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            SIGNATURE_HEADER: signature,
        },
    )
    with urllib.request.urlopen(
        request, timeout=DJANGO_CALLBACK_TIMEOUT_SECONDS
    ) as response:
        return response.status


async def finalize_session(
    session_id: uuid.UUID,
    *,
    status: str,
    end_time: datetime,
    duration_seconds: float,
    sample_rate_hz: int | None,
    chunks_sent: int,
    reason: str | None = None,
) -> bool:
    """Tell Django the recording has ended. Returns False when it was not sent.

    ``status`` is ``completed`` or ``aborted``. The payload contains only facts
    the simulator knows; Django re-checks them before persisting anything.
    """
    if not DJANGO_BASE_URL:
        return False

    payload = {
        "status": status,
        "end_time": end_time.isoformat(),
        "duration_seconds": round(max(0.0, float(duration_seconds)), 3),
        "sample_rate_hz": int(sample_rate_hz) if sample_rate_hz else None,
        "chunks_sent": int(chunks_sent),
        "reason": reason,
    }
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    url = f"{DJANGO_BASE_URL}/api/internal/sessions/{session_id}/finalize/"

    try:
        await asyncio.to_thread(_post, url, body, sign(body))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        logger.warning(
            "Django rejected finalization for session %s (HTTP %s): %s",
            session_id,
            exc.code,
            detail,
        )
        return False
    except (urllib.error.URLError, OSError, ValueError) as exc:
        logger.warning(
            "Could not finalize session %s in Django: %s", session_id, exc
        )
        return False

    logger.info("Django finalized session %s as %s", session_id, status)
    return True


__all__ = ["SIGNATURE_HEADER", "finalize_session", "sign"]
