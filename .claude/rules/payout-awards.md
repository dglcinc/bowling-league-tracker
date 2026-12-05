---
paths:
  - "routes/payout.py"
  - "templates/payout/**"
  - "docs/payout-implementation-plan.md"
---

# Payout, award certificates and the lifetime award

<!-- SPDX-License-Identifier: CC-BY-NC-4.0 -->
<!-- Copyright David Lewis -->

Loaded when a file under its `paths:` is read; `CLAUDE.md` says to read it first for any work on the payout calculation or on the print CSS of the payout summary and the certificates.

## Routes (`payout_bp`, `/payout/season/<id>`)

| Endpoint | Path | Purpose |
|---|---|---|
| `payout_overview` | `/` | YTD prize counts per bowler, weekly prize history, Most Improved |
| `payout_config` | `/config` | Admin form for `PayoutConfig` |
| `payout_summary` | `/summary` | Totals sheet: individual payouts, team payouts, currency breakdown |
| `award_page` | `/award/all`, `/award/bowler/<id>`, `/award/team/<id>` | Printable award certificates |

## Calculation (`_calculate_payout`)

`PayoutConfig` has one row per season: total available, tournament, weekly and YTD rates, trophy cost, team percentage splits and `high_avg_prize_1/2/3`. The waterfall runs tournament prizes, weekly wins, YTD prizes, the trophy deduction, then the team remainder by place percentage.

1. **Tournament prizes for rostered bowlers.** Each rostered tournament winner's prize is folded into his `ind_map` entry, so the certificate, the per-bowler total and the bill breakdown include it. `individual_total` is captured before this fold, and the "Less: Tournament Awards" waterfall line covers the tournament money once. Guests (no `bowler` record) stay only in `tournament_items`.
2. **Tournament labels** in the summary and on the certificate come from `season.tournament_labels` (for example "Harry E. Russell Championship").
3. **`grand_total`** in the summary is `sum(agg[d]*d)`, so it ties to the displayed bills whatever the cents in team awards.
4. **Whole-dollar team payouts.** `_split_whole_dollars(total, pcts)` is the one allocator. It splits the remainder into the 3 award pools and each pool into places. It returns ints that sum to `int(round(total))`. Leftover dollars from rounding go to lower-index (higher-ranked) positions first. `tt['total']` is an int, and templates render team totals as `{{ tt.total | int }}`.
5. **High Average prize.** `PayoutConfig.high_avg_prize_1/2/3` (defaults 125, 100, 75, matching the tournament amounts) pay the top three season averages. Eligibility is `build_leaders_list(season_id, final_week, min_games)` with `min_games` from `LeagueSettings.prizes_min_games` (fallback 9), the same filter the weekly prizes page uses. `avg_rows` arrives sorted by `(-average, last_name)`, so the top three are `avg_rows[:3]`. Section 4c folds each prize into the winner's `ind_map` entry after `individual_total` is captured, and exposes `high_avg_total` as its own waterfall line ("Less: High Average Awards") subtracted from the team remainder. The config page has a "High Average Prize" section and the summary a "High Average Awards" table. On the certificate these prizes render through the `{% else %}{{ item.label }}` fallback.

## Payout summary print CSS (`summary.html`)

- The bank inventory `<tfoot>` has three rows: a repeated denomination label row (`.denom-foot`), "Bills to withdraw" (counts per denomination and a grand total) and "Value of bills" (count × face value, summing to the grand total).
- Print CSS wraps each bowler in its own `<tbody>` so rowspan blocks do not split.
- Chrome repeats `thead` and `tfoot` across pages only when the table is in normal block flow, so the print CSS forces `.row` and `.col-*` to `display:block`.
- Print is tuned to 7pt text, `0 3px` padding and a `0.35in` margin, landscape.
- **Safari never repeats `<thead>` or `<tfoot>` across printed pages**, and no CSS changes that. The Currency Breakdown is therefore wrapped in `.currency-section` with `page-break-before:always`. A payee list of 25 to 40 rows fits on one fresh landscape page, so the header and the denomination footer hold in every browser. A season with more than about 50 payees would overflow. Do not add header-group CSS to solve this; it cannot work in Safari.

