---
paths:
  - "wsgi.py"
  - "app.py"
  - "check_health.py"
  - "crawl_routes.py"
  - "com.dglc.bowling-health.plist"
  - "requirements.txt"
  - ".env.example"
---

# Deployment and operations

<!-- SPDX-License-Identifier: CC-BY-NC-4.0 -->
<!-- Copyright David Lewis -->

Loaded when a file under its `paths:` is read; `CLAUDE.md` says to read it first for any deploy, server, backup, log or traffic work, including work done only in a shell.

## Hosts

- Production is `https://mlb.dglc.com` on the Mac Mini M4 at `10.0.0.84`. The SSH username is always `utilityserver`, and the dev Mac's SSH alias is `macmini`.
- nginx and TLS run on the Pi at `10.0.0.82` (user `pi`), config `/etc/nginx/sites-available/mlb.dglc.com`, proxying to `10.0.0.84:5001`. The vhost has `client_max_body_size 8m` to match `Config.MAX_CONTENT_LENGTH`.
- Claude Code runs on the Mac Mini. Run commands locally there.
- `DEPLOYMENT.md` (gitignored) is the full setup guide. It is absent from the Mac Mini clone.

## App service

- launchd agent `com.dglc.bowling-app` runs `/opt/homebrew/bin/python3.11 -m gunicorn` with `wsgi:app`, bound to `0.0.0.0:5001`, 2 workers, timeout 120 s.
- `wsgi.py` is the entry point (`from app import create_app; app = create_app()`) and must stay in the repo root.
- The DB is `~/bowling-data/league.db`, on local disk. SQLite in a cloud-synced folder risks corruption. Snapshots are in `~/bowling-data/snapshots/`, and email attachment stashes in `~/bowling-data/tmp/`.
- SQLite writes run natively on the Mac. VirtioFS file locking in a VM mount does not support SQLite.

## Deploy

```bash
~/bin/deploy-bowling.sh                      # on the Mac Mini
ssh macmini '~/bin/deploy-bowling.sh'        # from the dev Mac
```

The script runs `git checkout main`, `git pull --ff-only`, then stops and starts `com.dglc.bowling-app`, all under `set -e`.

1. A failed pull aborts the script before the restart, and production keeps the old code with no error on the site. After every deploy, confirm fresh worker boot timestamps in `/tmp/bowling-app.err`.
2. When `main` is already current and only the restart is missing, run `launchctl stop com.dglc.bowling-app; sleep 1; launchctl start com.dglc.bowling-app`.
3. The `checkout main` is deliberate. A Ralph loop can leave the working directory on a feature branch, and the deploy must ship `main`.
4. `pkill -f "gunicorn.*wsgi"` also restarts the app, because launchd restarts it. That command kills a running preview too.
5. After editing the plist itself, reload it: `launchctl unload ~/Library/LaunchAgents/com.dglc.bowling-app.plist && launchctl load ~/Library/LaunchAgents/com.dglc.bowling-app.plist`. A gunicorn restart does not pick up plist changes.

## Preview a branch

`~/bin/preview-bowling.sh <branch>` checks the branch out, detached, in the `~/github/bowling-preview` worktree. It copies the production DB to `~/bowling-data-preview/league.db`, fresh on every start, and runs gunicorn on port 5002 with `BOWLING_DB_DIR` pointing at the copy. It prints the LAN URL and a magic-link sign-in for the editor. The log is `/tmp/bowling-preview.log`.

No `.env` is loaded there, so email, Turnstile, passkeys and the Ask tab are off. `preview-bowling.sh stop` ends it. Production on 5001 is untouched.

Test scripts that write set `BOWLING_DB_DIR` to a scratch copy. Never POST against `~/bowling-data/league.db`.

## launchd agents on the Mac Mini

| Agent | Runs | Schedule |
|---|---|---|
| `com.dglc.bowling-app` | gunicorn | Always |
| `com.dglc.bowling-backup` | `~/bin/backup-bowling.sh` | 03:00 daily |
| `com.dglc.bowling-health` | `check_health.py` | Every 5 min |
| `com.dglc.bowling-notify` | `send_notifications.py` | Every 10 min |
| `com.dglc.bowling-logrotate` | `~/bin/rotate-bowling-logs.sh` | 04:00 daily |
| `com.dglc.r53-updater` | `~/bin/update-r53.sh` | Every 10 min |

