"""Score Gemma extraction receipts for the audio study.

Each case is labelled on all five booking facts. A fact the customer did not
state must stay null, so the scores separate stated facts extracted correctly
from unstated facts Gemma invented, usually by copying the context.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import defaultdict
from pathlib import Path

FACTS = ("service_name", "professional_name", "local_date", "local_time", "slot_index")
PT_WORDS = {
    "quero", "não", "para", "meu", "minha", "eu", "de", "às", "dia", "tem", "horário",
    "uma", "um", "por", "favor", "pode", "sim", "talvez", "qual", "é", "o", "a", "do",
    "da", "com",
}
EN_WORDS = {
    "i", "want", "to", "my", "the", "for", "at", "on", "is", "it", "please", "yes", "no",
    "a", "with", "maybe", "don't", "book", "of", "and",
}


def message_language(message: str | None) -> str | None:
    """Rough check of which language's function words dominate a message."""
    if not message:
        return None
    words = re.findall(r"[\w']+", message.casefold())
    pt = sum(word in PT_WORDS for word in words)
    en = sum(word in EN_WORDS for word in words)
    return None if pt == en else "pt" if pt > en else "en"


def score_receipt(path: Path) -> list[dict]:
    """One row per case with fact, transcription and timing scores."""
    receipt = json.loads(Path(path).read_text())
    rows = []
    for result in receipt["results"]:
        expected_case = result["expected"]
        expected = {f: expected_case["turns"][0]["expected"].get(f) for f in FACTS}
        turns = result["observed"]["turns"]
        turn = turns[0] if turns else {}
        observed = turn.get("interpretation") or {}
        language = result["observed"]["language"]
        error = result["observed"].get("error_type")
        rows.append({
            "case": result["scenario_id"],
            "sentence": expected_case["group_id"],
            "language": language,
            "variant": expected_case["category"],
            "audio_path": expected_case["turns"][0].get("audio_path"),
            "error": error,
            "expected": expected,
            "observed": {f: observed.get(f) for f in FACTS} if observed else None,
            "message": observed.get("message"),
            "correct": sum(observed.get(f) == v for f, v in expected.items()) if observed else 0,
            "stated": sum(v is not None for v in expected.values()),
            "stated_right": sum(v is not None and observed.get(f) == v for f, v in expected.items()),
            "unstated": sum(v is None for v in expected.values()),
            "invented": sum(v is None and observed.get(f) is not None for f, v in expected.items()),
            "same_language": message_language(observed.get("message")) in (None, language) if observed else None,
            "word_errors": turn.get("word_errors"),
            "reference_words": turn.get("reference_words"),
            "transcription_ms": turn.get("transcription_ms") or None,
            "understanding_ms": turn.get("understanding_ms"),
            "all_right": result["status"] == "pass",
        })
    return rows


def summarize(rows: list[dict]) -> dict:
    scored = [r for r in rows if not r["error"]]
    words = [r for r in scored if r["reference_words"]]
    transcription = [r["transcription_ms"] for r in scored if r["transcription_ms"]]
    # An invalid output (provider error) misses every stated fact; it cannot invent one.
    stated = sum(r["stated"] for r in rows)
    unstated = sum(r["unstated"] for r in scored)
    return {
        "cases": len(rows),
        "provider errors": sum(bool(r["error"]) for r in rows),
        "WER": sum(r["word_errors"] for r in words) / sum(r["reference_words"] for r in words) if words else None,
        "field accuracy": sum(r["correct"] for r in rows) / (len(rows) * len(FACTS)) if rows else None,
        "stated facts right": sum(r["stated_right"] for r in rows) / stated if stated else None,
        "invented facts": sum(r["invented"] for r in scored) / unstated if unstated else None,
        "language kept": statistics.mean(bool(r["same_language"]) for r in scored) if scored else None,
        "all facts right": statistics.mean(r["all_right"] for r in rows) if rows else None,
        "p50 transcription s": statistics.median(transcription) / 1000 if transcription else None,
    }


def summarize_by(rows: list[dict], *keys: str) -> dict:
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row[k] for k in keys)].append(row)
    return {key: summarize(items) for key, items in sorted(groups.items())}


def per_field(rows: list[dict]) -> dict:
    """Counts of stated facts extracted correctly and unstated facts invented, per fact.

    Invalid outputs count their stated facts as missed and are left out of the invented counts.
    """
    stats = {f: {"stated": 0, "stated_right": 0, "unstated": 0, "invented": 0} for f in FACTS}
    for row in rows:
        expected = row["expected"]
        for fact in FACTS:
            if row["error"]:
                stats[fact]["stated"] += expected.get(fact) is not None
            elif expected.get(fact) is None:
                stats[fact]["unstated"] += 1
                stats[fact]["invented"] += row["observed"][fact] is not None
            else:
                stats[fact]["stated"] += 1
                stats[fact]["stated_right"] += row["observed"][fact] == expected[fact]
    return stats


def load_transcripts(path: Path) -> dict[str, dict]:
    """Transcript rows from `app.finetune.audio_transcripts`, keyed by case id."""
    path = Path(path)
    if not path.exists():
        return {}
    return {row["case"]: row for row in map(json.loads, path.read_text().splitlines()) if row}


def wer_summary(transcripts: dict[str, dict], *keys: str) -> dict:
    """Raw and number-normalized word error rates grouped by the given row keys."""
    groups = defaultdict(list)
    for row in transcripts.values():
        groups[tuple(row[k] for k in keys)].append(row)
    out = {}
    for key, rows in sorted(groups.items()):
        ok = [r for r in rows if r["transcript"] is not None]
        out[key] = {
            "clips": len(rows),
            "transcription errors": len(rows) - len(ok),
            "raw WER": sum(r["raw_errors"] for r in ok) / sum(r["reference_words"] for r in ok) if ok else None,
            "normalized WER": sum(r["normalized_errors"] for r in ok) / sum(r["normalized_words"] for r in ok) if ok else None,
            "exact transcripts": statistics.mean(r["normalized_errors"] == 0 for r in ok) if ok else None,
            "p50 s": statistics.median(r["ms"] for r in ok) / 1000 if ok else None,
        }
    return out
