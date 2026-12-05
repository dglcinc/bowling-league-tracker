---
paths:
  - "models.py"
  - "config.py"
  - "seed_*.py"
  - "backfill_tournament_winners.py"
  - "SEASON_ROLLOVER_PLAN.md"
---

# Data model, seasons and seed scripts

<!-- SPDX-License-Identifier: CC-BY-NC-4.0 -->
<!-- Copyright David Lewis -->

Loaded when a file under its `paths:` is read; `CLAUDE.md` says to read it first for any work on tables, migrations, season setup or imports.

All stats are computed on each request from `matchup_entries`. The only derived data stored are the JSON snapshots.

## Core tables

| Table | Columns |
|---|---|
| `bowlers` | id, last_name, first_name, nickname, email, is_editor, career_notes |
| `seasons` | id, name, start_date, num_weeks, half_boundary_week (11), handicap_base (200), handicap_factor (0.9), blind_scratch (125), blind_handicap (60), is_active, bowling_format, venue, arrival_time, start_time, home_message, mobile_show_dues, mobile_show_banquet, name_* and desc_* per post-season event |
| `teams` | id, season_id, number (1–4), name, captain_name |
| `roster` | bowler_id, season_id, team_id, active, prior_handicap, joined_week, dues_paid, dues_method, dues_date, dues_note |
| `schedule` | season_id, week_num, matchup_num (1–4), team1_id, team2_id, lane_pair |
| `weeks` | season_id, week_num, date, is_position_night, is_cancelled, is_entered, notes, tournament_type, notif_tomorrow_sent, notif_tonight_sent, notif_scores_sent |
| `matchup_entries` | season_id, week_num, matchup_num, team_id, bowler_id, is_blind, lane_side (A/B), game1–game6 |
| `team_points` | season_id, week_num, matchup_num, team_id, points_earned |
| `tournament_entries` | season_id, week_num, bowler_id (nullable), guest_name (nullable), game1–game5, handicap, place (1/2/3, nullable) |
| `snapshots` | season_id, week_num, snapshot_json, created_at |

Other tables: `league_settings`, `payout_configs`, `banquet_configs`, `banquet_attendees`, `club_championship_results`, `viewer_permissions`, `push_subscriptions`, `chat_log`, `request_log`, `linked_accounts`, `login_otps`, `magic_link_tokens`, `webauthn_credentials`. Their subsystem files describe them.

## Notes by table

1. **`bowlers`** rows are never deleted. `career_notes` holds extra prize rows for the Lifetime Achievement certificate, one per line, as `Label | Score detail` or `Label` alone. It is edited at Admin → Edit Bowler → "Lifetime Award — Extra Lines", and its rows appear first in the lifetime prize list.
2. **`seasons.bowling_format`** is `single` (games 1–3, 8 lanes) or `double` (games 1–6, 4 lanes). 2024-2025 onward are `single`.
3. **`seasons.venue`** is `mountain_lakes_club` through 2023-2024 and `boonton_lanes` from 2024-2025.
4. **Tournament display names** are the `seasons.name_club_championship`, `name_indiv_scratch`, `name_indiv_hcp_1`, `name_indiv_hcp_2` and `name_banquet` columns, with `desc_*` text for the home page. They are stored in the DB so personal names stay out of the repo. `Season.tournament_labels` is a read-only property over them.
5. **`roster`** dues columns track season dues for active bowlers. `DUES_METHODS` in `models.py` is cash, check, venmo, zelle.
6. **`matchup_entries.matchup_num`** (1–4) identifies the lane pair and decides scoring. `EXTRA_MATCHUP_NUM` (5) marks an extra bowler on a fifth lane. One row per bowler-week is not guaranteed; read through `merge_week_entries()` (see `.claude/rules/scoring-entry.md`).
7. **`team_points.points_earned`** is a Float, because a tie splits a point into halves.
8. **`tournament_entries.place`** is set for historical imports and for placements entered at Admin → Tournament Placements.
9. **`schedule`** rows for the post-season can have `team1_id` and `team2_id` NULL.
10. **`league_settings`** has a single row (id=1) with `league_name`, `use_nickname`, `show_captain_name`, `invite_message`, `prizes_min_games` (default 9) and `prizes_top10` (default 0). Update it with explicit SQL: `db.session.execute(text('UPDATE league_settings SET prizes_min_games=:mg, prizes_top10=:t10 WHERE id=1'), {...})`. ORM attribute assignment plus commit is unreliable for this table; it does not mark the object dirty.
11. **`viewer_permissions`** maps an endpoint to `viewer_accessible`. Admin → Viewer Permissions (`/admin/viewer-access`) edits it, and `_VIEWER_DEFAULTS` in `app.py` seeds it.

## Migrations

