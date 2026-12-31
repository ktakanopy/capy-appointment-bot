# General Service Scheduling Development Guidelines

Auto-generated from the general service scheduling MVP plan. Last updated: 2026-11-10

## Active Technologies

- Python 3.11+ with FastAPI, LangGraph, Pydantic v2, psycopg 3, Alembic, PostgreSQL, Redis, and RabbitMQ through aio-pika.
- Gemma text/audio understanding and Laya routing are required in the application; deterministic providers are explicit evaluation baselines.
- Gemma returns a plain-language interpreted message and booking facts without intent/action labels. Laya receives only `message` and draft `context`; it chooses the next action. See `docs/model-contracts.md`.
- Langfuse Python SDK for optional observability.
- Redis-backed LangGraph checkpoints for short-lived conversation state; PostgreSQL for business, schedule, and booking data.

## Project Structure

```text
app/
alembic/
tests/
evals/
docs/
```

## Commands

- `uv run python -m app.evals.runner --understanding deterministic --routing deterministic` runs the offline bilingual task corpus.
- `uv run --extra dev pytest -q` runs the general scheduling contract and unit suite.
- `docker compose run --rm api python -m app.cli` prints the local owner agenda.
- PostgreSQL transaction and full Compose walkthrough checks require a local database runtime.

## Code Style

- Python 3.11+; follow standard conventions and keep booking policy in deterministic application services.
- Keep contact details and pasted legacy booking tokens out of model input, checkpoints, logs, traces, and errors; document the limits of free-text redaction.
- Keep migrations in `alembic/`; update them when persistence contracts change.

## Recent Changes

- The massage studio demo uses one professional, a table of service durations, PostgreSQL availability, and Telegram customer ownership.
- Made Telegram the only customer channel with text/audio and a local owner CLI; historical WhatsApp, SMS, and Streamlit implementations are in Git history.
- The Telegram webhook commits inbox work before publishing identifier hints to one RabbitMQ queue. Five initial processors share PostgreSQL chat claims and direct recovery; one independent sender reads the outbox. The private agenda API reuses the same scheduling and booking services as the worker.
- Laya is required in the app and bypassable in evaluations. `docs/fine-tuning.md` records the Laya fine-tune (code in `app/finetune/`, notebook in `notebooks/`) and a Gemma voice-note benchmark; Gemma fine-tuning and real recordings remain follow-up work.

<!-- MANUAL ADDITIONS START -->
- Review and resolve outstanding `TODO` comments as follow-up work; keep them visible until handled.
<!-- MANUAL ADDITIONS END -->
