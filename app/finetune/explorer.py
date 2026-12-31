"""Build the self-contained fine-tuning results explorer.

Reads the result files written by `notebooks/fine-tuning.ipynb` and the Gemma
evaluation receipts, then embeds them in `explorer_template.html`. The output
has no external dependencies and opens directly from disk or GitHub Pages.

    uv run --extra finetune python -m app.finetune.explorer
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import numpy as np

from app.finetune import gemma_study
from app.finetune.laya_study import ACTIONS, APP_THRESHOLD, load_routing_cases
from app.local_models import GEMMA_REVISION, LAYA_REPO, LAYA_REVISION, routing_inputs

RESULTS = Path("evals/finetune/results")
DATA = Path("evals/finetune")
TEMPLATE = Path(__file__).with_name("explorer_template.html")
REPO = "https://github.com/ktakanopy/capy-appointment-bot/blob/main"
COLORS = {"deterministic": "#257de0", "laya-base": "#f47230", "tuned": "#00b894"}


def _reliability(predictions, bins=10):
    conf = np.array([p["confidence"] for p in predictions])
    ok = np.array([p["correct"] for p in predictions], float)
    points = []
    edges = np.linspace(0, 1, bins + 1)
    for low, high in zip(edges[:-1], edges[1:]):
        mask = (conf > low) & (conf <= high)
        if mask.any():
            points.append([round(float(conf[mask].mean()), 4), round(float(ok[mask].mean()), 4), int(mask.sum())])
    return points


def _confusion(predictions):
    matrix = [[0] * len(ACTIONS) for _ in ACTIONS]
    for p in predictions:
        matrix[ACTIONS.index(p["expected"])][ACTIONS.index(p["predicted"])] += 1
    return matrix


def _recall(predictions):
    out = {}
    for action in ACTIONS:
        rows = [p for p in predictions if p["expected"] == action]
        if rows:
            out[action] = sum(p["correct"] for p in rows) / len(rows)
    return out


def build_data(results: Path = RESULTS, data: Path = DATA, audio_prefix: str = "../../evals/data/", link_base: str = REPO) -> dict:
    routing = json.loads((results / "laya-routing.json").read_text())
    predictions = json.loads((results / "laya-predictions.json").read_text())
    selected = routing["selected"]
    model_keys = {"deterministic": "deterministic", "laya-base": "laya-base", "tuned": selected}
    test_preds = {mid: predictions[f"{key}/test"] for mid, key in model_keys.items()}
    metrics = {
        mid: {split: routing["metrics"][f"{key}/{split}"] for split in ("dev", "test") if f"{key}/{split}" in routing["metrics"]}
        for mid, key in model_keys.items()
    }

    test_cases = load_routing_cases(data / "routing-test.jsonl")
    by_model = {mid: {p["case_id"]: p for p in preds} for mid, preds in test_preds.items()}
    cases = []
    for case in test_cases:
        state, questions = routing_inputs(case.message, case.draft)
        draft = {k: v for k, v in case.draft.model_dump().items() if v not in (None, [], "none", False)}
        cases.append({
            "id": case.case_id, "language": case.language, "state": case.state, "message": case.message,
            "expected": case.action, "draft": draft, "context": state["context"],
            "options": list(questions["next_action"]["criteria"]),
            "preds": {mid: {k: by_model[mid][case.case_id][k] for k in ("predicted", "confidence", "correct")} for mid in by_model},
        })

    counts = {s: len(load_routing_cases(data / f"routing-{s}.jsonl")) for s in ("train", "dev", "test")}
    counts.update(test_en=sum(c.language == "en" for c in test_cases), test_pt=sum(c.language == "pt" for c in test_cases))
    selected_label = f"Laya fine-tuned ({selected})"
    models = [
        {"id": "deterministic", "label": "Regex router", "short": "Regex", "color": COLORS["deterministic"]},
        {"id": "laya-base", "label": "Laya base", "short": "Base", "color": COLORS["laya-base"]},
        {"id": "tuned", "label": selected_label, "short": "Fine-tuned", "color": COLORS["tuned"]},
    ]
    calibrated_key = "laya-base-calibrated/test"
    tuned_calibrated_key = f"{selected}-calibrated/test"
    has_tuned_cal = tuned_calibrated_key in predictions
    runs = [
        {"name": name, "minutes": run["minutes"], "epoch_losses": run["epoch_losses"],
         "config": {k: run["config"].get(k) for k in ("freeze_encoder", "loss", "epochs", "micro_batch", "grad_accum")},
         "dev": routing["metrics"].get(f"{name}/dev", {})}
        for name, run in routing["runs"].items()
    ]

    transcripts = gemma_study.load_transcripts(results / "gemma-audio-transcripts.jsonl")
    audio_rows = gemma_study.score_receipt(results / "gemma-audio-extraction.json")
    text_rows = gemma_study.score_receipt(results / "gemma-text-extraction.json")
    sentences, seen = [], set()
    for row in text_rows:
        if row["sentence"] not in seen:
            seen.add(row["sentence"])
            manifest_text = next(
                json.loads(line) for line in (Path("evals/data") / "audio-study-text.jsonl").read_text().splitlines()
                if json.loads(line)["group_id"] == row["sentence"]
            )
            sentences.append({"id": row["sentence"], "language": row["language"],
                              "text": manifest_text["turns"][0]["utterance"], "expected": row["expected"]})
    cells = {}
    for row in text_rows + audio_rows:
        transcript = transcripts.get(row["case"], {})
        cells[f"{row['sentence']}|{row['variant']}"] = {
            "transcript": transcript.get("transcript"),
            "normalized_wer": [transcript["normalized_errors"], transcript["normalized_words"]] if "normalized_errors" in transcript else None,
            "correct": row["correct"], "invented": row["invented"], "error": row["error"],
            "observed": row["observed"], "message": row["message"],
            "wer": [row["word_errors"], row["reference_words"]] if row["reference_words"] else None,
            "ms": row["transcription_ms"], "understanding_ms": row["understanding_ms"],
            "audio": audio_prefix + row["audio_path"] if row["audio_path"] else None,
        }
    variants = {}
    for row in audio_rows:
        variants.setdefault(row["language"], [])
        if row["variant"] not in variants[row["language"]]:
            variants[row["language"]].append(row["variant"])
    summary = {f"audio/{lang}": s for (lang,), s in gemma_study.summarize_by(audio_rows, "language").items()}
    summary.update({f"text/{lang}": s for (lang,), s in gemma_study.summarize_by(text_rows, "language").items()})
    wer = {f"{lang}": v for (lang,), v in gemma_study.wer_summary(transcripts, "language").items()}
    wer_variant = gemma_study.wer_summary(transcripts, "language", "variant")
    for lang, values in wer.items():
        summary.setdefault(f"audio/{lang}", {}).update({"normalized WER": values["normalized WER"], "raw WER": values["raw WER"]})
    by_variant = [
        {"language": lang, "variant": variant, "cases": s["cases"], "errors": s["provider errors"], "WER": s["WER"],
         "stated": s["stated facts right"], "invented": s["invented facts"], "all": s["all facts right"],
         "p50": s["p50 transcription s"],
         "nWER": wer_variant.get((lang, variant), {}).get("normalized WER")}
        for (lang, variant), s in gemma_study.summarize_by(audio_rows, "language", "variant").items()
    ]

    environment = routing["environment"]
    return {
        "meta": {
            "Laya served checkpoint": f"{LAYA_REPO}@{LAYA_REVISION}",
            "Gemma bundle revision": GEMMA_REVISION,
            "Selected run": selected,
            "Seed": environment.get("seed"),
            "Routing dataset sha256": environment.get("dataset_sha256"),
            "Audio dataset sha256": json.loads((results / "gemma-audio-extraction.json").read_text())["dataset_sha256"],
            "Hardware": f"{environment.get('machine')} · torch {environment.get('torch')} · MPS {environment.get('mps')}",
        },
        "models": models, "selected": selected, "selectedLabel": selected_label,
        "threshold": APP_THRESHOLD, "actions": ACTIONS, "counts": counts,
        "actionCounts": dict(Counter(c.action for c in test_cases)),
        "metrics": metrics,
        "recall": {mid: _recall(p) for mid, p in test_preds.items()},
        "confusion": {mid: _confusion(p) for mid, p in test_preds.items()},
        "reliabilityModels": [models[1], {"id": "calibrated", "label": "Base + temperatures", "color": "#9aa6a0"}, models[2]]
        + ([{"id": "tuned-calibrated", "label": "Fine-tuned + temperatures", "color": COLORS["tuned"], "dash": "5 3"}] if has_tuned_cal else []),
        "reliability": {
            "laya-base": _reliability(test_preds["laya-base"]),
            "calibrated": _reliability(predictions[calibrated_key]),
            "tuned": _reliability(test_preds["tuned"]),
            **({"tuned-calibrated": _reliability(predictions[tuned_calibrated_key])} if has_tuned_cal else {}),
        },
        "calibration": {
            "base": routing["metrics"]["laya-base/test"],
            "calibrated": routing["metrics"][calibrated_key],
            "temperature": routing["calibration_fit"]["temperature"],
            "tunedCalibrated": routing["metrics"].get(tuned_calibrated_key),
            "tunedTemperature": routing.get("tuned_calibration_fit", {}).get("temperature"),
        },
        "runs": runs,
        "cases": cases,
        "audio": {"facts": list(gemma_study.FACTS), "sentences": sentences, "variants": variants,
                  "cells": cells, "summary": summary, "byVariant": by_variant},
        "links": {"doc": f"{link_base}/docs/fine-tuning.md", "notebook": f"{link_base}/notebooks/fine-tuning.ipynb",
                  "recording": f"{link_base}/evals/finetune/recording-script.md"},
    }


def render(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False, default=float).replace("</", "<\\/")
    return TEMPLATE.read_text().replace("/*__DATA__*/", payload)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path("docs/fine-tuning-explorer/index.html"))
    parser.add_argument("--audio-prefix", default="../../evals/data/",
                        help="URL prefix the page uses to find audio-study WAV files")
    parser.add_argument("--link-base", default=REPO,
                        help="Base URL for links to the doc, notebook and recording script (pin a commit when hosting)")
    args = parser.parse_args(argv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(build_data(audio_prefix=args.audio_prefix, link_base=args.link_base)))
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
