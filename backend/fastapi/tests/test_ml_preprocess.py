"""Pure preprocessing: resampling, filtering, normalization, windows, regions."""

from __future__ import annotations

import numpy as np
import pytest

from app.ml import preprocess


def test_resample_changes_length_and_preserves_shape():
    x = np.sin(np.linspace(0, 20 * np.pi, 2500))
    down = preprocess.resample(x, 250, 100)

    assert down.size == 1000
    assert np.isfinite(down).all()
    # The same rate is a no-op, not a copy with a different length.
    assert preprocess.resample(x, 250, 250).size == 2500


def test_bandpass_removes_baseline_wander_but_not_the_qrs_band():
    fs = 250
    t = np.arange(fs * 10) / fs
    wander = 1.0 * np.sin(2 * np.pi * 0.2 * t)
    qrs = 0.5 * np.sin(2 * np.pi * 12 * t)
    filtered = preprocess.bandpass(wander + qrs, fs, 0.5, 45, 4)

    assert abs(np.mean(filtered)) < 0.05
    assert np.std(filtered) > 0.2


def test_median_mad_is_robust_and_clipped():
    x = np.array([-1000.0, 0.0, 1.0, 2.0, 1000.0])
    normalized = preprocess.median_mad(x, scale=1.4826, epsilon=1e-6, clip=(-10, 10))

    assert normalized.min() >= -10 and normalized.max() <= 10
    assert abs(np.median(normalized)) < 1e-6
    finite = preprocess.median_mad(np.array([1.0, 2.0, 3.0]))
    assert np.isfinite(finite).all()


def test_unknown_normalization_raises():
    with pytest.raises(preprocess.PreprocessError):
        preprocess.normalize(np.zeros(10), {"method": "magic"})


def test_iter_windows_covers_the_tail():
    pairs = preprocess.iter_windows(60.0, 10.0, 10.0)
    assert len(pairs) == 6
    assert pairs[0] == (0.0, 10.0)
    assert pairs[-1] == (50.0, 60.0)

    tail = preprocess.iter_windows(25.0, 10.0, 10.0)
    assert tail[-1] == (15.0, 25.0)
    assert preprocess.iter_windows(9.0, 10.0, 10.0) == []


def test_windows_in_regions_never_cross_a_gap():
    regions = [
        {"start_seconds": 0.0, "end_seconds": 25.0},
        {"start_seconds": 40.0, "end_seconds": 65.0},
    ]
    pairs = preprocess.windows_in_regions(regions, 10.0, 10.0)

    for start, end in pairs:
        assert any(
            start >= region["start_seconds"] - 1e-9
            and end <= region["end_seconds"] + 1e-9
            for region in regions
        )
    # No window bridges 25 s -> 40 s.
    assert not any(start < 25.0 < end for start, end in pairs)


def test_merge_and_complement_intervals():
    merged = preprocess.merge_intervals([(0, 10), (10, 20), (30, 40)])
    assert merged == [
        {"start_seconds": 0.0, "end_seconds": 20.0},
        {"start_seconds": 30.0, "end_seconds": 40.0},
    ]
    excluded = preprocess.complement_intervals(merged, 50.0)
    assert excluded == [
        {"start_seconds": 20.0, "end_seconds": 30.0},
        {"start_seconds": 40.0, "end_seconds": 50.0},
    ]


def test_duration_and_overlap_helpers():
    regions = [{"start_seconds": 1.0, "end_seconds": 4.0}]
    assert preprocess.duration_of(regions) == 3.0
    assert preprocess.overlaps(regions[0], 3.5, 5.0) is True
    assert preprocess.overlaps(regions[0], 4.0, 5.0) is False


def test_timestamp_offsets_are_utc():
    from datetime import datetime, timezone

    start = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
    assert preprocess.timestamp_at(start, 12.5) == "2026-12-06T10:00:12.500000+00:00"
    assert preprocess.timestamp_at(None, 1.0) is None
