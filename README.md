# Anchorline news-driven paper-trading pilot

Alpaca **paper** account only. One FastAPI app on Vercel Hobby, one Neon Postgres database (pooled URL).
`POST /api/tick` runs one stateless cycle; cron-job.org calls it every 5 min, GitHub Actions every 10 min as backup.

Setup:
1. `python -m venv .venv && .venv/Scripts/pip install -e .[dev]`
2. Copy `.env.example` to `.env` and fill it in (never commit `.env`).
3. `python -m app.db migrate`
4. Tests: `docker run -d -p 54329:5432 -e POSTGRES_PASSWORD=test -e POSTGRES_DB=anchorline_test postgres:16-alpine`, then `pytest -q`
5. Run locally: `uvicorn app.web:app --reload`
6. Tick: `curl -X POST -H "Authorization: Bearer $CRON_SECRET" localhost:8000/api/tick`

Design: `docs/superpowers/specs/`. Plan: `docs/superpowers/plans/`.
