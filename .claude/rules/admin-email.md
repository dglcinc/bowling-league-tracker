---
paths:
  - "routes/admin.py"
  - "templates/admin/**"
  - "templates/entry/banquet_entry.html"
---

# Admin pages, roster, dues, banquet and email

<!-- SPDX-License-Identifier: CC-BY-NC-4.0 -->
<!-- Copyright David Lewis -->

Loaded when a file under its `paths:` is read; `CLAUDE.md` says to read it first for any work on admin pages or on any email the app sends.

## Admin routes (`admin_bp`, `/admin/...`)

| Endpoint | Purpose |
|---|---|
| `seasons`, `new_season`, `season_detail` | Season list, creation and the season manage page |
| `edit_team` | Team name and captain name (`Team.captain_name`); team badges on the season page link here |
| `add_bowler`, `edit_bowler`, `edit_roster`, `toggle_active` | Bowler and roster rows |
| `all_bowlers` | Every bowler across all seasons, with season badges and edit links |
| `schedule`, `save_schedule` | Lane-assignment schedule |
| `edit_weeks` | Week dates (a JS cascade adds 7 days), position-night flags, tournament types, venue, tournament display names |
| `banquet_config` | Banquet location, time and price |
| `tournament_placement` | 1st, 2nd and 3rd per individual tournament; Club Championship team places |
| `assign_matchups_list`, `assign_matchups` | Per-week tool that assigns bowlers to lane pair A or B |
| `import_season` | Upload an XLS and seed a full historical season |
| `mark_dues`, `payments_report`, `payment_email` | Season dues |
| `payment_status_report`, `payment_status_email`, `mobile_payment_display` | Payment status lists |
| `roster_report` | Roster page and PDF |
| `send_email`, `email_compose`, `mailing_list` | Ad-hoc email, weekly email, mailing list |
| `send_magic_links`, `send_bowler_otp`, `test_viewer_login` | Invitations and sign-in help |
| `save_home_message` | The season's home-page note (`Season.home_message`) |
| `league_settings`, `viewer_access` | League settings, viewer permissions |
| `backup_restore`, `backup_now`, `restore_backup` | DB backups from the UI |
| `activity` | Request log viewer |

`tournament_placement` stores dummy scores 300, 200 and 100 in `tournament_entries.game1` with `place` set, and calls `cache.clear()` so Records shows the placements at once.

## Season page (`season_detail.html`)

1. **Edit Bowler and Edit Roster are separate buttons** on the roster list. `edit_bowler` holds no roster fields.
2. **All filter**: rostered bowlers (active or inactive) and unrostered bowlers appear in one alphabetical list. An unrostered bowler shows as Inactive with an Add to Roster button.
3. **Team filter** (`?team=<team_id>`): a select beside the Active/All toggle narrows the roster table to one team, and the Active/All links carry the selection. An unknown or non-numeric id falls back to all teams. The invite modal's "team" mode resolves from `roster_map_json`, the full Active/All set built before the team filter, so inviting team B works while the table shows team A.
4. **Roster actions keep the filter.** `#rosterForm` carries a hidden `next` equal to the current `request.full_path`, and the Edit Bowler, Edit Roster and Add to Roster links pass the same value as `?next=`. Those routes, with `toggle_active`, `send_magic_links` and `mark_dues`, redirect through `_safe_next(season_id)`, which accepts only same-site paths (`_next_arg()`). A new per-row action does the same.
5. **No nested forms inside `#rosterForm`.** Browsers drop a nested `<form>` start tag, and then only the first row's button posts to the intended endpoint. The Activate/Deactivate toggle is a `formaction`/`formmethod` submit button on the outer form. A new per-row action does the same.

## Season dues

- `mark_dues` (POST `/roster/<id>/dues`) takes `action=pay|unpay` with method, date and note, and redirects to the `next` form field when it is a same-site path.
- `payments_report` (`/seasons/<id>/payments`) shows per-team tables with captain, paid and unpaid cards, method counts and an unpaid summary. It is print-friendly.
- `payment_email` renders `email_review.html` pre-filled on GET: TO is the captains (`_resolve_captain_emails`), BCC is the unpaid bowlers with an email, and the body is an intro plus `_dues_block_text`. A POST with `send_confirmed=1` sends.
- `_dues_summary(season_id)` is the shared builder.
- The manage page has a Paid column (badge plus Pay/undo) and an "N of M active paid" link. Pay and undo open the one shared modal in `templates/admin/_dues_modal.html`, which needs `dues_methods` and `today` in context. The modal sits outside the table so it never nests inside the roster form.

## Payment status lists (dues and banquet)

`_payment_status_context(season_id, kind)` with `kind` = `dues` or `banquet` builds active bowlers by team as `{name, paid, rsvp}` rows, named "Last, First". Banquet write-ins go in a trailing bucket. It returns None when the banquet is not configured. `_payment_status_text(ctx)` renders the plain-text block: a team header with the paid count, then one line per bowler.

