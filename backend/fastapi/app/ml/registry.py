"""The five-model MVC registry.

Single source of truth: ``ml/registry.json`` at the repository root. Every
window length, sampling frequency, threshold and normalization value in the
inference pipeline is read from here, so a model can be replaced (or a
threshold corrected) without touching Python code.

This module deliberately imports **no** machine-learning runtime: it is safe to
import when TensorFlow is absent, which is what lets the API start and report
``unavailable`` per model instead of failing to boot.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import ECG_MODELS_DIR, ROOT_DIR

logger = logging.getLogger(__name__)

REGISTRY_PATH = ROOT_DIR / "ml" / "registry.json"


class RegistryError(RuntimeError):
    """The committed registry file is missing or malformed."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class ModelSpec:
    """One model's exported facts, exactly as the artifact declares them."""

    id: str
    role: str
    name: str
    version: str
    phase: str
    dataset: str
    architecture: str
    archive: str
    artifact: str
    sha256: str
    sampling_rate_hz: int
    window_samples: int
    window_seconds: float
    stride_seconds: float
    classes: tuple[str, ...]
    activation: str
    threshold: float | None
    thresholds: dict[str, float] = field(default_factory=dict)
    positive_class: str | None = None
    output_name: str | None = None
    lead: str | None = None
    units: str = "mV"
    pre_r_samples: int = 0
    post_r_samples: int = 0
    filter: dict[str, Any] | None = None
    normalization: dict[str, Any] = field(default_factory=dict)
    rr_features: dict[str, Any] | None = None
    preprocessing_confidence: str = "config"
    metrics: dict[str, Any] = field(default_factory=dict)
    requires_r_peak_detection: bool = False

    # -- resolved at runtime, not part of the artifact metadata -------------

    @property
    def path(self) -> Path:
        return ECG_MODELS_DIR / self.id / self.artifact

    @property
    def pre_r_seconds(self) -> float:
        return self.pre_r_samples / self.sampling_rate_hz

    @property
    def post_r_seconds(self) -> float:
        return self.post_r_samples / self.sampling_rate_hz

    @property
    def decision_threshold(self) -> float:
        """The trained threshold, never an arbitrary 0.5 fallback."""

        if self.threshold is None:
            raise RegistryError(
                f"Model {self.name!r} has no decision threshold in ml/registry.json."
            )
        return float(self.threshold)


