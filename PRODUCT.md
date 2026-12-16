# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
- **Primary: MESA graders on a laptop.** Instructors open the public link once or twice to judge the Term 2 end-term project. The first screen decides their impression: they need to see at once what the pilot is, that it is running, and that it keeps its rules.
- **Karthik (operator).** Checks trades, ideas not traded, conditions and emails during US market hours.
- **Mr Anand (sponsor).** Wants a one-glance summary: value, return, rules held.
- **14 families.** Each owns an equal 1/14 share and opens their own page, often from the daily report email.

## Product Purpose
Anchorline Capital is a one-week news-driven **paper-trading** pilot (Mon 14 – Mon 21 Dec 2026). Each five-minute check reads market news, has an LLM judge it, and lets code (never the LLM) buy long-only positions with a stored news link and sell them within three trading days. The dashboard shows what happened and proves the rules held. Success: 20 completed trades, no rule broken, a clear record of why each buy happened.

## Positioning
Every buy is traceable to one news item and one written reason, every position has a visible sell-by time, and the rules are checked on every tick and shown as Held or Broken. A generic portfolio dashboard shows balances; this one shows reasons and limits.

## Operating Context
- Served by FastAPI + Jinja on Vercel Hobby; no JavaScript framework; charts are SVG drawn on the server (`app/charts.py`).
- Data refreshes every five minutes from cron-job.org (plus a GitHub Actions backup); pages are read-only.
- Times shown in ET (market) and IST (team).
- A daily HTML report email goes to the sponsor inbox.

## Capabilities and Constraints
- Routes: `/` overview, `/karthik` trades and ideas, `/family/{1-14}`, `/summary`, `/health`.
- Paper money only; long only; no margin; position cap and hold limit come from versioned settings changed only by email from one address.
- Tests assert certain strings ("All rules held.", "7.14%", news URLs, "14 Dec – 21 Dec").
- Keep it simple: no JS framework, no extra service.

## Brand Commitments
- The name **Anchorline** stays. Mark, colours and type are open.

## Evidence on Hand
- Real live data in Neon (ideas judged, equity points, emails, costs). Demo data for local screenshots comes from a local-only seed script.
- No testimonials, customers or performance claims exist; none may be invented. Everything is paper money and must say so.

## Product Principles
1. Show the reason next to every number: a trade without its news link and why is incomplete.
2. Rules are first-class: Held/Broken is always visible, never buried.
3. Honest about scale: paper money, one week, small numbers; nothing dressed up as a real fund.
4. Readable in five seconds by someone who has never seen it.
