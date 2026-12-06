"""Recording-specific evaluation against annotation CSVs."""

from __future__ import annotations

import pytest

from app.ml.recording_eval import (
    AnnotationError,
    evaluate_recording,
    parse_annotations,
)


def _payload() -> dict:
    return {
        "signal": {
            "quality": {
                "windows": [
                    {"start_seconds": 0, "end_seconds": 10, "clean": True, "noise_score": 0.01},
                    {"start_seconds": 10, "end_seconds": 20, "clean": False, "noise_score": 0.95},
                ]
            }
        },
        "rhythm": {
            "windows": [
                {
                    "start_seconds": 0,
                    "end_seconds": 30,
                    "afib_probability": 0.91,
                    "positive": True,
                },
                {
                    "start_seconds": 30,
                    "end_seconds": 60,
                    "afib_probability": 0.01,
                    "positive": False,
                },
            ]
        },
        "abnormality": {
            "classes": {
                "NORM": {"threshold": 0.33},
                "MI": {"threshold": 0.62},
            },
            "windows": [
                {
                    "start_seconds": 0,
                    "end_seconds": 10,
                    "probabilities": {"NORM": 0.8, "MI": 0.1},
                }
            ],
        },
        "beats": {
            "timeline": [
                {
                    "beat_index": 0,
                    "seconds": 1.0,
                    "analyzed": True,
                    "pvc_probability": 0.9,
                    "pvc_threshold": 0.628,
                    "pac_probability": 0.1,
                    "pac_threshold": 0.522,
                },
                {
                    "beat_index": 1,
                    "seconds": 2.0,
                    "analyzed": True,
                    "pvc_probability": 0.1,
                    "pvc_threshold": 0.628,
                    "pac_probability": 0.8,
                    "pac_threshold": 0.522,
                },
                {
                    "beat_index": 2,
                    "seconds": 3.0,
                    "analyzed": False,
                    "pvc_probability": None,
                    "pac_probability": None,
                },
            ]
        },
    }


def test_parse_intervals_and_beats():
    intervals, kind = parse_annotations(
        "start_seconds,end_seconds,label\n0,30,AFIB\n30,60,NON_AF\n"
    )
    assert kind == "intervals"
    assert len(intervals) == 2
    assert intervals[0].labels == frozenset({"AFIB"})

    beats, kind = parse_annotations("seconds,label\n1.01,V\n2.0,N\n")
    assert kind == "beats"
    assert len(beats) == 2


def test_parse_rejects_a_file_without_labels():
    with pytest.raises(AnnotationError):
        parse_annotations("time,value\n0,1\n")
    with pytest.raises(AnnotationError):
        parse_annotations("")


def test_afib_quality_and_morphology_evaluation_use_window_midpoints():
    annotations, kind = parse_annotations(
        "start_seconds,end_seconds,label\n"
        "0,30,AFIB\n30,60,NON_AF\n"
        "0,10,CLEAN\n10,20,NOISY\n"
        "0,10,NORM\n"
    )
    result = evaluate_recording(_payload(), annotations, kind)
    models = result["models"]

    assert models["afib"]["available"] is True
    assert models["afib"]["sample_count"] == 2
    assert models["afib"]["matrix"] == [[1, 0], [0, 1]]
    assert models["quality"]["available"] is True
    assert models["quality"]["matrix"] == [[1, 0], [0, 1]]
    assert models["ptbxl"]["available"] is True
    # NORM: one annotated window, predicted positive -> TP.
    assert models["ptbxl"]["per_class"]["NORM"]["matrix"] == [[0, 0], [0, 1]]
    # MI was annotated as absent -> TN.
    assert models["ptbxl"]["per_class"]["MI"]["matrix"] == [[1, 0], [0, 0]]


