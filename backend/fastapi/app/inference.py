"""The five-model inference service.

This module owns the lifecycle façade: the committed registry, the lazily
imported TensorFlow runtime, and the honest readiness status the API exposes.
It contains no model mathematics and no clinical policy - those live in
``app.ml.preprocess``, ``app.ml.quality``, ``app.ml.beats``,
``app.ml.predictors`` and ``app.ml.aggregate``.

Nothing here fabricates a prediction. A missing TensorFlow install, a missing
file, a hash mismatch or a load failure is reported per model with a concrete
reason, and the analysis marks itself partial.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from app.core.config import ECG_MODELS_ENABLED
from app.ml.registry import ModelRegistry, RegistryError, get_registry
from app.ml.runtime import ModelRuntime, get_runtime, runtime_available

logger = logging.getLogger(__name__)

ARCHITECTURE = "ECG-multimodel"


@dataclass
class InferenceStatus:
    """What this deployment can currently do, for `/health` and the UI."""

    available: bool
    enabled: bool = True
    reason: str = ""
    pipeline_version: str = ""
    schema_version: str = ""
    runtime: str = "tensorflow"
    runtime_available: bool = False
    runtime_reason: str = ""
    models: list[dict[str, Any]] = field(default_factory=list)
    architecture: str = ARCHITECTURE


class InferenceService:
    """Process-wide access to the registry and the model runtime."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        registry: ModelRegistry | None = None,
        runtime: ModelRuntime | None = None,
    ) -> None:
        self.enabled = bool(enabled)
        self.registry = registry or get_registry()
        # The runtime must share this registry, otherwise a service built with
        # an explicit registry would still load artifacts from the global root.
        self.runtime = runtime or ModelRuntime(self.registry)

    @property
    def status(self) -> InferenceStatus:
        runtime_ok, runtime_reason = runtime_available()
        if not self.enabled:
            return InferenceStatus(
                available=False,
                enabled=False,
                reason=(
                    "The five-model pipeline is disabled on this deployment "
                    "(ECG_MODELS_ENABLED=false)."
                ),
                runtime_available=runtime_ok,
                runtime_reason=runtime_reason,
            )

        try:
            models = self.registry.status()
        except RegistryError as exc:
            return InferenceStatus(
                available=False,
                reason=str(exc),
                runtime_available=runtime_ok,
                runtime_reason=runtime_reason,
            )

        available_models = [row for row in models if row.get("available")]
        return InferenceStatus(
            available=bool(available_models) and runtime_ok,
            enabled=True,
            reason="" if available_models and runtime_ok else (
                runtime_reason
                or "No model artifact is available. Run `python scripts/prepare_models.py`."
            ),
            pipeline_version=self.registry.pipeline_version,
            schema_version=self.registry.schema_version,
            runtime_available=runtime_ok,
            runtime_reason=runtime_reason,
            models=models,
        )

    def warm_up(self) -> list[str]:
        """Load every available model once. Returns the failures, if any."""

        failures: list[str] = []
        if not self.enabled:
            return failures
        for row in self.registry.status():
            if not row.get("available"):
                continue
            try:
                self.runtime.load(row["id"])
                self.runtime.warm_up(row["id"])
            except Exception as exc:  # noqa: BLE001 - one bad model must not stop the rest
                failures.append(f"{row['id']}: {exc}")
                logger.warning("Model %s failed to warm up: %s", row["id"], exc)
        return failures


_service: InferenceService | None = None


def get_inference_service() -> InferenceService:
    global _service
    if _service is None:
        _service = InferenceService(enabled=ECG_MODELS_ENABLED)
    return _service


def reset_inference_service() -> None:
    """Testing hook: rebuild the service (and the runtime cache)."""

    global _service
    _service = None
    reset_runtime_cache()


def reset_runtime_cache() -> None:
    from app.ml.runtime import reset_runtime

    reset_runtime()


__all__ = [
    "ARCHITECTURE",
    "InferenceService",
    "InferenceStatus",
    "get_inference_service",
    "reset_inference_service",
]
