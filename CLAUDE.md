# Bowling League Tracker — Project Context

**Licensing:** code and templates are PolyForm Noncommercial 1.0.0 (`LICENSE`), `docs/` CC BY-NC 4.0 (`LICENSE-DOCS`). New files start with an `SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0` line and `Copyright David Lewis` in their comment syntax (a `{# ... #}` comment above `{% extends %}` in templates).

## Overview

**Mountain Lakes Men's Bowling League** season tracker. The existing source of truth is an Excel workbook — analyzed but not committed (contains personal info). This project replaces it with a proper web application.

Season: 22 regular weeks + 4 post-season tournament weeks = 26 total. Currently in season 2025-2026.
Teams: 4. Bowlers: ~65 total (mix of active and inactive).

**Important:** Never put player names, team names (which are player surnames), or any other personal information in the repository, code, comments, or documentation.

## Repo / Branch State (as of 2026-12-14)

- GitHub: `dglcinc/bowling-league-tracker` (private)
- Local clone: `~/github/bowling-league-tracker`
- Open PRs: #197 (stage CLAUDE.md into a core plus rules files), #198 and #199 (email draft and Cancel fixes; #199 is stacked on #198).
- PRs #37–#201 merged to main (#201 a position night is 8 points per team pairing with the wood points held until game 3, deployed 2026-12-14 after #200 briefly scored each sheet on its own; #196 live team totals on the score entry pages, blinds fill as each game starts, unbowled games award no point, deployed 2026-12-05; #195 a tied game or series splits its point, deployed 2026-11-30 with 2026-2027 week 9 matchup 2 rescored; #192 licence files and SPDX headers; #193 partial blinds score in the game slots they cover, with 2026-2027 week 8 matchup 3 rescored; #194 weekly email standings show each team's points for the week — both deployed 2026-11-23); #133 closed unmerged (functionality replaced by `query_db` in #135; tool-schema shape obsoleted by #138); #145 superseded by #146 (CC-me checkbox replaced by BCC-all-recipients).

## League Structure

### Weekly Format
- 4 matchups per week, each on one pair of lanes (1 score sheet per lane pair)
- Each team is split across 2 of the 4 matchups simultaneously
- Each matchup: 2 teams, up to 3 games (series), scored on a physical score sheet

### Score Sheet
- Two columns: one team per side
- Teams must have equal player count per lane — if short, add a **blind** (scratch=125, hcp=60 per game, configurable per season)
- 6 game slots per player per week: games 1–3 = primary session, games 4–6 = legacy second session (only top 3 used now)
- Blind entry is a dropdown option (`value="BLIND"`) in the bowler selector; its scratch score fills into each game once that game has started (a rostered bowler on either team has a score in it)

### Points per Matchup (regular weeks)
- 1 point per game: team with higher total handicap pinfall wins (3 games = up to 3 pts)
- 1 point for series: team with higher total handicap wood wins
- A tied game or a tied series splits its point, 0.5 to each team (on a position night, 1 each of the 2 points). `score_matchup` and `score_position_night` award the split; templates print points through the `points` Jinja filter (registered in `app.py`), which shows whole numbers bare and a split as `4.5` — use it for any new points cell, never `| int`, which drops the half.
- Max 4 points per matchup; each team plays 2 matchups → max 8 points per team per week
- Forfeit: if a team has no players on a sheet, present team wins all 4 points

### Position Nights (weeks 11 and 22)
- Points aggregated across all 4 sheets for each team pairing (not per sheet)
- Per game: team with higher aggregate handicap total wins **2 points** (3 games = 6 possible)
- Series total: team with higher aggregate wood wins 2 more points
- The series points are awarded once game 3 has pins, so after game 1 a pairing shows 2 points, and 8 when the night is done
- A team with no bowlers on either sheet loses every game bowled: 8 points to the team present
- Max 8 points per position-night matchup = 16 total weekly (same max as regular)
- David calls a team pairing a "matchup"; the entry pages use the word for one lane-pair sheet. "8 points per matchup" means per pairing.
- `_rescore_saved_points` updates a position night's rows in place by team, so the week must hold one `TeamPoints` row per team; to rescore by hand, delete the week's rows and insert one per team from `score_position_night`.
- Lane assignments determined by standings: top-2 teams play each other, bottom-2 play each other
- **Auto-assigned**: whenever prior week's scores are saved, the position night's ScheduleEntry rows update automatically if the position night hasn't been entered yet

### Post-Season Tournaments (weeks 23–27)
Five post-season weeks are appended after every regular season. The first four are tournaments; week 27 is the end-of-season banquet. The order is the default; can be reordered via Admin → Week Dates without structural changes.

