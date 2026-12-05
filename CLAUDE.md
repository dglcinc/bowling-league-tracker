# Bowling League Tracker — Project Context

> Working style, prose style and GitHub conventions are in the global context, `~/.claude/CLAUDE.md`.

## What This Project Is

A Flask web application that runs the **Mountain Lakes Men's Bowling League**: score entry, handicaps, standings, weekly prizes, end-of-season payout, records, email to the league and a mobile view with push notifications. It replaced an Excel workbook, which holds personal information and stays out of the repo.

The league has 4 teams and about 60 bowlers on a season's roster, some 40 of them active. A season is 22 regular weeks (position nights in weeks 11 and 22), four tournament weeks (23–26) and a banquet (week 27). The active season is 2026-2027 at Boonton Lanes.

**Licensing:** code and templates are PolyForm Noncommercial 1.0.0 (`LICENSE`), `docs/` is CC BY-NC 4.0 (`LICENSE-DOCS`). A new source file starts with `SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0` and `Copyright David Lewis` in its comment syntax; in a template that is a `{# ... #}` comment above `{% extends %}`. A new doc in `docs/` starts with the same two lines as HTML comments naming `CC-BY-NC-4.0`.

## Stack

- Python 3.11, Flask on port 5001, SQLAlchemy, SQLite, gunicorn (2 workers) in production.
- Bootstrap 5 and Jinja2 with plain JavaScript. No JS framework.
- Flask-Login, Flask-Limiter (`memory://` storage), Flask-Caching (`SimpleCache`, 600 s default).
- Email through Microsoft Graph (`msal`), PDFs through WeasyPrint, Web Push through `pywebpush`, the stats assistant through the `anthropic` SDK.
- `enumerate` is a Jinja global: write `enumerate(x)`, never `x | enumerate`.

## Running and Testing

```bash
pip install -r requirements.txt
python app.py                                   # development server on port 5001

# Tests: run each module alone
python3 -m unittest tests.test_team_scoring     # builds its own scratch DB
python3 -m unittest tests.test_chat_tools

# Before merging any change to routes/admin.py
python3.11 -m pyflakes routes/admin.py | grep undefined

# Route crawl as editor and as viewer, after a significant change
python3 crawl_routes.py
```

Local scripts need `PYTHONPATH=$PWD` and `BOWLING_DB_DIR` pointing at a scratch directory. `config.get_db_path()` honours `BOWLING_DB_DIR`; without it the DB is `~/bowling-data/league.db`, which on this machine is production. `gen_magic_link.py [bowler_id]` prints a sign-in link when email is not configured.

On the dev Mac, anything that builds a PDF needs `export DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib WEASYPRINT_DLL_DIRECTORIES=/opt/homebrew/lib` first. Production already works.

## Production

| Item | Value |
|---|---|
| URL | `https://mlb.dglc.com` |
| App host | Mac Mini M4, `utilityserver@10.0.0.84`, SSH alias `macmini` |
| App service | launchd `com.dglc.bowling-app`, gunicorn `wsgi:app` on `0.0.0.0:5001` |
| Proxy and TLS | nginx on the Pi, `pi@10.0.0.82`, `/etc/nginx/sites-available/mlb.dglc.com` |
| Database | `~/bowling-data/league.db` on the Mac Mini |
| Backups | `~/bin/backup-bowling.sh` → `~/bowling-data/backups/`, 03:00 daily |
| Logs | `/tmp/bowling-app.err` (worker boots, tracebacks), `/tmp/bowling-app.log` (stdout), `/tmp/bowling-access.log` |
| Health | `/healthz`, probed every 5 min by `com.dglc.bowling-health` |
| Push sender | `com.dglc.bowling-notify`, every 10 min |

Claude Code runs on the production server itself. Run commands locally; do not SSH to `10.0.0.84`. From any other machine the SSH user is `utilityserver`.

