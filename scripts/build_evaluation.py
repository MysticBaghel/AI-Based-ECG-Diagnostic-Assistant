"""Rebuild ``ml/evaluation.json`` from the exported model archives.

The held-out test predictions are shipped inside four of the five archives as
``test_predictions.npz`` (labels + probabilities). This script applies the
deployed decision threshold from that archive's ``config.json``, computes the
binary confusion matrix and the metrics that follow from it, and verifies the
result against the metrics the training run exported. It refuses to write a
file whose recomputed accuracy/sensitivity/specificity disagree with the
exported values.

The PTB-XL archive exports per-class AUROC/average precision/sensitivity/
specificity but no test predictions, so no confusion counts can be recovered
for it; the script records that explicitly rather than inventing them.

Run with the ML virtualenv (it needs NumPy):

    backend/fastapi/.venv/bin/python scripts/build_evaluation.py
"""

from __future__ import annotations

import csv
import io
import json
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "ml" / "evaluation.json"
REGISTRY = ROOT / "ml" / "registry.json"

#: Models whose archive contains labelled test predictions.
BINARY_MODELS = {
    "rhythm": "rhythm",
    "pvc": "pvc",
    "pac": "pac",
    "quality": "quality",
}


def _read_json(archive: zipfile.ZipFile, name: str) -> dict:
    return json.loads(archive.read(name).decode("utf-8"))


def _binary_matrix(
    labels: np.ndarray, probabilities: np.ndarray, threshold: float
) -> tuple[list[list[int]], dict]:
    predicted = (probabilities >= threshold).astype(int)
    tn = int(((labels == 0) & (predicted == 0)).sum())
    fp = int(((labels == 0) & (predicted == 1)).sum())
    fn = int(((labels == 1) & (predicted == 0)).sum())
    tp = int(((labels == 1) & (predicted == 1)).sum())
    total = tn + fp + fn + tp
    sensitivity = tp / (tp + fn) if tp + fn else 0.0
    specificity = tn / (tn + fp) if tn + fp else 0.0
    precision = tp / (tp + fp) if tp + fp else 0.0
    metrics = {
        "accuracy": (tp + tn) / total if total else 0.0,
        "balanced_accuracy": (sensitivity + specificity) / 2,
        "precision": precision,
        "sensitivity": sensitivity,
        "specificity": specificity,
        "f1": (
            2 * precision * sensitivity / (precision + sensitivity)
            if precision + sensitivity
            else 0.0
        ),
    }
    return [[tn, fp], [fn, tp]], metrics


def _verify(exported: dict, computed: dict, model_id: str) -> None:
    checks = {
        "accuracy": computed["accuracy"],
        "sensitivity": computed["sensitivity"],
        "specificity": computed["specificity"],
        "precision": computed["precision"],
        "f1": computed["f1"],
    }
    for key, value in checks.items():
        recorded = exported.get(key)
        if recorded is None:
            continue
        if abs(float(recorded) - value) > 1e-6:
            raise SystemExit(
                f"{model_id}: recomputed {key} {value!r} disagrees with the "
                f"exported {recorded!r}; the threshold or prediction file is "
                "not the deployed one."
            )


def _binary_entry(spec: dict, archive_path: Path) -> dict:
    model_id = spec["id"]
    with zipfile.ZipFile(archive_path) as archive:
        config = _read_json(archive, "config.json")
        threshold = float(config["decision_threshold"])
        with archive.open("test_predictions.npz") as handle:
            predictions = np.load(io.BytesIO(handle.read()), allow_pickle=True)
        labels = predictions["labels"].astype(int)
        probabilities = predictions["probabilities"].astype(float)

    matrix, computed = _binary_matrix(labels, probabilities, threshold)
    exported = config.get("evaluation") or {}
    _verify(exported, computed, model_id)

    classes = list(spec["classes"])
    positive = spec.get("positive_class") or classes[-1]
    # The exported evaluation block is the authoritative source for AUROC and
    # average precision: neither can be derived from a 2x2 table.
    metrics = {
        **computed,
        "auroc": exported.get("auroc"),
        "average_precision": exported.get("average_precision"),
    }
    available = [
        key
        for key, value in metrics.items()
        if value is not None
    ]
    return {
        "id": model_id,
        "name": spec["name"],
        "version": spec["version"],
        "architecture": spec["architecture"],
        "dataset": spec["dataset"],
        "evaluation_unit": (
            "10 s quality windows"
            if model_id == "quality"
            else "30 s rhythm windows"
            if model_id == "rhythm"
            else "annotated beats"
        ),
        "classes": classes,
        "positive_class": positive,
        "threshold": threshold,
        "sample_count": int(labels.size),
        "confusion_matrix_available": True,
        "confusion_matrix": matrix,
        "confusion_matrix_axis": {"rows": "actual", "columns": "predicted"},
        "metrics": metrics,
        "available_metrics": available,
        "source_artifact": f"{archive_path.name}:test_predictions.npz",
        "notes": [
            "Confusion counts were recomputed from the archive's exported test "
            "predictions at the deployed threshold; they are not estimated.",
            "AUROC and average precision are copied from the training run's "
            "exported evaluation because a 2x2 table cannot reproduce them.",
            "This is historical held-out test performance, not performance on "
            "the current recording.",
        ],
    }


