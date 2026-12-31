# Real voice-note recording script

The synthetic audio study uses macOS text-to-speech. These recordings add real Portuguese speech to the Gemma audio evaluation. Record in your own voice, the way you would send a Telegram voice note.

## How to record

- Use your phone or laptop microphone. Record a normal environment and also a few with background sound, such as a TV, street or kitchen.
- Speak naturally. Hesitations such as "é…" or "hmm" are welcome; keep the requested words.
- Save each clip as `evals/data/audio-real/<id>.<ext>`, for example `pt-book-full.m4a`. Any format `ffmpeg` reads works; the study converts it to 16 kHz mono WAV.
- Today is assumed to be **Wednesday, 11 November 2026** when the clips are scored, so "amanhã" means 12 November.
- Do not mention real names, phone numbers, addresses or other personal details.

## Sentences

| ID | Say this |
| --- | --- |
| `pt-book-full` | Quero agendar Shiatsu sessenta minutos com a Ana Costa amanhã. |
| `pt-date-only` | Tem horário de liberação miofascial no dia vinte de novembro? |
| `pt-date-time` | Quero marcar Shiatsu trinta minutos para o dia quinze de dezembro às três da tarde. |
| `pt-slot-two` | A opção dois, por favor. |
| `pt-approve` | Sim, pode agendar. |
| `pt-decline` | Não, não agende esse horário. |
| `pt-reschedule` | Preciso remarcar minha sessão para sexta-feira, dia vinte, às dez e meia. |
| `pt-cancel` | Cancela meu horário de amanhã, por favor. |
| `pt-price` | Quanto custa o Shiatsu de sessenta minutos? |
| `pt-late-correction` | Quero marcar para o dia dezoito, não, desculpa, para o dia dezenove de novembro. |
| `pt-negation` | Não quero cancelar, quero mudar para o dia vinte e cinco às quatro da tarde. |
| `pt-uncertain` | Talvez eu precise cancelar, ainda não sei. |
| `pt-lookup` | Qual é o meu próximo agendamento? |
| `pt-morning` | Tem alguma coisa livre de manhã no dia vinte e dois? |
| `pt-confirm` | Quero confirmar minha sessão de amanhã às nove. |
| `pt-slot-three` | Pode ser a terceira opção. |
| `pt-full-afternoon` | Marca um shiatsu de trinta minutos com a Ana Costa no dia três de dezembro às duas e meia da tarde. |
| `pt-long-note` | A voice note of 40–60 seconds: talk freely about your week first, then ask for "uma liberação miofascial de sessenta minutos no dia vinte e sete de novembro, de preferência às cinco da tarde". |
| `pt-ambiguous-date` | Na quinta que vem tem horário? |
| `pt-day-after` | Eu queria ver horários para depois de amanhã. |

For `pt-long-note`, the transcript is not scored word by word. The booking facts are still scored.

After recording, ask Claude to run the real-audio section of `notebooks/fine-tuning.ipynb`.
