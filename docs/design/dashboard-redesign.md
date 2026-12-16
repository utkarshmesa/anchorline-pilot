# Dashboard redesign plan

Method: `design-taste-frontend`, app-screen run (the same skill glowleaf used). Style dealt:
**framed-sheet**, seed 1181450336 (`.taste-skill/direction.json`).

## What is wrong now (inspector + screenshots, 16 Dec)
- Every page fails `micro-label`: tiny uppercase tracked labels on the KPI tiles and section heads.
- A dark navy top bar over a light page: the template's shell, not this product's.
- Four identical KPI tiles; the biggest thing on every page is a $100,000.00 that never answers a question.
- No finding: the page never says what happened (14 ideas checked, none bought, and why).
- Tables with grey header bands and uppercase headers; numbers sit in a 1100px column with 300px voids.
- The summary page is 60% empty; the family page and home page repeat the same four tiles.
- Nothing to do: Karthik's one job (send a change by email) has no control.

## Inventory (data and jobs)
- Objects: trades (ticker, qty, entry, exit, P&L, opened, sells-by, exit reason), ideas (ticker, score, decision
  and reason, news headline + URL, source), equity snapshots every 5 min (equity, cash, positions), condition
  versions (settings, standing note, from which email), emails (sender, subject, action), cost per IST day, source trust.
- Magnitudes: $100,000 start; 0–20 completed trades; ~6 positions of ~$8,000 (cap 10%); hold ≤ 3 trading days;
  pilot Mon 14 – Fri 18 Dec; LLM cost cents per day.
- People: Karthik (operator, several looks a day, desktop), 14 families (a glance, often phone), Mr Anand (a glance).
- Jobs: Karthik checks what was bought and why, and emails a change of conditions; families see their share;
  Mr Anand checks return and that the rules held.

## Screens: one question each
| Route | h1 | The one question | Biggest thing |
| --- | --- | --- | --- |
| `/` | Pilot overview | How is the pilot doing right now? | Value + return, then the pilot week |
| `/karthik` | Trades and ideas | What did it buy, why, and when does it sell? | Open positions on the pilot week |
| `/family/{id}` | Family N | What is our share worth today? | Share value vs start |
| `/summary` | Pilot summary | Is it within its rules, and what has it returned? | Return + rules check |

Each page opens with a **finding line** computed from the data, e.g. "No buys yet: 14 ideas checked; 10 were
neutral and the system only buys on positive news." or "3 open positions worth $24,180; ACME sells by Thu 15:30 ET."

## Face and signature
- **Face:** the frame tinted a low-chroma sea grey (`#f1f5f5`) from the name *Anchorline*; the dealt teal
  `#1b6c80` is the one data hue (today's positions, the equity line). IBM Plex Sans; Plex Mono only for tickers.
- **Mark:** a small anchor line drawn in SVG in the teal, beside "Anchorline" and the scope "Paper pilot · 14–18 Dec".
- **Signature element: the pilot week.** Five trading days across (Mon–Fri, 09:30–16:00 ET each), one row per
  trade: a bar from the buy to the sale (or to its sell-by time, dashed), the ticker in the left lane, P&L at the
  bar's end, a 1px "now" line in teal. It shows the 3-day rule at a glance. Empty: the axis drawn and one sentence.

## Shell (framed-sheet)
Tinted L-frame: 228px sidebar + 48px top bar, no rule between; white sheet inset 8px right/bottom, radius 16,
1px #e8eaec edge, no shadow. Sidebar: mark + scope, then Overview / Trades and ideas / Families / Summary, grey
pill on the active item, freshness stamp and "Paper money · not advice" at the bottom. Top bar: breadcrumb left,
"Last check 21:16 IST · 10:46 ET" right; on `/karthik` the one primary action "Email a change" (mailto to the
pilot inbox). Phone: frame goes, 48px bar with menu sheet.

## Blocks per screen
- **Overview:** divided KPI strip (Value lead 28px, Return since 14 Dec, Cash, Completed trades n of 20) ·
  equity line (8 cols, $100k dashed reference, round ticks) + rules check (4 cols) · the pilot week (12) ·
  latest ideas, 6 rows + "View all".
- **Trades and ideas:** pilot week · open/closed trades table (reason + news link on line 2) · ideas not traded
  (12 rows, reason counts on top) · conditions in force (key-value well + standing note + versions) · emails ·
  cost per day + source trust side by side.
- **Family:** KPI strip (Value now lead, At start, Profit/loss) · equity line in the family's dollars · their
  share of each holding.
- **Summary:** KPI strip · rules check (three rules, each with a Held/Broken pill and the measured value) ·
  equity line · best and worst completed trade.

## Rules kept
No gradients, shadows at rest, tinted icon squares, sparklines, zebra rows, header bands, uppercase labels,
emoji. Right-aligned tabular figures; zeros printed, missing as "–". One gutter (24px). No JS: charts are
server-rendered SVG from a pure `app/charts.py` (tested). Existing routes, data and tests keep working.

## Check
`lint.mjs --app`, `inspect.mjs --app` at 1440/768/390 on all four routes against seeded data, 0 FAIL, three
look-and-fix rounds, then deploy.
