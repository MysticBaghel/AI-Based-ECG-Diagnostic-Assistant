"""Signed internal callbacks from the telemetry service.

This module is not part of the browser API. FastAPI calls it after a simulator
run ends so the Django session is finalized even when no browser is open.

Authentication is an HMAC-SHA256 signature over the exact request body using
``JWT_SIGNING_KEY`` - the same key both services already share. The key itself
never leaves either process. The endpoint is CSRF-exempt because it is a
server-to-server call, not a browser form.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Session
from .telemetry import sync_session

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-Telemetry-Signature"


def _valid_signature(body: bytes, signature: str) -> bool:
    expected = hmac.new(
        settings.JWT_SIGNING_KEY.encode("utf-8"), body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(signature or "", expected)


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in {float("inf"), float("-inf")}:
        return None
    return number


@csrf_exempt
@require_POST
def finalize_session(request, session_id):
    """POST /api/internal/sessions/<uuid>/finalize/

    Idempotent: an already completed session is not reopened or moved, but
    missing rate/duration facts are filled in.
    """
    if not _valid_signature(request.body, request.headers.get(SIGNATURE_HEADER, "")):
        return JsonResponse({"detail": "Invalid telemetry signature."}, status=403)

    try:
        payload = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"detail": "Expected a JSON body."}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"detail": "Expected a JSON object."}, status=400)

    raw_status = str(payload.get("status") or "").strip().lower()
    if raw_status not in {"completed", "aborted"}:
        return JsonResponse(
            {"detail": "status must be 'completed' or 'aborted'."}, status=400
        )

    end_time = None
    raw_end = payload.get("end_time")
    if isinstance(raw_end, str) and raw_end:
        end_time = parse_datetime(raw_end)
        if end_time is None:
            return JsonResponse({"detail": "end_time is not an ISO timestamp."}, status=400)
        if timezone.is_naive(end_time):
            end_time = timezone.make_aware(end_time, timezone.utc)

    duration = _number(payload.get("duration_seconds"))
    if duration is not None and duration < 0:
        duration = None

    sample_rate = _number(payload.get("sample_rate_hz"))
    sample_rate_hz = int(sample_rate) if sample_rate and sample_rate > 0 else None

    try:
        session = Session.objects.get(id=session_id)
    except Session.DoesNotExist:
        return JsonResponse({"detail": "Unknown session."}, status=404)

    changed: list[str] = []
    if session.status == Session.Status.ACTIVE:
        if end_time is None:
            end_time = (
                session.start_time + timedelta(seconds=duration)
                if duration is not None
                else timezone.now()
            )
        if end_time < session.start_time:
            end_time = session.start_time
        if duration is None:
            duration = max(0.0, (end_time - session.start_time).total_seconds())

        session.status = (
            Session.Status.COMPLETED
            if raw_status == "completed"
            else Session.Status.ABORTED
        )
        session.end_time = end_time
        session.recorded_duration_seconds = max(0.0, float(duration))
        changed.extend(["status", "end_time", "recorded_duration_seconds"])
        if sample_rate_hz is not None:
            session.sample_rate_hz = sample_rate_hz
            changed.append("sample_rate_hz")
    else:
        # A manual stop may have completed the row first. Do not move its end
        # time; only fill facts that were missing.
        if session.sample_rate_hz is None and sample_rate_hz is not None:
            session.sample_rate_hz = sample_rate_hz
            changed.append("sample_rate_hz")
        if session.recorded_duration_seconds is None and duration is not None:
            session.recorded_duration_seconds = max(0.0, float(duration))
            changed.append("recorded_duration_seconds")
        if session.end_time is None and end_time is not None:
            session.end_time = end_time
            changed.append("end_time")

    if changed:
        session.save(update_fields=[*changed, "updated_at"])
        # Push the finalized status into FastAPI's registry as well.
        sync_session(session)

    return JsonResponse(
        {
            "session_id": str(session.id),
            "status": session.status,
            "end_time": session.end_time.isoformat() if session.end_time else None,
            "duration_seconds": session.duration_seconds,
            "sample_rate_hz": session.sample_rate_hz,
        }
    )
