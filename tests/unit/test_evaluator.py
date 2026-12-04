"""Unit tests for production evaluator edge cases and undefined-metric handling."""

from __future__ import annotations

import json

from callaudit.datasets.evaluator import evaluate_predictions, score_confusion


def test_no_gold_positives_and_no_predictions() -> None:
    m = score_confusion(tp=0, fp=0, fn=0, tn=10, exact=10, support=10)
    assert m["precision"] is None
    assert m["recall"] is None
    assert m["f1"] is None
    assert m["exact_rate"] == 1.0
    # Valid JSON with null (no NaN/Infinity)
    dumped = json.dumps(m, allow_nan=False)
    assert '"precision": null' in dumped


def test_gold_positives_but_no_predictions() -> None:
    m = score_confusion(tp=0, fp=0, fn=5, tn=5, exact=5, support=10)
    assert m["precision"] is None
    assert m["recall"] == 0.0
    assert m["f1"] is None


def test_predictions_but_no_gold_positives() -> None:
    m = score_confusion(tp=0, fp=4, fn=0, tn=6, exact=6, support=10)
    assert m["precision"] == 0.0
    assert m["recall"] is None
    assert m["f1"] is None


def test_all_correct_and_all_incorrect() -> None:
    perfect = score_confusion(tp=5, fp=0, fn=0, tn=5, exact=10, support=10)
    assert perfect["precision"] == 1.0
    assert perfect["recall"] == 1.0
    assert perfect["f1"] == 1.0

    wrong = score_confusion(tp=0, fp=5, fn=5, tn=0, exact=0, support=10)
    assert wrong["precision"] == 0.0
    assert wrong["recall"] == 0.0
    assert wrong["f1"] == 0.0


def test_partially_annotated_and_multiple_violations_per_call() -> None:
    pairs = [
        ("P01", "ds1", "synthetic", "violation", "violation"),
        ("P05B", "ds1", "synthetic", "violation", "violation"),
        ("P05C", "ds1", "synthetic", "violation", "pass"),
        ("P02", "ds1", "synthetic", "pass", "pass"),
        ("P04", "ds2", "role-played", "pass", "violation"),
    ]
    res = evaluate_predictions(pairs)
    assert res["per_policy"]["P01"]["f1"] == 1.0
    assert res["per_policy"]["P05C"]["recall"] == 0.0
    assert res["per_policy"]["P02"]["precision"] is None
    assert res["per_policy"]["P04"]["precision"] == 0.0
    assert res["per_policy"]["P04"]["recall"] is None
    assert res["summary"]["macro"]["defined_precision_classes"] == 3
    assert res["summary"]["macro"]["defined_recall_classes"] == 3


def test_binary_vs_exact_reconciliation_with_abstention() -> None:
    """Inconclusive/not_applicable on a non-violation gold label must reconcile cleanly."""
    pairs = [
        ("P04", "ds", "synthetic", "violation", "violation"),
        ("P04", "ds", "synthetic", "pass", "pass"),
        ("P04", "ds", "synthetic", "pass", "inconclusive"),
    ]
    res = evaluate_predictions(pairs)
    m = res["per_policy"]["P04"]
    assert m["confusion_matrix"] == {"tp": 1, "fp": 0, "fn": 0, "tn": 2}
    assert m["binary_accuracy"] == 1.0  # (1+2)/3
    assert m["exact_matches"] == 2
    assert m["abstain_mismatch"] == 1
    assert m["exact_rate"] == round(2 / 3, 4)
    assert m["exact_matches"] + m["abstain_mismatch"] == m["confusion_matrix"]["tp"] + m["confusion_matrix"]["tn"]
