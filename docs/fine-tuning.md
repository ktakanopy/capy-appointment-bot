# Fine-tuning study: Laya routing and Gemma audio

This study asks two questions about the models CAPY uses in production:

1. Does fine-tuning Laya on bilingual scheduling turns make routing better than the pinned base checkpoint and the deterministic router?
2. How well does the pinned Gemma bundle handle Portuguese (and English) voice notes?

Laya was fine-tuned. Gemma was measured but not trained: it runs as a LiteRT `.litertlm` bundle, and re-exporting a tuned Gemma with audio support was out of scope on this machine.

- **Notebook** (analysis, preparation, training, results): [`notebooks/fine-tuning.ipynb`](../notebooks/fine-tuning.ipynb)
- **Results explorer** (every test case, confusion matrices, calibration, the Gemma audio grid with playable clips): [`docs/fine-tuning-explorer/index.html`](fine-tuning-explorer/index.html), built by `python -m app.finetune.explorer`. It is one self-contained page; to play the clips, regenerate them and serve the repository root (`python -m http.server`), then open `/docs/fine-tuning-explorer/`.
- **Result files**: [`evals/finetune/results/`](../evals/finetune/results/)

## Summary

| Handwritten test set (140 turns) | Regex router | Laya base | Laya fine-tuned (B) | B + dev temperatures |
| --- | ---: | ---: | ---: | ---: |
| Accuracy | 51.4% | 35.7% | **78.6%** | **78.6%** |
| Macro-F1 | 0.540 | 0.342 | **0.763** | **0.763** |
| English / Portuguese accuracy | 55.7% / 47.1% | 40.0% / 31.4% | 85.7% / 71.4% | 85.7% / 71.4% |
| Accepted & correct (confidence ≥ 0.55) | 43.6% | 33.6% | 77.9% | 69.3% |
| Accepted & wrong | 17.9% | 26.4% | 20.7% | **12.9%** |
| Escalated (below 0.55) | 38.6% | 40.0% | 1.4% | 17.9% |
| Calibration error (ECE) | 0.119 | 0.282 | 0.204 | **0.081** |

