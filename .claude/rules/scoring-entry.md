---
paths:
  - "calculations.py"
  - "routes/entry.py"
  - "templates/entry/**"
  - "snapshots.py"
  - "tests/test_team_scoring.py"
---

# League format, scoring, handicaps and score entry

<!-- SPDX-License-Identifier: CC-BY-NC-4.0 -->
<!-- Copyright David Lewis -->

Loaded when a file under its `paths:` is read; `CLAUDE.md` says to read it first for any work on league rules, points, handicaps, blinds or the entry pages.

## Weekly format

- Four matchups a week, each on one pair of lanes, with one score sheet per lane pair.
- Each team is split across two of the four matchups at the same time.
- Each matchup has 2 teams and up to 3 games (a series).

## Score sheet

- The sheet has two columns, one team per side.
- Teams need equal player counts per lane. A short team adds a **blind**: scratch 125 and handicap 60 per game, configurable per season (`Season.blind_scratch`, `Season.blind_handicap`).
- Each player has 6 game slots per week. Games 1–3 are the session in use; games 4–6 belong to the legacy `double` format.
- The blind is a dropdown option (`value="BLIND"`) in the bowler selector. Its scratch score fills into each game once that game has started.

## Points per matchup, regular weeks

- One point per game goes to the team with the higher handicap pinfall, up to 3 points.
- One point for the series goes to the team with the higher total handicap wood.
- A tied game or a tied series splits its point, 0.5 to each team. On a position night a tie gives each team 1 of the 2 points. `score_matchup` and `score_position_night` award the split.
- A game or a series with no pins on either side awards no points, so a sheet saved after game 1 leaves games 2 and 3 unscored.
- A matchup is worth at most 4 points. Each team plays 2 matchups, so the weekly maximum is 8 per team.
- Forfeit: when a team has no players on a sheet, the present team wins all 4 points.
- Templates print points through the `points` Jinja filter (registered in `app.py`). It shows whole numbers bare and a split as `4.5`. Use it for every points cell.

## Position nights (weeks 11 and 22)

- Points aggregate across all 4 sheets for each team pairing.
- Per game, the team with the higher aggregate handicap total wins **2 points**, 6 possible over 3 games.
- The series total is worth 2 more points to the team with the higher aggregate wood.
- A pairing is worth at most 8 points, 16 for the week, the same weekly maximum as a regular week.
- Standings set the lanes: the top two teams play each other and the bottom two play each other.
- Assignment is automatic. Whenever the prior week's scores are saved, `auto_assign_position_night()` in `calculations.py` rewrites the position night's `ScheduleEntry` rows, as long as the position night has not been entered.

## Post-season (weeks 23–27)

Five weeks follow every regular season: four tournaments, then the banquet. The order below is the default. Admin → Week Dates reorders them with no structural change.

| Week | `tournament_type` | Event | Format |
|---|---|---|---|
| 23 | `club_championship` | Club Championship | Team, scored as a position night |
| 24 | `indiv_scratch` | Harry E. Russell Championship | Individual scratch, 5 games |
| 25 | `indiv_hcp_1` | Handicap tournament 1 | Individual handicap, 3 games |
| 26 | `indiv_hcp_2` | Handicap tournament 2 | Individual handicap, 3 games |
| 27 | `banquet` | End of Season Banquet | Not scored |

1. **Club Championship** has `is_position_night=True`, uses the normal matchup entry and takes its lanes from standings. Its `ScheduleEntry` rows can have `team1_id` and `team2_id` NULL, because all four teams bowl with no fixed pairing. `score_position_night` skips null-team entries, and `position_entry` falls back to all season teams when `scheds[0].team1` or `.team2` is None.
2. **Club Championship finalists**: `tournament_placement` in `routes/admin.py` compares the first-half and second-half points leaders. Two different teams are the finalists. When one team won both halves, it plays the second-place team of the second half; it does not win automatically.
3. **Harry E. Russell Championship**: the entry dropdown lists the top-10 qualifiers (30 or more regular-season games, active on the roster, highest averages) and a write-in. All-time winners (`place=1`) who are not current qualifiers appear in a "Past Champions" optgroup, whether rostered below 30 games or off the roster. The entry page starts with 10 rows. The desktop and mobile home pages show the qualifiers list while the event is upcoming. The helpers are `get_hr_qualifiers()` and `get_hr_past_champions()` in `calculations.py`.
4. **Handicap tournaments**: active bowlers plus a write-in.
5. **Banquet**: see `.claude/rules/admin-email.md`.

