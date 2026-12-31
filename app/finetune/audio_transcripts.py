"""Record Gemma transcripts for the synthetic audio study and score them.

The evaluation runner deliberately keeps transcripts out of its receipts. The
study corpus is synthetic speech, so this script stores each transcript to
show it in the explorer and to compute a normalized word error rate: number
words and digits are unified ("vinte e cinco" and "25" both become "25"), so a
correct transcript written with digits is not counted as wrong.

    GEMMA_BASE_URL=http://127.0.0.1:8081 uv run python -m app.finetune.audio_transcripts
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from time import perf_counter

from rapidfuzz.distance import Levenshtein

from app.channels.audio_chunks import AudioChunker
from app.config import load_settings
from app.evals.runner import load_dataset
from app.llm.gemma import GemmaUnderstanding

UNITS = {
    "pt": {"zero": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "três": 3, "tres": 3, "quatro": 4, "cinco": 5,
           "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13,
           "catorze": 14, "quatorze": 14, "quinze": 15, "dezesseis": 16, "dezessete": 17, "dezoito": 18,
           "dezenove": 19},
    "en": {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
           "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19},
}
TENS = {
    "pt": {"vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60},
    "en": {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60},
}
ORDINALS = {
    "en": {"first": 1, "second": 2, "third": 3, "fifth": 5, "eighth": 8, "ninth": 9, "twelfth": 12,
           "fifteenth": 15, "eighteenth": 18, "nineteenth": 19, "twentieth": 20, "seventh": 7},
}


def normalize_words(text: str, language: str) -> list[str]:
    """Lowercase words with number words and digits unified."""
    words = re.findall(r"\w+", text.casefold().replace(":", " "))
    units, tens, ordinals = UNITS[language], TENS[language], ORDINALS.get(language, {})
    out, i = [], 0
    while i < len(words):
        word = words[i]
        if word in tens:
            value = tens[word]
            joiner = 2 if language == "pt" and i + 2 < len(words) and words[i + 1] == "e" else 1
            follower = words[i + joiner] if i + joiner < len(words) else None
            follower_value = units.get(follower) if follower else None
            if follower_value is None and language == "en" and follower in ordinals:
                follower_value = ordinals[follower]
            if follower_value is not None and follower_value < 10:
                out.append(str(value + follower_value))
                i += joiner + 1
                continue
            out.append(str(value))
        elif word in units:
            out.append(str(units[word]))
        elif word in ordinals:
            out.append(str(ordinals[word]))
        elif re.fullmatch(r"\d+(st|nd|rd|th|º|ª)", word):
            out.append(re.sub(r"\D", "", word))
        elif word == "00":
            pass  # "15:00" said as "três da tarde"; ignore the minutes placeholder
        else:
            out.append(word)
        i += 1
    return out


def word_errors(reference: str, hypothesis: str, language: str, normalize: bool) -> tuple[int, int]:
    if normalize:
        ref, hyp = normalize_words(reference, language), normalize_words(hypothesis, language)
    else:
        ref, hyp = re.findall(r"\w+", reference.casefold()), re.findall(r"\w+", hypothesis.casefold())
    return Levenshtein.distance(ref, hyp), len(ref)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", type=Path, default=Path("evals/data/audio-study.jsonl"))
    parser.add_argument("--output", type=Path, default=Path("evals/finetune/results/gemma-audio-transcripts.jsonl"))
    args = parser.parse_args(argv)
    settings = load_settings()
    # Same budget the app gives each audio chunk (telegram_audio_chunk_timeout_seconds).
    gemma = GemmaUnderstanding(
        settings.gemma_base_url, timeout_seconds=settings.telegram_audio_chunk_timeout_seconds
    )
    rows = []
    for case in load_dataset(args.dataset):
        turn = case.turns[0]
        context = {**case.context, **turn.context}
        started = perf_counter()
        try:
            transcript = gemma.transcribe_recording(
                (args.dataset.parent / turn.audio_path).read_bytes(), context, chunker=AudioChunker()
            )
            error = None
        except Exception as exc:  # keep provider payloads out of the results
            transcript, error = None, type(exc).__name__
        row = {"case": case.scenario_id, "language": case.language, "variant": case.category,
               "sentence": case.group_id, "reference": turn.reference_transcript, "transcript": transcript,
               "error": error, "ms": round((perf_counter() - started) * 1000, 1)}
        if transcript is not None:
            row["raw_errors"], row["reference_words"] = word_errors(turn.reference_transcript, transcript, case.language, False)
            row["normalized_errors"], row["normalized_words"] = word_errors(turn.reference_transcript, transcript, case.language, True)
        rows.append(row)
        print(f"{'ERR ' if error else 'ok  '}{case.scenario_id}", flush=True)
    args.output.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