`_migrate_db()` in `app.py` runs on every gunicorn start. Each statement sits in a try/except so a re-run is safe. It holds only idempotent schema statements (`ALTER`, `CREATE`, `INSERT OR IGNORE`) and key renames. Never add a data fix scoped to the active season: it re-applies to whichever season is active at the next restart.

The same function backfills post-season weeks. A season whose highest week equals `num_weeks` gets the four tournament weeks. An active season that has the four tournament weeks and no banquet gets a week 27 `banquet` row.

## Seasons in the DB

| Seasons | ids | Venue | Source |
|---|---|---|---|
| 2003-2004 | 23 | `mountain_lakes_club` | Imported after the seed script's list, which starts at 2004-2005 |
| 2004-2005 to 2016-2017 | 10–22 | `mountain_lakes_club` | `seed_historical_seasons.py` |
| 2017-2018 to 2023-2024 | 3–8 | `mountain_lakes_club` | `seed_historical_seasons.py` |
| 2024-2025 | 9 | `boonton_lanes` | `seed_historical_seasons.py` |
| 2025-2026 | 2 | `boonton_lanes` | `seed_historical.py`, `seed_week.py`, then live entry |
| 2026-2027 (active) | 1 | `boonton_lanes` | `seed_from_xls.py`, `seed_schedule.py`, live entry |

1. There was no 2020-2021 season. 2019-2020 is the COVID season: its tournament week rows exist and hold no tournament entries.
2. Historical seasons hold regular scores plus tournament 1st, 2nd and 3rd place entries with `place` set.
3. Historical seasons have 26 weeks: 22 regular, then weeks 23–26 for the four tournaments. 2025-2026 and 2026-2027 also have week 27, the banquet.
4. 2025-2026 is complete: 22 regular weeks and tournament weeks 23–26 are entered. Its `TeamPoints` came from the spreadsheet.
5. `TeamPoints` for historical seasons come from the spreadsheet and are not recomputed from scores.
6. Historical data uses `matchup_num = team_number` as a simplification. The Assign Matchups admin tool corrects it per week.
7. 2026-2027 has a schedule for weeks 1–10 and 12–21; position nights 11 and 22 assign themselves. All 27 week dates are set. Week 27 (2027-05-10) is a placeholder seven days after week 26 until Admin → Week Dates sets the banquet date.
8. The 2026-2027 `prior_handicap` values are the handicaps in force after the 2025-2026 regular season, from `calculate_handicap(bowler_id, prior_season_id, for_week=23)`. Bowlers with under 6 games that season keep their carried value.

## Season activation

No admin route activates an existing season. `new_season` sets `is_active` only on the season it creates. To activate one by hand, back up first (`~/bin/backup-bowling.sh`), then run:

```sql
UPDATE seasons SET is_active = CASE WHEN name='2026-2027' THEN 1 ELSE 0 END;
```

Every request re-reads `is_active`, so no restart is needed. `SEASON_ROLLOVER_PLAN.md` is the design for a wizard that would replace this.

## Seed scripts

Run them natively on the Mac with the Flask app stopped. The source workbooks are in `~/OneDrive - DGLC/Claude/Historic Scoresheets/`, with the historical seasons under `Bowling Spreadsheets/`. The workbooks hold personal information and never enter the repo.

| Script | Purpose |
|---|---|
| `seed_from_xls.py <xlsx>` | Seeds roster and prior handicaps from the `wkly alpha` sheet |
| `seed_schedule.py` | Seeds the lane-assignment schedule for the active season from a DOCX |
| `seed_historical.py <xlsx>` | Seeds the 2025-2026 structure: season, teams, bowlers, roster, weeks, schedule |
| `seed_week.py <week_num> <xlsx>` | Imports one week's scores, verifies the lane assignment, saves a snapshot |
| `seed_all_weeks.py` | Runs `seed_historical.py`, then `seed_week.py` for weeks 1–21 |
| `seed_historical_seasons.py` | Imports the 20 seasons 2004-2005 to 2024-2025; skips seasons that exist |
| `backfill_tournament_winners.py` | Re-reads the XLS Payout Formula sheets to backfill 2nd and 3rd place; safe to re-run |

Admin → Import Season (`/admin/import_season`) uploads one XLS and seeds a full historical season through the web UI. It reads `wkly alpha` for the roster, the individual bowler sheets for scores and `team scoring` for standings.

In a source workbook, the "final handicap" tab holds the prior season's data. Comparing a season's DB rows against it produces false mismatches.

## Reference docs

| Doc | Covers |
|---|---|
| `docs/history.md` | Season seeding and activation dates, roster counts, import verification |
| `SEASON_ROLLOVER_PLAN.md` | Rollover wizard design |
| `README.md` | Public data-model summary |
