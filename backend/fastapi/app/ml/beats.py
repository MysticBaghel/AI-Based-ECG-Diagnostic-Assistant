"""Stage 4: one shared heartbeat timeline for the two beat models.

R-peaks come from the deterministic DSP detector (``app.dsp``), not from a
second algorithm: PVC and PAC classify the *same* beats. This module builds the
timeline, decides which beats are eligible, slices each model's window and
computes the 10 RR features both beat models expect.

Eligibility is deliberately strict:

* the whole beat window must sit inside one usable quality region (never across
  an excluded gap and never inside an excluded region);
* both neighbouring R-peaks must exist, because the models take previous and
  next RR intervals as input;
* the beat must be fully inside the recording.
Ineligible beats stay on the timeline with ``analyzed: false`` and a reason, so
the UI can show them without pretending they were classified.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np

from app.ml import preprocess


@dataclass
class BeatTimeline:
    beats: list[dict[str, Any]] = field(default_factory=list)
    analyzed_indexes: list[int] = field(default_factory=list)
    rr_seconds: list[float | None] = field(default_factory=list)


def build_timeline(
    peak_samples: list[int],
    *,
    source_rate_hz: int,
    model_rate_hz: int,
    duration_seconds: float,
    usable_regions: list[dict[str, float]],
    start_time: datetime | None,
    pre_samples: int,
    post_samples: int,
) -> BeatTimeline:
    """Turn DSP peak indices into the shared beat timeline.

    Peak indices are in the original recording's sampling frequency; the
    returned ``sample`` is the same instant at ``model_rate_hz``, which is where
    the beat models operate. The rate is passed in (it is a registry fact), never
    assumed, because the two beat models may declare different input rates.
    """

    if not peak_samples or source_rate_hz <= 0 or model_rate_hz <= 0:
        return BeatTimeline()

    seconds = [sample / source_rate_hz for sample in peak_samples]
    rr = [seconds[index + 1] - seconds[index] for index in range(len(seconds) - 1)]

    pre_seconds = pre_samples / model_rate_hz
    post_seconds = post_samples / model_rate_hz

    beats: list[dict[str, Any]] = []
    analyzed: list[int] = []
    rr_by_beat: list[float | None] = []

    for index, (sample, moment) in enumerate(zip(peak_samples, seconds)):
        beat_model_sample = int(round(moment * model_rate_hz))
        reasons: list[str] = []

        if moment - pre_seconds < -1e-9 or moment + post_seconds > duration_seconds + 1e-9:
            reasons.append("beat window falls outside the recording")

        if not any(
            moment - pre_seconds >= float(region["start_seconds"]) - 1e-9
            and moment + post_seconds <= float(region["end_seconds"]) + 1e-9
            for region in usable_regions
        ):
            reasons.append("beat window is not inside a usable signal region")

        previous_rr = rr[index - 1] if index > 0 else None
        next_rr = rr[index] if index < len(rr) else None
        if previous_rr is None or next_rr is None:
            reasons.append("beat has no previous/next R-peak for RR features")

        eligible = not reasons
        if eligible:
            analyzed.append(len(beats))
        rr_by_beat.append(previous_rr)

        beats.append(
            {
                "beat_index": index,
                "sample": beat_model_sample,
                "source_sample": int(sample),
                "seconds": round(moment, 3),
                "timestamp": preprocess.timestamp_at(start_time, moment),
                "rr_previous_s": round(previous_rr, 4) if previous_rr is not None else None,
                "rr_next_s": round(next_rr, 4) if next_rr is not None else None,
                "quality": "clean" if eligible else "excluded",
                "analyzed": eligible,
                "reason": "; ".join(reasons),
            }
        )

    return BeatTimeline(beats=beats, analyzed_indexes=analyzed, rr_seconds=rr_by_beat)


def beat_windows(
    signal: np.ndarray,
    timeline: BeatTimeline,
    *,
    pre_samples: int,
    post_samples: int,
    model_rate_hz: int,
) -> np.ndarray:
    """``(n, pre + post, 1)`` windows for the eligible beats.

    The centre is recomputed from the beat's time at *this* model's rate, so a
    beat model with a different input rate than the shared timeline cannot be
    sliced at the other model's sample index.
    """

    windows: list[np.ndarray] = []
    for index in timeline.analyzed_indexes:
        center = int(round(float(timeline.beats[index]["seconds"]) * model_rate_hz))
        start = center - pre_samples
        stop = center + post_samples
        if start < 0 or stop > len(signal):
            windows.append(np.zeros(pre_samples + post_samples, dtype=np.float64))
            continue
        windows.append(np.asarray(signal[start:stop], dtype=np.float64))
    if not windows:
        return np.zeros((0, pre_samples + post_samples, 1), dtype=np.float64)
    return np.stack(windows)[..., None]


def normalized_windows(windows: np.ndarray, normalization: dict[str, Any]) -> np.ndarray:
    """Per-beat median/MAD normalization, as declared by the model config."""

    normalized = [
        preprocess.normalize(array.reshape(-1), normalization) for array in windows
    ]
    if not normalized:
        return np.zeros((0, windows.shape[1], 1), dtype="float32")
    return np.stack([item[..., None] for item in normalized]).astype("float32")


def rr_feature_matrix(
    timeline: BeatTimeline,
    feature_config: dict[str, Any],
) -> np.ndarray:
    """The 10 RR features, standardized with the model's own scaler.

    The formulas follow the integration brief and the exported feature names:

    * ``previous_rr`` / ``next_rr`` - the two RR intervals around the beat;
    * local mean/median/std over the last ``history_beats`` intervals, including
      the current previous RR;
    * relative RRs divide by ``local_median + 1e-6``;
    * ``rr_difference`` is **next - previous**;
    * ``local_heart_rate`` is ``60 / (local_median + 1e-6)``.

    The field names and the scaler come from the artifact. Both beat models use
    the same ten names but keep their own scaler, so this function never shares
    one model's mean/scale with the other.
    """

    history = int(feature_config.get("history_beats") or 10)
    epsilon = float(feature_config.get("epsilon") or 1e-6)
    rr = timeline.rr_seconds
    rows: list[list[float]] = []

    for index in timeline.analyzed_indexes:
        beat = timeline.beats[index]
        previous = beat["rr_previous_s"]
        following = beat["rr_next_s"]
        if previous is None or following is None:
            continue

        # Slice ends immediately after the current previous RR, so the local
        # history always includes it and never includes the unknown next one.
        history_values = [
            value
            for value in rr[max(0, index - history):index]
            if value is not None and value > 0
        ]
        if history_values:
            local_mean = float(np.mean(history_values))
            local_median = float(np.median(history_values))
            local_std = float(np.std(history_values))
        else:
            local_mean = float(previous)
            local_median = float(previous)
            local_std = 0.0

        denominator = local_median + epsilon
        previous_relative = float(previous) / denominator
        next_relative = float(following) / denominator
        ratio = float(previous) / (float(following) + epsilon)
        difference = float(following) - float(previous)
        heart_rate = 60.0 / denominator

        rows.append(
            [
                float(previous),
                float(following),
                local_mean,
                local_median,
                local_std,
                previous_relative,
                next_relative,
                ratio,
                difference,
                heart_rate,
            ]
        )

    if not rows:
        return np.zeros((0, len(feature_config.get("features") or []) or 10), dtype="float32")

    array = np.asarray(rows, dtype=np.float64)
    mean = np.asarray(feature_config.get("mean") or [], dtype=np.float64)
    scale = np.asarray(feature_config.get("scale") or [], dtype=np.float64)
    if mean.size == array.shape[1] and scale.size == array.shape[1]:
        array = (array - mean) / np.where(scale == 0, 1.0, scale)
    return array.astype("float32")


def annotate_predictions(
    timeline: BeatTimeline,
    probabilities: list[float],
    threshold: float,
    key: str,
) -> None:
    """Attach one model's probability to its eligible beats, in order."""

    for index, probability in zip(timeline.analyzed_indexes, probabilities):
        beat = timeline.beats[index]
        beat[f"{key}_probability"] = round(float(probability), 4)
        beat[f"{key}_positive"] = bool(float(probability) >= threshold)
        beat[f"{key}_threshold"] = threshold


def finalise_classification(timeline: BeatTimeline) -> None:
    """Reconcile PVC and PAC into one per-beat classification.

    Both positive is *ambiguous*: both raw probabilities are kept, the beat is
    not counted as a definitive PVC or PAC, and no probability comparison is
    made (the two models were trained separately and are not calibrated against
    each other).
    """

    for beat in timeline.beats:
        if not beat.get("analyzed"):
            beat["classification"] = "unclassified"
            continue
        pvc = bool(beat.get("pvc_positive"))
        pac = bool(beat.get("pac_positive"))
        if pvc and pac:
            beat["classification"] = "ambiguous"
        elif pvc:
            beat["classification"] = "pvc"
        elif pac:
            beat["classification"] = "pac"
        else:
            beat["classification"] = "normal"


__all__ = [
    "BeatTimeline",
    "annotate_predictions",
    "beat_windows",
    "build_timeline",
    "finalise_classification",
    "normalized_windows",
    "rr_feature_matrix",
]
