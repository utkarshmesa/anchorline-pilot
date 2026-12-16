# Kickoff prompt for Claude Code

Open Claude Code in this folder (`Term 2 Endterm`) and paste the prompt below.

---

You are building the Anchorline Capital news-driven paper-trading pilot (MESA Term 2 end-term).

Read these three files fully before doing anything:
1. `CLAUDE.md` – hard rules and how to work
2. `docs/superpowers/specs/2026-12-16-anchorline-pilot-design.md` – decisions, default settings, the stress-test table
3. `docs/superpowers/plans/2026-12-16-anchorline-pilot.md` – 12 tasks with interfaces and tests

Then:
- Use superpowers:executing-plans and implement the plan task by task, in order, with superpowers:test-driven-development for every task. Commit after each task.
- Initialise a git repo here first if there isn't one, with a `.gitignore` that covers `.env`.
- Keep it the simplest version: one FastAPI app on Vercel Hobby (a `/api/tick` endpoint called every 5 minutes by cron-job.org, with a GitHub Actions backup, plus the read-only dashboard) and one Postgres database. Don't add services, frameworks or features the plan doesn't ask for. If you think something is missing, ask me instead of building it.
- Never touch a live trading account. Paper only. Never print or commit secrets: ask me to put keys into `.env` myself.
- Hosting is decided: Vercel Hobby + cron-job.org + a GitHub Actions backup caller (all free). Do Task 1's deploy smoke early so hosting problems show up first.
- Stop and ask me before: creating accounts or connecting services (I will do the clicking), anything that costs money, sending any email to squad_1, or placing the first paper order.
- After each task, give me a 2-line status: what passed, and what's next.

Time matters: the system has to be deployed and running on its own before a US market open (about 20:00 IST). If you see the plan won't finish in time, tell me early, so we can decide together what to cut.

Start by confirming you've read the three files, list any contradiction you find between them, then begin Task 1.
