---
paths:
  - "routes/mobile.py"
  - "routes/auth.py"
  - "templates/mobile/**"
  - "templates/auth/**"
  - "static/sw.js"
  - "static/manifest.json"
  - "send_notifications.py"
  - "com.dglc.bowling-notify.plist"
  - "extensions.py"
  - "gen_magic_link.py"
  - "generate_icons.py"
  - "bowling-ios-app.md"
---

# Mobile pages, PWA, push notifications and login

<!-- SPDX-License-Identifier: CC-BY-NC-4.0 -->
<!-- Copyright David Lewis -->

Loaded when a file under its `paths:` is read; `CLAUDE.md` says to read it first for any work on the mobile pages, push notifications, login or rate limits.

## Mobile pages (`mobile_bp`, `/m/...`)

| Path | Page |
|---|---|
| `/m/` | Home: lane assignments, last week's results, standings, tournament state, Notes card, payment status boxes |
| `/m/standings` | Standings |
| `/m/scores`, `/m/scores/week/<n>` | Scores |
| `/m/schedule` | Schedule |
| `/m/me` | The bowler's stats, history and notification settings |
| `/m/prefer-desktop`, `/m/prefer-mobile` | Set or clear the `prefer_desktop` cookie |

The app ships `static/manifest.json` and `static/sw.js`, so it installs as a PWA on iOS, Android and desktop Chrome. The native iOS app planned in `bowling-ios-app.md` is not started; that file's PWA addendum describes what was built.

## Mobile redirect

`mobile_redirect` in `app.py` sends every endpoint outside `mobile.*` and `auth.*` to `mobile.home` for iPhone and Android phone user agents, unless the `prefer_desktop` cookie is set. A desktop page that renders well on a phone is listed in `_MOBILE_ALLOWED_ENDPOINTS` so phones reach it directly; the set holds `entry.banquet_entry` and `entry.banquet_update`. When a `<table>` works on phones, add the endpoint to that set and skip building a parallel `/m/` route.

## Push notifications

- `PushSubscription` (`push_subscriptions` table) holds the endpoint, the subscription JSON, the platform and three preference booleans.
- Routes: `/m/push/subscribe`, `/m/push/unsubscribe`, `/m/push/preferences`, `/m/push/vapid-public-key`.
- `send_notifications.py` is a standalone sender with three triggers.

| Trigger | When |
|---|---|
| `bowling_tomorrow` | 6 PM the evening before a bowl date |
| `bowling_tonight` | 9 AM on the bowl date |
| `scores_posted` | After a week's `is_entered` goes true |

- Per-week flags (`weeks.notif_tomorrow_sent`, `notif_tonight_sent`, `notif_scores_sent`) prevent duplicates.
- The launchd agent `com.dglc.bowling-notify` on the Mac Mini runs the sender every 10 minutes.
- VAPID keys are in `.env` (`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_PEM`, `VAPID_CLAIMS_EMAIL`). Never change them after the first subscriber.
- The Me tab walks through the iOS install prompt, the permission button and the three preference toggles.
- A names-only draft save on a tournament entry leaves `is_entered` false, so it sends no `scores_posted` notification.

## Login (`auth_bp`, `/auth/...`)

- A bowler signs in with an emailed 6-digit one-time code (valid 10 minutes), a magic link (valid 24 hours, single use) or a passkey. The remember cookie lasts 90 days.
- Cloudflare Turnstile guards the login form when its keys are set. With blank keys, verification is skipped.
- `Bowler.is_editor` separates editors from viewers. Viewer access per endpoint is in `viewer_permissions`.
- `login_manager.login_view = 'auth.login'` is set in `extensions.py`. Without it, `@login_required` calls `abort(401)` and users see a bare 401 page. If users report 401 pages on login flows, check that the setting is present and that `auth.login` resolves.
- `templates/auth/login.html` calls `startConditionalPasskey()` on every load of the login page. That POSTs `/auth/webauthn/authenticate/begin` to enable passkey autofill, and `complete` fires only when the user picks a passkey. A `begin` count far above the `complete` count in the request log is normal.
- `gen_magic_link.py [bowler_id]` prints a magic link from the command line. The preview script uses it.

## Rate limits

`extensions.py` configures Flask-Limiter with `storage_uri="memory://"`. Each gunicorn worker keeps its own counter, so the effective limit per IP is the configured limit times the worker count, 2× at the production setting. Set configured limits with that in mind, or move to a shared backend (Redis, memcached) if exact limits matter.

| Route | Limit |
|---|---|
| `POST /auth/login` | 5 per 15 minutes |
| `POST /auth/login/verify` | 10 per 15 minutes |
| `/auth/webauthn/authenticate/begin` | 20 per minute |
| `POST /chat/ask` | 20 per hour, 5 per minute |

## Reference docs

| Doc | Covers |
|---|---|
| `bowling-ios-app.md` | Native iOS plan and the PWA addendum |
| `README.md` | Environment variables, VAPID key generation |
