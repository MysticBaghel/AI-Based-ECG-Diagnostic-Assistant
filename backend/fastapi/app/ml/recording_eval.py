"""Recording-specific evaluation against a ground-truth annotation file.

This module aligns the production analysis output with an annotation CSV and
computes confusion matrices for the recording at hand. It is deliberately
separate from the historical held-out evaluation in ``ml/evaluation.json``:
a recording-level matrix must never be presented as model test performance.

Supported annotation shapes
---------------------------
Intervals (AFib rhythm, signal quality, morphology)::

    start_seconds,end_seconds,label
    0,30,AFIB
    30,60,NON_AF

Beats (PVC/PAC)::

    seconds,label
    1.23,N
    2.05,V

A CSV with a time column but no end column is treated as beat annotations.
Labels are case-insensitive; unknown labels are counted as unevaluated rather
than silently converted to a negative.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from typing import Any

AFIB_POSITIVE = {"AFIB", "AF", "ATRIAL_FIBRILLATION", "AFIB_POSITIVE", "1"}
AFIB_NEGATIVE = {
    "NON_AF",
    "NONAF",
    "NORMAL",
    "NSR",
    "SINUS",
    "SINUS_RHYTHM",
    "NEGATIVE",
    "N",
    "0",
}
NOISY = {"NOISY", "NOISE", "ARTIFACT", "CORRUPTED", "1"}
CLEAN = {"CLEAN", "NORMAL", "GOOD", "0"}
PVC_POSITIVE = {"V", "E", "PVC", "VEB", "PVC_BEAT"}
PVC_NEGATIVE = {"N", "L", "R", "e", "j", "A", "a", "J", "S", "NON_V", "NORMAL"}
PAC_POSITIVE = {"S", "A", "a", "J", "PAC", "SVE", "SVEB", "PAC_BEAT"}
PAC_NEGATIVE = {"N", "V", "L", "R", "e", "j", "NON_PAC", "NORMAL"}
PTBXL_CATEGORIES = {"NORM", "MI", "STTC", "CD", "HYP"}


class AnnotationError(ValueError):
    """The annotation file cannot be parsed or aligned."""


@dataclass(frozen=True)
class Annotation:
    start: float
    end: float | None
    seconds: float | None
    labels: frozenset[str]


def _label_set(value: str) -> frozenset[str]:
    parts = re.split(r"[;,/|]", value)
    cleaned = (part.strip().upper().strip("()[]{} ") for part in parts)
    return frozenset(part for part in cleaned if part)


def parse_annotations(text: str) -> tuple[list[Annotation], str]:
    """Parse annotation CSV text into intervals or beat annotations."""

    try:
        reader = csv.DictReader(io.StringIO(text))
        rows = list(reader)
        fieldnames = {
            (name or "").strip().lower(): name for name in (reader.fieldnames or [])
        }
    except csv.Error as exc:
        raise AnnotationError(f"The annotation CSV is not readable: {exc}") from exc

    def pick(*names: str) -> str | None:
        for name in names:
            if name in fieldnames:
                return fieldnames[name]
        return None

    if not rows:
        raise AnnotationError("The annotation CSV has no data rows.")

    start_key = pick("start_seconds", "start", "start_s", "from", "onset")
    end_key = pick("end_seconds", "end", "end_s", "to", "offset")
    time_key = pick("seconds", "time", "timestamp", "time_s", "sample_time")
    rhythm_key = pick("rhythm", "rhythm_label", "rhythm_class")
    label_key = pick("label", "class", "annotation", "symbol", "event", "category")
    if label_key is None and rhythm_key is None:
        raise AnnotationError(
            "The annotation CSV needs a label/class/annotation or rhythm column."
        )

    annotations: list[Annotation] = []

    # Two-column interval form: start,end,label
    if start_key and end_key and label_key:
        for row in rows:
            labels = _label_set(str(row.get(label_key) or ""))
            if not labels:
                continue
            try:
                start = float(row[start_key])
                end = float(row[end_key])
            except (TypeError, ValueError):
                continue
            if end <= start:
                continue
            annotations.append(Annotation(start, end, None, labels))

    # Rhythm-transition form: timestamp,symbol,rhythm where each rhythm label
    # runs until the next timestamp. The last label runs to the end.
    elif time_key and rhythm_key:
        timed: list[tuple[float, frozenset[str]]] = []
        for row in rows:
            labels = _label_set(str(row.get(rhythm_key) or ""))
            if not labels:
                continue
            try:
                moment = float(row[time_key])
            except (TypeError, ValueError):
                continue
            timed.append((moment, labels))
        timed.sort(key=lambda item: item[0])
        for position, (start, labels) in enumerate(timed):
            end = (
                timed[position + 1][0]
                if position + 1 < len(timed)
                else float("inf")
            )
            annotations.append(Annotation(start, end, None, labels))

    # Beat form: time,label
    elif time_key and label_key:
        for row in rows:
            labels = _label_set(str(row.get(label_key) or ""))
            if not labels:
                continue
            try:
                moment = float(row[time_key])
            except (TypeError, ValueError):
                continue
            annotations.append(Annotation(moment, None, moment, labels))
    else:
        raise AnnotationError(
            "The annotation CSV needs start/end columns, a rhythm column, or a "
            "time/seconds column."
        )

    if not annotations:
        raise AnnotationError("No usable annotation row was found.")
    kind = "intervals" if (start_key and end_key) or rhythm_key else "beats"
    return annotations, kind


def _labels_at(annotations: list[Annotation], moment: float) -> frozenset[str] | None:
    """Union of every annotation covering ``moment``.

    A single file may carry rhythm, quality and morphology intervals on separate
    rows; taking only the first match would hide the labels for the other model.
    """

    labels: set[str] = set()
    for item in annotations:
        end = item.end if item.end is not None else item.start
        if item.start - 1e-9 <= moment <= end + 1e-9:
            labels.update(item.labels)
    return frozenset(labels) if labels else None


def _matrix(pairs: list[tuple[int, int]]) -> list[list[int]]:
    tn = sum(1 for actual, predicted in pairs if actual == 0 and predicted == 0)
    fp = sum(1 for actual, predicted in pairs if actual == 0 and predicted == 1)
    fn = sum(1 for actual, predicted in pairs if actual == 1 and predicted == 0)
    tp = sum(1 for actual, predicted in pairs if actual == 1 and predicted == 1)
    return [[tn, fp], [fn, tp]]


def _auroc(actual: list[int], scores: list[float]) -> float | None:
    positives = [score for label, score in zip(actual, scores) if label == 1]
    negatives = [score for label, score in zip(actual, scores) if label == 0]
    if not positives or not negatives:
        return None
    wins = 0.0
    for positive in positives:
        for negative in negatives:
            if positive > negative:
                wins += 1.0
            elif positive == negative:
                wins += 0.5
    return wins / (len(positives) * len(negatives))


def _average_precision(actual: list[int], scores: list[float]) -> float | None:
    positives = sum(actual)
    if positives == 0:
        return None
    order = sorted(range(len(scores)), key=lambda index: scores[index], reverse=True)
    hits = 0
    total = 0.0
    for rank, index in enumerate(order, start=1):
        if actual[index] == 1:
            hits += 1
            total += hits / rank
    return total / positives


def _metrics(
    matrix: list[list[int]],
    probabilities: list[float] | None = None,
    actual: list[int] | None = None,
) -> dict[str, float | None]:
    tn, fp = matrix[0]
    fn, tp = matrix[1]
    total = tn + fp + fn + tp
    sensitivity = tp / (tp + fn) if tp + fn else None
    specificity = tn / (tn + fp) if tn + fp else None
    precision = tp / (tp + fp) if tp + fp else None
    metrics: dict[str, float | None] = {
        "accuracy": (tp + tn) / total if total else None,
        "balanced_accuracy": (
            (sensitivity + specificity) / 2
            if sensitivity is not None and specificity is not None
            else None
        ),
        "precision": precision,
        "sensitivity": sensitivity,
        "specificity": specificity,
        "f1": (
            2 * precision * sensitivity / (precision + sensitivity)
            if precision and sensitivity
            else None
        ),
    }
    if (
        probabilities is not None
        and actual is not None
        and len(probabilities) == len(actual) == total
        and 0 < tp + fn < total
    ):
        metrics["auroc"] = _auroc(actual, probabilities)
        metrics["average_precision"] = _average_precision(actual, probabilities)
    return metrics


def _overlap_seconds(
    start: float, end: float, regions: list[dict[str, Any]]
) -> float:
    total = 0.0
    for region in regions:
        try:
            region_start = float(region.get("start_seconds"))
            region_end = float(region.get("end_seconds"))
        except (TypeError, ValueError):
            continue
        total += max(0.0, min(end, region_end) - max(start, region_start))
    return total


def _uncovered_positive(
    annotations: list[Annotation],
    regions: list[dict[str, Any]],
    positive_labels: set[str],
) -> tuple[float, list[dict[str, float]]]:
    """Annotated positive time outside the analyzed regions.

    These intervals are not added to the confusion matrix as true negatives;
    they are reported separately so a gated miss cannot look like a clean TN.
    """

    seconds = 0.0
    intervals: list[dict[str, float]] = []
    for item in annotations:
        if not (item.labels & positive_labels):
            continue
        end = item.end if item.end is not None else item.start
        if end == float("inf"):
            # The transition form's last interval is open-ended. Only the
            # analyzed regions are meaningful, so cap it at the largest region.
            end = max(
                (float(region.get("end_seconds")) for region in regions),
                default=item.start,
            )
        duration = max(0.0, end - item.start)
        covered = _overlap_seconds(item.start, end, regions)
        missing = max(0.0, duration - covered)
        if missing > 1e-6:
            seconds += missing
            intervals.append(
                {
                    "start_seconds": round(item.start, 3),
                    "end_seconds": round(end, 3),
                    "uncovered_seconds": round(missing, 3),
                }
            )
    return round(seconds, 3), intervals


def _evaluate_afib(
    payload: dict[str, Any], annotations: list[Annotation], kind: str
) -> dict[str, Any]:
    if kind != "intervals":
        return {
            "available": False,
            "reason": (
                "AFib evaluation needs rhythm intervals (start/end + label); beat "
                "annotations cannot be aligned to 30 s rhythm windows."
            ),
        }
    if not any(item.labels & (AFIB_POSITIVE | AFIB_NEGATIVE) for item in annotations):
        return {
            "available": False,
            "reason": "The annotation file has no AFIB/NON_AF interval labels.",
        }
    windows = (payload.get("rhythm") or {}).get("windows") or []
    pairs: list[tuple[int, int]] = []
    probabilities: list[float] = []
    unevaluated = 0
    for window in windows:
        midpoint = (float(window["start_seconds"]) + float(window["end_seconds"])) / 2
        labels = _labels_at(annotations, midpoint)
        if labels is None:
            unevaluated += 1
            continue
        if labels & AFIB_POSITIVE:
            actual = 1
        elif labels & AFIB_NEGATIVE:
            actual = 0
        else:
            unevaluated += 1
            continue
        pairs.append((actual, int(bool(window.get("positive")))))
        probabilities.append(float(window.get("afib_probability") or 0.0))
    matrix = _matrix(pairs)
    regions = ((payload.get("signal") or {}).get("quality") or {}).get(
        "usable_regions"
    ) or []
    excluded_seconds, excluded_intervals = _uncovered_positive(
        annotations, regions, AFIB_POSITIVE
    )
    return {
        "available": bool(pairs),
        "unit": "30 s rhythm windows",
        "matrix": matrix,
        "sample_count": len(pairs),
        "unevaluated_count": unevaluated,
        "excluded_positive_seconds": excluded_seconds,
        "excluded_positive_intervals": excluded_intervals,
        "limited_by_excluded_ground_truth": excluded_seconds > 0,
        "metrics": _metrics(matrix, probabilities, [pair[0] for pair in pairs])
        if pairs
        else {},
        "reason": "" if pairs else "No annotated rhythm window overlapped a prediction.",
    }


def _evaluate_quality(
    payload: dict[str, Any], annotations: list[Annotation], kind: str
) -> dict[str, Any]:
    if kind != "intervals":
        return {
            "available": False,
            "reason": "Quality evaluation needs labelled time intervals.",
        }
    if not any(item.labels & (NOISY | CLEAN) for item in annotations):
        return {
            "available": False,
            "reason": "The annotation file has no CLEAN/NOISY interval labels.",
        }
    windows = ((payload.get("signal") or {}).get("quality") or {}).get("windows") or []
    pairs: list[tuple[int, int]] = []
    probabilities: list[float] = []
    unevaluated = 0
    for window in windows:
        midpoint = (float(window["start_seconds"]) + float(window["end_seconds"])) / 2
        labels = _labels_at(annotations, midpoint)
        if labels is None:
            unevaluated += 1
            continue
        if labels & NOISY:
            actual = 1
        elif labels & CLEAN:
            actual = 0
        else:
            unevaluated += 1
            continue
        pairs.append((actual, int(not bool(window.get("clean")))))
        probabilities.append(float(window.get("noise_score") or 0.0))
    matrix = _matrix(pairs)
    return {
        "available": bool(pairs),
        "unit": "10 s quality windows",
        "matrix": matrix,
        "sample_count": len(pairs),
        "unevaluated_count": unevaluated,
        "metrics": _metrics(matrix, probabilities, [pair[0] for pair in pairs])
        if pairs
        else {},
        "reason": "" if pairs else "No annotated quality window overlapped a prediction.",
    }


def _evaluate_ptbxl(
    payload: dict[str, Any], annotations: list[Annotation], kind: str
) -> dict[str, Any]:
    if kind != "intervals":
        return {
            "available": False,
            "reason": "Morphology evaluation needs labelled time intervals.",
        }
    if not any(item.labels & PTBXL_CATEGORIES for item in annotations):
        return {
            "available": False,
            "reason": "The annotation file has no NORM/MI/STTC/CD/HYP interval labels.",
        }
    classes = (payload.get("abnormality") or {}).get("classes") or {}
    windows = (payload.get("abnormality") or {}).get("windows") or []
    per_class: dict[str, dict[str, Any]] = {}
    for category in classes:
        if category not in PTBXL_CATEGORIES:
            continue
        class_block = classes.get(category) or {}
        threshold = class_block.get("threshold")
        if threshold is None:
            continue
        pairs: list[tuple[int, int]] = []
        probabilities: list[float] = []
        unevaluated = 0
        for window in windows:
            midpoint = (float(window["start_seconds"]) + float(window["end_seconds"])) / 2
            labels = _labels_at(annotations, midpoint)
            if labels is None:
                unevaluated += 1
                continue
            actual = int(category in labels)
            predicted = int(
                float(window.get("probabilities", {}).get(category, 0.0))
                >= float(threshold)
            )
            pairs.append((actual, predicted))
            probabilities.append(float(window.get("probabilities", {}).get(category, 0.0)))
        if pairs:
            matrix = _matrix(pairs)
            per_class[category] = {
                "matrix": matrix,
                "sample_count": len(pairs),
                "unevaluated_count": unevaluated,
                "metrics": _metrics(matrix, probabilities, [pair[0] for pair in pairs]),
            }
    return {
        "available": bool(per_class),
        "unit": "10 s morphology windows, one-vs-rest per class",
        "per_class": per_class,
        "reason": ""
        if per_class
        else "No annotated morphology window overlapped a prediction.",
    }


def _beat_actual(label: str, model: str) -> int | None:
    if model == "pvc":
        if label in PVC_POSITIVE:
            return 1
        if label in PVC_NEGATIVE:
            return 0
        return None
    if label in PAC_POSITIVE:
        return 1
    if label in PAC_NEGATIVE:
        return 0
    return None


def _evaluate_beats(
    payload: dict[str, Any],
    annotations: list[Annotation],
    kind: str,
    model: str,
    tolerance: float,
) -> dict[str, Any]:
    if kind != "beats":
        return {
            "available": False,
            "reason": "PVC/PAC evaluation needs beat annotations (time + label).",
        }
    by_time = sorted(
        (item.seconds if item.seconds is not None else item.start, item.labels)
        for item in annotations
    )
    pairs: list[tuple[int, int]] = []
    probabilities: list[float] = []
    unmatched_predictions = 0
    unevaluated_annotations = 0
    used: set[int] = set()

    for beat in (payload.get("beats") or {}).get("timeline") or []:
        if not beat.get("analyzed"):
            continue
        moment = float(beat.get("seconds") or 0.0)
        nearest = None
        for position, (annotated_time, labels) in enumerate(by_time):
            if position in used:
                continue
            distance = abs(annotated_time - moment)
            if distance <= tolerance and (nearest is None or distance < nearest[0]):
                nearest = (distance, position, labels)
        if nearest is None:
            unmatched_predictions += 1
            continue
        _, position, labels = nearest
        used.add(position)
        actual = None
        for label in labels:
            actual = _beat_actual(label, model)
            if actual is not None:
                break
        if actual is None:
            unevaluated_annotations += 1
            continue
        threshold = beat.get(f"{model}_threshold")
        if threshold is None:
            unevaluated_annotations += 1
            continue
        probability = float(beat.get(f"{model}_probability") or 0.0)
        predicted = int(probability >= float(threshold))
        pairs.append((actual, predicted))
        probabilities.append(probability)

    matrix = _matrix(pairs)
    return {
        "available": bool(pairs),
        "unit": f"annotated beats matched within {tolerance * 1000:.0f} ms",
        "matrix": matrix,
        "sample_count": len(pairs),
        "unmatched_predictions": unmatched_predictions,
        "unevaluated_annotations": unevaluated_annotations,
        "annotations_not_analyzed": max(0, len(annotations) - len(used)),
        "metrics": _metrics(matrix, probabilities, [pair[0] for pair in pairs])
        if pairs
        else {},
        "reason": "" if pairs else "No annotated beat matched a classified beat.",
    }


def evaluate_recording(
    payload: dict[str, Any],
    annotations: list[Annotation],
    kind: str,
    *,
    beat_tolerance_seconds: float = 0.15,
) -> dict[str, Any]:
    """Evaluate every applicable model against this recording's annotations."""

    return {
        "available": True,
        "reason": "",
        "source": "ground_truth_annotations",
        "models": {
            "afib": _evaluate_afib(payload, annotations, kind),
            "quality": _evaluate_quality(payload, annotations, kind),
            "ptbxl": _evaluate_ptbxl(payload, annotations, kind),
            "pvc": _evaluate_beats(
                payload, annotations, kind, "pvc", beat_tolerance_seconds
            ),
            "pac": _evaluate_beats(
                payload, annotations, kind, "pac", beat_tolerance_seconds
            ),
        },
    }


__all__ = [
    "Annotation",
    "AnnotationError",
    "evaluate_recording",
    "parse_annotations",
]