- **Fine-tuning works for routing.** The full fine-tune (config B) more than doubles test accuracy over the base checkpoint and beats the regex router by 27 points. Compared with the base it fixed 67 test turns and broke 7.
- **Raw fine-tuned confidence cannot be trusted.** B memorized its training set (final loss ≈ 5·10⁻⁶) and states ~98% confidence on almost everything, so the graph would act on 20.7% of test turns with the wrong action. Refitting temperatures on dev cuts that to 12.9% at the cost of escalating 17.9% of turns: it gives up 13 correct actions to avoid 12 wrong ones. **Decision: serve B with the dev temperatures**, because a wrong booking action costs more than a hand-off. The fine-tuned weights are local and git-ignored, so the repository default stays the pinned base Laya; [Calibration](#calibration) has the serve command.
- **Portuguese and the rare actions stay weak.** On the handwritten test, Portuguese accuracy is 71.4% against 85.7% for English (70 turns each). `ESCALATE` recall is 25% and `FAQ` 50%.
- **Gemma transcribes Portuguese TTS reasonably but extracts booking facts poorly.** On 220 Portuguese voice notes it had a normalized word error rate of 22.1% but extracted only 40.6% of the facts the speaker stated. It never extracts a slot choice ("a opção dois"), often drops relative dates, and invents the professional from context.
- **Latency is a risk for the app's 8 s text timeout.** In sequential evaluation calls, interpretation took a median of 4.7 s (text) and 4.0 s (after audio) on this Mac, and 2 of 32 text calls passed 8 s. A short burst of identical back-to-back calls reached 10–12 s.

## Laya routing

### Data

All routing data runs through `routing_inputs()` in `app/local_models.py`, the function `route()` uses at serving time. Training rows therefore see exactly the served state: the reduced draft context, the action criteria (`BOOK` only when times are offered or pending), and the `explicit_cancellation` cross-check question that caps `CANCEL` confidence.

| Split | Turns | Source |
| --- | ---: | --- |
| train | 835 | `app/finetune/routing_data.py`: paired EN/PT template families × 11 conversation states |
| dev | 198 | same generator, held-out template groups |
| test | 140 | `evals/finetune/routing-test.tsv`, 70 EN + 70 PT written by hand in a colloquial style |

- The generator has 18 families: booking, details, slot choice, approve/decline, rescheduling, cancellation, booking choice, lookup, FAQ, escalation, undecided, negation, late correction and more.
- **Grouping.** A template and its translation share a group, so a paraphrase never crosses train and dev. About 20% of each family's groups go to dev, which guarantees that every action appears in every split.
- **Test set.** It is separate from the generator and was not used to tune templates.
- **Data hygiene.** Three test rows duplicated generated messages (`"1"` twice, `"The first one."`). They were rewritten before any model was scored on test. `tests/unit/test_finetune_data.py` now asserts that test messages are disjoint from train and dev.

### Starting checkpoint

Training needs the PyTorch layout, while production serves the MLX checkpoint `aac6fef/laya-multilingual-mlx@f2b4faf`.

- **Rebuilt, not downloaded.** Downloading the upstream PyTorch weights stalled at about 200 KB/s. The MLX conversion only renames keys, and both checkpoints are fp16, so the PyTorch checkpoint was rebuilt by inverting those renames (strict load, 170 tensors).
- **Round-trip check.** Converting the rebuilt checkpoint back to MLX gives identical actions on all 198 dev turns, with a maximum confidence difference of 0. Training therefore starts from exactly the production model.

### Configurations

| Config | Encoder | Loss | Epochs | Time on M4 Pro (MPS) | Dev accuracy | Dev macro-F1 | Dev accepted & wrong |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Laya base | — | — | — | — | 56.6% | 0.535 | 16.7% |
| A | frozen (head only) | soft cross-entropy | 8 | 50 min* | 58.6% | 0.529 | 11.1% |
| **B** | trained | soft cross-entropy | 4 | 125 min | **71.2%** | **0.725** | 17.2% |

\* A ran while Gemma evaluations shared the GPU; alone, one head-only epoch takes about 1.3 minutes.

**Shared settings.** Both runs used `micro_batch=8` with `grad_accum=2` and shuffled option order every epoch (`shuffle_options=("choice",)`). `laya.train.finetune` holds out 10% of train to fit temperatures.

**Config C dropped.** A third configuration (full fine-tune with the RLCD loss) was planned. It was not run because one full-encoder epoch takes about 38 minutes here, so it would have added roughly 2.5 hours.

**Selection rule.** B was selected on dev by macro-F1, with ties to be broken by fewer accepted-and-wrong turns. Only B was scored on test.

### Checks before reading the test set

B ends with near-zero training loss, yet its Portuguese dev accuracy is 52% against 89% for English. Two checks ruled out a serving bug:

- **Training labels reproduced.** The served MLX checkpoint scores 100% on its own training turns in both languages through `route()`.
- **Conversion matches.** The PyTorch checkpoint written by training and its MLX conversion choose the same action on 198/198 dev turns (maximum confidence difference 0.015, fp32 versus fp16).

**Why dev and test disagree.** Dev holds only 20 distinct templates per language; its ~100 turns per language are those templates repeated across states, services and dates. B gets 9 of the 20 Portuguese templates wrong and 4 of the 20 English ones, and each wrong template costs about 5 points. Portuguese dev accuracy therefore measures 20 sentences, not a broad weakness. The labels of the failed templates were checked and are correct ("Quais horários estão livres para …?" → `CHECK_AVAILABILITY` predicted `FAQ`; "Mostre meus próximos horários." → `LOOKUP_BOOKING` predicted `CHECK_AVAILABILITY`; "Cancele meu agendamento." → `CANCEL` predicted `CLARIFY`). The handwritten test has 70 distinct sentences per language and is the measure to trust: 71.4% Portuguese against 85.7% English. Dev is still adequate for choosing between A and B, whose macro-F1 differs by 0.2, but its low diversity also limits the temperature fit below.

### Calibration

`laya.train.finetune` fits temperatures on a slice of train. B has memorized train, so those temperatures stay at 1.0.

- **Refit on dev.** As with the base checkpoint, temperatures were refitted on dev with `fit_temperatures`. This was decided before scoring test, and both versions are reported.
- **The fit reaches the bound.** Fitted temperatures are `[5.0, 1.0, 5.0]`; two of them sit at laya's upper bound of 5.0. They were fitted on 198 dev turns that come from about 40 independent templates, so they are a coarse correction.
- **Accuracy unchanged.** Temperature scaling never changes the chosen action, so accuracy and macro-F1 are the same with and without it.

**What changes is the threshold trade-off.** The raw model acts on 98.6% of test turns, with 20.7% wrong. With dev temperatures it acts on 82.1%, with 12.9% wrong, and escalates the rest. Of the 25 turns it escalates, the raw model would have handled 13 correctly and 12 wrongly. Portuguese keeps more confident errors: 13 of 70 test turns accepted and wrong (18.6%), against 5 of 70 in English.

The cost is visible on simple turns. "quero marcar um shiatsu" with an empty draft is routed correctly to `CHECK_AVAILABILITY`, but at confidence 0.26, so the app would escalate it.

**Served version: calibrated B.** A wrong action (booking or cancelling the wrong thing) costs more than escalating a turn to the owner, so the local server runs B with the dev temperatures. The calibration is saved next to the run as `calibration-dev.json`. `--laya-calibration` is optional: without it the server uses the raw fine-tuned confidences, and without `--laya-model` it serves the pinned base checkpoint. Because the fine-tuned weights stay out of Git, a fresh clone serves the base checkpoint until the notebook is rerun.

```bash
uv run --locked --with litert-lm-api==0.19.1 --with laya-mlx==0.6.0 \
  python -m app.local_models serve \
  --laya-model .local-models/finetune-runs/B-full-softce/mlx \
  --laya-calibration .local-models/finetune-runs/B-full-softce/calibration-dev.json
```

### Per-action recall on test

| Action | Test turns | Regex | Laya base | Fine-tuned |
| --- | ---: | ---: | ---: | ---: |
| BOOK | 20 | 30% | 5% | 95% |
| CHECK_AVAILABILITY | 20 | 45% | 0% | 90% |
| CLARIFY | 20 | 60% | 55% | 85% |
| LOOKUP_BOOKING | 12 | 25% | 17% | 83% |
| RESCHEDULE | 16 | 69% | 62% | 81% |
| CANCEL | 14 | 64% | 93% | 86% |
| CONFIRM | 12 | 58% | 92% | 92% |
| FAQ | 14 | 29% | 14% | 50% |
| ESCALATE | 12 | 92% | 0% | 25% |

**Where B fails.**
- **Escalation.** Out-of-scope requests are mostly routed to scheduling actions. The regex router's keyword rules still escalate better.
- **Pending confirmations.** In Portuguese, follow-ups such as "Sim, mas pode ser às 16:00?" or "Dá pra ser no dia seguinte?" are routed to `BOOK` with confidence 1.0, where the base checkpoint correctly asked for clarification.
- **Short English requests with an empty draft.** These were the other broken turns: "Can you list my bookings?" went to `FAQ`, and "Which massages do you offer?" to `CHECK_AVAILABILITY`.

The explorer lists every fixed, broken and still-wrong turn with the draft Laya saw.

## Gemma on voice notes

### Corpus

`app/finetune/audio_corpus.py` renders 20 Portuguese and 12 English sentences.

- **Content.** Bookings with all facts, date only, date and time, slot choices, approvals, cancellations, price questions, a late correction, a negation, an ambiguous "Na quinta que vem", and a long note over 30 seconds.
- **Variants.** Portuguese uses 11 variants: Brazilian voices Luciana, Eddy, Flo, Reed and Grandpa; Joana in European Portuguese; Luciana slow (130 wpm) and fast (250 wpm); and Luciana with pink noise at 20, 10 and 5 dB SNR. English uses Eddy, Flo and Eddy at 10 dB.
- **Size and baseline.** That gives 256 clips, plus the same 32 sentences typed as text as a no-audio baseline.

**Labels.** Every case is labelled on all five booking facts, with null when the sentence does not state one. A fact Gemma fills in that the speaker never said therefore counts as invented instead of being ignored.

**Word error rate.** It is reported after normalizing number words and digits ("vinte e cinco" = "25"). Without that, Gemma's habit of writing digits inflates raw WER from 22% to 31% in Portuguese.

### Results

| | Portuguese text | Portuguese audio | English text | English audio |
| --- | ---: | ---: | ---: | ---: |
| Cases | 20 | 220 | 12 | 36 |
| Word error rate (normalized) | — | 22.1% | — | 11.7% |
| Exact transcripts | — | 34.5% | — | 47.2% |
| Stated facts extracted correctly | 57.1% | 40.6% | 59.1% | 56.1% |
| Invented facts (share of unstated) | 11.1% | 7.1% | 10.5% | 12.3% |
| Reply kept in the customer's language | 100% | 99.1% | 91.7% | 91.7% |
| Invalid outputs (counted as missing every stated fact) | 0 | 7 (3.2%) | 0 | 0 |
| Median transcription time | — | 0.69 s | — | 0.84 s |

**Per Portuguese variant**

| Variant | Normalized WER | Stated facts right |
| --- | ---: | ---: |
| Luciana (clean, slow, fast) | 8–9% | 39–46% |
| Joana (pt-PT) | 8% | 36% |
| Luciana +20 dB noise | 12% | 57% |
| Luciana +10 dB noise | 21% | 54% |
| Luciana +5 dB noise | 44% | 46% |
| Eddy, Reed, Grandpa | 21–29% | 25–46% |
| Flo | 59% | 14% |

Transcription quality tracks voice and heavy noise more than speed. Fact extraction varies less than WER suggests, because most misses (slot choices, relative dates) happen even on clean transcripts. With Flo, "Quero agendar Shiatsu sessenta minutos com a Ana Costa amanhã" was transcribed as unrelated words.

**Per booking fact (Portuguese audio)**

| Fact | Stated | Extracted correctly | Invented when unstated |
| --- | ---: | ---: | ---: |
| service_name | 66 | 70% | 3% |
| professional_name | 22 | 73% | 19% |
| local_date | 132 | 29% | 16% |
| local_time | 66 | 38% | 0% |
| slot_index | 22 | 0% | 0% |

**What fails, in order of impact:**
1. **Slot choices are never extracted.** "A opção dois" returns no `slot_index` in text or audio, so a voice reply choosing a time cannot book.
2. **Relative dates are dropped.** "Amanhã às nove" and "depois de amanhã" often come back without a date.
3. **The professional and today's date are invented** from the context Gemma receives (one professional, today's date) when the customer did not say them.
4. **Seven Portuguese audio cases returned invalid output** in the clean run. The server rejected the reply at schema validation, four of them on the "date and time" sentence. The server logs only the error type, so the failing field is not known.

