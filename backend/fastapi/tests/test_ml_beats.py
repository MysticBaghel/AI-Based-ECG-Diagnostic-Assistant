"""Beat timeline, eligibility, RR features and the PVC/PAC reconciliation."""

from __future__ import annotations

import numpy as np
import pytest

from app.ml import beats
from app.ml.registry import ModelRegistry


def _peaks(fs: int = 250, seconds: float = 10.0, step: float = 0.8) -> list[int]:
    count = int(seconds / step)
    return [int(round((0.4 + index * step) * fs)) for index in range(count)]


def test_timeline_marks_first_and_last_beats_ineligible():
    registry = ModelRegistry()
    spec = registry.get("pvc")
    timeline = beats.build_timeline(
        _peaks(),
        source_rate_hz=250,
        model_rate_hz=250,
        duration_seconds=10.0,
        usable_regions=[{"start_seconds": 0.0, "end_seconds": 10.0}],
        start_time=None,
        pre_samples=spec.pre_r_samples,
        post_samples=spec.post_r_samples,
    )

    assert timeline.beats
    first = timeline.beats[0]
    assert first["analyzed"] is False
    assert "previous" in first["reason"]
    assert timeline.beats[-1]["analyzed"] is False
    assert len(timeline.analyzed_indexes) == len(timeline.beats) - 2
    # 250 Hz sampling: the beat sample index is the model-domain index.
    assert timeline.beats[1]["sample"] == pytest.approx(
        int(round(timeline.beats[1]["seconds"] * 250))
    )


def test_beats_outside_usable_regions_are_excluded():
    registry = ModelRegistry()
    spec = registry.get("pvc")
    timeline = beats.build_timeline(
        _peaks(),
        source_rate_hz=250,
        model_rate_hz=250,
        duration_seconds=10.0,
        usable_regions=[{"start_seconds": 0.0, "end_seconds": 3.0}],
        start_time=None,
        pre_samples=spec.pre_r_samples,
        post_samples=spec.post_r_samples,
    )

    for index in timeline.analyzed_indexes:
        assert timeline.beats[index]["seconds"] <= 3.0
    # Beats outside the region say why they were not analysed.
    excluded = [beat for beat in timeline.beats if not beat["analyzed"]]
    assert any("usable signal region" in beat["reason"] for beat in excluded)


def test_beat_windows_and_rr_features_have_the_model_shape():
    registry = ModelRegistry()
    spec = registry.get("pvc")
    timeline = beats.build_timeline(
        _peaks(),
        source_rate_hz=250,
        model_rate_hz=250,
        duration_seconds=10.0,
        usable_regions=[{"start_seconds": 0.0, "end_seconds": 10.0}],
        start_time=None,
        pre_samples=spec.pre_r_samples,
        post_samples=spec.post_r_samples,
    )
    signal = np.zeros(2500, dtype=np.float64)
    windows = beats.beat_windows(
        signal,
        timeline,
        pre_samples=spec.pre_r_samples,
        post_samples=spec.post_r_samples,
        model_rate_hz=spec.sampling_rate_hz,
    )
    assert windows.shape == (len(timeline.analyzed_indexes), 250, 1)

    normalized = beats.normalized_windows(windows, spec.normalization)
    assert normalized.shape == windows.shape

    features = beats.rr_feature_matrix(timeline, spec.rr_features)
    assert features.shape == (len(timeline.analyzed_indexes), 10)
    assert np.isfinite(features).all()


def test_confidence_annotation_and_ambiguity_never_double_counts():
    registry = ModelRegistry()
    spec = registry.get("pvc")
    timeline = beats.build_timeline(
        _peaks(),
        source_rate_hz=250,
        model_rate_hz=250,
        duration_seconds=10.0,
        usable_regions=[{"start_seconds": 0.0, "end_seconds": 10.0}],
        start_time=None,
        pre_samples=spec.pre_r_samples,
        post_samples=spec.post_r_samples,
    )

    count = len(timeline.analyzed_indexes)
    beats.annotate_predictions(timeline, [0.9] * count, 0.628, "pvc")
    beats.annotate_predictions(timeline, [0.8] * count, 0.522, "pac")
    beats.finalise_classification(timeline)

    classifications = [
        beat["classification"] for beat in timeline.beats if beat["analyzed"]
    ]
    assert set(classifications) == {"ambiguous"}
    # Both raw probabilities survive; no comparison decides a winner.
    for beat in timeline.beats:
        if beat["analyzed"]:
            assert beat["pvc_probability"] == 0.9
            assert beat["pac_probability"] == 0.8


def test_no_peaks_yields_an_empty_timeline():
    timeline = beats.build_timeline(
        [],
        source_rate_hz=250,
        model_rate_hz=250,
        duration_seconds=10.0,
        usable_regions=[],
        start_time=None,
        pre_samples=100,
        post_samples=150,
    )
    assert timeline.beats == []
    assert timeline.analyzed_indexes == []