class ModelRegistry:
    """Loads and caches the registry, and answers "is this model usable?".

    Availability is deliberately *not* "the file exists": the recorded SHA-256
    is verified too, so a truncated copy or a swapped file is reported as
    unavailable rather than producing quietly wrong probabilities.
    """

    def __init__(self, path: Path | None = None, root: Path | None = None) -> None:
        self.path = path or REGISTRY_PATH
        self.root = root or ECG_MODELS_DIR
        self._lock = threading.Lock()
        self._specs: dict[str, ModelSpec] | None = None
        self._availability: dict[str, tuple[bool, str]] = {}
        self._hashes: dict[str, str] = {}
        self.schema_version = ""
        self.pipeline_version = ""

    # -- loading -----------------------------------------------------------

    def _load(self) -> dict[str, ModelSpec]:
        if self._specs is not None:
            return self._specs
        if not self.path.exists():
            raise RegistryError(f"Model registry not found at {self.path}")

        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RegistryError(f"Model registry {self.path} is unreadable: {exc}") from exc

        self.schema_version = str(raw.get("schema_version") or "")
        self.pipeline_version = str(raw.get("pipeline_version") or "")

        specs: dict[str, ModelSpec] = {}
        for entry in raw.get("models") or []:
            try:
                model_id = str(entry["id"])
                specs[model_id] = ModelSpec(
                    id=model_id,
                    role=str(entry["role"]),
                    name=str(entry["name"]),
                    version=str(entry["version"]),
                    phase=str(entry.get("phase") or ""),
                    dataset=str(entry.get("dataset") or ""),
                    architecture=str(entry.get("architecture") or ""),
                    archive=str(entry.get("archive") or ""),
                    artifact=str(entry["artifact"]),
                    sha256=str(entry.get("sha256") or ""),
                    sampling_rate_hz=int(entry["sampling_rate_hz"]),
                    window_samples=int(entry["window_samples"]),
                    window_seconds=float(
                        entry.get("window_seconds")
                        or int(entry["window_samples"]) / int(entry["sampling_rate_hz"])
                    ),
                    stride_seconds=float(
                        entry.get("stride_seconds")
                        or entry.get("window_seconds")
                        or int(entry["window_samples"]) / int(entry["sampling_rate_hz"])
                    ),
                    classes=tuple(entry.get("classes") or ()),
                    activation=str(entry.get("activation") or ""),
                    threshold=(
                        float(entry["threshold"]) if entry.get("threshold") is not None else None
                    ),
                    thresholds={
                        str(key): float(value)
                        for key, value in (entry.get("thresholds") or {}).items()
                    },
                    positive_class=entry.get("positive_class"),
                    output_name=entry.get("output_name"),
                    lead=entry.get("lead"),
                    units=str(entry.get("units") or "mV"),
                    pre_r_samples=int(entry.get("pre_r_samples") or 0),
                    post_r_samples=int(entry.get("post_r_samples") or 0),
                    filter=dict(entry["filter"]) if entry.get("filter") else None,
                    normalization=dict(entry.get("normalization") or {}),
                    rr_features=dict(entry["rr_features"]) if entry.get("rr_features") else None,
                    preprocessing_confidence=str(
                        entry.get("preprocessing_confidence") or "config"
                    ),
                    metrics=dict(entry.get("metrics") or {}),
                    requires_r_peak_detection=bool(entry.get("requires_r_peak_detection")),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise RegistryError(
                    f"Model registry entry {entry!r} is invalid: {exc}"
                ) from exc

        if len(specs) != 5:
            logger.warning(
                "Model registry lists %d models; the pipeline expects five.",
                len(specs),
            )
        for spec in specs.values():
            if spec.role == "abnormality":
                missing = set(spec.classes) - set(spec.thresholds)
                if missing:
                    raise RegistryError(
                        f"Model {spec.id!r} has no per-class threshold for "
                        + ", ".join(sorted(missing))
                    )
            elif spec.threshold is None:
                raise RegistryError(
                    f"Model {spec.id!r} has no decision threshold in ml/registry.json."
                )
        self._specs = specs
        return specs

    # -- public API --------------------------------------------------------

    def all(self) -> list[ModelSpec]:
        return list(self._load().values())

    def get(self, model_id: str) -> ModelSpec:
        try:
            return self._load()[model_id]
        except KeyError as exc:
            raise RegistryError(f"Unknown model {model_id!r}") from exc

    def by_role(self, role: str) -> ModelSpec | None:
        for spec in self._load().values():
            if spec.role == role:
                return spec
        return None

    def verify(self, model_id: str, *, check_hash: bool = True) -> tuple[bool, str]:
        """Return ``(available, reason)`` and cache the answer.

        A missing file, an unreadable file or a hash mismatch are all
        "unavailable" with a human-readable reason; none of them raises.
        """

        with self._lock:
            if model_id in self._availability:
                return self._availability[model_id]
            spec = self.get(model_id)
            path = self.root / spec.id / spec.artifact

            if not path.exists():
                result = (
                    False,
                    f"Model file not found at {path}. Run "
                    "`python scripts/prepare_models.py` to extract it.",
                )
            elif not path.is_file():
                result = (False, f"Model path {path} is not a regular file.")
            elif check_hash:
                try:
                    digest = file_sha256(path)
                except OSError as exc:
                    result = (False, f"Model file {path} could not be read: {exc}")
                else:
                    self._hashes[model_id] = digest
                    if spec.sha256 and digest != spec.sha256:
                        result = (
                            False,
                            "Model file does not match the hash recorded in "
                            f"ml/registry.json ({digest[:12]}… != {spec.sha256[:12]}…). "
                            "Re-extract it with `python scripts/prepare_models.py --force`.",
                        )
                    else:
                        result = (True, "")
            else:
                result = (True, "")

            self._availability[model_id] = result
            return result

    def sha256_of(self, model_id: str) -> str | None:
        return self._hashes.get(model_id)

    def status(self) -> list[dict[str, Any]]:
        """Model readiness for ``/health`` and the analysis payload."""

        rows: list[dict[str, Any]] = []
        try:
            specs = self.all()
        except RegistryError as exc:
            return [
                {
                    "id": "registry",
                    "role": "registry",
                    "name": None,
                    "version": None,
                    "sha256": None,
                    "available": False,
                    "reason": str(exc),
                }
            ]
        for spec in specs:
            available, reason = self.verify(spec.id)
            rows.append(
                {
                    "id": spec.id,
                    "role": spec.role,
                    "name": spec.name,
                    "version": spec.version,
                    "sha256": self.sha256_of(spec.id),
                    "available": available,
                    "reason": reason,
                    "sampling_rate_hz": spec.sampling_rate_hz,
                    "window_seconds": spec.window_seconds,
                    "preprocessing_confidence": spec.preprocessing_confidence,
                }
            )
        return rows

    def reset(self) -> None:
        """Testing hook: forget cached specs, hashes and availability."""

        with self._lock:
            self._specs = None
            self._availability.clear()
            self._hashes.clear()


_registry: ModelRegistry | None = None


def get_registry() -> ModelRegistry:
    global _registry
    if _registry is None:
        _registry = ModelRegistry()
    return _registry


def reset_registry() -> None:
    global _registry
    _registry = None


__all__ = [
    "ModelRegistry",
    "ModelSpec",
    "REGISTRY_PATH",
    "RegistryError",
    "file_sha256",
    "get_registry",
    "reset_registry",
]
