"""Synthesize the bilingual voice-note corpus used to measure Gemma on audio.

Every utterance is rendered with macOS `say`, converted to 16 kHz mono WAV and
varied by voice, speaking rate and additive noise. The manifest uses the
existing `EvaluationScenario` format so `app.evals.runner --layer extraction`
scores transcription word errors and booking facts. A matching text manifest
holds the same reference sentences so audio and text can be compared directly.

TTS is cleaner than a person speaking into a phone. Results from this corpus
describe synthetic speech only; real recordings go in `evals/data/audio-real/`
(see `evals/finetune/recording-script.md`).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import TYPE_CHECKING

from app.evals.models import EvaluationScenario, EvaluationTurn

if TYPE_CHECKING:
    import numpy as np

SAMPLE_RATE = 16_000
SEED = 20261230
TODAY = "2026-11-11"  # A Wednesday; relative dates below resolve against it.
CONTEXT = {
    "today": TODAY,
    "service_names": ["Shiatsu 30 min", "Shiatsu 60 min", "Liberação miofascial 60 min"],
    "professional_names": ["Ana Costa"],
}

LONG_PT = (
    "Oi, tudo bem? Aqui é a cliente que esteve aí no mês passado. Então, eu estava "
    "pensando aqui, porque a semana está bem corrida, tenho reunião quase todo dia e "
    "ainda preciso buscar meu filho na escola às quatro, então fica complicado sair "
    "cedo. Mas as minhas costas estão travadas de novo, principalmente o ombro "
    "direito, e eu lembrei que a última sessão ajudou muito. Enfim, eu queria marcar "
    "uma liberação miofascial de sessenta minutos no dia vinte e sete de novembro, "
    "de preferência às cinco da tarde. Muito obrigada e até logo!"
)
LONG_EN = (
    "Hi, how are you? This is the customer who came in last month. So, I was "
    "thinking, because this week is really busy, I have meetings almost every day "
    "and I still need to pick up my son from school at four, so it is hard to leave "
    "early. But my back is stiff again, especially my right shoulder, and I "
    "remembered that the last session helped a lot. Anyway, I would like to book a "
    "myofascial release for sixty minutes on November twenty seventh, preferably at "
    "five in the afternoon. Thank you so much and see you soon!"
)

# id, text, stated facts, has_slots. Every case is scored on all five booking facts:
# a fact the customer did not state must stay null, so invented facts count as errors.
# A spoken service is labelled with the catalog name it uniquely matches.
PT_UTTERANCES = [
    ("pt-book-full", "Quero agendar Shiatsu sessenta minutos com a Ana Costa amanhã.",
     {"service_name": "Shiatsu 60 min", "professional_name": "Ana Costa", "local_date": "2026-11-12"}, False),
    ("pt-date-only", "Tem horário de liberação miofascial no dia vinte de novembro?",
     {"service_name": "Liberação miofascial 60 min", "local_date": "2026-11-20"}, False),
    ("pt-date-time", "Quero marcar Shiatsu trinta minutos para o dia quinze de dezembro às três da tarde.",
     {"service_name": "Shiatsu 30 min", "local_date": "2026-12-15", "local_time": "15:00"}, False),
    ("pt-slot-two", "A opção dois, por favor.", {"slot_index": 2}, True),
    ("pt-approve", "Sim, pode agendar.", {}, False),
    ("pt-decline", "Não, não agende esse horário.", {}, False),
    ("pt-reschedule", "Preciso remarcar minha sessão para sexta-feira, dia vinte, às dez e meia.",
     {"local_date": "2026-11-20", "local_time": "10:30"}, False),
    ("pt-cancel", "Cancela meu horário de amanhã, por favor.", {"local_date": "2026-11-12"}, False),
    ("pt-price", "Quanto custa o Shiatsu de sessenta minutos?", {"service_name": "Shiatsu 60 min"}, False),
    ("pt-late-correction", "Quero marcar para o dia dezoito, não, desculpa, para o dia dezenove de novembro.",
     {"local_date": "2026-11-19"}, False),
    ("pt-negation", "Não quero cancelar, quero mudar para o dia vinte e cinco às quatro da tarde.",
     {"local_date": "2026-11-25", "local_time": "16:00"}, False),
    ("pt-uncertain", "Talvez eu precise cancelar, ainda não sei.", {}, False),
    ("pt-lookup", "Qual é o meu próximo agendamento?", {}, False),
    ("pt-morning", "Tem alguma coisa livre de manhã no dia vinte e dois?", {"local_date": "2026-11-22"}, False),
    ("pt-confirm", "Quero confirmar minha sessão de amanhã às nove.",
     {"local_date": "2026-11-12", "local_time": "09:00"}, False),
    ("pt-slot-three", "Pode ser a terceira opção.", {"slot_index": 3}, True),
    ("pt-full-afternoon", "Marca um shiatsu de trinta minutos com a Ana Costa no dia três de dezembro às duas e meia da tarde.",
     {"service_name": "Shiatsu 30 min", "professional_name": "Ana Costa", "local_date": "2026-12-03", "local_time": "14:30"}, False),
    ("pt-long-note", LONG_PT,
     {"service_name": "Liberação miofascial 60 min", "local_date": "2026-11-27", "local_time": "17:00"}, False),
    ("pt-ambiguous-date", "Na quinta que vem tem horário?", {}, False),
    ("pt-day-after", "Eu queria ver horários para depois de amanhã.", {"local_date": "2026-11-13"}, False),
]
EN_UTTERANCES = [
    ("en-book-full", "I want to book Shiatsu sixty minutes with Ana Costa tomorrow.",
     {"service_name": "Shiatsu 60 min", "professional_name": "Ana Costa", "local_date": "2026-11-12"}, False),
    ("en-date-time", "I want to book Shiatsu thirty minutes on December fifteenth at three in the afternoon.",
     {"service_name": "Shiatsu 30 min", "local_date": "2026-12-15", "local_time": "15:00"}, False),
    ("en-slot-two", "Option two, please.", {"slot_index": 2}, True),
    ("en-approve", "Yes, please book it.", {}, False),
    ("en-reschedule", "I need to move my session to Friday the twentieth at ten thirty.",
     {"local_date": "2026-11-20", "local_time": "10:30"}, False),
    ("en-late-correction", "Book it for the eighteenth, no, sorry, for November nineteenth.",
     {"local_date": "2026-11-19"}, False),
    ("en-negation", "I don't want to cancel, I want to move it to the twenty fifth at four in the afternoon.",
     {"local_date": "2026-11-25", "local_time": "16:00"}, False),
    ("en-uncertain", "Maybe I need to cancel, I don't know yet.", {}, False),
    ("en-confirm", "I want to confirm my session tomorrow at nine.",
     {"local_date": "2026-11-12", "local_time": "09:00"}, False),
    ("en-full-afternoon", "Book a thirty minute shiatsu with Ana Costa on December third at two thirty in the afternoon.",
     {"service_name": "Shiatsu 30 min", "professional_name": "Ana Costa", "local_date": "2026-12-03", "local_time": "14:30"}, False),
    ("en-long-note", LONG_EN,
     {"service_name": "Liberação miofascial 60 min", "local_date": "2026-11-27", "local_time": "17:00"}, False),
    ("en-day-after", "I'd like to see times for the day after tomorrow.", {"local_date": "2026-11-13"}, False),
]

# variant name, voice, words per minute (None = voice default), noise SNR in dB (None = clean)
PT_VARIANTS = [
    ("luciana", "Luciana (Portuguese (Brazil))", None, None),
    ("eddy", "Eddy (Portuguese (Brazil))", None, None),
    ("flo", "Flo (Portuguese (Brazil))", None, None),
    ("reed", "Reed (Portuguese (Brazil))", None, None),
    ("grandpa", "Grandpa (Portuguese (Brazil))", None, None),
    ("joana-pt-pt", "Joana", None, None),
    ("luciana-slow", "Luciana (Portuguese (Brazil))", 130, None),
    ("luciana-fast", "Luciana (Portuguese (Brazil))", 250, None),
    ("luciana-snr20", "Luciana (Portuguese (Brazil))", None, 20),
    ("luciana-snr10", "Luciana (Portuguese (Brazil))", None, 10),
    ("luciana-snr5", "Luciana (Portuguese (Brazil))", None, 5),
]
EN_VARIANTS = [
    ("eddy", "Eddy (English (US))", None, None),
    ("flo", "Flo (English (US))", None, None),
    ("eddy-snr10", "Eddy (English (US))", None, 10),
]


def synthesize(text: str, voice: str, rate: int | None) -> np.ndarray:
    """Render speech with `say` and return 16 kHz mono int16 samples."""
    import numpy as np

    with tempfile.TemporaryDirectory() as tmp:
        aiff, wav_path = Path(tmp) / "speech.aiff", Path(tmp) / "speech.wav"
        command = ["say", "-v", voice, "-o", str(aiff)]
        if rate:
            command += ["-r", str(rate)]
        subprocess.run([*command, text], check=True, timeout=120)
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-y", "-i", str(aiff), "-ac", "1",
             "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", str(wav_path)],
            check=True, timeout=120,
        )
        with wave.open(str(wav_path)) as handle:
            return np.frombuffer(handle.readframes(handle.getnframes()), dtype=np.int16)


def add_noise(samples: np.ndarray, snr_db: float, rng: np.random.Generator) -> np.ndarray:
    """Mix pink-like noise at the requested speech-to-noise ratio."""
    import numpy as np

    speech = samples.astype(np.float64)
    white = rng.standard_normal(len(speech))
    spectrum = np.fft.rfft(white)
    spectrum /= np.sqrt(np.maximum(np.arange(len(spectrum)), 1))
    noise = np.fft.irfft(spectrum, n=len(speech))
    active = speech[np.abs(speech) > 300]
    speech_power = np.mean((active if active.size else speech) ** 2)
    noise *= np.sqrt(speech_power / (np.mean(noise**2) * 10 ** (snr_db / 10)))
    return np.clip(speech + noise, -32768, 32767).astype(np.int16)


def write_wav(path: Path, samples: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(samples.tobytes())


FACTS = ("service_name", "professional_name", "local_date", "local_time", "slot_index")


def full_labels(stated: dict) -> dict:
    """Expand stated facts to all five fields, with null for anything not said."""
    return {field: stated.get(field) for field in FACTS}


def _case(case_id, language, variant, turn, group_id) -> EvaluationScenario:
    return EvaluationScenario(
        scenario_id=case_id,
        title=f"{language}: {group_id} [{variant}]",
        category=variant,
        language=language,
        split="test",
        group_id=group_id,
        provenance="macOS TTS synthetic speech; not real customer audio",
        context=CONTEXT,
        turns=[turn],
    )


def build(out_dir: Path) -> dict:
    import numpy as np

    rng = np.random.default_rng(SEED)
    audio_cases, text_cases = [], []
    for language, utterances, variants in (
        ("pt", PT_UTTERANCES, PT_VARIANTS),
        ("en", EN_UTTERANCES, EN_VARIANTS),
    ):
        for utterance_id, text, stated, has_slots in utterances:
            expected = full_labels(stated)
            context = {"has_slots": True} if has_slots else {}
            text_cases.append(_case(
                f"{utterance_id}-text", language, "text",
                EvaluationTurn(utterance=text, expected=expected, context=context),
                utterance_id,
            ))
            clean = {}
            for variant, voice, rate, snr in variants:
                key = (voice, rate)
                if key not in clean:
                    clean[key] = synthesize(text, voice, rate)
                samples = clean[key] if snr is None else add_noise(clean[key], snr, rng)
                relative = f"audio-study/{utterance_id}-{variant}.wav"
                write_wav(out_dir / relative, samples)
                audio_cases.append(_case(
                    f"{utterance_id}-{variant}", language, variant,
                    EvaluationTurn(audio_path=relative, reference_transcript=text,
                                   expected=expected, context=context),
                    utterance_id,
                ))
    for name, cases in (("audio-study.jsonl", audio_cases), ("audio-study-text.jsonl", text_cases)):
        (out_dir / name).write_text("".join(c.model_dump_json() + "\n" for c in cases))
    return {"audio_cases": len(audio_cases), "text_cases": len(text_cases)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path("evals/data"))
    print(json.dumps(build(parser.parse_args(argv).out)))


if __name__ == "__main__":
    main()
