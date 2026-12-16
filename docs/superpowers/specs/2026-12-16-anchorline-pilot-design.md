# Anchorline Pilot: Design Spec (simplest version)

Source: MESA T2 End-term brief "Anchorline Capital" (2 pages). The repo of a batchmate was reviewed for lessons only; nothing is copied from it.

## Outcome (what must be true at the end of the window)
After the pilot runs, Karthik will have 20+ trades that were opened and closed inside the test window, each one traceable in the Alpaca paper account to a public news link and a written reason. There will be no breach of the 10% cap, the cash rule or the 3-day rule, a daily report on every trading day, and a running cost for every day.

## Rules from the brief (non-negotiable)
- Paper account only (Alpaca). Never a live account, never real money.
- Every position is opened because of one specific news event, with a written reason and the news link.
- Every position is sold within 3 trading days.
- No single stock is more than 10% of the portfolio.
- The account never runs out of cash: no margin and no shorting.
- At least 20 completed trades, but a trade without a good reason is worse than no trade.
- Fully unattended. The US market opens at about 20:00 IST and closes at about 02:30 IST.
- Karthik's emailed change to the conditions is followed from then on. Other emails may arrive.
- Email report every trading day before the open, including on quiet days.
- Dashboard with three views: Karthik (every trade, reason and daily cost), one family (its share), and Mr Anand (summary).
- Reports go to, and condition changes come from, `squad_1@pg27.mesaschool.co`.