Display names are per season, set at Admin → Week Dates and stored in the `seasons.name_*` columns; `Season.tournament_labels` is a property that maps each internal key to its name. The two handicap tournaments carry these names in the DB:

| Seasons | `indiv_hcp_1` | `indiv_hcp_2` |
|---|---|---|
| Through 2022-2023 | Buz Bedford Championship | Rose Bowl |
| 2023-2024, 2024-2025 | Shep Belyea Open | Chad Harris Memorial Bowl |
| 2025-2026 onward | Chad Harris Memorial Bowl | Shep Belyea Open |

Tournament scores live in `tournament_entries`. Every tournament week is excluded from `get_bowler_entries`, so tournaments never affect season averages or handicaps. Top-3 placements can also be set at Admin → Tournament Placements, which stores dummy scores 300, 200 and 100 in `game1` so the prizes page orders them.

## Handicap

**Case 1, established bowler (6 or more cumulative games):**
```
handicap = ROUND((200 - prior_week_running_avg) * 0.9)
```

**Case 2, new bowler with no prior-year handicap (under 6 games):**
```
handicap = ROUND((200 - tonight_avg) * 0.9)
```

**Case 3, returning bowler with a prior-year handicap (under 6 games):**
```
handicap = prior_year_handicap      (unchanged until 6 games are reached)
```

The base (200) and factor (0.9) are `Season.handicap_base` and `Season.handicap_factor`. A bowler averaging above 200 gets a negative handicap (208 gives −7). This is intended.

`calculate_handicap` rounds the running average first, then applies `round((200 - avg) * 0.9)` with Python's `round()`, which rounds half to even. For averages 115, 135, 155 and 175 the product ends in .5, and Python gives the even number (135 gives 58) where Excel's ROUND gives 59. The rule is app-wide and the 2026-2027 prior handicaps were computed with it.

**"Use This Handicap" on the print sheet:** show the prior-year handicap while cumulative games are 3 or fewer, then the calculated handicap. The 6-game threshold governs the calculation; the 3-game threshold governs this display only.

**Total wood (recon):**
```
total_wood = sum over all entries of: total_pins + (handicap × game_count)
```
Blind entries use `season.blind_handicap` per game. Real bowlers use their calculated handicap.

**High series with handicap:**
```
winning_set = whichever of games 1–3 or 4–6 had the higher scratch total
high_series_hcp = high_series_scratch + (handicap × games_in_winning_set)
```

## Helpers in `calculations.py`

- `merge_week_entries(entries)` collapses a bowler's rows for one week into a `BowlerWeek` that keeps game slots. `get_bowler_entries`, `get_bowler_entries_bulk` and `get_weekly_prizes` return merged rows, so averages, handicaps, highs and prizes see one week. New code that reads `MatchupEntry` per bowler-week from the DB passes it through this function.
- `entry_game_slots(entry, season)` returns the three slots for any row. A blind scores `blind_scratch` in each filled slot, and a blind row with no games stored covers all three. `score_matchup`, `score_position_night` and `get_position_night_breakdown` read slots through it. New team-total code does the same.
- Team game totals read `game1`–`game3` by slot, so a bowler who skipped game 1 has his second game counted in game 2.
- `entry_handicap(entry, season, season_id, week_num, entries_by_bowler=None)` and `entry_total_wood(...)` hold the blind and non-blind handicap expression in one place.
- `get_bowler_entries_bulk(bowler_ids, season_id)` fetches season entries for N bowlers in 2 queries. Pass the result as `entries_by_bowler` to avoid one query per bowler.
- `handicap_from_tonight(bowler_id, season_id, for_week)` is true for a bowler with no prior handicap and under six games.
- `build_leaders_list(season_id, through_week, min_games, top10)` returns `(leaders, avg_rows)`.
- `get_latest_entered_week(season_id, exclude_cancelled=False)` replaces inline `Week.query.filter_by(is_entered=True)` lookups.
- `get_bowler_stats()` names the average `running_avg` and the games count `cumulative_games`. It also returns `ytd_high_*_week` fields.