| Consumer | Detail |
|---|---|
| `payment_status_report` | `/seasons/<id>/payment-status/<kind>`; table Team, Name, RSVP (banquet only), Paid; "Send as email" button |
| `payment_status_email` | `.../payment-status/<kind>/email`; TO captains, BCC bowlers still owing |
| Send Email modal | **Append payment status list** select (`include_payment_status` = `dues` or `banquet`), appended to the body before the review page |
| Mobile home page | One scrollable box per kind (`max-height:240px`) under the Notes card |

For dues, "still owing" means unpaid. For the banquet it means unpaid and not answered "no". `Season.mobile_show_dues` and `Season.mobile_show_banquet` turn the mobile boxes on; `mobile_payment_display`, the checkbox form above the Roster header on the season page, saves them. The Notes card shows `season.home_message`. Both boxes are login-only and visible to viewers by design.

## Banquet

The banquet is week 27 (`tournament_type='banquet'`) and is not scored. Location, time and price are set per season at Admin → Banquet Config and stored in `banquet_configs`; the date is `Week.date`.

- Attendance and payment are tracked at `/entry/season/<id>/banquet`, which viewers can open and admins can edit. It lists active rostered bowlers and write-ins with a three-state attending value (yes, no, unknown) and a paid checkbox. A non-active bowler who attends is a write-in.
- The home pages show a green banner with date, location and price and a "Track attendance" link while the banquet date is in the future.
- `_ensure_banquet_rows(season_id)` in `routes/entry.py` runs from the banquet entry GET and from `_banquet_summary`. It creates `attending='unknown'`, `paid=False` rows for any active rostered bowler without one, so the page and the email summary cover the full active roster, including bowlers added mid-season.
- The entry page renders four team sections, each with a header row naming the captain. `_build_banquet_rows` returns `team_groups`, `writeins` and `extras`.
- The weekly email and the ad-hoc email each have an **Include banquet attendance list** checkbox. It appends a list grouped by paid status; within each status group, attendees are subdivided by team as indented `Team N: names` lines.
- `_banquet_summary` exposes `teams` and `team_by_bowler`, built from all rosters so a deactivated bowler still groups with his team. `_banquet_team_segments` does the per-status team split for the HTML and text renderers. The sort key is `(team.number, last_name, first_name)`; write-ins and non-rostered attendees sort last with `team_num=999`.
- `_email_name_map(groups)` renders rostered bowlers as last name only, or "F. Last" when two share a last name. Write-ins pass through as typed.

## One email flow

Every email path renders the shared review page through `_review_email(season, subject=, body_text=, to_emails=, bcc_emails=, cc_emails=, uploads=, **ctx)` and sends through `_send_reviewed_email(ok_url=, fail_url=, label=, html_body_fn=, build_attachments=)`. The four callers are `send_email`, `payment_email`, `payment_status_email` and `email_compose`. Add a new email path by building its recipients and calling these two helpers.

`_send_reviewed_email` does the following in order:

1. Reads subject, body, TO, CC and BCC from the review form (`_recipient_lists`; one address per line or comma-separated) and validates them.
2. Claims the one-shot token.
3. Calls `build_attachments()` for server-generated files (the roster PDF, the weekly standings PDF). When it raises, nothing is sent. The weekly builder catches its own PDF failure and sends without the PDF.
4. Merges stashed compose-time uploads and any files added on the review page, and enforces `ATTACH_MAX_TOTAL`.
5. Renders the body with `html_body_fn` (default `_paragraph_html`; the weekly flow passes `_build_email_html` plus the optional banquet block).
6. Sends once through `_send_via_graph` and flashes `'<label> sent (N TO, N CC, N BCC — N total) with N attachments.'`

Route-specific state (`attach_roster`, `attach_pdf`, `include_banquet`, `pdf_min_games`, `pdf_top10`) rides through the review page as `hidden_fields`.

### Review page (`email_review.html`)

The template takes `action_url`, `cancel_url`, `page_title`, `bcc_label`, `body_note`, `hidden_fields` (a dict rendered as hidden inputs and read back by the confirmed POST), `generated_attachments` (a list of `{name, note, url}` for server-built files, shown above the upload input) and `allow_attachments` (on by default through `_review_email`). All are optional and default to the ad-hoc `send_email` flow. TO, CC and BCC are textareas, one address per line. The Send Now button disables itself on submit.

### Attachments and the one-shot send guard