def _ptbxl_entry(spec: dict, archive_path: Path) -> dict:
    with zipfile.ZipFile(archive_path) as archive:
        config = _read_json(archive, "config.json")
        text = archive.read("evaluation.csv").decode("utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise SystemExit("PTB-XL archive has an empty evaluation.csv")

    per_class: dict[str, dict] = {}
    for row in rows:
        name = row.get("Class") or row.get("class")
        if not name:
            continue
        per_class[name] = {
            "threshold": float(row["Threshold"]),
            "auroc": float(row["AUROC"]),
            "average_precision": float(row["Avg Precision"]),
            "sensitivity": float(row["Sensitivity"]),
            "specificity": float(row["Specificity"]),
            "confusion_matrix": None,
        }

    raw_thresholds = config.get("thresholds") or {}
    if isinstance(raw_thresholds, dict):
        thresholds = {name: float(value) for name, value in raw_thresholds.items()}
    else:
        thresholds = {
            name: float(value)
            for name, value in zip(config.get("classes") or [], raw_thresholds)
        }
    for name, value in thresholds.items():
        if name in per_class and abs(per_class[name]["threshold"] - value) > 1e-9:
            raise SystemExit(
                f"ptbxl: evaluation.csv threshold for {name} disagrees with config.json"
            )

    return {
        "id": "ptbxl",
        "name": spec["name"],
        "version": spec["version"],
        "architecture": spec["architecture"],
        "dataset": spec["dataset"],
        "evaluation_unit": "10 s labelled records (multi-label)",
        "classes": list(spec["classes"]),
        "positive_class": None,
        "threshold": None,
        "thresholds": thresholds,
        "sample_count": None,
        "confusion_matrix_available": False,
        "confusion_matrix": None,
        "confusion_matrix_axis": {"rows": "actual", "columns": "predicted"},
        "unavailable_reason": (
            "The PTB-XL training archive exports per-class AUROC, average "
            "precision, sensitivity and specificity, but not the test-set "
            "predictions. Confusion counts cannot be recovered without "
            "inventing them, so they are reported as unavailable."
        ),
        "per_class": per_class,
        "metrics": {
            "auroc_macro": config.get("test_auroc"),
            "average_precision_macro": config.get("test_average_precision"),
        },
        "available_metrics": ["auroc", "average_precision", "sensitivity", "specificity"],
        "source_artifact": f"{archive_path.name}:evaluation.csv",
        "notes": [
            "Each class is evaluated one-vs-rest, as in the training run.",
            "Only metrics the training run exported are shown; AUROC and "
            "average precision cannot be calculated from a confusion matrix.",
            "This is historical held-out test performance, not performance on "
            "the current recording.",
        ],
    }


def build() -> dict:
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    specs = {entry["id"]: entry for entry in registry["models"]}

    models: dict[str, dict] = {}
    for model_id, folder in BINARY_MODELS.items():
        spec = specs[model_id]
        archive_path = ROOT / spec["archive"]
        if not archive_path.exists():
            raise SystemExit(f"Missing model archive {archive_path}")
        models[model_id] = _binary_entry(spec, archive_path)

    ptbxl = specs["ptbxl"]
    ptbxl_archive = ROOT / ptbxl["archive"]
    if not ptbxl_archive.exists():
        raise SystemExit(f"Missing model archive {ptbxl_archive}")
    models["ptbxl"] = _ptbxl_entry(ptbxl, ptbxl_archive)

    return {
        "schema_version": "model-evaluation/v1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provenance": (
            "Recovered from the test_predictions.npz / evaluation.csv files "
            "exported inside the original model archives. Confusion matrices "
            "use the deployed decision threshold from each model's config.json."
        ),
        "models": models,
    }


def main() -> int:
    payload = build()
    OUTPUT.write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Wrote {OUTPUT}")
    for model_id, entry in payload["models"].items():
        if entry["confusion_matrix_available"]:
            matrix = entry["confusion_matrix"]
            print(
                f"  {model_id}: {entry['sample_count']} samples, matrix {matrix}, "
                f"accuracy {entry['metrics']['accuracy']:.4f}"
            )
        else:
            print(f"  {model_id}: matrix unavailable (documented), metrics exported")
    return 0


if __name__ == "__main__":
    sys.exit(main())