- **Club Championship** (`tournament_type='club_championship'`, `is_position_night=True`): team competition scored as a position night; uses normal matchup entry; auto-assigns lane assignments from standings
- **Harry E. Russell Championship** (`indiv_scratch`): individual scratch, 5 games; entry dropdown shows top-10 qualifiers (≥30 regular-season games, active rostered, top avg) in the main list + write-in; all-time winners (place=1) who are NOT current qualifiers appear in a "Past Champions" optgroup (covers both rostered-but-below-30-games and un-rostered past winners); entry page starts with 10 rows; desktop and mobile home pages both show qualifiers list when Russell is upcoming. Shared helpers: `get_hr_qualifiers()` and `get_hr_past_champions()` in `calculations.py`.
- **Hcp Tournament 1** (`indiv_hcp_1`): individual handicap, 3 games; active bowlers + write-in (named "Buzz Bedford Championship" pre-2023, "Shep Belyea Open" 2023+)
- **Hcp Tournament 2** (`indiv_hcp_2`): individual handicap, 3 games; active bowlers + write-in (named "Rose Bowl" pre-2023, "Chad Harris Memorial Bowl" 2023+)
- **End of Season Banquet** (`banquet`): not a scored event; date/location/time/price configured per season at Admin → Banquet Config (location/time/price in `banquet_configs`, date in `Week.date`). Attendance + payment tracked at `/entry/season/<id>/banquet` (viewer-accessible; admin-editable) — active rostered bowlers + write-ins with tri-state attending (yes/no/unknown) + paid checkbox. Home pages show a green banner with date/location/price + "Track attendance" link when banquet date is in the future. Both email flows (`admin.send_email` and `admin.email_compose`) have an **Include banquet attendance list** checkbox that appends a formatted list (grouped by paid-status) to the email body. `_ensure_banquet_rows(season_id)` in `routes/entry.py` is called from the banquet entry GET and from `_banquet_summary` (admin) — it creates `attending='unknown'`, `paid=False` placeholder rows for any active rostered bowler that doesn't have one yet, so the entry page and email summary always reflect the full active roster even before anyone's been touched. Self-healing for bowlers added to the roster mid-season. Email block uses `_email_name_map(groups)`: rostered bowlers render as last name only, falling back to "F. Last" when two share a last name; write-ins pass through as typed (PR #152). Non-active bowlers attending are handled via the write-in path, not a roster picker. **Team grouping (PR #153)**: the entry page renders four team sections (header row per team with captain), and within each email status group attendees are subdivided by team and rendered as indented `Team N: names` lines so captains can scan their team. `_build_banquet_rows` returns `team_groups` / `writeins` / `extras`; `_banquet_summary` exposes `teams` + `team_by_bowler` (built from all rosters, not just active, so deactivated bowlers still group with their team); `_banquet_team_segments` does the per-status team subdivision for both HTML and text renderers. Sort key is `(team.number, last_name, first_name)`; write-ins / non-rostered sort last with `team_num=999`.

Tournament display names are configurable per season via Admin → Week Dates and stored as JSON in `Season.tournament_labels`. Tournament scores stored in `tournament_entries` table (game1=300/200/100 for placement ordering on the prizes page). All tournament weeks excluded from `get_bowler_entries` so they never affect season averages/handicaps. Tournament entry form shows live JS rankings. Top-3 placement can also be set via Admin → Tournament Placements (uses dummy scores 300/200/100).

## Key Formulas

### Handicap — Three Cases

**Case 1: Established bowler (≥ 6 cumulative games)**
```
handicap = ROUND((200 - prior_week_running_avg) * 0.9)
```

**Case 2: New bowler, no prior year handicap (< 6 games)**
```
handicap = ROUND((200 - tonight_avg) * 0.9)
```

**Case 3: Returning bowler with prior year handicap (< 6 games)**
```
handicap = prior_year_handicap  (unchanged until 6 games reached)
```

A bowler averaging above 200 gets a negative handicap (208 → −7). This is intended: the handicap base is 200.

### "Use This Handicap" display rule
Show prior-year handicap if cumulative games ≤ 3, otherwise current calculated handicap. (6-game threshold governs actual calculation; 3-game threshold governs display on the print sheet.)

### Total Wood (recon)
```
total_wood = sum over all entries of: total_pins + (handicap × game_count)
```
Blind entries use season.blind_handicap (60) per game. Real bowlers use calculated handicap.

### High Series with Handicap
```
winning_set = whichever of games 1–3 or 4–6 had higher scratch total
high_series_hcp = high_series_scratch + (handicap × games_in_winning_set)
```

## Data Model

All stats computed on the fly from `matchup_entries` — nothing derived stored except JSON snapshots.

### Tables

- **bowlers**: id, last_name, first_name, nickname, email, career_notes (TEXT, nullable). Never deleted. `career_notes` holds extra prize rows for the Lifetime Achievement certificate — one per line, "Label | Score detail" or "Label" only; edited via Admin → Edit Bowler → "Lifetime Award — Extra Lines" textarea; rows appear FIRST in the lifetime prize list.
- **seasons**: id, name, start_date, num_weeks, half_boundary_week (default 11), handicap_base (200), handicap_factor (0.9), blind_scratch (125), blind_handicap (60), is_active, bowling_format ('single'/'double'), venue ('mountain_lakes_club' pre-2024-2025, 'boonton_lanes' 2024-2025+), tournament_labels (JSON dict mapping internal key → display name)
- **teams**: id, season_id, number (1–4), name
- **roster**: bowler_id, season_id, team_id, active, prior_handicap, joined_week, dues_paid, dues_method (`DUES_METHODS` = cash/check/venmo/zelle), dues_date, dues_note — season dues tracking, active bowlers only
- **schedule**: season_id, week_num, matchup_num (1–4), team1_id, team2_id, lane_pair
- **weeks**: season_id, week_num, date, is_position_night, is_cancelled, is_entered, notes, tournament_type
- **matchup_entries**: season_id, week_num, matchup_num, team_id, bowler_id, is_blind, lane_side (A/B), game1–game6
- **team_points**: season_id, week_num, matchup_num, team_id, points_earned (Float — supports 0.5-pt ties)
- **tournament_entries**: season_id, week_num, bowler_id (nullable), guest_name (nullable), game1–game5, handicap, place (1/2/3, nullable — set for historical imports)
- **snapshots**: season_id, week_num, snapshot_json, created_at

### Key notes
- **One row per bowler-week is not guaranteed** (see `extra_entry` under Routes). `merge_week_entries()` in `calculations.py` collapses a bowler's rows for the same week into a `BowlerWeek` that keeps game slots (G1 from the extra lane + G2/G3 from a matchup = one 3-game series). `get_bowler_entries` / `get_bowler_entries_bulk` / `get_weekly_prizes` return merged rows, so averages, handicaps, highs and prizes see one week. Any new code that reads `MatchupEntry` per bowler-week straight from the DB should pass it through `merge_week_entries()`.
- Team game totals in `score_matchup` / `score_position_night` read `game1`–`game3` by slot, so a bowler who skipped G1 has G2 counted in game 2.
- **Lineup changes mid-series**: enter the departing bowler's games in the slots he bowled and add a second Blind row with 125 only in the games the blind covered (clear the auto-filled slots). `entry_game_slots(entry, season)` in `calculations.py` returns the three slots for any row — a blind scores `blind_scratch` in each filled slot, and a blind row with no games stored covers all three. `score_matchup`, `score_position_night` and `get_position_night_breakdown` all read slots through it; new team-total code should too. `tests/test_team_scoring.py` covers it and ties on a scratch DB (`python3 -m unittest tests.test_team_scoring`, run alone).
- **Live totals on the entry pages**: `templates/entry/_live_totals.html` is included by `matchup_entry.html` and `position_entry.html`. It shows each team's handicap total per game, the series and the margin in a bar that sticks to the bottom of the form, recomputed on every keystroke from all rows with a `select.bowler-select` (so the lane pairs of a position night add up). A game is started once a rostered bowler on either team has a score in it; a blind counts, and its 125 is filled in, only in started games. Bowlers flagged `tonight` in `roster_data` (`handicap_from_tonight()`: no prior handicap, under six games) get their handicap recomputed from the typed scores with Python-style half-even rounding. The arithmetic mirrors `score_matchup`; change the two together. Stored rows are scored as stored: a blind saved with 125 in a game no one bowled still counts on the server.
- A game or series with no pins on either side awards no points (`score_matchup`, `score_position_night`), so a sheet saved after game 1 does not split the points of games 2 and 3.
- `MatchupEntry.matchup_num` (1–4) identifies which lane pair — critical for correct scoring; historical data required manual assignment via admin Assign Matchups tool
- `TeamPoints.points_earned` is Float to handle tied games (0.5 pts each)
- `Season.bowling_format`: `'single'` (G1–G3, 8 lanes) or `'double'` (G1–G6, 4 lanes). Both current seasons are 'single'.
- DB migration runs on every startup via `_migrate_db()` in `app.py` — safe to re-run (try/except on ALTER TABLE). Also backfills post-season weeks for seasons where `max(week_num) == num_weeks`.

## Application Structure

### Stack
- Python 3 / Flask (port 5001), SQLAlchemy, SQLite
- Bootstrap 5, Jinja2 — no JS frameworks
- DB stored in OneDrive for auto-backup (see `config.py`); falls back to local `data/`
- `enumerate` registered as a Jinja2 global function — use `enumerate(x)`, NOT `x | enumerate`

### Routes / Blueprints

**`entry_bp`** (`/entry/season/<id>/...`)
- `week_list` — pick a week to enter; shows cancel/uncancel toggle per row
- `week_entry` — week summary with matchup cards, recon totals, prize results; cancel/uncancel button
- `matchup_entry` — score entry form for one lane pair; saves points on POST; triggers position night auto-assignment; blind via dropdown; G4–G6 hidden for 'single' format
- `reconcile` — blind reconciliation view
- `extra_entry` (`/entry/season/<id>/week/<n>/extras`) — **extra bowlers**: when a team has more than 8 bowlers, the extras bowl individually on another lane. Stored as `MatchupEntry` rows with `matchup_num = EXTRA_MATCHUP_NUM` (5, defined in `models.py`), `team_id` from the bowler's roster row. No `ScheduleEntry` has matchup 5, so `score_matchup` / `score_position_night` never see them: no game points, series points or matchup wood. The week page shows a fifth "Extra Bowlers" card (regular weeks and position nights only); the form starts with 4 rows plus Add Row, and the pick list is every active bowler, since a bowler can rotate between a matchup and the extra lane. Games go in the slot they were bowled in. Saving warns when a slot is filled both here and on a matchup sheet, and re-scores the week's stored TeamPoints in place (`_rescore_saved_points`) because extra games change tonight's average, and so the handicap, of a new bowler with no prior handicap. Recon totals (week page, reconcile, prizes page, print batch) and Assign Matchups exclude lane 5.
- `toggle_cancelled` — POST to cancel/uncancel a week
- `tournament_entry` — individual tournament score entry (Harry Russell/Chad Harris/Shep Belyea); live JS rankings

**`reports_bp`** (`/reports/season/<id>/...`)
- `wkly_alpha` — alphabetical roster with YTD stats, printable landscape
- `ytd_alpha` — sorted by average descending, YTD column set
- `wkly_high_avg` — same columns as wkly_alpha, sorted by average with rank
- `standings` — summary tables + week-by-week scoring grid (A/B pts per team, cumulative)
- `high_games` — average leaders + top-10 HG/HS scratch & hcp; `?min_games=N` filter
- `bowler_detail` — full season week-by-week for one bowler; includes venue badge per season; week rows have `id="week-N"` anchors for score link deep-linking; breadcrumb shows "Records" when `?back=records` is in URL
- `week_prizes` — per-week prize winners (4 categories with ties), team standings, YTD leaders; first-half/second-half/season points winners highlighted yellow
- `print_batch` — combined print page: Group 1 = 4× wkly alpha; Group 2 = alpha + YTD + high avg + high games
- `team_points` — season points totals table

**`records_bp`** (`/records`, `/bowler_dir`)
- `records` — all-time leaderboards, season comparison, tournament winners by year, most improved; venue filter (`?venue=all/mountain_lakes_club/boonton_lanes`); tab state persisted via URL hash; `?at=top|bottom|all` filter on All-Time tab; Fun Stats tab (lowest avg, most games, most 200+, lowest individual games); Ask tab (LLM stats assistant)
- Score cells throughout are invisible links (`text-decoration-none text-body`) — clicking any score navigates to `bowler_detail` for that season, scrolled to the specific week via `#week-N` anchor. `get_bowler_stats()` now returns `ytd_high_*_week` fields. Pages arrived via score links pass `?back=records`; bowler_detail breadcrumb swaps "Bowler Directory" for "Records" when `back=records` is present.
- `bowler_dir` — alphabetical list of all bowlers with career highlights and season badges
- `award_lifetime` (`/records/lifetime/<bowler_id>`, PR #164) — printable **Lifetime Achievement ("so far")** certificate for any bowler with regular play. Reuses `payout/award_page.html` with `lifetime={'subtitle','span'}` passed and `season=None`: the template guards every `season.*` use behind `{% if not lifetime %}`/`{% if lifetime %}` and suppresses the page-2 money insert. Content from `get_lifetime_achievements(bowler_id)` in `calculations.py` — career bests (with tie/bookend season list), weekly-prize totals + per-category split, tournament titles grouped by label, 2nd/3rd podium counts, multi-venue longevity. Nothing personal is hardcoded (name renders from DB at request time, per the no-PII rule). The cross-season weekly-prize scan is `cache.set/get` keyed `lifetime:<id>` (900s; also dropped by the `cache.clear()` every score post does). Endpoint is in `_VIEWER_DEFAULTS` (viewer-accessible); "Lifetime Award" button on `bowler_detail`.

**`admin_bp`** (`/admin/...`)
- Season, team, roster, week, and schedule management
- `edit_weeks` — set dates (with JS cascade +7 days), position night flags, tournament types, venue, tournament display names
- `tournament_placement` — set 1st/2nd/3rd place finishers per individual tournament; stores dummy scores 300/200/100 in tournament_entries
- `all_bowlers` — lists every bowler across all seasons with season badges and edit links
- `import_season` — web UI to upload XLS and seed a full historical season
- `assign_matchups_list` / `assign_matchups` — per-week tool to assign bowlers to lane pair A or B
- `edit_team` — edit team name and captain name (`Team.captain_name` column); team badges on season_detail are clickable links to this page
- **Season dues**: `mark_dues` (POST `/roster/<id>/dues`, `action=pay|unpay` + method/date/note, redirects to the `next` form field when it is a same-site path), `payments_report` (`/seasons/<id>/payments` — per-team tables with captain, paid/unpaid cards, method counts, unpaid summary, print-friendly), `payment_email` (GET renders `email_review.html` pre-filled: TO captains via `_resolve_captain_emails`, BCC unpaid bowlers with email, body = intro + `_dues_block_text`; POST with `send_confirmed=1` sends through `_send_via_graph`). `_dues_summary(season_id)` is the shared builder. The manage page has a Paid column (badge + Pay/undo) and a "N of M active paid" link; Pay/undo open the one shared modal in `templates/admin/_dues_modal.html` (needs `dues_methods` + `today` in context) — it lives outside the table so it never nests inside the roster invite form.
- **Roster actions keep the season-page filter**: `#rosterForm` carries a hidden `next` = the current `request.full_path`, and the Edit Bowler / Edit Roster / Add to Roster links pass the same value as `?next=`. Those routes (plus `toggle_active`, `send_magic_links`, `mark_dues`) redirect through `_safe_next(season_id)`, which accepts only same-site paths (`_next_arg()`), so an Active/All or team filter survives the edit. New per-row actions should do the same.
- **Payment status list (mobile box + report + email)**: `_payment_status_context(season_id, kind)` in `routes/admin.py` (`kind` = `dues` | `banquet`) builds active bowlers by team with `{name, paid, rsvp}` rows ("Last, First"; banquet write-ins in a trailing bucket; returns None when the banquet is unconfigured). `_payment_status_text(ctx)` renders the plain-text block (team header with paid count, then one line per bowler). Consumers: `payment_status_report` (`/seasons/<id>/payment-status/<kind>`, table Team | Name | RSVP (banquet only) | Paid, with a "Send as email" button), `payment_status_email` (`.../payment-status/<kind>/email`, same two-step `email_review.html` shape as `payment_email`: TO captains, BCC bowlers still owing — unpaid for dues; unpaid and not "no" for banquet), the Send Email modal's **Append payment status list** select (`include_payment_status` = `dues`/`banquet`, appended to the body before the review page), and the mobile home page. `Season.mobile_show_dues` / `Season.mobile_show_banquet` (saved by `mobile_payment_display`, the checkbox form above the Roster header on the season page) turn on one scrollable box each (`max-height:240px`) on `mobile/home.html`, placed under the Notes card that shows `season.home_message` on mobile. Both are login-only, viewer-visible by design.
- **Roster report + email attachment**: `roster_report` (`/seasons/<id>/roster-report`, `?format=pdf` for the inline PDF) renders `templates/admin/roster_report.html` — a standalone page (no `base.html`, no CDN assets) so WeasyPrint renders it offline. Active bowlers grouped by team with captain, alphabetical by last/first, with nickname and email. `_roster_report_context()` builds the data; `_generate_roster_pdf()` wraps WeasyPrint. The Send Email modal's **Attach the roster as a PDF** checkbox (`attach_roster=1`) is carried through `email_review.html` as a hidden input and, on the confirmed POST, `send_email` attaches `<season> Roster.pdf` via the existing `pdf_attachment` argument of `_send_via_graph`. A PDF failure aborts the send with a flash rather than sending without the attachment.
- **Email file attachments** (`send_email`): the Send Email modal and the review page are `multipart/form-data` with an `attachments` file input (multiple). Files uploaded at compose time are stashed on disk under `<data dir>/tmp/email-attachments/<32-hex token>/` (`_stash_attachments`, manifest.json + `N.bin`), the token rides through `email_review.html` as a hidden `attach_token`, and the confirmed POST merges roster PDF + stashed files + any files added on the review page (`_stashed_attachments`, `_read_uploads`) into `_send_via_graph(..., attachments=[(name, content_type, bytes)])`. The stash is deleted after the send attempt; dirs older than 6 h are purged whenever a new stash is written. **The token is also the one-shot send guard (PRs #185/#186/#187)**: `_review_email()` always stashes (even with no uploads) and `_send_reviewed_email()` claims the token with `_claim_attachments(token)`, which renames the stash dir atomically — the second of two POSTs with the same token (a double-clicked Send Now) gets `None`, flashes `DUPLICATE_SEND_MSG`, and does not send. `email_review.html` also disables the Send Now button on submit. Before this, a double click sent twice: the first with the attachment, the second without (stash already deleted). `ATTACH_MAX_TOTAL` = 3 MB per email (Graph inline `fileAttachment` ceiling) — over that the send is refused with a flash. `Config.MAX_CONTENT_LENGTH` = 8 MB with a 413 handler in `app.py` that flashes and returns to the referrer; nginx on the Pi has `client_max_body_size 8m` in the `mlb.dglc.com` vhost to match (default was 1 MB). `attach_limit` is a Jinja global (formatted size) for the labels.
- **No nested forms inside `#rosterForm`** on season_detail: browsers drop a nested `<form>` start tag, and the parser quirk meant only the first row's Activate/Deactivate button posted to the invite endpoint. The toggle is now a `formaction`/`formmethod` submit button on the outer form; do the same for any new per-row action.
- `email_review.html` is parametrized: `action_url`, `cancel_url`, `page_title`, `bcc_label`, `body_note`, `hidden_fields` (dict rendered as hidden inputs and read back by the route's confirmed POST), `generated_attachments` (list of `{name, note, url}` for server-built files shown above the upload input), `allow_attachments` (on by default via `_review_email`) — all optional, defaults = the ad-hoc `send_email` flow. TO / CC / BCC are textareas, one address per line.
- Edit Bowler and Edit Roster are separate buttons on the roster list; edit_bowler no longer includes roster fields
- Season detail All filter: rostered (active or inactive) and unrostered bowlers appear in one unified alphabetical list; unrostered entries show as Inactive with Add to Roster button (no separate section)
- Season detail team filter (`?team=<team_id>`): a select beside the Active/All toggle narrows the roster table to one team, and the Active/All links carry the selection. Unknown or non-numeric ids fall back to all teams. The invite modal's "team" mode resolves from `roster_map_json` — the full Active/All set built before the team filter — so inviting team B works while the table shows team A.

**`payout_bp`** (`/payout/season/<id>`)
- `payout_overview` — YTD prize counts per bowler, weekly prize history, Most Improved
- `payout_config` — Admin: configure PayoutConfig (total available, tournament/weekly/YTD rates, trophy cost, team pct splits)
- `payout_summary` — Totals sheet: individual payouts, team payouts, currency breakdown (bill inventory). Bank inventory `<tfoot>` has three rows: a repeated denomination label row (`.denom-foot`, so the totals are labeled on every page when the table breaks), then "Bills to withdraw" (counts per denom + grand total) and "Value of bills" (count×face value per denom, sums to grand total). Print CSS wraps each bowler in its own `<tbody>` so rowspan'd blocks don't split. **`thead`/`tfoot` page-break repetition (PR #157)**: Chrome only repeats them when the table is in normal block flow, so print CSS forces `.row` + `.col-*` to `display:block`. Print tuned to 7pt / `0 3px` padding / `0.35in` margin for page fit. **Safari caveat + fix (PR #158)**: Safari/WebKit never repeats `<thead>`/`<tfoot>` across printed page breaks (no header-group pagination support) — no CSS fixes that. So the Currency Breakdown is wrapped in `.currency-section` with `page-break-before:always`; a realistic payee list (~25-40 rows) then fits on one fresh landscape page and never breaks, so header-on-top / denom-footer-on-bottom hold in every browser. Only a >~50-payee season would overflow. Do not "fix" this by re-adding header-group CSS — it can't work in Safari.
- `award_page` — Per-recipient printable award certificate (guilloche SVG border, Playfair Display/Lato fonts, navy/gold). **Two pages per recipient (PR #160)**: page 1 is the certificate front showing the award list with NO dollar amounts and no total; page 2 is a compact `column-count:2` "money insert" (name + awards + amounts + total, ~8.5pt, top third) that lands on the back under duplex printing so the cash folds inside and never shows on the front. Prize text is rendered through the `prize_label()` / `prize_detail()` Jinja macros — shared by the front list and the money insert so they can't drift; edit the macro, not two copies. Each recipient emits exactly two full-sheet pages (certificate + money insert) — keep that count even if adding sections, or duplex front/back pairing breaks. **Print pagination (PRs #161/#162) — the recipe is load-bearing, do not "simplify" it:** `.certificate-wrap` is `display:flex` for screen centering only; `@media print` forces it to `display:block` (break props are ignored on flex items — same flex-defeats-pagination class as the payout-summary `thead` fix). `.certificate`/`.money-page` are each *exactly* 8.5×11in with `overflow:hidden` and **`page-break-after:auto` / `break-after:auto`** (NOT `always`) + `break-inside:avoid`. Pagination is by natural flow of consecutive exactly-one-sheet boxes — correct with zero blanks/drift. Do **not** add a forced `page-break-after`: a full-page box + forced break makes the engine emit a redundant blank page after every box (Cmd-P preview doubles to 2× pages: cert, blank, money, blank…; the printer/PDF path hides it by dropping trailing blanks, so it only shows in preview). The base (screen) `.certificate`/`.money-page` rules still say `page-break-after:always`; the print override to `auto` is what matters — keep it. **Money insert two columns (PR #163)**: `.money-list` is an explicit `display:flex` of two `.money-col` divs, with `rec.prizes` halved in Jinja (`_half = (n+1)//2`, left col gets the extra). Do NOT use CSS `column-count` here — Chrome's print path silently collapses multicol to one column when the children are `display:flex` rows in a paged context (prints single-column with the rule still present, so it looks like nothing's wrong in the source). **Blank-page root cause + fix (PR #178)**: screen `.certificate-wrap { padding: 24px 0 }` was not reliably zeroed in Safari's print pass — the wrapper became 11.67in, overflowing a blank sliver onto a second page. For yearly certs this was hidden (money-page filled the overflow page); for a single-page lifetime cert the blank was obvious. Fix: in print, `.certificate-wrap` now has `height: 11in; overflow: hidden; padding: 0 !important` — hard-capping the wrapper at exactly one page regardless of padding cascade behaviour. Do NOT add `@page { margin }` — non-zero @page margins cause blank pages in the Safari print path (preview looks correct, printer outputs nothing). `award_page.html` does not load Bootstrap; any Bootstrap utility class (e.g. `fw-bold`) must be defined locally in the page `<style>` block.
- `PayoutConfig` model: one row per season; waterfall: tournament prizes → weekly wins → YTD prizes → trophy deduction → team remainder by place %
- **Tournament prizes for rostered bowlers** (PR #154): `_calculate_payout` folds each rostered tournament winner's prize into their `ind_map` entry (so the certificate, per-bowler total, and bill breakdown all reflect it). `individual_total` is captured *before* this fold so the waterfall stays accurate — the "Less: Tournament Awards" waterfall line still covers tournament money, no double-count. Guests (no `bowler` record) stay only in `tournament_items`. Tournament labels in summary + certificate come from `season.tournament_labels` (e.g. "Harry E. Russell Championship"), not the internal key. `grand_total` in the summary is derived from `sum(agg[d]*d)` so it ties exactly to the displayed bills regardless of cents in team awards.
- **Whole-dollar team payouts** (PR #155): `_split_whole_dollars(total, pcts)` is the canonical allocator — used for both the outer pool split (remainder → 3 award pools) and each inner place split (pool → places). Returns ints whose sum equals `int(round(total))`. Leftover dollars from rounding go to lower-index (higher-ranked) positions first, so when a tie/fractional cent forces a round-up it favors the better-ranked team. `tt['total']` is therefore an int; templates render team totals as `{{ tt.total | int }}`.
- **Long-list award certificate** (PR #155): `.prize-table` gets a `compact` class at ≥9 prizes (9pt, 3pt padding) and `compact-xl` at ≥14 (8pt, 2pt padding). Short-list certificates are untouched — only the overflowing certificates tighten up.
- **High Average prize** (PR #156): `PayoutConfig.high_avg_prize_1/2/3` (defaults 125/100/75, matching tournament amounts) fund a 1st/2nd/3rd prize for the top-3 season averages. Eligibility = `build_leaders_list(season_id, final_week, min_games)` with `min_games` from `LeagueSettings.prizes_min_games` (fallback 9) — the same filter the weekly prizes page uses; `avg_rows` is pre-sorted `(-average, last_name)` so top-3 is just `avg_rows[:3]`. Section 4c in `_calculate_payout` folds each prize into the winner's `ind_map` entry (so it hits per-bowler total, bill breakdown, certificate via the `{% else %}{{ item.label }}` fallback) *after* `individual_total` is captured, and exposes `high_avg_total` as its own waterfall line ("Less: High Average Awards") subtracted from the team remainder — same no-double-count pattern as tournament prizes. Config page has a "High Average Prize" section; summary has a "High Average Awards" table.

### Print batch groups
- **Group 1 (4 pages)**: 4 copies of Weekly Alpha — the physical hand-in score sheets
- **Group 2 (4 pages)**: Weekly Alpha + YTD Alpha + Weekly High Avg + High Games — report copies
- JS body-class technique isolates groups: `printGroup(n)` sets `print-group-N` on body, CSS hides the other group

### Snapshots
Written automatically after each week is fully entered. Stored as JSON at OneDrive path next to the DB.

## Current State (as of 2026-04-20)

### Seasons in DB
- **2004-2005 through 2016-2017** (historical, venue=mountain_lakes_club): imported via `seed_historical_seasons.py`; seasons id=10–22; regular scores + tournament 1st/2nd/3rd place entries with `place` field set
- **2017-2018 through 2023-2024** (historical, venue=mountain_lakes_club): imported via `seed_historical_seasons.py`; regular scores + tournament 1st/2nd/3rd place entries
- **2024-2025** (historical, venue=boonton_lanes): imported via `seed_historical_seasons.py`
- **2025-2026** (archived, venue=boonton_lanes): complete — 22 regular weeks and the 4 tournament weeks (23–26) entered; week 27 banquet is unscored by design; TeamPoints from spreadsheet
- **2026-2027** (active since 2026-09-01, venue=boonton_lanes): 54 roster rows (41 active) seeded from `seed_from_xls.py`; `prior_handicap` refreshed 2026-09-01 to the handicap in force after the 2025-2026 regular season via `calculate_handicap(bowler_id, prior_season_id, for_week=23)` (bowlers with <6 games keep their carried value); schedule seeded from `seed_schedule.py` for weeks 1–10 and 12–21 (position nights 11 and 22 auto-assign); all 27 week dates set — week 27 banquet is a +7-day placeholder (2027-05-10) until Admin → Week Dates sets the real one

All seasons have 26 weeks: 22 regular + Club Championship (23), Harry Russell/indiv_scratch (24), indiv_hcp_1 (25), indiv_hcp_2 (26). 2025-2026 and 2026-2027 also have a week 27 `banquet` row (the startup backfill in `_migrate_db` adds one to the active season). 2019-2020 is a COVID season with no tournament weeks.

### Seed scripts (run on Mac, Flask app stopped)
XLS path: `~/OneDrive - DGLC/Claude/Historic Scoresheets/`

| Script | Purpose |
|--------|---------|
| `seed_from_xls.py <xlsx>` | Seeds roster + prior handicaps from `wkly alpha` sheet |
| `seed_schedule.py` | Seeds lane-assignment schedule for the active season from DOCX |
| `seed_historical.py <xlsx>` | Seeds 2025-2026 structure: season, teams, bowlers, roster, weeks, schedule |
| `seed_week.py <week_num> <xlsx>` | Imports one week's scores + verifies lane assignment; saves JSON snapshot |
| `seed_all_weeks.py` | Runs `seed_historical.py` then `seed_week.py` for weeks 1–21 in sequence |
| `seed_historical_seasons.py` | Imports all 20 historical seasons (2004-2005 through 2024-2025) from XLS; idempotent (skips existing seasons); new seasons read from `~/OneDrive - DGLC/Claude/Historic Scoresheets/Bowling Spreadsheets/` |
| `backfill_tournament_winners.py` | Re-reads XLS Payout Formula sheets to backfill 2nd/3rd place tournament entries; safe to re-run |
| `crawl_routes.py` | BFS route tester: crawls all GET routes as editor (all 200) and viewer (checks ALLOW/DENY); run after significant changes |

### Known technical notes
- **WeasyPrint on the dev Mac** needs the Homebrew libs on the loader path: `export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib WEASYPRINT_DLL_DIRECTORIES=/opt/homebrew/lib` before running anything that builds a PDF (production on the Mac Mini already works). Local test scripts need `PYTHONPATH=$PWD` and `BOWLING_DB_DIR` pointing at a scratch directory.
- **Season activation**: no admin route activates an existing season; `new_season` flips `is_active` only when it creates one. Activate by hand after a backup (`~/bin/backup-bowling.sh`): `UPDATE seasons SET is_active = CASE WHEN name='2026-2027' THEN 1 ELSE 0 END;`. Nothing caches `is_active` — every request re-reads it — so no restart is needed.
- **`_migrate_db` runs on every gunicorn start** and must hold only idempotent schema statements (`ALTER`/`CREATE`/`INSERT OR IGNORE`) or key renames. Never add a data fix-up scoped to the active season; it re-applies to whichever season is active at the next restart (PR #179 removed three such team-name UPDATEs).
- SQLite writes must run natively on Mac (not from VM) — VirtioFS file locking doesn't support SQLite
- `TeamPoints.points_earned` is Float to support 0.5-pt ties from tied games
- Historical data uses `matchup_num = team_number` as a simplification; corrected per-week via Assign Matchups admin tool
- TeamPoints for historical seasons come from the spreadsheet directly, not recomputed from scores
- Viewer permissions stored in `viewer_permissions` table (endpoint → viewer_accessible bool); managed via Admin → Settings
- Post-season `ScheduleEntry` rows can have `team1_id = NULL` / `team2_id = NULL` (club championship uses all 4 teams via position night, no fixed pairing). `score_position_night` skips null-team entries; `position_entry` falls back to all season teams when scheds[0].team1/.team2 are None.
- **Club championship finalists rule**: `tournament_placement` route checks if first-half and second-half points leaders are the same team. If so, that team plays the second-place second-half team (not an automatic win). Otherwise the two half-winners are the finalists.
- **`league_settings` table**: single row (id=1). Contains `prizes_min_games` (INTEGER DEFAULT 9) and `prizes_top10` (BOOLEAN DEFAULT 0). Always update with explicit `db.session.execute(text('UPDATE league_settings SET prizes_min_games=:mg, prizes_top10=:t10 WHERE id=1'), {...})` — SQLAlchemy ORM attribute assignment + commit is unreliable for this table (doesn't mark object dirty).
- **Handicap rounding is Python's `round()` (banker's)**: `calculate_handicap` rounds the running average first, then `round((200 - avg) * 0.9)`. For averages ending in 5 where that lands on .5 (115, 135, 155, 175) Python rounds to even (135 → 58) where Excel's ROUND gives 59. Pre-existing and app-wide; the 2026-2027 prior handicaps were computed the same way. Changing it would alter in-season handicaps for those averages.
- **`get_bowler_stats()` key names**: average is `running_avg`, not `current_average`. Games count is `cumulative_games`.
- **`login_manager.login_view = 'auth.login'`** is set in `extensions.py`. Without it, `@login_required` calls `abort(401)` instead of redirecting to the login page. If users report bare 401 pages on login flows, verify this is still set and `auth.login` still resolves.
- **`/healthz`** is the public health probe — no auth, no DB, no `request_log` row. Used by `check_health.py` and `com.dglc.bowling-health` launchd timer. Do NOT route the health check at `/` — that goes through `index()` which redirects unauthenticated callers to `/auth/login`, which polluted the access log with 1,700+ entries per week pre-PR.
- **Mobile UA redirect** (`app.py:mobile_redirect`): bounces every non-`mobile.*` / non-`auth.*` endpoint to `mobile.home` for iPhone/Android UAs unless the `prefer_desktop` cookie is set. Pages that don't have a mobile-specific template but render responsively (the banquet attendance page) are listed in `_MOBILE_ALLOWED_ENDPOINTS` so phones reach the desktop page directly. Add new responsive endpoints to that set rather than building parallel `/m/` routes when a `<table>` works on phones.
- **WebAuthn `authenticate/begin`:`complete` ratio is intentionally lopsided.** `templates/auth/login.html` calls `startConditionalPasskey()` on every login page load — this POSTs `/auth/webauthn/authenticate/begin` to enable passkey autofill mediation, but `complete` only fires if the user actually picks a passkey from the autofill prompt. Most page loads end without a `complete`. This is normal; not a bug.
- **Flask-Limiter storage**: `extensions.py` uses `storage_uri="memory://"`. Each gunicorn worker has its own counter, so the worst-case effective limit per IP is `configured_limit × num_workers` (≈ 2× at current config). Tighten configured limits accordingly, or move to a shared backend (Redis, memcached) if effective limits ever matter.
- **Shared helpers in `calculations.py`** (PR #110): `entry_handicap(entry, season, season_id, week_num, entries_by_bowler=None)` and `entry_total_wood(...)` centralise the blind/non-blind handicap expression. `get_bowler_entries_bulk(bowler_ids, season_id)` pre-fetches season entries for N bowlers in 2 queries (pass result as `entries_by_bowler` to avoid N+1). `build_leaders_list(season_id, through_week, min_games, top10)` returns `(leaders, avg_rows)`. `get_latest_entered_week(season_id, exclude_cancelled=False)` replaces the inline `Week.query.filter_by(is_entered=True)...first()` pattern. `auto_assign_position_night(season_id, week_num)` moved here from `entry.py`.
- **Cache invalidation**: `cache.clear()` must be called after `week.is_entered = True` in every scoring POST (matchup_entry, position_entry, tournament_entry). All three paths do this as of PR #110.
- **Tournament entry dropdown JS**: new rows are created by cloning `firstSelect.innerHTML`, so `<optgroup>` elements added in the Jinja template automatically carry through to dynamically-added rows. New row's bowler-select is reset with `sel.selectedIndex = 0` (PR #114) — don't switch back to `sel.value = ''`, that's brittle when the cloned innerHTML carries a `selected` attribute.
- **Tournament entry row buffer + draft saves** (PR #114): all three `tournament_entry` types (`indiv_scratch`, `indiv_hcp_1`, `indiv_hcp_2`) render `max(existing+5, 10)` rows so there's always headroom to add bowlers. POST handler persists rows that have a bowler/guest_name even when no scores are entered (names-only "draft" save). `week.is_entered` is only set when at least one score is present — names-only saves leave the week in draft state so the "scores posted" push notification doesn't fire prematurely.
- **One email flow everywhere (PR #187)**: every email path renders the shared review page through `_review_email(season, subject=, body_text=, to_emails=, bcc_emails=, cc_emails=, uploads=, **ctx)` and sends through `_send_reviewed_email(ok_url=, fail_url=, label=, html_body_fn=, build_attachments=)` in `routes/admin.py`. The four callers are `send_email` (ad-hoc modal on the season page), `payment_email`, `payment_status_email`, and the weekly `email_compose`. The helper reads subject / body / TO / CC / BCC from the review form (`_recipient_lists`, one address per line or comma-separated), validates, claims the one-shot token, calls `build_attachments()` (server-generated files: the roster PDF, the weekly standings PDF — if it raises, nothing is sent; the weekly builder catches its own PDF failure and sends without), merges stashed compose-time uploads and any files added on the review page, enforces `ATTACH_MAX_TOTAL`, renders the body with `html_body_fn` (default `_paragraph_html`; the weekly flow passes `_build_email_html` + optional banquet block), sends once via `_send_via_graph`, and flashes `'<label> sent (N TO, N CC, N BCC — N total) with N attachments.'`. Route-specific state (attach_roster, attach_pdf, include_banquet, pdf_min_games, pdf_top10) rides through the review page as `hidden_fields`. Add a new email path by building its recipients and calling these two helpers; do not copy the send code.
- **Weekly email** (`admin/email_compose`): the compose page (subject, TO captains, CC, BCC scope select, message, banquet/PDF checkboxes, PDF filter settings — settings are saved to `league_settings` on every POST) posts to itself; the first POST resolves BCC by scope and renders the shared review page (`page_title` "Review Weekly Email — Week N"). The message box opens prefilled with `_weekly_auto_text()` — notable bowling (30+ over average, by team; bowlers with no handicap yet — no prior-year handicap and fewer than 6 games — are left out), the four weekly prizes, and standings (each line is the season total plus `(N this week)` from `_week_team_points()`, omitted when the week has no stored points) — as plain text, so the editor types commentary above it and edits it freely; `_build_email_html(body_text)` sends exactly that text (escaped, line breaks and leading-space indents kept), plus the optional banquet block. Nothing is appended behind the editor's back. The review page's Cancel (`cancel_to_compose=True`) is a `formaction` submit with `back_to_compose=1` that posts the edited subject/TO/CC/body plus the `bcc_scope`/checkbox hidden fields back to `email_compose`, which re-renders the compose form from them (`form_vals`) and discards the stash; a failed Send Test does the same. `test_only=1` (Send Test to Me) sends directly to `GRAPH_SENDER_EMAIL` with `[TEST]` prefixed, no review. The PDF attachment is the same `reports/week_prizes.html` the navbar serves (PR #116) — both go through `routes.reports.build_week_prizes_context()` so they can never drift. Tournament weeks still get the PDF (PR #115).
- **Email footer**: `_with_footer()` in `routes/admin.py` appends "Don't forget to log into the app at https://mlb.dglc.com" (`EMAIL_FOOTER_TEXT`/`APP_URL`) to every email sent through `_send_reviewed_email` and to the weekly Send Test. Magic-link/OTP invites and the health alerts do not get it.
- **`_msal_app_cache` is a module-level dict in `routes/admin.py`** that `_get_msal_app` fills per client id. PR #187 deleted the definition while consolidating the email routes and every send failed with `name '_msal_app_cache' is not defined` until PR #188 restored it. Before merging any change to `routes/admin.py`, run `python3.11 -m pyflakes routes/admin.py | grep undefined` — the tests stub `_send_via_graph`, so an undefined name inside the real send path never fails a test.
- **`_send_via_graph` signature**: `(app_config, subject, html_body, to_list, bcc_list, cc_list=None, pdf_attachment=None, pdf_filename=None, attachments=None)`. `attachments` is a list of `(filename, content_type, bytes)`; the `pdf_attachment`/`pdf_filename` pair (weekly standings path) is folded in first. `cc_list` passes through to Graph as `ccRecipients`.
- **Admin Send Email modal** (`templates/admin/season_detail.html`): Subject prefills with `league_settings.league_name` (PR #117). Different route from the weekly email — `admin.send_email`, ad-hoc. Now has its own two-step review/confirm (PR #144): first POST resolves recipients by mode, second POST with `send_confirmed=1` actually sends. Review screen lives at `templates/admin/email_review.html` (full-page, not a modal — distinct from the weekly path's inline modal). Default routing: **TO = team captains** via `_resolve_captain_emails`, **BCC = selected recipients**. The `bcc_recipients` checkbox in the modal (checked by default, PR #146) controls recipient placement — unchecked routes recipients to **CC** with captains still on TO (PR #148). `cc_self`/`bcc_self` are gone.
- **Prizes page / print batch**: prize calculation skipped entirely for tournament weeks (`tournament_type` not None); YTD leaders and high averages are still shown for all weeks including tournament weeks. Print orientation is portrait (`@page { size: portrait }` in `week_prizes.html`).
- **Gunicorn error log**: tracebacks go to `/tmp/bowling-app.err`, not `/tmp/bowling-app.log` (which is stdout/access).
- **Traffic auditing**: `request_log` table is the authoritative source for in-app traffic (bowler_id, endpoint, path, status, remote_addr, user_agent). `healthz`, `static`, and `admin.activity` are excluded from logging in `app.py:349`. Filter `WHERE user_agent NOT LIKE 'crawl_routes.py%'` to drop test-crawler runs (PR #142 tagged `crawl_routes.py` with `User-Agent: crawl_routes.py/1.0`; older crawl runs show as `Werkzeug/3.1.8` from `127.0.0.1`). nginx logs on the Pi are dominated by bot probes hitting the default vhost — filter by `Host: mlb.dglc.com` first to see only app traffic. A full `crawl_routes.py` run writes 50–75k rows because BFS expands season × bowler × week × query-string variants × (editor + viewer pass).
- **Season selector JS** (base.html): admin routes use `/seasons/<id>` (plural, no trailing slash); entry routes use `/season/<id>` (singular, NO trailing slash — week_list is `/entry/season/<id>` with no slash). `replaceSeasonInPath()` uses `(\/|$)` to handle both trailing-slash and end-of-path cases. `onSeasonScopedPage` uses same pattern. Records/BowlerDir pages set `isCrossSeasonPage=true` (via Jinja endpoint check) to suppress stored-season restore. Pages arrived at via `?back=records` set `arrivedFromRecords=true` to skip localStorage update (prevents browsing historical records from corrupting the working season).
- **Sortable columns**: `sortable-head` class on `<thead>`, `data-sort="num"|"text"` on `<th>`, optional `data-sort-val` on `<td>` when display differs from sort value (e.g. medal emoji, "3, 3, 3" games string, score+name cell). Applied to: Weekly Alpha, YTD Alpha, Bowler Directory, Records (All-Time + By Season + Most Improved), Bowler Detail (all 3 tables).
- Records By Season tab: two-row merged header was flattened to single row (required for column-index sort to match td positions). Column labels abbreviated to HG Scr / HG Hcp / HS Scr / HS Hcp.

### Deployment

Production is live at **https://mlb.dglc.com** on Mac Mini M4 (`utilityserver@10.0.0.84`). nginx + TLS on Pi (`pi@10.0.0.82`; config: `/etc/nginx/sites-available/mlb.dglc.com`). App: gunicorn via launchd (`com.dglc.bowling-app`), binds `0.0.0.0:5001`. DB: `~/bowling-data/league.db` (local — NOT OneDrive; SQLite + cloud sync = corruption risk). Restart: `pkill -f "gunicorn.*wsgi"` (launchd auto-restarts). Logs: `/tmp/bowling-app.log`. Full setup guide in `DEPLOYMENT.md` (gitignored).

- SSH username is always `utilityserver` — never `david` or any other name.
- Deploy from dev Mac (single command): `ssh macmini '~/bin/deploy-bowling.sh'`
- `~/bin/deploy-bowling.sh` runs `git checkout main && git pull --ff-only && launchctl restart` under `set -e`, so a failed pull aborts before the restart and production silently keeps the old code (happened 2026-09-01 on a GitHub timeout). After every deploy, confirm fresh worker boot timestamps in `/tmp/bowling-app.err`; if `main` is already current, `launchctl stop com.dglc.bowling-app; sleep 1; launchctl start com.dglc.bowling-app` finishes it. The `checkout main` is deliberate — Ralph loops can leave the working dir on a feature branch, and prior to 2026-05-02 the deploy would happily ship that branch's HEAD to production. Hardened after Ralph's `ralph-finish.sh` accidentally deployed an unmerged stack of 6 PRs.
- Backup: `~/bin/backup-bowling.sh` → `~/bowling-data/backups/`, 3am daily via launchd; 30-day retention.
- Route 53: `~/bin/update-r53.sh`, profile `dglc-admin`, zone `Z0225171IDMZU3O5FZM0`, every 10 min via launchd.
- Health check: `check_health.py` + `com.dglc.bowling-health` launchd timer (5-min interval). Two independent probes per run: `local` (`http://localhost:5001/healthz` — gunicorn on this host) and `public` (`https://mlb.dglc.com/healthz` — DNS + Pi nginx + TLS + app). Each emails `david@dglc.com` via Graph API on first failure and again on recovery. Sentinels `/tmp/bowling-health-down` (local) and `/tmp/bowling-health-public-down` (public) prevent repeat alerts. Logs: `/tmp/bowling-health.log` / `/tmp/bowling-health.err`. The public probe exists because the local probe alone misses Pi/network outages — the app stays "up" on the Mac while the public URL is unreachable, exactly the case that produced no alert on 2026-05-07.
- **wsgi.py**: gunicorn entrypoint (`from app import create_app; app = create_app()`). Must exist in repo root — plist uses `wsgi:app`. Was lost in a rebase on 2026-04-26 causing a production outage; now tracked in git.

Claude Code runs directly on the production server — do not SSH to `10.0.0.84`, run commands locally. Production serves from this clone, so keep it on `main` and make code edits in a separate `git worktree`; a feature branch checked out here puts unmerged templates under the live app. After a restart gunicorn takes about 10 seconds to answer `/healthz`.

**Preview a branch before merging**: `~/bin/preview-bowling.sh <branch>` checks the branch out in the `~/github/bowling-preview` worktree, copies production's DB to `~/bowling-data-preview/league.db` (fresh on every start), and runs gunicorn on port 5002 with `BOWLING_DB_DIR` pointing at the copy (`config.get_db_path()` honours that override). It prints the LAN URL and a magic-link sign-in for the editor. No `.env` is loaded there, so email, Turnstile, passkeys and the Ask tab are off. `preview-bowling.sh stop` ends it. Production on 5001 is untouched; note that `pkill -f "gunicorn.*wsgi"` would also kill the preview. Test scripts that write should also set `BOWLING_DB_DIR` to a scratch copy — never POST against `~/bowling-data/league.db`.

To reload the launchd plist after editing it directly: `launchctl unload ~/Library/LaunchAgents/com.dglc.bowling-app.plist && launchctl load ~/Library/LaunchAgents/com.dglc.bowling-app.plist`. Needed when plist changes don't take effect on a simple gunicorn restart.

To send email outside the web UI (e.g. an ad-hoc bulk send), wrap the call in `app.test_request_context('/', base_url='https://mlb.dglc.com')` so `url_for(_external=True)` resolves:

```python
from app import create_app
app = create_app()
with app.app_context():
    with app.test_request_context('/', base_url='https://mlb.dglc.com'):
        # call send_otp_invite, send_otp, etc.
```

### Stats assistant (`/chat`, Records → Ask tab)
- **Surface**: standalone page at `/chat` plus an "Ask" tab on `/records` (partial: `templates/reports/chat_panel.html`). Streaming Q&A — type a stats question, watch tokens render live, tool-call disclosure panel shows what the model looked up. Optional press-and-hold mic uses Web Speech API (iOS Safari + Chrome/Edge); hidden where unsupported. Thumbs-up/down POSTs to `POST /chat/feedback`. The mic stop is delayed 350 ms so trailing audio isn't clipped (`templates/reports/chat_panel.html`).
- **Markdown rendering** (PR #139): tokens stream into the answer div as `textContent` so the user sees them appear live; on the SSE `done` event a small inline `renderMarkdown()` function (~30 lines, no deps, HTML-escapes input) swaps `textContent` for `innerHTML`. Handles `**bold**`, `*italic*`, `- ` / `* ` bulleted lists, and `N. ` numbered lists. Function is duplicated in `templates/reports/chat_panel.html` and `templates/chat/index.html` — comments in each point at the other; if it grows much beyond this subset, extract to a shared `static/js/` file.
- **Routes** (`routes/chat.py`, blueprint `chat_bp` at `/chat`): `GET /chat` (page), `POST /chat/ask` (SSE stream — `tool_call` / `token` / `done` / `error` events), `POST /chat/feedback`. All `@login_required`. `chat.ask` is in `viewer_permissions` so viewers see the same UI as editors. Per-IP rate limit on `/chat/ask`: `20/hour;5/minute`.
- **Backend**: Anthropic Claude API via the official `anthropic` SDK (PR #134, deployed 2026-05-02). Default model `claude-haiku-4-5` (switched from Sonnet 4.6 — tools encode the business logic so Haiku is sufficient and ~5× cheaper); override with `CHAT_MODEL` env var. Auth via `ANTHROPIC_API_KEY` in `.env`. Manual streaming loop in `ask()` so per-token streaming + `tool_call` SSE events both work. ~$0.001–0.005 per question on Haiku; system prompt + tool catalog cached via `cache_control` (5-min TTL) so follow-ups in a session pay ~0.1× on the prefix.
- **Architecture: hybrid — focused tools for business rules + `query_db` SQL escape hatch.** The model picks per question. Seven LLM-facing tools in `chat_tools.py`:
    - `bowler_season_stats`, `bowler_career_stats`, `season_leaders`, `all_time_records`, `most_improved`, `weekly_prizes` — wrap helpers in `calculations.py` / `routes/records.py` that encode handicap math, blind-skipping, and tournament-week-from-averages exclusion. Plain SQL on `matchup_entries` would get those wrong.
    - `query_db(sql, params=None)` — read-only SELECT (or `WITH ... SELECT`) for everything else. Validation: single statement, must start with `SELECT` or `WITH`, mutation keywords rejected, auth/log tables denied (`user_account` / `request_log` / `chat_log` / `viewer_permission` / `audit_log` / `payout_config` / `webauthn_credential` / sqlite internals), `PRAGMA query_only=1` set on the connection as defense-in-depth, capped at 200 rows. Schema for the model lives in `SYSTEM_PROMPT`.
- **System prompt**: `SYSTEM_PROMPT` in `routes/chat.py` — league overview + handicap rules + tournament glossary + WHAT-IS-NOT-IN-THE-DATA refusal rule + database schema + when-to-use-which-tool guidance + "make tool calls silently, do not narrate" instruction. ~5K chars; cached.
- **Tool result truncation**: 64 KB per tool call (was 8 KB pre-#135). With `query_db` capped at 200 rows this rarely bites, but it's headroom for future tools.
- **`ChatLog` model** (`chat_log` table): `id, user_id (FK user_account.id, nullable), question_text, answer_text, tool_calls_json, helpful (nullable bool), created_at`. Written best-effort at end of each `/chat/ask` stream. Migration in `_migrate_db()` is additive (try/except `CREATE TABLE`).

### Push notifications
- `PushSubscription` model + `push_subscriptions` table (endpoint, subscription JSON, platform, 3 preference booleans)
- `/m/push/subscribe`, `/m/push/unsubscribe`, `/m/push/preferences`, `/m/push/vapid-public-key` routes
- `send_notifications.py` — standalone sender, three triggers: bowling_tomorrow (6 PM prior evening), bowling_tonight (9 AM bowl day), scores_posted (after `week.is_entered`). Per-week `notif_*_sent` flags prevent duplicates.
- `com.dglc.bowling-notify` launchd timer on utilityserver, 10-min interval
- VAPID keys in `.env` (`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_PEM`, `VAPID_CLAIMS_EMAIL`) — never change after first subscriber
- Me tab: iOS install prompt → permission button → preference toggles (bowling tomorrow / tonight / scores)

### Still to build
- Season rollover wizard

## Data Quality Issues

### Tietjen
Bowler id=244 has `first_name="Ma"` — truncated in the original 2007-2008 spreadsheet (XLS also shows "Ma"). Cannot determine correct name from source data; needs manual lookup.

### Missing first names (source data never included them)
Four early bowlers have no first name in any XLS file — these are unfixable from existing spreadsheets:
- id=185 Casey, id=186 Dejackmo, id=201 Parker, id=214 Wagner

### Incomplete score imports — ✅ VERIFIED CORRECT (2026-04-26)
All previously flagged cases (Zorlas 2010-2011, Gellert 2015-2016, Maute 2016-2017, Tellie 2016-2017, Brian Lewis 2016-2017) were verified against individual bowler sheets. DB matches XLS exactly — those bowlers simply bowled fewer weeks. Caution: the XLS "final handicap" tab contains the *prior* season's data, not the current year's; comparisons against it produce false positives.

### Bowler merge procedure
When merging duplicates: (1) find both Bowler rows by name, (2) re-point all FK refs (Roster.bowler_id, MatchupEntry.bowler_id, TournamentEntry.bowler_id, UserAccount.bowler_id, PushSubscription.bowler_id) to canonical record, (3) delete duplicate.

No pending merges — all resolved as of 2026-04-26:
- Ramich: Joel (id=105) and Neil (id=280) are separate legitimate bowlers, both with correct first names
- Martorana: Scott (id=97) and Mike (id=295) are separate legitimate bowlers, both with correct first names

### Historical same-surname pairs (confirmed separate bowlers, verified 2026-04-26)
These are all distinct people with separate DB records and non-overlapping or distinguishable histories. No merging was done or should be done.
- Lewis: David (id=34) and Brian (id=90, bowled 2015-2020 only)
- Faehner: Josh (id=16) and Kyle (id=17)
- Drews: Jon (id=12) and Mike (id=13)
- Ferrante: Dan (id=18) and Ryan (id=19) — previously noted Ferrante Daniel id=172 no longer exists in DB

## Git Workflow

CLAUDE.md pushes directly to main. All other code and documentation changes use feature branches + PRs. See global CLAUDE.md for full workflow.

For `gh` CLI: use the stored keyring credential as-is (`gh auth status` shows account `dglcinc`). The `origin` remote is HTTPS (`https://github.com/dglcinc/bowling-league-tracker.git`) with `gh auth setup-git` as the credential helper, switched from SSH on 2026-09-01 after GitHub port-22 timeouts aborted a deploy mid-script. Do not extract a token from the remote URL — there is none.