def test_beat_evaluation_matches_by_time_and_keeps_excluded_beats_out():
    annotations, kind = parse_annotations("seconds,label\n1.0,V\n2.0,S\n3.0,N\n")
    result = evaluate_recording(_payload(), annotations, kind)
    models = result["models"]

    # Beat 0 (V) is a PVC true positive and a PAC true negative; beat 1 (S) is
    # the mirror image. The excluded beat 2 is not counted at all.
    assert models["pvc"]["matrix"] == [[1, 0], [0, 1]]
    assert models["pac"]["matrix"] == [[1, 0], [0, 1]]
    assert models["pvc"]["sample_count"] == 2
    assert models["pvc"]["annotations_not_analyzed"] >= 1


def test_unknown_labels_are_unevaluated_not_negative():
    annotations, kind = parse_annotations("seconds,label\n1.0,Q\n2.0,?\n")
    result = evaluate_recording(_payload(), annotations, kind)
    pvc = result["models"]["pvc"]

    assert pvc["available"] is False
    assert "No annotated beat matched" in pvc["reason"]


def test_missing_annotations_are_explicitly_unavailable():
    annotations, kind = parse_annotations("start_seconds,end_seconds,label\n0,60,AFIB\n")
    result = evaluate_recording(_payload(), annotations, kind)

    # A rhythm-only file must not fabricate a quality or morphology matrix.
    assert result["models"]["quality"]["available"] is False
    assert result["models"]["ptbxl"]["available"] is False
    assert result["models"]["pvc"]["available"] is False


def test_excluded_intervals_are_unevaluated_not_true_negatives():
    payload = _payload()
    # The gate accepted only the first 10 s; the second window was excluded.
    payload["signal"]["quality"]["windows"] = [
        payload["signal"]["quality"]["windows"][0]
    ]
    annotations, kind = parse_annotations(
        "start_seconds,end_seconds,label\n"
        "0,10,CLEAN\n10,20,NOISY\n20,30,CLEAN\n"
    )

    quality = evaluate_recording(payload, annotations, kind)["models"]["quality"]

    assert quality["sample_count"] == 1
    assert quality["matrix"] == [[1, 0], [0, 0]]
    assert quality["unevaluated_count"] == 0
    # Only windows the pipeline actually scored are in the denominator; an
    # excluded interval never silently becomes a correct clean prediction.
    assert quality["sample_count"] != 3


def test_rhythm_transition_annotations_become_intervals():
    text = (
        "timestamp,symbol,rhythm\n"
        "0.0,+,(AFIB\n"
        "68.08,+,(N\n"
        "76.756,+,(AFIB\n"
        "78.44,+,(N\n"
    )
    annotations, kind = parse_annotations(text)

    assert kind == "intervals"
    assert len(annotations) == 4
    assert annotations[0].labels == frozenset({"AFIB"})
    assert annotations[1].labels == frozenset({"N"})
    assert annotations[0].start == 0.0
    assert annotations[0].end == 68.08
    assert annotations[-1].end == float("inf")


def test_excluded_annotated_afib_is_not_counted_as_a_true_negative():
    payload = _payload()
    # The gate analysed only 70-120 s; the annotated AFib runs from 0-68 s.
    payload["signal"]["quality"]["usable_regions"] = [
        {"start_seconds": 70.0, "end_seconds": 120.0}
    ]
    payload["rhythm"]["windows"] = [
        {
            "start_seconds": 70.0,
            "end_seconds": 100.0,
            "afib_probability": 0.001,
            "positive": False,
        }
    ]
    annotations, kind = parse_annotations(
        "timestamp,symbol,rhythm\n0,+,(AFIB\n68.08,+,(N\n78.44,+,(N\n"
    )
    result = evaluate_recording(payload, annotations, kind)
    afib = result["models"]["afib"]

    assert afib["matrix"] == [[1, 0], [0, 0]]
    assert afib["excluded_positive_seconds"] == 68.08
    assert afib["limited_by_excluded_ground_truth"] is True
    assert afib["excluded_positive_intervals"][0]["start_seconds"] == 0.0
