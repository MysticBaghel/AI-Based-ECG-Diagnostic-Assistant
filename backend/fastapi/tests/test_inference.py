"""Registry, runtime and the honest model-availability path.

The artifact smoke test at the bottom only runs when `ml/models/` has been
prepared; the rest of the suite must pass on a clean checkout without TensorFlow
models (and without the ML extras at all).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import ROOT_DIR
from app.inference import InferenceService
from app.ml import runtime as runtime_module
from app.ml.registry import ModelRegistry, RegistryError, get_registry, reset_registry

MODELS_DIR = ROOT_DIR / "ml" / "models"
EXPECTED_IDS = {"ptbxl", "rhythm", "pvc", "pac", "quality"}


def test_registry_lists_the_five_models():
    registry = ModelRegistry()
    rows = registry.status()

    assert {row["id"] for row in rows} == EXPECTED_IDS
    assert registry.schema_version == "unified-analysis/v1"
    assert registry.pipeline_version.startswith("ecg-multimodel")


def test_registry_keeps_the_artifact_facts():
    registry = ModelRegistry()

    ptbxl = registry.get("ptbxl")
    assert ptbxl.role == "abnormality"
    assert ptbxl.sampling_rate_hz == 100
    assert ptbxl.window_samples == 1000
    assert ptbxl.classes == ("NORM", "MI", "STTC", "CD", "HYP")
    assert ptbxl.thresholds["HYP"] == pytest.approx(0.7216801643371582)
    assert ptbxl.lead == "III"

    quality = registry.get("quality")
    assert quality.window_samples == 2500
    assert quality.threshold == pytest.approx(0.5265397429466248)
    assert quality.filter is None

    pvc = registry.get("pvc")
    assert pvc.pre_r_samples == 100 and pvc.post_r_samples == 150
    assert len(pvc.rr_features["features"]) == 10


def test_missing_files_are_unavailable_with_a_reason(tmp_path):
    registry = ModelRegistry(root=tmp_path)
    available, reason = registry.verify("quality")

    assert available is False
    assert "prepare_models.py" in reason


def test_a_hash_mismatch_is_unavailable(tmp_path):
    registry = ModelRegistry(root=tmp_path)
    spec = registry.get("quality")
    target = tmp_path / spec.id / spec.artifact
    target.parent.mkdir(parents=True)
    target.write_bytes(b"not the exported weights")

    available, reason = registry.verify("quality")

    assert available is False
    assert "hash" in reason.lower()


def test_a_broken_registry_does_not_crash_status(tmp_path):
    path = tmp_path / "registry.json"
    path.write_text("{not json", encoding="utf-8")
    registry = ModelRegistry(path=path, root=tmp_path)

    rows = registry.status()

    assert rows[0]["role"] == "registry"
    assert rows[0]["available"] is False
    assert "unreadable" in rows[0]["reason"].lower()


def test_unknown_model_raises(tmp_path):
    registry = ModelRegistry(root=tmp_path)
    with pytest.raises(RegistryError):
        registry.get("does-not-exist")


def test_inference_service_can_be_disabled():
    service = InferenceService(enabled=False)
    status = service.status

    assert status.available is False
    assert status.enabled is False
    assert "disabled" in status.reason.lower()
    assert service.warm_up() == []


def test_missing_runtime_is_reported(monkeypatch):
    monkeypatch.setattr(runtime_module.importlib.util, "find_spec", lambda name: None)
    ok, reason = runtime_module.runtime_available()

    assert ok is False
    assert "TensorFlow" in reason


@pytest.mark.skipif(
    not (MODELS_DIR / "quality" / "quality_model.keras").exists(),
    reason="ml/models has not been prepared",
)
def test_the_real_quality_artifact_loads_and_scores():
    """Artifact smoke: load Model 5 and score one 10 s window of zeros."""

    np = pytest.importorskip("numpy")
    runtime = runtime_module.ModelRuntime(registry=ModelRegistry(root=MODELS_DIR))
    model = runtime.load("quality")
    assert model.count_params() == 182241

    output = runtime.predict("quality", np.zeros((1, 2500, 1), dtype="float32"))
    value = float(np.asarray(output).reshape(-1)[0])
    assert 0.0 <= value <= 1.0


@pytest.mark.skipif(not MODELS_DIR.exists(), reason="ml/models has not been prepared")
def test_all_five_artifacts_are_reported_available():
    service = InferenceService(registry=ModelRegistry(root=MODELS_DIR))
    status = service.status

    assert status.runtime_available is True
    assert len(status.models) == 5
    assert all(row["available"] for row in status.models)
    assert status.available is True