**Latency.** These timings come from one Apple M4 Pro with the Docker stack running, not from a production host.

- **Spaced calls.** A short text interpretation takes about 2 s when calls are at least 6 s apart.
- **Evaluation run.** In the sequential evaluation calls, interpretation took a median of 4.7 s for text and 4.0 s after audio (90th percentile 5.1 s). 2 of 32 text calls passed 8 s.
- **Bursts.** Identical back-to-back calls climbed to 10–12 s after three to five requests. Memory did not grow and no thermal warning was recorded.

The app gives each audio chunk 60 s, but the text interpretation that follows gets only 8 s (`GemmaUnderstanding(timeout_seconds=8)`). An earlier evaluation run with that 8 s timeout failed 31 of 32 text cases, each at exactly 8.00 s. That pattern fits a cascade: the client gives up, the single-threaded server keeps generating the abandoned reply, and every later request queues behind it. A burst of customer messages could do the same in the app; this has not been reproduced against the running workers.

The evaluation runner now has an evaluation-only `--gemma-timeout` flag, recorded in each receipt, so quality is measured without that latency budget. The 8 s run was discarded: its surviving cases were a biased sample of short sentences. Extraction quality here is therefore an upper bound for burst load.

## Limits

- **Synthetic, single-author data.** All routing data is synthetic and written by the same author as the labels. The test set differs in style, not in authorship.
- **Small test set.** 140 turns, so one turn is 0.7 points of accuracy, and some actions have only 12 test turns.
- **Speech is text-to-speech.** Real recordings are pending: [`evals/finetune/recording-script.md`](../evals/finetune/recording-script.md) lists the 20 Portuguese sentences to record into `evals/data/audio-real/`, and the notebook's last section scores them.
- **Not committed.** The synthetic clips (`evals/data/audio-study/`, about 43 MB) are git-ignored. Regenerate them with `python -m app.finetune.audio_corpus`.
- **Gemma was not fine-tuned.** Its extraction gaps (slot choices, relative dates) are prompt or training work for a later study.
- **Config C (RLCD loss) was not run.**

