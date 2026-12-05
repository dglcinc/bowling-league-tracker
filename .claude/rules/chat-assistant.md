---
paths:
  - "routes/chat.py"
  - "chat_tools.py"
  - "templates/chat/**"
  - "templates/reports/chat_panel.html"
  - "tests/test_chat_tools.py"
---

# Stats assistant (`/chat` and the Records Ask tab)

<!-- SPDX-License-Identifier: CC-BY-NC-4.0 -->
<!-- Copyright David Lewis -->

Loaded when a file under its `paths:` is read; `CLAUDE.md` says to read it first for any work on the stats assistant.

## Pages

- A standalone page at `/chat` (`templates/chat/index.html`) and an "Ask" tab on Records (partial `templates/reports/chat_panel.html`).
- The user types a stats question. Tokens render as they stream, and a disclosure panel shows the tool calls the model made.
- A press-and-hold microphone button uses the Web Speech API (iOS Safari, Chrome, Edge) and is hidden where the API is missing. The stop is delayed 350 ms so trailing audio is kept (`chat_panel.html`).
- Thumbs up and down POST to `/chat/feedback`.

## Markdown rendering

Tokens stream into the answer div as `textContent`. On the SSE `done` event an inline `renderMarkdown()` function swaps `textContent` for `innerHTML`. The function is about 30 lines with no dependencies, and it HTML-escapes its input. It handles `**bold**`, `*italic*`, `- ` and `* ` bulleted lists, and `N. ` numbered lists. It is duplicated in `templates/reports/chat_panel.html` and `templates/chat/index.html`, and a comment in each points at the other. If it grows beyond this subset, move it to a shared file under `static/js/`.

## Routes (`routes/chat.py`, `chat_bp` at `/chat`)

| Route | Purpose |
|---|---|
| `GET /chat/` | Page |
| `POST /chat/ask` | SSE stream with `tool_call`, `token`, `done` and `error` events |
| `POST /chat/feedback` | Stores the thumbs value |

All three need a login. `chat.index` and `chat.ask` are in `viewer_permissions`, so viewers see the same UI as editors. `/chat/ask` is limited per IP to 20 per hour and 5 per minute.

## Backend

- The Anthropic Claude API through the official `anthropic` SDK. `ANTHROPIC_API_KEY` is in `.env`.
- The default model is `claude-haiku-4-5`; the `CHAT_MODEL` environment variable overrides it. The tools encode the business logic, so Haiku suffices at about a fifth of the cost of Sonnet. A question costs about $0.001 to $0.005.
- `ask()` runs a manual streaming loop so per-token streaming and `tool_call` SSE events both work. It allows `MAX_TOOL_ROUNDS` = 4 tool rounds and `ANSWER_TOKEN_CAP` = 2048 output tokens.
- The system prompt and the tool catalog are cached with `cache_control` (5-minute TTL), so follow-up questions in a session pay about 0.1× on the prefix.
- Each tool result is truncated to 64,000 characters.

## Tools (`chat_tools.py`)

The design is hybrid: focused tools for business rules plus a SQL tool for everything else. The model picks per question.

- `bowler_season_stats`, `bowler_career_stats`, `season_leaders`, `all_time_records`, `most_improved` and `weekly_prizes` wrap helpers in `calculations.py` and `routes/records.py`. Those helpers encode handicap math, blind skipping and the exclusion of tournament weeks from averages. Plain SQL on `matchup_entries` gets those wrong.
- `query_db(sql, params=None)` runs a read-only `SELECT` or `WITH ... SELECT`. It accepts a single statement, rejects mutation keywords, and denies the tables `user_account`, `request_log`, `chat_log`, `push_subscription`, `viewer_permission`, `audit_log`, `payout_config`, `webauthn_credential` and the SQLite internals. It sets `PRAGMA query_only=1` on the connection as a second barrier and returns at most 200 rows.

## System prompt

`SYSTEM_PROMPT` in `routes/chat.py` is about 5,000 characters: the league overview, the handicap rules, the tournament glossary, a rule for refusing questions about data the DB does not hold, the database schema, guidance on which tool to use, and an instruction to make tool calls without narrating them. A schema change that the assistant should know about needs an edit here.

## Chat log

`ChatLog` (`chat_log` table) has `id`, `user_id` (FK `bowlers.id`, nullable), `question_text`, `answer_text`, `tool_calls_json`, `helpful` (nullable bool) and `created_at`. A row is written best-effort at the end of each `/chat/ask` stream. `_migrate_db()` creates the table.

## Off in the preview

The preview instance loads no `.env`, so the Ask tab does not answer there.

## Reference docs

| Doc | Covers |
|---|---|
| `docs/history.md` | The move to the Claude API, the tool changes, the unmerged tool PR |