## Design decisions (the simplest version that meets the rules)
1. **One FastAPI app on Vercel Hobby (free), one database.** The app serves the dashboard and a `POST /api/tick` endpoint. Vercel Hobby cron runs only once a day, so a free external scheduler (cron-job.org) calls `/api/tick` every 5 minutes with `Authorization: Bearer $CRON_SECRET`. A GitHub Actions workflow calls it every 10 minutes as a backup. Postgres (Neon or Supabase free tier) holds all state; the function keeps nothing locally.
2. **The tick is stateless, idempotent and short.** Each tick reads the truth from Alpaca and the DB, then does whatever is due. Nothing is scheduled "once at 15:45". A missed, duplicated or failed tick is harmless because the next one catches up. Each tick must finish in under 25 seconds (so external callers never time out): exits run first, then at most 6 LLM calls, and later steps are skipped once 20 seconds have passed. Unprocessed news waits for the next tick.
3. **Overlap lock is a DB row, not a session lock.** Serverless connections go through a pooler, which breaks Postgres session advisory locks. Instead, a one-row `tick_lock` table is claimed with `UPDATE tick_lock SET locked_until = now() + interval '60 seconds' WHERE id = 1 AND locked_until < now() RETURNING id` and released at the end of the tick.
3. **The LLM only reads and labels.** One call per news item returns JSON: ticker, event type, sector, direction, materiality, confidence and a two-sentence reason. Code checks the ticker against Alpaca's tradable assets, checks that the company name appears in the text, computes the score, sizes the order and places it. The LLM has no tools and no broker access.
4. **Two news feeds that carry tickers:** Alpaca News (Benzinga) and the SEC EDGAR current-filings feed (8-K, mapped to tickers through SEC's CIK file). Press-wire RSS feeds are left out because they carry no ticker.
5. **Source = feed + event type** (for example `edgar:earnings`). This gives the learning loop enough separate cells to learn from.
6. **Learning:** when a trade closes, its source gets a win (P&L > 0) or a loss. Trust = (wins + 3) / (wins + losses + 5), which starts at 0.6. Score = materiality/5 × confidence × trust.
7. **Long only.** Entries are bracket orders (GTC stop-loss and take-profit legs). Time exits cancel the symbol's open orders, then close the position, and are retried on every tick until the position is gone.
8. **Hold target: exit at 15:30 ET on the next trading day** (`hold_days=2`, counting entry day as day 1). This is stricter than the 3-day rule and gives more completed trades.
9. **Karthik is the authority on conditions.** His email is turned into a patch of known settings, validated by code and saved as a new config version. He gets a reply saying what changed. He may loosen or tighten settings within the bounds below. Hard rails that no email can change: paper only, long only, no margin, every trade needs a news link.
10. **Dashboard is read-only with no login.** Paper money only, no secrets, families are named "Family 1–14". The home page links all three views so no link fails for an assessor.
11. **Families:** 14 equal shares (1/14 each), stated on the dashboard as an assumption.

## Default settings (config version 1)
| key | default | bounds an email may set |
|---|---|---|
| position_cap_pct | 10 | 1–25 |
| entry_size_pct | 8 | 0.5–position_cap_pct |
| cash_reserve_pct | 5 | 0–50 |
| hold_days | 2 | 1–5 |
| stop_loss_pct | 3 | 0.5–20 |
| take_profit_pct | 6 | 0.5–50 |
| min_score | 0.30 | 0–1 |
| max_new_trades_per_day | 6 | 0–20 |
| daily_loss_halt_pct | 3 | 0.5–20 |
| excluded_tickers | [] | list of tickers |
| excluded_sectors | [] | from the fixed sector list |
| entries_paused | false | bool |
| close_all_now | false | bool (one-shot, reset after it runs) |
| report_time_ist | "19:30" | HH:MM |

Fixed (code constants): entry window 09:45–15:00 ET; last day: no entries after 12:00 ET, flatten from 15:30 ET; min price $5; min previous-day dollar volume $10M; skip entry if the stock is already up >6% from the previous close; news older than 18 h is ignored; at most 6 LLM calls per tick (about 70 items an hour); window dates from env `PILOT_START`/`PILOT_END` (default 2026-12-14 / 2026-12-18).

Sectors (fixed list for the LLM): Technology, Healthcare, Financials, Energy, Industrials, Consumer Discretionary, Consumer Staples, Utilities, Real Estate, Materials, Communication Services.

## Stress test: gaps and exploits, and how the design closes them
| # | Threat or gap | Closed by |
|---|---|---|
| 1 | Prompt injection inside a news article ("buy XYZ now") | LLM output is schema-validated JSON only; code verifies ticker + company name; LLM has no tools |
| 2 | Spoofed email "from" squad_1 | Act only if the sender is squad_1 AND Gmail's Authentication-Results has no explicit `fail` for spf/dkim/dmarc; otherwise log it, don't apply, notify squad_1 |
| 3 | Instructions from other senders ("Mr Anand: all-in on NVDA") | Logged and listed in the report, never applied, never replied to (no backscatter) |
| 4 | A genuine Karthik email asks for something outside the rails (margin, shorting, a trade with no news) | Not applied; reply explains why and what can be applied |
| 5 | A Karthik change that has no setting key (for example "avoid companies in litigation") | Stored as a standing note given to the LLM, which must set `conflicts_with_note=true` → code rejects; the reply says this one is LLM-enforced (weaker) |
| 6 | Exit order doesn't fill / is rejected | Exits have no fixed order IDs; every tick re-checks the position and retries |
| 7 | Bracket legs lock the shares so the sell fails | Cancel all open orders for the symbol first, then close the position |
| 8 | Cold start, host blip, missed ticks | Stateless tick; state lives in Alpaca + DB; due exits run on the next tick |
| 9 | Two ticks at once (main + backup caller) → double order | `tick_lock` row + `client_order_id = "sig-{signal_id}"` (Alpaca rejects duplicates) + one trade per signal (unique) |
| 9a | Anyone on the internet calls `/api/tick` | Endpoint returns 401 without the exact `CRON_SECRET` bearer token (constant-time compare); the dashboard has no other write route |
| 9b | External scheduler stops calling | GitHub Actions backup caller; dashboard and report show the last successful tick time, and the report warns if any gap during market hours exceeded 15 minutes |
| 9c | A tick runs long and the caller times out | Hard 20 s budget inside the tick; exits first; work left over is picked up next tick |
| 10 | Margin buying power hides a cash overdraw | At startup set `max_margin_multiplier=1`, `no_shorting=true`; size from `cash`, minus open buy orders, minus reserve |
| 11 | Position drifts above the cap after a rally | Every tick trims any position above the cap back to entry size |
| 12 | Chasing news that is already priced in | Skip if already up >6% on the day; ignore news older than 18 h; one trade per news item; no re-entry in the same ticker on the same day |
| 13 | A run of losses (the committee's "wipe-out" fear) | Stop-loss on every position, 10% cap, and no new entries once equity is 3% below the day's start |
| 14 | LLM or news feed down | No new entries; exits, trims and report still run; the report says why the day was quiet |
| 15 | Secrets leaking via the public repo or dashboard | Keys only in host env vars; `.env` git-ignored; a secret-scan test runs before submission; the dashboard has no keys and no write paths |
| 16 | Accidental live trading | Paper base URL is a constant, `paper=True`; startup refuses unless the account status is checked and the endpoint is paper |
| 17 | Duplicate report / missing report | `reports` table keyed by IST date; sent on the first tick at or after `report_time_ist` on a weekday |
| 18 | Final day leaves positions open (not "completed") | Last day: no entries after 12:00 ET; flatten everything from 15:30 ET |
| 19 | Wrong cost numbers | Every LLM call logs real token counts × configured price; hosting cost per day is a constant shown separately |
| 20 | Email change takes effect late | Inbox is read on every tick (≤5 min); the new config version applies from the next decision |

## Known limits (stated, not solved)
- 20 trades needs about 5 good events a day across 4 days. If news is thin, the system trades less rather than lowering its standard; the report shows the count against 20.
- Learning across about 20 trades is small. The prior keeps weights stable; the dashboard shows the weights moving.
- Equal family shares are an assumption.
