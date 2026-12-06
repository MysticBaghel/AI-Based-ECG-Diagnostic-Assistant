"""The quality gate: mask, regions, DSP fallback and fatal overrides."""

from __future__ import annotations

import numpy as np

from app.ml.quality import assess_quality
from app.ml.registry import ModelRegistry

SPEC = ModelRegistry().get("quality")


class FakeRuntime:
    """A runtime whose quality model returns a scripted list of noise scores."""

    def __init__(self, scores, *, available=True, reason=""):
        self.scores = list(scores)
        self._available = available
        self._reason = reason

    def available(self, model_id):
        return self._available, self._reason

    def predict_batches(self, model_id, feeds, batch_size=64):
        assert np.asarray(feeds).shape[1:] == (2500, 1)
        return np.asarray(self.scores, dtype="float32").reshape(-1, 1)


def _dsp(usable=True, *, flatline=False, clipping=False, score=100.0, level="good"):
    return {
        "score": score,
        "level": level,
        "usable": usable,
        "reasons": ["deterministic check"],
        "flatline": flatline,
        "clipping": clipping,
        "missing_samples": 0,
    }


def test_clean_recording_is_fully_usable():
    gate = assess_quality(
        np.zeros(250 * 60),
        250,
        dsp_quality=_dsp(),
        spec=SPEC,
        runtime=FakeRuntime([0.01] * 6),
        min_usable_seconds=10.0,
    )

    assert gate.usable is True
    assert gate.usable_seconds == 60.0
    assert gate.excluded_regions == []
    assert gate.section["source"] == "model"
    assert gate.section["status"] == "good"
    assert [row["clean"] for row in gate.windows] == [True] * 6


def test_a_noisy_window_is_excluded_with_its_timestamps():
    gate = assess_quality(
        np.zeros(250 * 60),
        250,
        dsp_quality=_dsp(),
        spec=SPEC,
        runtime=FakeRuntime([0.0, 0.0, 0.9, 0.0, 0.0, 0.0]),
        min_usable_seconds=10.0,
    )

    assert gate.usable is True
    assert gate.usable_seconds == 50.0
    assert gate.excluded_regions[0]["start_seconds"] == 20.0
    assert gate.excluded_regions[0]["end_seconds"] == 30.0
    assert "noise score" in gate.excluded_regions[0]["reason"]
    assert gate.section["usable_percentage"] == 83.3


def test_dsp_flatline_overrides_a_clean_model_verdict():
    gate = assess_quality(
        np.zeros(250 * 60),
        250,
        dsp_quality=_dsp(usable=False, flatline=True, score=0.0, level="unusable"),
        spec=SPEC,
        runtime=FakeRuntime([0.0] * 6),
        min_usable_seconds=10.0,
    )

    assert gate.usable is False
    assert gate.usable_regions == []
    assert gate.excluded_regions[0]["start_seconds"] == 0.0
    assert "deterministic" in gate.excluded_regions[0]["reason"]


def test_model_unavailable_falls_back_to_the_dsp_score():
    gate = assess_quality(
        np.zeros(250 * 60),
        250,
        dsp_quality=_dsp(score=72.0, level="fair"),
        spec=SPEC,
        runtime=FakeRuntime([], available=False, reason="Model file not found."),
        min_usable_seconds=10.0,
    )

    assert gate.usable is True
    assert gate.section["source"] == "dsp"
    assert gate.section["model"]["available"] is False
    assert gate.section["usable_regions"] == [
        {"start_seconds": 0.0, "end_seconds": 60.0}
    ]
    assert "Model file not found." in gate.section["reasons"]


def test_short_recording_cannot_use_the_quality_model():
    gate = assess_quality(
        np.zeros(250 * 5),
        250,
        dsp_quality=_dsp(),
        spec=SPEC,
        runtime=FakeRuntime([], available=True),
        min_usable_seconds=2.0,
    )

    # No 10 s window exists, so the DSP fallback is used and it says so.
    assert gate.section["source"] == "dsp"
    assert gate.model_available is False
    assert "shorter than the 10 s quality window" in gate.model_reason


def test_usable_seconds_below_the_minimum_is_unusable():
    gate = assess_quality(
        np.zeros(250 * 30),
        250,
        dsp_quality=_dsp(),
        spec=SPEC,
        runtime=FakeRuntime([0.0, 0.9, 0.9]),
        min_usable_seconds=15.0,
    )

    # Only the first 10 s window is clean, below the 15 s minimum, so the
    # recording is not reported as usable even though one window passed.
    assert gate.usable is False
    assert gate.section["status"] == "unusable"


def test_disabled_assessment_does_not_run_or_reuse_the_quality_model():
    class ExplodingRuntime:
        def available(self, model_id):
            raise AssertionError("quality availability must not be checked")

        def predict_batches(self, *args, **kwargs):
            raise AssertionError("quality inference must not run")

    gate = assess_quality(
        np.zeros(250 * 60),
        250,
        dsp_quality=_dsp(),
        spec=SPEC,
        runtime=ExplodingRuntime(),
        min_usable_seconds=10.0,
        enforce=False,
    )

    assert gate.assessed is False
    assert gate.gate_applied is False
    assert gate.section["status"] == "not_assessed"
    assert gate.section["score"] is None
    assert gate.section["source"] == "disabled"
    assert gate.windows == []
    assert gate.excluded_regions == []
    assert gate.section["diagnostic_excluded_regions"] == []
    assert gate.usable_seconds == 60.0
    assert gate.usable_regions[0]["start_seconds"] == 0.0
    assert gate.usable_regions[0]["end_seconds"] == 60.0
