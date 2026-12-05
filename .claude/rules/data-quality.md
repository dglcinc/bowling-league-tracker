---
paths:
  - "fix_bowler_merges.py"
  - "fix_tournament_year_shift.py"
  - "repair_tournament_winners.py"
  - "seed_historical_seasons.py"
  - "templates/admin/all_bowlers.html"
  - "templates/admin/edit_bowler.html"
---

# Data quality: bowler records

<!-- SPDX-License-Identifier: CC-BY-NC-4.0 -->
<!-- Copyright David Lewis -->

Loaded when a file under its `paths:` is read; `CLAUDE.md` says to read it first for any work on bowler records, duplicates or historical imports. Bowlers are named here by `bowlers.id` only, because names stay out of the repo; look the id up in the DB.

## Name gaps the source data cannot fill

| Bowler id | Gap |
|---|---|
| 244 | `first_name` is two letters, truncated in the 2007-2008 spreadsheet |
| 185, 186, 201, 214 | No first name in any XLS file |

1. Id 244 needs a manual lookup outside the spreadsheets; the XLS shows the same truncated value.
2. The four early bowlers cannot be fixed from the existing spreadsheets.

## Same-surname pairs that are separate bowlers

Each pair below is two distinct people with separate records and distinguishable histories. Do not merge them.

| Ids | Note |
|---|---|
| 105, 280 | Both first names correct |
| 97, 295 | Both first names correct |
| 34, 90 | Id 90 bowled 2015 to 2020 only |
| 16, 17 | |
| 12, 13 | |
| 18, 19 | Id 172, a former duplicate of one of these, is gone from the DB |

No merges are pending.

## Score imports checked against the workbooks

The DB matches the individual bowler sheets for these bowler-seasons, which hold fewer weeks than a full season because the bowler bowled fewer weeks: id 234 in 2010-2011, id 69 in 2015-2016, and ids 98, 115 and 90 in 2016-2017.

When checking an import, compare against the individual bowler sheets. The workbook's "final handicap" tab holds the prior season's data and produces false mismatches.

## Merge procedure for a real duplicate

1. Find both `Bowler` rows.
2. Re-point every foreign key to the canonical record. `models.py` has these keys to `bowlers.id`: `bowler_id` on `Roster`, `MatchupEntry`, `TournamentEntry`, `LinkedAccount`, `LoginOtp`, `MagicLinkToken`, `WebAuthnCredential`, `PushSubscription`, `BanquetAttendee` and `RequestLog`, and `ChatLog.user_id`. `roster` has a unique constraint on (bowler_id, season_id), so resolve a season both records share before re-pointing.
3. Delete the duplicate.

Back up first (`~/bin/backup-bowling.sh`) and run the change natively on the Mac.

## Reference docs

| Doc | Covers |
|---|---|
| `docs/history.md` | The 2026-04-26 verification pass |