## Entry routes (`entry_bp`, `/entry/season/<id>/...`)

| Endpoint | Purpose |
|---|---|
| `week_list` | Pick a week; cancel or uncancel toggle per row |
| `week_entry` | Week summary: matchup cards, recon totals, prize results, cancel button |
| `matchup_entry` | Score form for one lane pair |
| `position_entry` | Score form for one position-night pairing |
| `extra_entry` | Extra bowlers on a fifth lane (`.../week/<n>/extras`) |
| `reconcile` | Blind reconciliation view |
| `toggle_cancelled` | POST to cancel or uncancel a week |
| `tournament_entry` | Individual tournament scores with live JS rankings |
| `banquet_entry`, `banquet_update` | Banquet attendance and payment |

`matchup_entry` saves points on POST and triggers the position-night assignment. Games 4–6 are hidden for the `single` format. Every scoring POST (`matchup_entry`, `extra_entry`, `position_entry`, `tournament_entry`) calls `cache.clear()` after it sets `week.is_entered = True`; keep that in any new scoring path.

## Lineup changes mid-series

Enter the departing bowler's games in the slots he bowled. Add a second Blind row with 125 only in the games the blind covered, and clear the auto-filled slots. `tests/test_team_scoring.py` covers partial blinds and ties on a scratch DB.

## Live totals on the entry pages

`templates/entry/_live_totals.html` is included by `matchup_entry.html` and `position_entry.html`. It shows each team's handicap total per game, the series and the margin in a bar fixed to the bottom of the form. It recomputes on every keystroke from all rows with a `select.bowler-select`, so the lane pairs of a position night add up.

A game is started once a rostered bowler on either team has a score in it. A blind counts, and its 125 is filled in, only in started games. Bowlers flagged `tonight` in `roster_data` (from `handicap_from_tonight()`) get their handicap recomputed from the typed scores with Python-style half-even rounding. The arithmetic mirrors `score_matchup`; change the two together. The server scores stored rows as stored: a blind saved with 125 in a game no one bowled still counts.

## Extra bowlers

When a team has more than 8 bowlers, the extras bowl individually on another lane. They are stored as `MatchupEntry` rows with `matchup_num = EXTRA_MATCHUP_NUM` (5, in `models.py`) and `team_id` from the bowler's roster row. No `ScheduleEntry` has matchup 5, so `score_matchup` and `score_position_night` never see them: they earn no game points, no series points and no matchup wood. Their games count toward averages, handicaps and weekly prizes.

- The week page shows a fifth "Extra Bowlers" card on regular weeks and position nights.
- The form starts with 4 rows plus Add Row. The pick list is every active bowler, because a bowler can rotate between a matchup and the extra lane.
- Games go in the slot they were bowled in. Saving warns when a slot is filled both here and on a matchup sheet.
- Saving re-scores the week's stored `TeamPoints` in place (`_rescore_saved_points`), because extra games change tonight's average, and so the handicap, of a new bowler with no prior handicap.
- Recon totals (week page, reconcile, prizes page, print batch) and Assign Matchups exclude lane 5.

## Tournament entry form

- All three individual types render `max(existing + 5, 10)` rows.
- The POST handler keeps rows that have a bowler or a guest name with no scores, as a names-only draft. `week.is_entered` is set only when at least one score is present, so a draft does not fire the "scores posted" push notification.
- New rows are made by cloning `firstSelect.innerHTML`, so `<optgroup>` elements in the Jinja template carry into added rows. The new row's select is reset with `sel.selectedIndex = 0`. Keep that; `sel.value = ''` fails when the cloned HTML carries a `selected` attribute.

## Snapshots

`snapshots.py` writes a JSON snapshot after each week is fully entered: a file in `~/bowling-data/snapshots/` (`config.get_snapshot_dir()`, next to the DB) and a row in the `snapshots` table. Apart from these snapshots, nothing derived is stored; all stats are computed from `matchup_entries` on each request.

## Reference docs

| Doc | Covers |
|---|---|
| `docs/history.md` | Rescored weeks, scoring rule changes by date |
| `README.md` | Public description of the scoring rules |