- The Send Email modal and the review page are `multipart/form-data` with a multiple-file `attachments` input.
- Files uploaded at compose time are stashed under `<data dir>/tmp/email-attachments/<32-hex token>/` by `_stash_attachments` (a `manifest.json` plus `N.bin` files). The token rides through the review page as the hidden `attach_token`.
- The confirmed POST merges the roster PDF, the stashed files and any files added on the review page (`_stashed_attachments`, `_read_uploads`) into `_send_via_graph(..., attachments=[(name, content_type, bytes)])`.
- The stash is deleted after the send attempt. Directories older than 6 hours are purged whenever a new stash is written.
- **The token is the one-shot send guard.** `_review_email()` always stashes, even with no uploads. `_send_reviewed_email()` claims the token with `_claim_attachments(token)`, which renames the stash directory atomically. The second of two POSTs with the same token (a double-clicked Send Now) gets `None`, flashes `DUPLICATE_SEND_MSG` and sends nothing.
- `ATTACH_MAX_TOTAL` is 3 MB per email, the Graph inline `fileAttachment` ceiling. A larger total is refused with a flash.
- `Config.MAX_CONTENT_LENGTH` is 8 MB, with a 413 handler in `app.py` that flashes and returns to the referrer. nginx on the Pi has `client_max_body_size 8m` in the `mlb.dglc.com` vhost to match.
- `attach_limit` is a Jinja global holding the formatted size for the labels.

### Graph send

- `_send_via_graph(app_config, subject, html_body, to_list, bcc_list, cc_list=None, pdf_attachment=None, pdf_filename=None, attachments=None)`. `attachments` is a list of `(filename, content_type, bytes)`; the `pdf_attachment`/`pdf_filename` pair is folded in first. `cc_list` goes to Graph as `ccRecipients`.
- `_msal_app_cache` is a module-level dict in `routes/admin.py` that `_get_msal_app` fills per client id. Removing it breaks every send with a `NameError`, and no test catches that, because the tests stub `_send_via_graph`. Run `python3.11 -m pyflakes routes/admin.py | grep undefined` before merging any change to this file.
- `_with_footer()` appends "Don't forget to log into the app at https://mlb.dglc.com" (`EMAIL_FOOTER_TEXT`, `APP_URL`) to every email sent through `_send_reviewed_email` and to the weekly Send Test. Magic-link and OTP invitations and the health alerts carry no footer.

## Ad-hoc email (`send_email`, the Send Email modal)

- The modal is in `templates/admin/season_detail.html`. Its Subject prefills with `league_settings.league_name`.
- The first POST resolves recipients by mode and renders the review page. The second POST, with `send_confirmed=1`, sends.
- Default routing: **TO is the team captains** (`_resolve_captain_emails`) and **BCC is the selected recipients**. The `bcc_recipients` checkbox, checked by default, controls placement: unchecked, the recipients go to **CC** with the captains still on TO.
- **Attach the roster as a PDF** (`attach_roster=1`) rides through the review page as a hidden input. On the confirmed POST, `send_email` attaches `<season> Roster.pdf`. A PDF failure aborts the send with a flash.

## Roster report

`roster_report` (`/seasons/<id>/roster-report`, `?format=pdf` for the inline PDF) renders `templates/admin/roster_report.html`. The page is standalone, with no `base.html` and no CDN assets, so WeasyPrint renders it offline. It lists active bowlers by team with captain, alphabetical by last then first name, with nickname and email. `_roster_report_context()` builds the data and `_generate_roster_pdf()` wraps WeasyPrint.

## Weekly email (`email_compose`, `/seasons/<id>/week/<n>/email`)

- The compose page holds subject, TO captains, CC, a BCC scope select, the message, the banquet and PDF checkboxes and the PDF filter settings. The settings save to `league_settings` on every POST.
- The page posts to itself. The first POST resolves BCC by scope and renders the shared review page (`page_title` "Review Weekly Email — Week N").
- The message box opens prefilled with `_weekly_auto_text()` as plain text: notable bowling (30 or more over average, by team), the four weekly prizes and standings. Bowlers with no handicap yet (no prior-year handicap and under 6 games) are left out of notable bowling. Each standings line is the season total plus `(N this week)` from `_week_team_points()`, omitted when the week has no stored points.
- The editor types commentary above that text and edits it freely. `_build_email_html(body_text)` sends that text as typed (escaped, with line breaks and leading-space indents kept), plus the optional banquet block. Nothing else is appended.
- The review page's Cancel (`cancel_to_compose=True`) is a `formaction` submit with `back_to_compose=1`. It posts the edited subject, TO, CC and body, plus the `bcc_scope` and checkbox hidden fields, back to `email_compose`, which re-renders the compose form from them (`form_vals`) and discards the stash. A failed Send Test does the same.
- `test_only=1` (Send Test to Me) sends straight to `GRAPH_SENDER_EMAIL` with `[TEST]` prefixed and no review.
- The PDF attachment is the same `reports/week_prizes.html` the navbar serves. Both go through `routes.reports.build_week_prizes_context()`, so they cannot drift. Tournament weeks get the PDF too.

## Reference docs

| Doc | Covers |
|---|---|
| `docs/history.md` | The double-send and MSAL-cache incidents, email flow changes by date |