```bash
~/bin/deploy-bowling.sh                 # on the Mac Mini; from the dev Mac: ssh macmini '~/bin/deploy-bowling.sh'
tail -5 /tmp/bowling-app.err            # confirm fresh worker boot timestamps after every deploy
~/bin/preview-bowling.sh <branch>       # preview a branch on port 5002 against a copy of the DB
~/bin/preview-bowling.sh stop
~/bin/backup-bowling.sh                 # before any manual SQL
```

The deploy script aborts before the restart when `git pull` fails, and production then keeps the old code. The recovery steps, the launchd agents and the health check are in `.claude/rules/deployment-ops.md`.

## Key File Locations

| Path | Holds |
|---|---|
| `app.py` | `create_app()`, `_migrate_db()`, `_VIEWER_DEFAULTS`, the mobile redirect, request logging, `/healthz` |
| `models.py` | All models, `EXTRA_MATCHUP_NUM`, `DUES_METHODS` |
| `calculations.py` | Handicaps, matchup and position-night scoring, stats, prizes, records helpers |
| `routes/entry.py` | Score, tournament and banquet entry (`/entry`) |
| `routes/reports.py`, `routes/records.py` | Reports, records, bowler directory, lifetime award (`/reports`) |
| `routes/admin.py` | Seasons, roster, dues, schedule, every email flow, backups (`/admin`) |
| `routes/payout.py` | Payout and award certificates (`/payout`) |
| `routes/mobile.py`, `routes/auth.py` | Mobile pages and push (`/m`), login and passkeys (`/auth`) |
| `routes/chat.py`, `chat_tools.py` | Stats assistant (`/chat`) |
| `config.py`, `extensions.py`, `wsgi.py` | DB path and settings, shared extensions, gunicorn entry point |
| `send_notifications.py`, `check_health.py` | launchd jobs, with `com.dglc.bowling-*.plist` |
| `seed_*.py`, `backfill_*.py`, `fix_*.py`, `repair_*.py` | One-off data scripts; run with the app stopped |
| `tests/` | `test_team_scoring.py`, `test_chat_tools.py` |
| `SEASON_ROLLOVER_PLAN.md` | Design for the season rollover wizard, which is not built |
| `bowling-ios-app.md` | Native iOS plan (not started) and the PWA addendum that was built |
| `.env` (gitignored) | Graph, Turnstile, WebAuthn, VAPID, `ANTHROPIC_API_KEY`, `SECRET_KEY` |
| `DEPLOYMENT.md` (gitignored) | Full server setup guide; absent from the Mac Mini clone |

## Topic files: read before working

This file holds what every session needs. The rules for each subsystem are in `.claude/rules/`, and each file loads by itself when a file under its `paths:` is read. **When the work touches a topic below and its file is not already in context, read it first**, including for work done in the database or on the server, where no repo file triggers the load.

| Topic | Read first |
|---|---|
| League format, points, handicap formulas, blinds, extra bowlers, score entry pages, tournaments entry | `.claude/rules/scoring-entry.md` |
| Tables, columns, migrations, seasons in the DB, seed scripts, season activation | `.claude/rules/data-model.md` |
| Bowler name gaps, same-surname pairs, the merge procedure | `.claude/rules/data-quality.md` |
| Admin pages, roster, dues, payment status, banquet, every email flow | `.claude/rules/admin-email.md` |
| Weekly Alpha and the other season stats pages, prizes page, print batch, records, bowler directory, sortable tables, the season selector | `.claude/rules/stats-records.md` |
| Payout waterfall, payout summary, award and lifetime certificates, their print CSS | `.claude/rules/payout-awards.md` |
| Stats assistant: `/chat`, the Ask tab, tools, `query_db` | `.claude/rules/chat-assistant.md` |
| Mobile pages, PWA, push notifications, login, passkeys, rate limits | `.claude/rules/mobile-push-auth.md` |
| Deploy, launchd agents, health check, backups, preview, logs, traffic audit, sending email from a shell | `.claude/rules/deployment-ops.md` |

