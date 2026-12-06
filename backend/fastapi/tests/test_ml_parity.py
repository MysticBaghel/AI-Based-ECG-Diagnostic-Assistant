"""Training/inference preprocessing parity.

These tests do not merely assert that functions run. Each reference pipeline is
written directly from the documented training definition (independent of the
production helpers), then compared numerically with the production output. A
mismatch in resampling order, filter domain, normalization constants, RR formula
or feature ordering fails here.

The training notebooks themselves were not shipped in this checkout; the
reference pipelines therefore encode the training behaviour recorded in the
integration brief and the exported ``config.json`` files. The two artifact-
derived values (scaler mean/scale and PTB-XL global mean/std) are read from
``ml/registry.json`` so the test cannot silently drift from the deployed model.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy.signal import butter, resample_poly, sosfiltfilt

from app.ml import beats, preprocess, predictors
from app.ml.registry import ModelRegistry


def _ecg(seconds: float = 60.0, fs: int = 250, seed: int = 7) -> np.ndarray:
    """Deterministic ECG-like signal: baseline wander, QRS band, T waves."""

    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * fs)) / fs
    signal = 0.35 * np.sin(2 * np.pi * 0.22 * t) + 0.06 * np.sin(2 * np.pi * 50 * t)
    beat_period = 0.8
    for start in np.arange(0.3, seconds, beat_period):
        signal += 1.2 * np.exp(-0.5 * ((t - start) / 0.012) ** 2)
        signal += 0.22 * np.exp(-0.5 * ((t - start - 0.22) / 0.05) ** 2)
    signal += rng.normal(0.0, 0.01, signal.size)
    return signal


# --- AFib -----------------------------------------------------------------


def test_afib_filters_at_250_hz_before_resampling_to_100_hz():
    spec = ModelRegistry().get("rhythm")
    raw = _ecg(60.0, 250)

    # Reference training pipeline: band-pass on the acquisition-rate grid, then
    # resample the filtered signal to 100 Hz.
    sos = butter(4, [0.5, 40.0], btype="band", fs=250, output="sos")
    reference = resample_poly(sosfiltfilt(sos, raw), 2, 5)

    produced = predictors.rhythm_signal(raw, 250, spec)

    assert produced.shape == (6000,)
    assert np.isfinite(produced).all()
    np.testing.assert_allclose(produced, reference, rtol=0, atol=1e-10)

    # The old (incorrect) order produced a materially different signal; this
    # guard keeps the regression from silently returning.
    wrong_order = sosfiltfilt(
        butter(4, [0.5, 40.0], btype="band", fs=100, output="sos"),
        resample_poly(raw, 2, 5),
    )
    assert np.max(np.abs(produced - wrong_order)) > 1e-3


def test_afib_windows_are_3000_samples_at_100_hz_with_15_s_stride():
    spec = ModelRegistry().get("rhythm")
    region = [{"start_seconds": 0.0, "end_seconds": 60.0}]
    pairs = preprocess.windows_in_regions(region, 30.0, 15.0)

    assert pairs == [(0.0, 30.0), (15.0, 45.0), (30.0, 60.0)]
    signal = np.arange(6000, dtype=np.float64)
    for start, end in pairs:
        window = preprocess.window_slice(signal, 100, start, end)
        assert window.shape == (3000,)


def test_afib_median_mad_normalization_and_clip():
    spec = ModelRegistry().get("rhythm")
    raw = _ecg(30.0, 250)
    prepared = predictors.rhythm_signal(raw, 250, spec)
    window = prepared[:3000]

    median = np.median(window)
    mad = np.median(np.abs(window - median))
    reference = np.clip((window - median) / (1.4826 * mad + 1e-6), -10.0, 10.0)
    produced = preprocess.normalize(window, spec.normalization)

    np.testing.assert_allclose(produced, reference, rtol=0, atol=1e-10)
    assert produced.min() >= -10.0 and produced.max() <= 10.0


def test_disconnected_usable_regions_never_join_into_one_rhythm_window():
    regions = [
        {"start_seconds": 0.0, "end_seconds": 25.0},
        {"start_seconds": 40.0, "end_seconds": 70.0},
    ]
    pairs = preprocess.windows_in_regions(regions, 30.0, 15.0)

    assert pairs == [(40.0, 70.0)]
    assert not any(start < 25.0 < end for start, end in pairs)


# --- quality --------------------------------------------------------------


def test_quality_uses_no_filter_and_2500_sample_windows():
    spec = ModelRegistry().get("quality")
    raw = _ecg(20.0, 250)
    pairs = preprocess.iter_windows(20.0, spec.window_seconds, spec.stride_seconds)

    assert pairs == [(0.0, 10.0), (10.0, 20.0)]
    window = preprocess.window_slice(raw, 250, *pairs[0])
    assert window.shape == (2500,)

    median = np.median(window)
    mad = np.median(np.abs(window - median))
    reference = np.clip((window - median) / (1.4826 * mad + 1e-6), -20.0, 20.0)
    np.testing.assert_allclose(
        preprocess.normalize(window, spec.normalization), reference, atol=1e-10
    )
    # The quality config declares no band-pass; the only filter in the pipeline
    # is the deterministic DSP check, not this normalization.
    assert spec.filter is None


# --- PTB-XL ---------------------------------------------------------------


def test_ptbxl_uses_global_training_statistics_not_a_per_window_zscore():
    spec = ModelRegistry().get("ptbxl")
    raw = _ecg(10.0, 250)
    produced = predictors.ptbxl_signal(raw, 250, spec)

    reference = resample_poly(raw, 2, 5)
    reference = (reference - spec.normalization["mean"]) / spec.normalization["std"]

    assert produced.shape == (1000,)
    np.testing.assert_allclose(produced, reference, rtol=0, atol=1e-12)
    # A per-window normalization would subtract this window's own mean; the
    # global transform keeps the trained offset.
    per_window = (reference - reference.mean()) / reference.std()
    assert np.max(np.abs(produced - per_window)) > 1e-2


# --- RR features ----------------------------------------------------------


def _irregular_timeline(intervals: list[float]) -> beats.BeatTimeline:
    seconds = [0.4]
    for interval in intervals:
        seconds.append(seconds[-1] + interval)
    rr = [seconds[index + 1] - seconds[index] for index in range(len(seconds) - 1)]
    rows = []
    for index, moment in enumerate(seconds):
        rows.append(
            {
                "beat_index": index,
                "sample": int(round(moment * 250)),
                "source_sample": int(round(moment * 250)),
                "seconds": moment,
                "timestamp": None,
                "rr_previous_s": rr[index - 1] if index > 0 else None,
                "rr_next_s": rr[index] if index < len(rr) else None,
                "quality": "clean",
                "analyzed": 0 < index < len(seconds) - 1,
                "reason": "",
            }
        )
    analyzed = [index for index in range(len(seconds)) if 0 < index < len(seconds) - 1]
    return beats.BeatTimeline(beats=rows, analyzed_indexes=analyzed, rr_seconds=rr)


def test_rr_feature_order_matches_the_exported_feature_list():
    expected = [
        "previous_rr",
        "next_rr",
        "local_mean_rr",
        "local_median_rr",
        "local_std_rr",
        "previous_relative_rr",
        "next_relative_rr",
        "rr_ratio",
        "rr_difference",
        "local_heart_rate",
    ]
    registry = ModelRegistry()
    assert list(registry.get("pvc").rr_features["features"]) == expected
    assert list(registry.get("pac").rr_features["features"]) == expected


def test_rr_features_match_the_documented_training_formulas():
    intervals = [0.62, 0.71, 0.55, 0.9, 0.6, 0.58, 0.64, 0.77, 0.52, 0.61, 0.66, 0.7]
    timeline = _irregular_timeline(intervals)
    spec = ModelRegistry().get("pvc")
    produced = beats.rr_feature_matrix(timeline, spec.rr_features)

    rr = timeline.rr_seconds
    history = int(spec.rr_features["history_beats"])
    epsilon = float(spec.rr_features["epsilon"])
    reference = []
    for index in timeline.analyzed_indexes:
        previous = rr[index - 1]
        following = rr[index]
        local = [
            value for value in rr[max(0, index - history):index] if value and value > 0
        ]
        local_mean = float(np.mean(local))
        local_median = float(np.median(local))
        local_std = float(np.std(local))
        reference.append(
            [
                previous,
                following,
                local_mean,
                local_median,
                local_std,
                previous / (local_median + epsilon),
                following / (local_median + epsilon),
                previous / (following + epsilon),
                following - previous,
                60.0 / (local_median + epsilon),
            ]
        )

    reference = np.asarray(reference, dtype=np.float64)
    mean = np.asarray(spec.rr_features["mean"])
    scale = np.asarray(spec.rr_features["scale"])
    reference = ((reference - mean) / scale).astype("float32")

    assert produced.shape == (len(timeline.analyzed_indexes), 10)
    np.testing.assert_allclose(produced, reference, rtol=0, atol=1e-6)


def test_rr_difference_is_next_minus_previous_and_heart_rate_uses_median():
    timeline = _irregular_timeline([0.6, 0.8, 0.6, 0.8, 0.6])
    spec = ModelRegistry().get("pvc")
    raw = []
    for index in timeline.analyzed_indexes:
        beat = timeline.beats[index]
        raw.append((beat["rr_previous_s"], beat["rr_next_s"]))

    features = beats.rr_feature_matrix(timeline, spec.rr_features)
    mean = np.asarray(spec.rr_features["mean"])
    scale = np.asarray(spec.rr_features["scale"])
    unstandardized = features * scale + mean

    for row, (previous, following), index in zip(
        unstandardized, raw, timeline.analyzed_indexes
    ):
        assert row[8] == pytest.approx(following - previous, abs=1e-6)
        local = [
            value
            for value in timeline.rr_seconds[max(0, index - 10): index]
            if value
        ]
        assert row[9] == pytest.approx(60.0 / (float(np.median(local)) + 1e-6), rel=1e-5)


def test_local_history_includes_the_current_previous_rr():
    # Twelve intervals: the eleventh is the current previous RR for the twelfth
    # beat. A history of ten must end on it, not before it.
    intervals = [0.5, 0.52, 0.48, 0.6, 0.58, 0.55, 0.9, 0.47, 0.51, 0.53, 0.99, 0.6]
    timeline = _irregular_timeline(intervals)
    spec = ModelRegistry().get("pvc")
    features = beats.rr_feature_matrix(timeline, spec.rr_features)
    mean = np.asarray(spec.rr_features["mean"])
    scale = np.asarray(spec.rr_features["scale"])
    unstandardized = features * scale + mean

    # Row for beat index 11 (the last analysed beat): previous == intervals[10].
    last = unstandardized[-1]
    local = intervals[1:11]  # rr[1]..rr[10], ten values ending on the current one
    assert len(local) == 10
    assert last[0] == pytest.approx(intervals[10], abs=1e-5)
    assert last[2] == pytest.approx(float(np.mean(local)), abs=1e-5)
    assert last[3] == pytest.approx(float(np.median(local)), abs=1e-5)


def test_pvc_and_pac_keep_their_own_scalers():
    timeline = _irregular_timeline([0.6, 0.8, 0.7, 0.9, 0.6])
    registry = ModelRegistry()
    pvc = beats.rr_feature_matrix(timeline, registry.get("pvc").rr_features)
    pac = beats.rr_feature_matrix(timeline, registry.get("pac").rr_features)

    assert pvc.shape == pac.shape == (4, 10)
    assert not np.allclose(pvc, pac)


def test_beat_window_is_aligned_on_the_r_peak():
    timeline = beats.build_timeline(
        [250, 450, 650, 850, 1050],
        source_rate_hz=250,
        model_rate_hz=250,
        duration_seconds=5.0,
        usable_regions=[{"start_seconds": 0.0, "end_seconds": 5.0}],
        start_time=None,
        pre_samples=100,
        post_samples=150,
    )
    signal = np.zeros(1250, dtype=np.float64)
    for beat in timeline.beats:
        signal[beat["sample"]] = 1.0

    windows = beats.beat_windows(
        signal, timeline, pre_samples=100, post_samples=150, model_rate_hz=250
    )
    assert windows.shape == (3, 250, 1)
    for row, index in enumerate(timeline.analyzed_indexes):
        assert windows[row, 100, 0] == 1.0
        assert timeline.beats[index]["sample"] == 450 + row * 200


# --- boundaries and degenerate inputs ------------------------------------


def test_short_recording_has_no_rhythm_or_quality_window():
    assert preprocess.windows_in_regions(
        [{"start_seconds": 0.0, "end_seconds": 12.0}], 30.0, 15.0
    ) == []
    assert preprocess.iter_windows(8.0, 10.0, 10.0) == []


def test_no_r_peaks_yields_empty_features_and_windows():
    empty = beats.BeatTimeline()
    features = beats.rr_feature_matrix(empty, ModelRegistry().get("pvc").rr_features)

    assert features.shape == (0, 10)
    assert features.dtype == np.float32
    windows = beats.beat_windows(
        np.zeros(1000), empty, pre_samples=100, post_samples=150, model_rate_hz=250
    )
    assert windows.shape == (0, 250, 1)


def test_constant_signal_normalizes_to_zero_and_stays_finite():
    constant = np.full(2500, 3.7)
    normalized = preprocess.median_mad(constant, clip=(-20, 20))

    assert np.isfinite(normalized).all()
    np.testing.assert_array_equal(normalized, np.zeros(2500))


def test_missing_samples_are_replaced_before_preprocessing():
    array = preprocess.to_array([0.0, float("nan"), 1.0, float("inf"), -1.0])

    assert array.dtype == np.float64
    np.testing.assert_array_equal(array, np.array([0.0, 0.0, 1.0, 0.0, -1.0]))


def test_filtering_a_too_short_signal_is_a_no_op_not_an_exception():
    produced = preprocess.bandpass(np.ones(8), 250, 0.5, 40.0, 4)
    np.testing.assert_array_equal(produced, np.ones(8))