## Award certificate (`award_page.html`)

The certificate has a guilloche SVG border, Playfair Display and Lato fonts, and navy and gold colours. The page does not load Bootstrap; define any Bootstrap utility class it needs (for example `fw-bold`) in the page's own `<style>` block.

**Two pages per recipient.** Page 1 is the certificate front: the award list with no dollar amounts and no total. Page 2 is a compact "money insert" (name, awards, amounts and total, about 8.5pt, in the top third) that lands on the back under duplex printing, so the cash folds inside. Each recipient emits exactly two full-sheet pages. Keep that count even when adding sections, or duplex front and back pairing breaks.

**Prize text** renders through the `prize_label()` and `prize_detail()` Jinja macros, shared by the front list and the money insert. Edit the macro.

**Long lists.** `.prize-table` gets the `compact` class at 9 or more prizes (9pt, 3pt padding) and `compact-xl` at 14 or more (8pt, 2pt padding). Short lists are untouched.

**Print pagination. Keep every part of this recipe:**

1. `.certificate-wrap` is `display:flex` on screen for centring. `@media print` forces it to `display:block`, because break properties are ignored on flex items.
2. `.certificate` and `.money-page` are each exactly 8.5 × 11 in with `overflow:hidden`, `break-inside:avoid` and, in print, **`page-break-after:auto` / `break-after:auto`**. Pages break by the natural flow of consecutive one-sheet boxes.
3. Do not add a forced `page-break-after` in print. A full-page box plus a forced break makes the engine emit a blank page after every box. The Cmd-P preview then shows twice the pages (certificate, blank, money, blank), while the printer and PDF paths drop trailing blanks and hide the fault.
4. The screen rules for `.certificate` and `.money-page` still say `page-break-after:always`. The print override to `auto` is the one that matters; keep it.
5. In print, `.certificate-wrap` has `height: 11in; overflow: hidden; padding: 0 !important`. Safari does not reliably zero the screen rule `padding: 24px 0` in its print pass; the wrapper then measures 11.67 in and spills a blank sliver onto a second page. The hard cap holds the wrapper to one page.
6. `@page` is `size: letter; margin: 0`. Do not set a non-zero `@page` margin: in Safari the preview looks correct and the printer outputs blank pages.

**Money insert columns.** `.money-list` is an explicit `display:flex` of two `.money-col` divs, with `rec.prizes` halved in Jinja (`_half = (n+1)//2`; the left column gets the extra). Do not use CSS `column-count` here. Chrome's print path collapses multicol to one column when the children are `display:flex` rows in a paged context, and the rule stays in the source looking correct.

## Lifetime Achievement certificate

`award_lifetime` (`/reports/records/lifetime/<bowler_id>`, in `routes/records.py`) prints a **Lifetime Achievement ("so far")** certificate for any bowler with regular play. A "Lifetime Award" button on `bowler_detail` opens it. The endpoint is in `_VIEWER_DEFAULTS`, so viewers can open it.

- It reuses `payout/award_page.html` with `lifetime={'subtitle','span'}` and `season=None`. The template guards every `season.*` use behind `{% if not lifetime %}` or `{% if lifetime %}` and omits the page-2 money insert, so this certificate is a single page.
- Content comes from `get_lifetime_achievements(bowler_id)` in `calculations.py`: career bests (with the list of seasons for a tie), weekly-prize totals with a per-category split, tournament titles grouped by label, 2nd and 3rd place counts, and longevity across venues.
- `bowlers.career_notes` adds manual rows, which appear first.
- Nothing personal is hardcoded. The name renders from the DB at request time.
- The cross-season weekly-prize scan is cached with `cache.set/get` under `lifetime:<id>` for 900 s. The `cache.clear()` in every scoring POST also drops it.

## Reference docs

| Doc | Covers |
|---|---|
| `docs/payout-implementation-plan.md` | Original payout design: pages, data model, waterfall, layouts |
| `docs/history.md` | The certificate print fixes of 2026-05-16 and what each attempt showed |
