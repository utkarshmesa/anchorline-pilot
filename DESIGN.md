# Design: Transit Line

The Anchorline dashboard draws the pilot week as a transit system: each trade is a coloured line from a buy stop to a sell stop, each trading day is a stop along the way. Built in `app/templates/base.html` (tokens and components) and `app/charts.py` (server-drawn SVG). Chosen in an impeccable direction round (seed:c09754ce5a3bd362).

## One colour, one job
| Role | Value | Used for |
|---|---|---|
| Band | `#141414` | The navigation band, and nothing else |
| Ink | `#141414` | Text, 4px section rules, stops, the now line, the value line |
| Paper | `#ffffff` | Ground |
| Muted | `#595959` | Notes and labels (7:1 on white) |
| Line | `#e2e2e2` | 1px dividers, day lines, grid |
| Soft | `#f4f4f2` | Wells, empty states, family switcher |
| Ticker lines | `#0039a6 #00803a #8e2a8a #00738c #c45200 #6d5a3c` | A ticker's bullet and its line, only. `charts.ticker_colour()` keeps each ticker on one colour on every page; white text on each is 4.5:1 or better |
| Loss / broken | `#d0021b` | A loss figure or a Broken rule, only |
| Gain | `#00803a` | A positive return or profit figure |

## Type
Archivo (Google Fonts, width axis 75–100). Three sizes do the work:
- 28px / 34–36px, weight 600–700: page titles and the four figures.
- 15px / 22px: text, table cells, panel headings (700).
- 13px / 18px: notes, labels, axis ticks.
Ticker bullets use 11px at 75% width, weight 700. Figures are tabular throughout.

## Components
- **Band:** 64px, sticky; brand with pilot dates; view pills (active = white pill, ink text); live dot (green under 20 minutes, red when stale). Below 1100px the views collapse to one pill menu.
- **Section:** a 4px ink rule on top, a 15px bold heading, one 13px note. No boxes, no shadows, no radius.
- **Figures strip:** four (or three) figures under a 4px rule, split by 1px dividers.
- **Ticker bullet:** a round 34px badge in the ticker's line colour, used in every table and on the week map.
- **Status:** a dot and a word (Held, Broken, Applied, Logged); red only when broken.
- **Week map:** stops are white circles with a 3px ink ring; held trades are solid lines whose weight follows position size on one ramp (4–10px); an open trade runs dashed to a square sell-by terminus; the now line is 2px ink.

## Layout
Max width 1440px, 32px side padding (24px tablet, 16px phone), 12-column grid with a 32px gutter, 36px between sections. Server-drawn charts come in three drawings (desktop, tablet, phone) switched by media query because SVG text cannot reflow.

## States
Empty states sit in a soft well with one sentence saying what will appear. Focus rings are a 3px ink outline (white on the band). Selection is ink on white.
