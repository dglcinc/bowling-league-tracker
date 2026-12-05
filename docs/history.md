<!-- SPDX-License-Identifier: CC-BY-NC-4.0 -->
<!-- Copyright David Lewis -->

# Project history

Dated incidents, deployments, data fixes and the reasons behind rules in `CLAUDE.md` and `.claude/rules/`. Newest first. `git log` and `gh pr list --state merged` hold the full list of changes; this file keeps what they do not record: deploy dates, changes made to production data, outages, and what each failed attempt showed.

## 2026

### December

- **2026-12-05.** PR #196 deployed: live team totals on the score entry pages, blinds fill as each game starts, and a game nobody bowled awards no point.
- **2026-12-05.** The 2026-2027 roster holds 60 rows, 43 active. Weeks 1–9 are entered.

### November

- **2026-11-30.** PR #195 deployed: a tied game or series splits its point. 2026-2027 week 9 matchup 2 was rescored in production under the new rule.
- **2026-11-23.** PRs #193 and #194 deployed. #193 scores a partial blind in the game slots it covers; 2026-2027 week 8 matchup 3 was rescored in production. #194 adds each team's points for the week to the weekly email standings.
- **2026-11-07.** PR #192 added the licence files and SPDX headers.

### October

- **2026-10-12.** PRs #190 and #191 deployed. The weekly email's generated sections moved into the editable body, every reviewed email gained the login footer, and Cancel on the review page returns to the compose form with the typing kept. Bowlers with no handicap yet are left out of notable bowling.
- **2026-10-06.** PR #189 deployed: extra bowlers on a fifth lane (`EXTRA_MATCHUP_NUM`).

### September

- **2026-09-13.** PR #188 restored `_msal_app_cache`. PR #187 had deleted the module-level definition on 2026-09-12 while consolidating the email routes, and every send failed with `name '_msal_app_cache' is not defined` until the fix. The tests stub `_send_via_graph`, so none failed. The pyflakes check on `routes/admin.py` dates from this incident.
- **2026-09-12.** PRs #185, #186 and #187 made every confirmed send one-shot and moved all four email paths onto one review page and one send helper. Before #185, a double-clicked Send Now sent the email twice: the first copy with its attachment and the second without, because the stash was already deleted.
- **2026-09-09 to 2026-09-10.** PRs #182, #183 and #184 deployed: roster filters kept across edits, the roster PDF attachment, uploaded file attachments, and the payment status lists. For #183, `client_max_body_size` in the Pi's `mlb.dglc.com` vhost went from the 1 MB default to `8m`.
- **2026-09-01.** Season 2026-2027 became the active season. Its roster was seeded with 54 rows, 41 active, from `seed_from_xls.py`. `prior_handicap` was refreshed to the handicap in force after the 2025-2026 regular season. The schedule was seeded for weeks 1–10 and 12–21, and all 27 week dates were set.
- **2026-09-01.** A deploy aborted mid-script on a GitHub port-22 timeout: `git pull` failed under `set -e`, the restart never ran, and production kept the old code with no visible error. The `origin` remote was switched from SSH to HTTPS with `gh auth setup-git` the same day. The rule to confirm worker boot timestamps after every deploy dates from this.
- **2026-09-01.** PR #179 removed three team-name `UPDATE` statements from `_migrate_db()`. They were scoped to the active season and re-ran on every start, so they applied to whichever season was active at each restart. PRs #180 (team filter) and #181 (season dues) deployed the same day.
- **2026-09-01.** The handicap rounding behaviour (Python's half-to-even `round()` against Excel's ROUND) was noted while computing the 2026-2027 prior handicaps. It predates that work and applies app-wide.

### May

