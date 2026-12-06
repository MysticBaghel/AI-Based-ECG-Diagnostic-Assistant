#!/usr/bin/env python3
"""Independent ML validation utility.

Runs the *production* five-model pipeline against a CSV recording, prints the
per-window scores, beat predictions and quality rejection intervals, optionally
compares gated and ungated inference, and - when a ground-truth annotation file
is supplied - computes recording-specific confusion matrices.

It deliberately imports ``app.analysis.run_analysis`` and the production model
loaders. There is no second inference implementation here.

No Django, database or React frontend is needed.

Examples
--------
::

    python scripts/validate_ml.py --csv AFIB_250Hz.csv --model afib
    python scripts/validate_ml.py --csv AFIB_250Hz.csv --model quality
    python scripts/validate_ml.py --csv AFIB_250Hz.csv \
        --ground-truth AFIB_Ground_Truth.csv --model all --compare-gating
    python scripts/validate_ml.py --csv recording.csv --model pvc \
        --json results.json

CSV input
---------
A header with a time column (``time``/``timestamp``/``seconds``) and a voltage
column (``voltage``/``mv``/``value``/``ecg``/``signal``) is preferred. A single
voltage column is accepted; the sample rate is then read from ``--sample-rate``
or inferred from the file name (``..._250Hz.csv``), defaulting to 250 Hz with a
printed warning.

Ground-truth input
------------------
Interval annotations (AFib, quality, morphology)::

    start_seconds,end_seconds,label
    0,30,AFIB
    30,60,NON_AF

Beat annotations (PVC/PAC)::

    seconds,label
    1.23,N
    2.05,V

A rhythm-transition file is also accepted; each row's rhythm label runs until
the next timestamp::

    timestamp,symbol,rhythm
    0.0,+,(AFIB
    68.08,+,(N

A three-column ``time,label`` file without a rhythm column is treated as beats.
Labels are case-insensitive and surrounding parentheses are ignored. Unknown
labels are reported as unevaluated rather than silently counted as negatives.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "fastapi"))

import numpy as np  # noqa: E402

from app.analysis import run_analysis  # noqa: E402
from app.ml.recording_eval import (  # noqa: E402
    Annotation,
    AnnotationError,
    evaluate_recording,
    parse_annotations,
)
from app.ml.registry import get_registry  # noqa: E402

MODEL_ALIASES = {
    "afib": "rhythm",
    "rhythm": "rhythm",
    "ptbxl": "ptbxl",
    "morphology": "ptbxl",
    "pvc": "pvc",
    "pac": "pac",
    "quality": "quality",
    "all": "all",
}

# --------------------------------------------------------------------------
# CSV loading
# --------------------------------------------------------------------------


@dataclass
class Recording:
    samples: np.ndarray
    rate_hz: int
    time_seconds: np.ndarray | None = None
    notes: list[str] = field(default_factory=list)
    path: str = ""


def _infer_rate_from_name(path: Path) -> int | None:
    match = re.search(r"(?<!\d)(\d{2,4})\s*hz", path.name, re.IGNORECASE)
    if match:
        return int(match.group(1))
    match = re.search(r"[_-](\d{2,4})[_-]", path.name)
    if match:
        return int(match.group(1))
    return None


def load_recording(
    path: Path,
    *,
    sample_rate: int | None = None,
    time_column: str | None = None,
    value_column: str | None = None,
) -> Recording:
    if not path.exists():
        raise SystemExit(f"CSV not found: {path}")

    with path.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.reader(handle))
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    if not rows:
        raise SystemExit(f"{path} is empty")
    if len(rows) < 5:
        raise SystemExit(f"{path} has too few rows to analyse")

    header: list[str] = []
    try:
        float(rows[0][0])
    except (TypeError, ValueError):
        header = [cell.strip().lower() for cell in rows[0]]
        rows = rows[1:]

    def find(names: set[str]) -> int | None:
        for index, name in enumerate(header):
            if name in names:
                return index
        return None

    time_index = find({time_column.lower()}) if time_column else None
    if time_index is None:
        time_index = find(
            {"time", "timestamp", "seconds", "t", "time_s", "time_seconds"}
        )
    value_index = find({value_column.lower()}) if value_column else None
    if value_index is None:
        value_index = find(
            {
                "voltage",
                "mv",
                "value",
                "ecg",
                "signal",
                "amplitude",
                "samples",
                "sample",
                "ecg_mv",
            }
        )

    if not header:
        column_count = len(rows[0])
        if column_count >= 2:
            time_index, value_index = 0, 1
        else:
            value_index = 0
    elif value_index is None:
        if len(header) >= 2:
            value_index = 1 if time_index == 0 else 0
        else:
            value_index = 0

    times: list[float] = []
    values: list[float] = []
    bad = 0
    for row in rows:
        try:
            raw_value = row[value_index]
        except IndexError:
            continue
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            bad += 1
            continue
        if not math.isfinite(value):
            bad += 1
            value = 0.0
        values.append(value)
        if time_index is not None:
            try:
                times.append(float(row[time_index]))
            except (IndexError, TypeError, ValueError):
                times.append(float("nan"))

    if len(values) < 5:
        raise SystemExit(f"{path} did not contain enough numeric voltage samples")

    notes: list[str] = []
    time_seconds: np.ndarray | None = None
    if time_index is not None and all(math.isfinite(item) for item in times):
        time_seconds = np.asarray(times, dtype=np.float64)
        deltas = np.diff(time_seconds)
        deltas = deltas[deltas > 0]
        if deltas.size:
            median_delta = float(np.median(deltas))
            uniform = float(np.max(np.abs(deltas - median_delta))) <= max(
                1e-6, median_delta * 0.01
            )
            derived = int(round(1.0 / median_delta)) if median_delta > 0 else 0
            if derived <= 0:
                raise SystemExit("The time column has a non-positive sample interval")
            if sample_rate is not None and sample_rate not in {derived}:
                notes.append(
                    f"Time column implies {derived} Hz but --sample-rate is "
                    f"{sample_rate}; the declared rate is used."
                )
            elif uniform:
                sample_rate = derived
            else:
                notes.append(
                    "The time column is not uniformly sampled; using "
                    f"{sample_rate or derived} Hz."
                )
                sample_rate = sample_rate or derived
    if sample_rate is None:
        inferred = _infer_rate_from_name(path)
        sample_rate = inferred or 250
        notes.append(
            f"Sample rate not supplied; using {sample_rate} Hz"
            + (" (from the file name)" if inferred else " (acquisition default)")
            + ". Pass --sample-rate to override."
        )

    if bad:
        notes.append(f"{bad} non-numeric/non-finite sample(s) were treated as 0 mV.")
    return Recording(
        samples=np.asarray(values, dtype=np.float64),
        rate_hz=int(sample_rate),
        time_seconds=time_seconds,
        notes=notes,
        path=str(path),
    )


# --------------------------------------------------------------------------
# Production pipeline
# --------------------------------------------------------------------------


def _chunks(recording: Recording) -> list[dict[str, Any]]:
    rate = recording.rate_hz
    size = rate * 5
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    chunks = []
    for offset in range(0, len(recording.samples), size):
        part = recording.samples[offset: offset + size]
        if len(part) < 1:
            continue
        chunks.append(
            {
                "chunk_index": len(chunks),
                "sample_rate_hz": rate,
                "start_time": start,
                "samples": [float(value) for value in part],
            }
        )
    return chunks


def run_pipeline(recording: Recording, *, gated: bool, lead: str | None = None) -> dict:
    simulation = {
        "kind": "csv",
        "label": Path(recording.path).name,
        "lead": lead,
    }
    return run_analysis(
        "00000000-0000-4000-8000-000000000000",
        _chunks(recording),
        simulation=simulation,
        include_advice=False,
        ignore_quality_gate=not gated,
    )


# --------------------------------------------------------------------------
# Ground truth
# --------------------------------------------------------------------------


def load_ground_truth(path: Path) -> tuple[list[Annotation], str]:
    """Read an annotation CSV using the production recording-evaluation parser."""

    if not path.exists():
        raise SystemExit(f"Ground truth not found: {path}")
    try:
        text = path.read_text(encoding="utf-8-sig")
        return parse_annotations(text)
    except AnnotationError as exc:
        raise SystemExit(f"Could not parse {path}: {exc}") from exc


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


def _fmt(value: Any, digits: int = 3) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def print_quality(payload: dict) -> None:
    quality = payload["signal"]["quality"]
    print("\n== Signal quality ==")
    print(
        f"source={quality.get('source')} level={quality.get('level')} "
        f"usable={quality.get('usable')} gate_applied={quality.get('gate_applied', True)}"
    )
    print(
        f"usable {_fmt(quality.get('usable_seconds'), 1)} s / "
        f"{_fmt(payload['recording'].get('duration_seconds'), 1)} s "
        f"({_fmt(quality.get('usable_percentage'), 1)}%)"
    )
    for row in quality.get("windows") or []:
        print(
            f"  window {row['start_seconds']:6.1f}-{row['end_seconds']:6.1f} s  "
            f"noise={row['noise_score']:.4f}  quality={row['quality_score']:.4f}  "
            f"{'clean' if row['clean'] else 'EXCLUDED'}"
        )
    if quality.get("excluded_regions"):
        print("  excluded intervals:")
        for region in quality["excluded_regions"]:
            print(
                f"    {region['start_seconds']:.1f}-{region['end_seconds']:.1f} s "
                f"({region.get('reason') or 'excluded'})"
            )


def print_rhythm(payload: dict) -> None:
    rhythm = payload["rhythm"]
    print("\n== AFib (rhythm) ==")
    print(
        f"status={rhythm.get('status')} detected={rhythm.get('afib_detected')} "
        f"max_probability={_fmt(rhythm.get('afib_probability'))} "
        f"flagged={_fmt(rhythm.get('flagged_percentage_of_analyzed'), 1)}%"
    )
    for window in rhythm.get("windows") or []:
        print(
            f"  {window['start_seconds']:6.1f}-{window['end_seconds']:6.1f} s  "
            f"p(AFib)={window['afib_probability']:.4f}  "
            f"threshold={window['threshold']:.4f}  "
            f"{'POSITIVE' if window['positive'] else 'negative'}"
        )


def print_ptbxl(payload: dict) -> None:
    abnormality = payload["abnormality"]
    print("\n== PTB-XL morphology ==")
    print(
        f"status={abnormality.get('status')} lead={abnormality.get('lead')} "
        f"lead_status={abnormality.get('lead_status')} "
        f"reliability={abnormality.get('reliability')}"
    )
    for name, item in (abnormality.get("classes") or {}).items():
        print(
            f"  {name:5s} mean={item['probability']:.4f} threshold={item['threshold']:.4f} "
            f"windows_positive={item['windows_positive']}/{item['windows_total']} "
            f"{'POSITIVE' if item['positive'] else 'negative'}"
        )
    print(f"  positive categories: {abnormality.get('positive_categories') or []}")


def print_beats(payload: dict) -> None:
    for key in ("pvc", "pac"):
        section = payload[key]
        print(f"\n== {key.upper()} ==")
        print(
            f"status={section.get('status')} count={section.get('count')} "
            f"analyzed_beats={section.get('analyzed_beats')} "
            f"burden={_fmt(section.get('burden_percent'), 2)}%"
        )
        for beat in section.get("beats") or []:
            print(
                f"  positive beat {beat['beat_index']:5d} at {beat['seconds']:.3f} s  "
                f"p({key.upper()})={_fmt(beat.get('probability'))}  "
                f"threshold={_fmt(beat.get('threshold'))}"
            )

    timeline = [
        beat
        for beat in (payload.get("beats") or {}).get("timeline") or []
        if beat.get("analyzed")
    ]
    if timeline:
        print(
            f"\n  analyzed beat predictions (first {min(20, len(timeline))} of "
            f"{len(timeline)}):"
        )
        for beat in timeline[:20]:
            print(
                f"    {beat['beat_index']:5d} at {beat['seconds']:7.3f} s  "
                f"p(PVC)={_fmt(beat.get('pvc_probability'))}  "
                f"p(PAC)={_fmt(beat.get('pac_probability'))}  "
                f"class={beat.get('classification')}"
            )


def print_ground_truth(evaluation: dict[str, dict], title: str = "Ground-truth evaluation") -> None:
    print(f"\n== {title} ==")
    if not evaluation:
        print("  no ground truth supplied")
        return
    for name, result in evaluation.items():
        print(f"  {name}:")
        if not result.get("available"):
            print(f"    unavailable: {result.get('reason')}")
            continue
        if "matrix" in result:
            matrix = result["matrix"]
            print(
                f"    unit={result['unit']} n={result['sample_count']} "
                f"matrix={matrix} metrics={result['metrics']}"
            )
            if result.get("unmatched_predictions"):
                print(
                    f"    unmatched predictions (excluded): "
                    f"{result['unmatched_predictions']}"
                )
            if result.get("excluded_positive_seconds"):
                print(
                    "    annotated positive time outside analysed regions "
                    f"(not counted as TN): {result['excluded_positive_seconds']:.1f} s"
                )
        else:
            for category, item in result.get("per_class", {}).items():
                print(
                    f"    {category}: n={item['sample_count']} "
                    f"matrix={item['matrix']} metrics={item['metrics']}"
                )


def print_gating_comparison(gated: dict, ungated: dict) -> None:
    print("\n== Gated vs ungated ==")
    print(
        f"  usable seconds: {_fmt(gated['signal']['quality'].get('usable_seconds'), 1)} "
        f"vs {_fmt(ungated['signal']['quality'].get('usable_seconds'), 1)}"
    )
    for label, payload in (("gated", gated), ("ungated", ungated)):
        quality = payload["signal"]["quality"]
        noisy = sum(1 for row in quality.get("windows") or [] if not row.get("clean"))
        print(
            f"  {label:8s}: gate={quality.get('gate_applied')} "
            f"usable={_fmt(quality.get('usable_percentage'), 1)}% "
            f"noisy_windows={noisy}/{len(quality.get('windows') or [])} "
            f"afib={payload['rhythm'].get('status')} "
            f"p={_fmt(payload['rhythm'].get('afib_probability'))}"
        )
    for name in ("abnormality", "rhythm", "pvc", "pac"):
        left = gated[name].get("status")
        right = ungated[name].get("status")
        print(f"  {name:12s}: {left} -> {right}")
    print(
        "  gated excluded intervals: "
        f"{[(r['start_seconds'], r['end_seconds']) for r in gated['signal']['quality'].get('excluded_regions') or []]}"
    )


def build_report(
    recording: Recording,
    gated: dict,
    ungated: dict | None,
    models: list[str],
    evaluation: dict[str, dict],
) -> dict:
    report: dict[str, Any] = {
        "recording": {
            "path": recording.path,
            "sample_rate_hz": recording.rate_hz,
            "sample_count": int(recording.samples.size),
            "duration_seconds": round(recording.samples.size / recording.rate_hz, 3),
            "notes": recording.notes,
        },
        "models": models,
        "gated": {
            "analysis_mode": gated.get("analysis_mode", "clinical"),
            "status": gated.get("status"),
            "quality": gated["signal"]["quality"],
            "abnormality": gated.get("abnormality"),
            "rhythm": gated.get("rhythm"),
            "pvc": gated.get("pvc"),
            "pac": gated.get("pac"),
            "beats": gated.get("beats"),
            "findings": gated.get("findings"),
            "warnings": gated.get("warnings"),
        },
        "ground_truth_evaluation": evaluation,
    }
    if ungated is not None:
        report["ungated"] = {
            "analysis_mode": ungated.get("analysis_mode", "research_ungated"),
            "status": ungated.get("status"),
            "quality": ungated["signal"]["quality"],
            "abnormality": ungated.get("abnormality"),
            "rhythm": ungated.get("rhythm"),
            "pvc": ungated.get("pvc"),
            "pac": ungated.get("pac"),
            "beats": ungated.get("beats"),
        }
    return report


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate the production ECG models against a CSV recording."
    )
    parser.add_argument("--csv", required=True, type=Path, help="ECG recording CSV")
    parser.add_argument(
        "--model",
        default="all",
        choices=sorted(MODEL_ALIASES),
        help="Which model result to print (all five still run).",
    )
    parser.add_argument(
        "--ground-truth",
        type=Path,
        default=None,
        help="Optional annotation CSV (intervals or beats).",
    )
    parser.add_argument(
        "--compare-gating",
        action="store_true",
        help="Also run with the quality gate disabled and compare.",
    )
    parser.add_argument("--sample-rate", type=int, default=None, help="Input Hz")
    parser.add_argument("--time-column", default=None, help="Time column header")
    parser.add_argument("--value-column", default=None, help="Voltage column header")
    parser.add_argument(
        "--lead",
        default=None,
        help="Declared lead placement (e.g. III). Absence is reported as unknown.",
    )
    parser.add_argument(
        "--beat-tolerance-ms",
        type=float,
        default=150.0,
        help="Matching tolerance for annotated beats (default 150 ms).",
    )
    parser.add_argument("--json", type=Path, default=None, help="Write JSON results")
    args = parser.parse_args(argv)

    requested = MODEL_ALIASES[args.model]
    models = ["ptbxl", "rhythm", "pvc", "pac", "quality"] if requested == "all" else [requested]

    recording = load_recording(
        args.csv,
        sample_rate=args.sample_rate,
        time_column=args.time_column,
        value_column=args.value_column,
    )
    print("== Recording ==")
    print(f"  file: {recording.path}")
    print(f"  samples: {recording.samples.size} at {recording.rate_hz} Hz")
    print(f"  duration: {recording.samples.size / recording.rate_hz:.2f} s")
    for note in recording.notes:
        print(f"  note: {note}")

    registry = get_registry()
    unavailable = [row["id"] for row in registry.status() if not row["available"]]
    if unavailable:
        print(
            "\nWARNING: unavailable model artifact(s): "
            + ", ".join(unavailable)
            + ". Their results will be reported as unavailable, never negative."
        )

    gated = run_pipeline(recording, gated=True, lead=args.lead)
    ungated = (
        run_pipeline(recording, gated=False, lead=args.lead)
        if args.compare_gating
        else None
    )

    if requested in {"quality", "all"}:
        print_quality(gated)
    if requested in {"rhythm", "all"}:
        print_rhythm(gated)
    if requested in {"ptbxl", "all"}:
        print_ptbxl(gated)
    if requested in {"pvc", "pac", "all"}:
        print_beats(gated)
    if ungated is not None:
        print_gating_comparison(gated, ungated)

    evaluation: dict[str, dict] = {}
    ungated_evaluation: dict[str, dict] = {}
    if args.ground_truth:
        annotations, kind = load_ground_truth(args.ground_truth)
        print(
            f"\nGround truth: {len(annotations)} {kind} annotation(s) from "
            f"{args.ground_truth}"
        )
        wanted = {"afib" if model == "rhythm" else model for model in models}
        result = evaluate_recording(
            gated,
            annotations,
            kind,
            beat_tolerance_seconds=args.beat_tolerance_ms / 1000.0,
        )
        evaluation = {
            key: value
            for key, value in (result.get("models") or {}).items()
            if key in wanted
        }
        print_ground_truth(evaluation, "Ground-truth evaluation (gated)")
        if ungated is not None:
            result_ungated = evaluate_recording(
                ungated,
                annotations,
                kind,
                beat_tolerance_seconds=args.beat_tolerance_ms / 1000.0,
            )
            ungated_evaluation = {
                key: value
                for key, value in (result_ungated.get("models") or {}).items()
                if key in wanted
            }
            print_ground_truth(ungated_evaluation, "Ground-truth evaluation (ungated)")
    else:
        print(
            "\nRecording-specific evaluation unavailable — ground truth "
            "annotations required."
        )

    report = build_report(recording, gated, ungated, models, evaluation)
    report["gated"]["ground_truth_evaluation"] = evaluation
    if ungated is not None:
        report["ungated"]["ground_truth_evaluation"] = ungated_evaluation
    report["generated_at"] = datetime.now(timezone.utc).isoformat()
    report["pipeline_version"] = registry.pipeline_version
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2, default=str) + "\n")
        print(f"\nJSON written to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
