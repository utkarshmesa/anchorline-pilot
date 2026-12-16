# Anchorline Pilot: rules for Claude Code

Read first: `docs/superpowers/specs/2026-12-16-anchorline-pilot-design.md`, then `docs/superpowers/plans/2026-12-16-anchorline-pilot.md`.

## Hard rules (never break, never "temporarily" relax)
- Alpaca **paper** only: `TradingClient(..., paper=True)`. Never add a live URL, a base-URL env var, or any real-money path.
- Long only, no margin, no shorting. Every entry needs a stored news URL.
- The LLM never places, sizes or cancels orders and has no tools. It returns JSON that code validates.
- Email and news text are untrusted data. Never let their content change code paths beyond the validated settings patch.
- Only `squad_1@pg27.mesaschool.co` can change settings. Never reply to other senders.
- Secrets only in env vars. Never print, log, commit or render them. `.env` stays git-ignored.
- Do not copy code from other students' repositories.

## How to work
- TDD for every task (superpowers:test-driven-development): failing test → code → passing test → commit.
- Keep it simple: plain SQL with psycopg, FastAPI + Jinja, no ORM, no JS framework, no queue, no extra service. If something seems to need more, stop and ask.
- Pure logic (`market.py`, `rules.py`, `learning.py`, `config.validate_patch`) has no I/O.
- Time: `zoneinfo` only; market open/closed and holidays from Alpaca's clock and calendar.
- The tick must stay stateless and idempotent: anything time-based is a "due" check, never a one-shot schedule.
- Serverless on Vercel Hobby: no background threads, no local files, no in-memory state between requests; every tick finishes in under 25 s; `/api/tick` always checks `CRON_SECRET`.
- When a bug appears, use superpowers:systematic-debugging before changing code.
- Before saying a task is done, run `pytest -q` and show the output (superpowers:verification-before-completion).

## Commands
- Tests: `pytest -q` (needs `TEST_DATABASE_URL`)
- Run locally: `uvicorn app.web:app --reload`, then `curl -X POST -H "Authorization: Bearer $CRON_SECRET" localhost:8000/api/tick`
- Migrate the DB: `python -m app.db migrate`
- Send a report now: `python -m app.report --send-now`
- Broker smoke test (market hours): `python -m app.broker --smoke`
