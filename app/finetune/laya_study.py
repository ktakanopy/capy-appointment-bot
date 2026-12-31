"""Routing evaluation, training rows and metrics for the Laya fine-tuning study.

Predictions go through `app.local_models.route`, the same function the model
server calls, so measured actions and confidences match serving. Training rows
are built by `routing_inputs`, which `route` also uses, so the state and
questions Laya is trained on are byte-identical to the ones it sees in
production.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import numpy as np

from app.evals.runner import load_dataset
from app.graph.contracts import NextAction, WorkflowDraft
from app.graph.decision import DeterministicDecision
from app.local_models import RoutingTurn, route, routing_inputs

ACTIONS: list[str] = list(NextAction.__args__)
APP_THRESHOLD = 0.55  # app/graph/builder.py: below this the graph escalates.


@dataclass(frozen=True)
class RoutingCase:
    case_id: str
    language: str
    state: str
    message: str
    draft: WorkflowDraft
    action: str
    split: str


def load_routing_cases(path: Path) -> list[RoutingCase]:
    cases = []
    for scenario in load_dataset(path):
        turn = scenario.turns[0]
        cases.append(
            RoutingCase(
                scenario.scenario_id,
                scenario.language,
                scenario.category,
                turn.interpreted_message,
                turn.draft,
                turn.expected_action,
                scenario.split,
            )
        )
    return cases


def file_sha256(*paths: Path) -> str:
    digest = hashlib.sha256()
    for path in paths:
        digest.update(Path(path).read_bytes())
    return digest.hexdigest()


def training_row(case: RoutingCase) -> dict:
    """One `laya.train` row with the serving state, questions and expected answers."""
    state, questions = routing_inputs(case.message, case.draft)
    return {
        "state": state,
        "questions": questions,
        "expected": {
            "next_action": case.action,
            "explicit_cancellation": case.action == "CANCEL",
        },
    }


def write_training_rows(cases: list[RoutingCase], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(training_row(c), ensure_ascii=False) + "\n" for c in cases)
    )
    return path


def predict_laya(agent, cases: list[RoutingCase]) -> list[dict]:
    rows = []
    for case in cases:
        started = perf_counter()
        decision = route(agent, RoutingTurn(message=case.message, context=case.draft))
        rows.append(
            _prediction(case, decision.next_action, decision.confidence, started)
        )
    return rows


def predict_deterministic(cases: list[RoutingCase]) -> list[dict]:
    router, rows = DeterministicDecision(), []
    for case in cases:
        started = perf_counter()
        decision = router.decide(case.message, case.draft)
        rows.append(
            _prediction(case, decision.next_action, decision.confidence, started)
        )
    return rows


def _prediction(case, action, confidence, started) -> dict:
    return {
        "case_id": case.case_id,
        "language": case.language,
        "state": case.state,
        "message": case.message,
        "expected": case.action,
        "predicted": action,
        "confidence": float(confidence),
        "correct": action == case.action,
        "ms": (perf_counter() - started) * 1000,
    }


def expected_calibration_error(confidence, correct, bins: int = 10) -> float:
    confidence, correct = np.asarray(confidence, float), np.asarray(correct, float)
    edges = np.linspace(0, 1, bins + 1)
    error = 0.0
    for low, high in zip(edges[:-1], edges[1:]):
        mask = (confidence > low) & (confidence <= high)
        if mask.any():
            error += mask.mean() * abs(confidence[mask].mean() - correct[mask].mean())
    return float(error)


def summarize(predictions: list[dict]) -> dict:
    """Accuracy, macro-F1, calibration and the effect of the app's threshold."""
    expected = [p["expected"] for p in predictions]
    predicted = [p["predicted"] for p in predictions]
    correct = np.array([p["correct"] for p in predictions], float)
    confidence = np.array([p["confidence"] for p in predictions], float)
    f1s = []
    for action in ACTIONS:
        tp = sum(e == a == action for e, a in zip(expected, predicted))
        fp = sum(a == action != e for e, a in zip(expected, predicted))
        fn = sum(e == action != a for e, a in zip(expected, predicted))
        if tp + fn:
            precision = tp / (tp + fp) if tp + fp else 0.0
            recall = tp / (tp + fn)
            f1s.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
    accepted = confidence >= APP_THRESHOLD
    by_language = {
        lang: float(np.mean([p["correct"] for p in predictions if p["language"] == lang]))
        for lang in sorted({p["language"] for p in predictions})
    }
    return {
        "n": len(predictions),
        "accuracy": float(correct.mean()),
        "macro_f1": float(np.mean(f1s)),
        "accuracy_by_language": by_language,
        "ece": expected_calibration_error(confidence, correct),
        "mean_confidence": float(confidence.mean()),
        # What the graph actually does: a correct action below the threshold still escalates.
        "accepted_rate": float(accepted.mean()),
        "accepted_correct_rate": float((accepted & (correct == 1)).mean()),
        "accepted_wrong_rate": float((accepted & (correct == 0)).mean()),
        "p50_ms": float(np.median([p["ms"] for p in predictions])),
    }


def confusion(predictions: list[dict]) -> np.ndarray:
    matrix = np.zeros((len(ACTIONS), len(ACTIONS)), int)
    for p in predictions:
        matrix[ACTIONS.index(p["expected"]), ACTIONS.index(p["predicted"])] += 1
    return matrix


def per_action_recall(predictions: list[dict]) -> dict:
    return {
        action: float(np.mean([p["correct"] for p in predictions if p["expected"] == action]))
        for action in ACTIONS
        if any(p["expected"] == action for p in predictions)
    }
