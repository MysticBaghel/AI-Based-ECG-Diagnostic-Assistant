"""Lazy TensorFlow runtime: load each model once, score one batch at a time.

TensorFlow is imported only when the first model is requested. The API therefore
starts in under a second without the ML extras and simply reports every model as
unavailable; that is the same honesty rule the old torch path used.

Every model is wrapped in its own lock, so a threadpool analysis cannot mutate
one Keras model concurrently, and a load failure is captured per model instead of
aborting the pipeline.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

from app.ml.registry import ModelRegistry, get_registry

logger = logging.getLogger(__name__)

#: Set before the first TensorFlow import. 3 = errors only: the CPU wheel is
#: extremely chatty about instructions and devices on every start.
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")

RUNTIME_NAME = "tensorflow"


def runtime_available() -> tuple[bool, str]:
    """Is TensorFlow installed? Never imports it, so it is cheap to call."""

    try:
        spec = importlib.util.find_spec("tensorflow")
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        return False, (
            "TensorFlow is not installed, so the five ECG models cannot run. "
            "Install backend/fastapi/requirements-ml.txt."
        )
    return True, ""


class ModelRuntime:
    """Process-wide holder for the five Keras models."""

    def __init__(self, registry: ModelRegistry | None = None) -> None:
        self.registry = registry or get_registry()
        self._models: dict[str, Any] = {}
        self._errors: dict[str, str] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._load_lock = threading.Lock()

    # -- lifecycle ---------------------------------------------------------

    def available(self, model_id: str) -> tuple[bool, str]:
        if model_id in self._models:
            return True, ""
        return self.registry.verify(model_id)

    def load(self, model_id: str):
        """Load (once) and return the Keras model, raising on failure."""

        if model_id in self._models:
            return self._models[model_id]

        with self._load_lock:
            if model_id in self._models:
                return self._models[model_id]
            if model_id in self._errors:
                raise RuntimeError(self._errors[model_id])

            ok, reason = self.registry.verify(model_id)
            if not ok:
                self._errors[model_id] = reason
                raise RuntimeError(reason)

            runtime_ok, runtime_reason = runtime_available()
            if not runtime_ok:
                self._errors[model_id] = runtime_reason
                raise RuntimeError(runtime_reason)

            spec = self.registry.get(model_id)
            path: Path = self.registry.root / spec.id / spec.artifact
            started = time.perf_counter()
            try:
                import keras  # noqa: PLC0415 - deliberately lazy
                import tensorflow as tf  # noqa: PLC0415

                # Keras retraces a tf.function when batch sizes vary; that is
                # expected here and its warning is noise in a service log.
                tf.get_logger().setLevel("ERROR")
                model = keras.models.load_model(str(path), compile=False)
            except Exception as exc:  # noqa: BLE001 - a bad file must not crash the API
                message = f"Model {spec.name} could not be loaded: {str(exc)[:300]}"
                self._errors[model_id] = message
                logger.warning("%s", message)
                raise RuntimeError(message) from exc

            self._models[model_id] = model
            self._locks[model_id] = threading.Lock()
            logger.info(
                "Loaded %s (%s) in %.2fs",
                spec.name,
                path.name,
                time.perf_counter() - started,
            )
            return model

    def warm_up(self, model_id: str) -> None:
        """One zero batch, so the first real request does not pay graph tracing."""

        spec = self.registry.get(model_id)
        import numpy as np  # noqa: PLC0415 - numpy follows the runtime

        feeds: Any
        if spec.rr_features is not None:
            feeds = [
                np.zeros((1, spec.window_samples, 1), dtype="float32"),
                np.zeros((1, len(spec.rr_features["features"])), dtype="float32"),
            ]
        else:
            feeds = np.zeros((1, spec.window_samples, 1), dtype="float32")
        self.predict(model_id, feeds)

    # -- inference ---------------------------------------------------------

    def predict(self, model_id: str, feeds: Any) -> Any:
        """Run one batch. ``feeds`` is an array or a list of arrays."""

        model = self.load(model_id)
        lock = self._locks[model_id]

        import numpy as np  # noqa: PLC0415

        if isinstance(feeds, np.ndarray):
            prepared = feeds.astype("float32", copy=False)
        else:
            prepared = [np.asarray(item, dtype="float32") for item in feeds]

        with lock:
            output = model.predict(prepared, verbose=0)

        return np.asarray(output)

    def predict_batches(
        self,
        model_id: str,
        feeds: Any,
        *,
        batch_size: int = 64,
    ) -> Any:
        """Split a big input into batches and concatenate the outputs."""

        import numpy as np  # noqa: PLC0415

        count = feeds[0].shape[0] if isinstance(feeds, (list, tuple)) else feeds.shape[0]
        if count == 0:
            return np.zeros((0, 1), dtype="float32")
        if count <= batch_size:
            return self.predict(model_id, feeds)

        outputs = []
        for start in range(0, count, batch_size):
            stop = start + batch_size
            if isinstance(feeds, (list, tuple)):
                batch = [item[start:stop] for item in feeds]
            else:
                batch = feeds[start:stop]
            outputs.append(self.predict(model_id, batch))
        return np.concatenate(outputs, axis=0)

    def reset(self) -> None:
        with self._load_lock:
            self._models.clear()
            self._errors.clear()
            self._locks.clear()

    def errors(self) -> dict[str, str]:
        return dict(self._errors)


_runtime: ModelRuntime | None = None


def get_runtime() -> ModelRuntime:
    global _runtime
    if _runtime is None:
        _runtime = ModelRuntime()
    return _runtime


def reset_runtime() -> None:
    global _runtime
    _runtime = None


__all__ = [
    "ModelRuntime",
    "RUNTIME_NAME",
    "get_runtime",
    "reset_runtime",
    "runtime_available",
]
