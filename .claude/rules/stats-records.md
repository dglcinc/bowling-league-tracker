---
paths:
  - "routes/reports.py"
  - "routes/records.py"
  - "templates/reports/**"
  - "templates/base.html"
  - "templates/home.html"
---

# Season stats pages, prizes, print batch, records and shared page behaviour

<!-- SPDX-License-Identifier: CC-BY-NC-4.0 -->
<!-- Copyright David Lewis -->

Loaded when a file under its `paths:` is read; `CLAUDE.md` says to read it first for any work on the season stats pages, the prizes page, records or the shared navigation script.

## Season stats routes (`reports_bp`, `/reports/season/<id>/...`)

| Endpoint | Path | Purpose |
|---|---|---|
| `wkly_alpha` | `alpha/<week>` | Alphabetical roster with YTD stats, printable landscape |
| `ytd_alpha` | `ytd-alpha/<week>` | YTD column set, sortable |
| `bowler_detail` | `bowler/<bowler_id>` | One bowler's season, week by week |
| `week_prizes` | `week/<week>/prizes` | Weekly prize winners, team standings, YTD leaders |
| `team_points` | `points` | First-half, second-half and full-year points, plus the weekly points grid |
| `print_batch` | `print-batch/<week>` | Combined print page |

1. `bowler_detail` shows a venue badge per season. Week rows carry `id="week-N"` anchors for deep links. The breadcrumb reads "Records" when `?back=records` is in the URL and "Bowler Directory" otherwise. A "Lifetime Award" button links to the lifetime certificate.
2. `week_prizes` shows four prize categories with ties. First-half, second-half and season points winners are highlighted yellow. `?min_games=N` and `?top10=` save to `league_settings` and redirect to the clean URL.
3. `build_week_prizes_context(season_id, week_num, min_games, top10)` in `routes/reports.py` builds the prizes page for the navbar route and for the weekly email PDF.
4. For a tournament week (`tournament_type` set), prize calculation is skipped. YTD leaders and high averages still show for every week.
5. `week_prizes.html` prints portrait (`@page { size: portrait }`).
6. High games and average leaders have no route of their own. `_build_high_games_leaders()` feeds the print batch.

## Print batch

- **Group 1** is 4 copies of Weekly Alpha, the physical hand-in score sheets.
- **Group 2** is the file copies: Prizes & Standings, Weekly Alpha, YTD Alpha, and High Games & Averages.
- `printGroup(n)` sets `print-group-N` on the body, and CSS hides the other group.

## Records (`records_bp`, registered under `/reports`)

| Endpoint | Path | Purpose |
|---|---|---|
| `records` | `/reports/records` | All-time leaderboards and season comparison |
| `bowler_dir` | `/reports/bowler_dir` | Alphabetical list of all bowlers with career highlights and season badges |
| `award_lifetime` | `/reports/records/lifetime/<bowler_id>` | Lifetime Achievement certificate; see `.claude/rules/payout-awards.md` |

- Records tabs: All-Time, By Season, Tournament Winners (by year), Most Improved, Fun Stats (lowest average, most games, most 200+ games, lowest individual games) and Ask (the stats assistant).
- `?venue=all|mountain_lakes_club|boonton_lanes` filters by venue. `?at=top|bottom|all` filters the All-Time tab. The URL hash keeps the tab state.
- The By Season tab has a single header row, which column-index sorting needs to match the `td` positions. Its labels are HG Scr, HG Hcp, HS Scr and HS Hcp.
- Score cells are invisible links (`text-decoration-none text-body`). Clicking a score opens `bowler_detail` for that season at the week's `#week-N` anchor. `get_bowler_stats()` returns the `ytd_high_*_week` fields the links need. These links pass `?back=records`.
- `records` and `bowler_dir` are cached for 600 s per query string. Every scoring POST and `tournament_placement` call `cache.clear()`.

## Sortable columns

Put `sortable-head` on the `<thead>` and `data-sort="num"` or `data-sort="text"` on each `<th>`. Add `data-sort-val` to a `<td>` when the display differs from the sort value (a medal emoji, a "3, 3, 3" games string, a score-plus-name cell). The script is in `templates/base.html`. It is applied to Weekly Alpha, YTD Alpha, Bowler Directory, Records (All-Time, By Season, Most Improved) and all three tables of Bowler Detail.

## Season selector script (`templates/base.html`)

- Admin routes use `/seasons/<id>` (plural). Entry routes use `/season/<id>` (singular); `week_list` is `/entry/season/<id>` with no trailing slash.
- `replaceSeasonInPath()` matches `(\/|$)` after the id, so it handles a trailing slash and an end of path. `onSeasonScopedPage` uses the same pattern.
- The Records and Bowler Directory pages set `isCrossSeasonPage=true` through a Jinja endpoint check, which suppresses the stored-season restore.
- A page reached with `?back=records` sets `arrivedFromRecords=true` and skips the localStorage update, so browsing historical records does not change the working season.

## Viewer access

`_VIEWER_DEFAULTS` in `app.py` lists the endpoints a viewer can open by default: the stats routes above except `print_batch`, `payout.payout_overview`, `records.records`, `records.bowler_dir`, `records.award_lifetime`, `entry.week_list`, `entry.week_entry`, `entry.banquet_entry`, `chat.index` and `chat.ask`. The `viewer_permissions` table holds the live values.

## Reference docs

| Doc | Covers |
|---|---|
| `README.md` | Public list of the stats pages |
| `docs/history.md` | Page changes by date |