- **2026-05-16.** Payout and certificate session, PRs #157 to #178.
  - #157 and #159 reworked the payout summary's bank inventory footer and print fonts. #158 moved the Currency Breakdown to its own print page after Safari proved unable to repeat `thead` and `tfoot`.
  - #160 split each certificate into a front page with no money and a page-2 money insert. #161 put the print wrapper in block flow so page breaks were honoured. #162 dropped the forced page break, which had produced a blank page after every certificate in the print preview. #163 replaced CSS `column-count` on the money insert with two explicit flex columns, after Chrome printed a single column.
  - #164 to #172 built the Lifetime Achievement certificate: year range, spelled-out prizes, `career_notes` rows first, grouped tournament titles, a locally defined `fw-bold`.
  - #173 to #178 chased a blank second page on the single-page lifetime certificate. A 3/8 in `@page` margin for a 10 3/8 × 8 in frame mat (#173) printed blank pages from Safari although the preview looked right. Wrapper padding (#174) and a return to full bleed (#175) did not cure it, nor did removing the base `page-break-after` (#176). #177 restored the #172 state. #178 found the cause: the screen rule `padding: 24px 0` on `.certificate-wrap` survived into Safari's print pass, the wrapper measured 11.67 in, and the overflow made a blank page. Yearly certificates had hidden it because the money page filled the overflow page. The fix caps the wrapper at 11 in in print.
- **2026-05-14 to 2026-05-15.** PRs behind current rules: #152 and #153 (banquet email names and team grouping), #154 (tournament prizes folded into rostered winners' totals), #155 (whole-dollar team payouts, compact certificate tables), #156 (High Average prize).
- **2026-05-13.** Send Email modal: #144 added the two-step review with TO captains and BCC recipients. #145 restored a CC-me checkbox, and #146 replaced it the same day with the BCC-recipients checkbox. #148 routed recipients to CC when the box is unchecked. The `cc_self` and `bcc_self` options no longer exist.
- **2026-05-07.** The public site was unreachable through the Pi while the app stayed up on the Mac Mini, and no alert fired. The health check probed only `localhost`. The second, public probe of `https://mlb.dglc.com/healthz` was added afterwards.
- **2026-05-02.** Ralph's `ralph-finish.sh` ran the deploy while the working directory sat on a feature branch, and an unmerged stack of 6 PRs went to production. `deploy-bowling.sh` gained `git checkout main` before the pull.
- **2026-05-06.** PR #142 tagged the route crawler's requests with the `crawl_routes.py/1.0` user agent.
- **2026-05-02.** PR #134 deployed: the stats assistant moved from a local Ollama backend to the Anthropic Claude API. The default model then changed from Sonnet 4.6 to `claude-haiku-4-5`. PR #135 added `query_db` and raised the tool result limit from 8 KB to 64 KB. PR #133 (a tournament-placement tool) was closed unmerged: `query_db` replaced its function, and #138 made its tool-schema shape obsolete. PR #139 added the inline Markdown renderer.
- **2026-05-02.** `/healthz` was added. Until then the health check requested `/`, which redirected to the login page and wrote more than 1,700 access-log entries a week.

### April

- **2026-04-28.** PRs behind current rules: #114 (tournament entry row buffer and names-only draft saves), #115 and #116 (the weekly email PDF is the page the navbar serves, tournament weeks included), #117 (Send Email subject prefill).
- **2026-04-26.** `wsgi.py` was dropped by a rebase and production went down, because the launchd plist starts `wsgi:app`. The file was restored the same day and has been tracked in git since.
- **2026-04-26.** Data-quality pass. Five bowler-seasons flagged as incomplete imports were checked against the individual bowler sheets and found correct; the earlier comparison had used the "final handicap" tab, which holds the prior season. Two suspected duplicate pairs were confirmed as separate bowlers, and the same-surname pairs were verified. No merges remained. `.claude/rules/data-quality.md` lists the ids.
- **2026-04-20.** PR #110 moved the shared helpers into `calculations.py` and added `cache.clear()` to every scoring POST.
- **2026-04-20.** State at that date: historical seasons 2004-2005 to 2024-2025 imported with tournament placements, season 2025-2026 live with `TeamPoints` taken from the spreadsheet.
- **2026-04-11.** Production went live on the Mac Mini behind the Pi's nginx. The same day the mobile plan changed from a native iOS app to the Flask mobile pages and PWA (`bowling-ios-app.md`, addendum).