Dated history (incidents, deployments, data fixes, the reasons behind some rules) is in `docs/history.md`. `docs/payout-implementation-plan.md` is the original payout design.

## Hard rules

These hold whatever the task, whether or not a topic file is loaded.

1. **No personal information in the repo.** No player names, no team names (they are surnames), no email addresses, in code, comments, tests, documents, commit messages or PR text. Names render from the DB at request time.
2. **Never write to `~/bowling-data/league.db` from a test or an ad-hoc script.** Set `BOWLING_DB_DIR` to a scratch copy. Run `~/bin/backup-bowling.sh` before any manual SQL on production.
3. **SQLite writes run natively on the Mac**, never from a VM mount. VirtioFS file locking does not support SQLite. The DB never goes in OneDrive or iCloud.
4. **`_migrate_db()` runs on every gunicorn start.** It holds only idempotent schema statements (`ALTER`, `CREATE`, `INSERT OR IGNORE`) and key renames. A data fix scoped to the active season re-applies to whichever season is active at the next restart.
5. **Read bowler-weeks through `merge_week_entries()` and team game slots through `entry_game_slots()`.** One row per bowler-week is not guaranteed, and a blind can cover part of a series.
6. **`score_matchup` and the live totals in `templates/entry/_live_totals.html` hold the same arithmetic.** Change the two together.
7. **Print points through the `points` Jinja filter**, never `| int`, which drops the half of a split point.
8. **Call `cache.clear()` after setting `week.is_entered = True`** in every scoring POST.
9. **Handicap rounding is Python's `round()`** (half to even). Changing it alters in-season handicaps.
10. **A new email path calls `_review_email()` and `_send_reviewed_email()`.** Do not copy the send code. The tests stub `_send_via_graph`, so run pyflakes on `routes/admin.py` before merging.
11. **Do not change the print CSS of `templates/payout/award_page.html` or `summary.html`** before reading `.claude/rules/payout-awards.md`. The pagination recipe there is the only one that prints correctly in both Chrome and Safari.
12. **VAPID keys never change** after the first subscriber; every push subscription would break.
13. **`wsgi.py` stays in the repo root.** The launchd plist starts `wsgi:app`.
14. **After every deploy, confirm fresh worker boot timestamps** in `/tmp/bowling-app.err`.
15. **`pkill -f "gunicorn.*wsgi"` restarts production and also kills a running preview.**

## Still to Build

- Season rollover wizard (`SEASON_ROLLOVER_PLAN.md`). Until it exists, a season is activated by hand; see `.claude/rules/data-model.md`.

## Git Workflow

`CLAUDE.md` and `.claude/rules/` push directly to `main`. All other code and documentation changes use a feature branch and a PR.

The repo is `dglcinc/bowling-league-tracker` (private), cloned at `~/github/bowling-league-tracker`. The `origin` remote is HTTPS (`https://github.com/dglcinc/bowling-league-tracker.git`) with `gh auth setup-git` as the credential helper. Use the stored `gh` keyring credential as it is (`gh auth status` shows account `dglcinc`); the remote URL holds no token. `.gitignore` excludes `.claude/` except `.claude/rules/`.

## Keeping These Files Current

`CLAUDE.md` loads in every session, so keep it under 12,000 characters; the save-context skill refuses anything over 30,000. A new fact goes to the narrowest place that holds it:

- **An incident, a deployment date, a data fix, a date-stamped count or the reasoning behind a rule** goes in `docs/history.md`, newest first.
- **A rule or a description for one subsystem** goes in that subsystem's file in `.claude/rules/`, as a sentence or two. A new rules file needs `paths:` frontmatter whose globs match tracked files, and a row in the routing table above. Keep each rules file under 40,000 characters.
- **This file changes only for** a new or retired service or host (Production), a new command for running, testing or deploying, a new key file, a new topic file, a new season becoming active, or a prohibition that must hold in every session (Hard rules).

Merged PRs are recorded by `git log` and `gh pr list`; do not list them here. Write each passage as the current position. The before and after belong in the commit message.