The repo holds copies of the health and notify plists. The others exist only in `~/Library/LaunchAgents/`.

## Backups

- `~/bin/backup-bowling.sh` writes `~/bowling-data/backups/league-YYYYMMDD-HHMM.db` with `sqlite3 .backup` and deletes files older than 30 days. Run it by hand before any manual SQL.
- The app also copies the DB to the same directory after committed writes, at most once a minute (`_do_backup` in `app.py`), and keeps the newest 30 `league-*.db` files there.
- Admin → Backup (`/admin/backup`) lists backups, takes one on demand and restores one.

## Logs

| File | Holds |
|---|---|
| `/tmp/bowling-app.err` | gunicorn stderr: worker boots and tracebacks |
| `/tmp/bowling-app.log` | gunicorn stdout |
| `/tmp/bowling-access.log` | gunicorn access log |
| `/tmp/bowling-health.log`, `.err` | Health check |
| `/tmp/bowling-notify.log`, `.err` | Push sender |
| `/tmp/bowling-backup.log`, `.err` | Nightly backup |
| `/tmp/bowling-preview.log` | Preview instance |

`rotate-bowling-logs.sh` truncates each app log to its last 5,000 lines. macOS clears `/tmp` on reboot.

## Health check

- `/healthz` is the public probe: no auth, no DB access and no `request_log` row. Do not point a health check at `/`; `index()` redirects unauthenticated callers to `/auth/login` and each probe then fills the access log.
- `check_health.py` makes two independent probes per run: `local` (`http://localhost:5001/healthz`, gunicorn on this host) and `public` (`https://mlb.dglc.com/healthz`, which covers DNS, the Pi's nginx, TLS and the app).
- Each probe emails the address in `RECIPIENT` (set in `check_health.py`) through the Graph API on its first failure and again on recovery. The sentinels `/tmp/bowling-health-down` (local) and `/tmp/bowling-health-public-down` (public) prevent repeat alerts.
- The public probe catches a Pi or network outage, during which the app stays up on the Mac and the local probe passes.

## DNS

`~/bin/update-r53.sh` updates the Route 53 A record for `mlb.dglc.com` when the public IP changes. It uses AWS profile `dglc-admin` and hosted zone `Z0225171IDMZU3O5FZM0`.

## Traffic auditing

- The `request_log` table is the authoritative record of in-app traffic: bowler_id, endpoint, path, status, remote_addr, user_agent. `app.py` skips the `healthz`, `static` and `admin.activity` endpoints. Admin → Activity shows it.
- Filter `WHERE user_agent NOT LIKE 'crawl_routes.py%'` to drop crawler runs. Crawl runs older than the `crawl_routes.py/1.0` user agent show as `Werkzeug/3.1.8` from `127.0.0.1`.
- nginx logs on the Pi are dominated by bot probes hitting the default vhost. Filter by `Host: mlb.dglc.com` first.

## Route crawler

`python3 crawl_routes.py [--verbose]` crawls every reachable GET route breadth-first with the Flask test client. The editor pass expects 200 everywhere. The viewer pass checks each page against the viewer ALLOW and DENY lists. Run it after significant changes. A full run writes 50,000 to 75,000 `request_log` rows, because the crawl expands season × bowler × week × query-string variants for both passes.

## Sending email from a shell

To send outside the web UI (for example an ad-hoc bulk send), wrap the call in a request context so `url_for(_external=True)` resolves:

```python
from app import create_app
app = create_app()
with app.app_context():
    with app.test_request_context('/', base_url='https://mlb.dglc.com'):
        # call send_otp_invite, send_otp, etc.
```

## WeasyPrint

Production on the Mac Mini builds PDFs with no extra setup. On the dev Mac, export `DYLD_FALLBACK_LIBRARY_PATH=/opt/homebrew/lib WEASYPRINT_DLL_DIRECTORIES=/opt/homebrew/lib` before running anything that builds a PDF.

## Reference docs

| Doc | Covers |
|---|---|
| `docs/history.md` | Outages, the deploy incidents and the dates of each safeguard |
| `README.md` | Requirements, environment variables, first-time setup |
