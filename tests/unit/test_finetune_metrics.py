import pytest

np = pytest.importorskip("numpy")

from app.finetune.laya_study import expected_calibration_error, summarize  # noqa: E402


def _prediction(expected, predicted, confidence, language="en"):
    return {
        "expected": expected,
        "predicted": predicted,
        "confidence": confidence,
        "correct": expected == predicted,
        "language": language,
        "ms": 1.0,
    }


def test_perfectly_calibrated_predictions_have_zero_ece():
    assert expected_calibration_error([1.0, 1.0], [1, 1]) == 0.0
    assert expected_calibration_error([0.95, 0.95], [1, 0]) == pytest.approx(0.45)


def test_summary_separates_accepted_wrong_from_escalated_turns():
    predictions = [
        _prediction("BOOK", "BOOK", 0.9),
        _prediction("CANCEL", "CONFIRM", 0.8, "pt"),  # accepted and wrong
        _prediction("FAQ", "ESCALATE", 0.3, "pt"),  # below threshold: escalated
        _prediction("FAQ", "FAQ", 0.4),  # correct but escalated
    ]
    summary = summarize(predictions)
    assert summary["accuracy"] == 0.5
    assert summary["accepted_rate"] == 0.5
    assert summary["accepted_correct_rate"] == 0.25
    assert summary["accepted_wrong_rate"] == 0.25
    assert summary["accuracy_by_language"] == {"en": 1.0, "pt": 0.0}