## Reproduce

```bash
uv sync --extra dev --extra finetune
python -m app.finetune.routing_data          # writes evals/finetune/routing-{train,dev,test}.jsonl
python -m app.finetune.audio_corpus          # renders evals/data/audio-study/*.wav (macOS `say` + ffmpeg)

# Gemma measurements need the local model server (see README); run nothing else on the GPU meanwhile.
export GEMMA_BASE_URL=http://127.0.0.1:8081 LAYA_BASE_URL=http://127.0.0.1:8081
R=2d74ac41a33d7da82f39f7d5720a04c68514a103
python -m app.evals.runner --dataset evals/data/audio-study-text.jsonl --understanding gemma \
  --routing deterministic --layer extraction --gemma-revision $R --gemma-timeout 60 \
  --output evals/finetune/results/gemma-text-extraction.json
python -m app.evals.runner --dataset evals/data/audio-study.jsonl --understanding gemma \
  --routing deterministic --layer extraction --gemma-revision $R --gemma-timeout 60 \
  --output evals/finetune/results/gemma-audio-extraction.json
python -m app.finetune.audio_transcripts

# Training, selection, test, calibration and figures (cached runs are reused)
jupyter nbconvert --to notebook --execute --inplace notebooks/fine-tuning.ipynb
python -m app.finetune.explorer
```

| Artifact | Value |
| --- | --- |
| Served Laya base | `aac6fef/laya-multilingual-mlx@f2b4faf51023039425946074e2cf1361d2db11d5` (upstream `convaiinnovations/laya-multilingual@052592a`) |
| Gemma bundle | LiteRT Gemma 4 E2B IT, revision `2d74ac41a33d7da82f39f7d5720a04c68514a103` |
| Training stack | `laya` 0.5.12 (PyTorch 2.16, MPS), `laya-mlx` 0.6.0 |
| Seed | 20261230 |
| Hardware | Apple M4 Pro, 24 GB |

Fine-tuned weights live under the git-ignored `.local-models/finetune-runs/` and are not published.
