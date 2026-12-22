# Progress

## Done
- Docs: PRD spec fixes, build plan (`docs/PLAN.md`), root `CLAUDE.md` import.
- Wave 0: contracts (`config.py`, `schemas.py`, `db.py`, `/health`).
- Wave 1: optimizer (`score.py`, `cover.py`), Groq client + plan parsing (`llm.py`, `parse.py`), YouTube search/transcripts/segments, Next.js pages.
- Wave 2: tagging (`tag.py`: video cap, keyword pre-filter, truncation, batching, closed vocabulary), job runner (`jobs.py`) and all PRD §12 routes plus `GET /plans/{id}`.

- Wave 3: correctness, security and simplicity reviews; all medium+ findings fixed (YouTube key moved to header, one search attempt per topic, per-item failure isolation, transcript timeout, Groq json_validate_failed retry, topic edits 409 during a run, stale jobs reported failed, segment upsert no longer cascades tags, global run + daily quota guards, input length/control-char limits, 413 body limit, generic 502).
- Database: added PostgreSQL / Supabase support (`psycopg` + `psycopg-pool` with `prepare_threshold=None` for PgBouncer transaction pooler, automatic `sslmode=require` on remote hosts, `TIMESTAMPTZ` schema, `ON CONFLICT` standard SQL across routes/job runner, and comma-separated `CORS_ORIGIN`), while keeping SQLite support for local runs and offline tests.
- Hardening, Latency & Deploy Readiness:
  - Backend bugs & concurrency: rolled back aborted Postgres transactions on crash, removed long-lived DB connections across network I/O, handled `asyncio.CancelledError` cleanly on shutdown, added `updated_at` job heartbeat & non-overwriting stale check, enforced atomic job locks (`acquire_job_lock`), fixed per-key Groq 429 cooldowns & tier-isolated token buckets, bounded transcript `ThreadPoolExecutor` + `requests.Session` timeouts, clamped segment bounds & metadata chapter confidence, fixed overlapping-budget accounting in `cover.py`.
  - Latency: batched transcript/search/topic DB operations (`executemany` & chunked `IN`), pre-ranked candidates before transcript fetching, throttled job progress writes, reused shared `httpx.AsyncClient`, removed per-checkout pool `check_connection` RTT, converted DB-only routes to sync `def`, added `GZipMiddleware` and Postgres partial active-job index.
  - Security & deploy: pure ASGI streaming body-size limiter, security headers, per-IP rate limiting (`429` + `Retry-After`), `TrustedHostMiddleware`, `ENABLE_DOCS` toggle, prompt-injection delimiters, `\x00`/`Cc`/URL/bounds schema validation, `/health` 503 readiness + `/health/live`, Dockerfiles + `docker-compose.yml` + `render.yaml`.
- UI Finalization (`web/`): SSR review page, `dirty`-aware topic updates, visibility-aware polling + prefetching, `Content-Type` preflight fix, `API_INTERNAL_URL` support, `next.config.ts` `standalone` + CSP/security headers, and polished responsive UI across all 4 routes.
- Supabase Auth & User Ownership: added `api/auth.py` (JWKS + HS256 JWT verification, verified-email enforcement), `plans.user_id` schema migration + cross-user `403` isolation across all plan/job/result routes, `GET /plans`, CORS `Authorization` header, and Next.js `@supabase/ssr` login/signup/email-verification/password-reset UI (`/login`, `/auth/callback`, `middleware.ts`, `UserMenu`, `SavedPlansList`).
- Study tracking: per-user item progress (`item_progress`: todo/done/skipped, minutes, resume note, resume position; key `video_id_start_end`, orphans ignored), calibration (`user_calibration`: EMA of actual/video minutes, 1.4 start, clamp 1.0-2.5, only on Done with explicit minutes), pure scheduler `pipeline/schedule.py` + `plan_schedules` pace (hours/week or finish date, study days, session length; overdue vs the pace anchor). Endpoints: `PUT /plans/{id}/progress/{item_key}`, `GET|DELETE /me/calibration`, `GET|PUT|DELETE /plans/{id}/schedule`, `GET /today`; result now carries progress/summary/calibration, `GET /plans` carries a progress summary. UI: Done/Skip/Undo + note/minutes on result cards, progress bars, Continue button, Schedule panel, `/today` page, plans-list % complete, Settings ratio + reset.
- Phase 2, calendar sync + push reminders:
  - `pipeline/schedule.py` `place_sessions` (pure): parts get clock times inside the study window (default 18:00-22:00 local), skipping merged free/busy intervals; overflow carries to the next study day; `in_quiet_hours`. Sessions are materialized per user in `study_sessions` (14-day horizon, stable key `plan:item:part/parts`) by `sessions.py`.
  - Google (`gcal.py`, httpx only): OAuth code flow + state + PKCE (S256), refresh token Fernet-encrypted (`TOKEN_ENCRYPTION_KEY`), "Coverly study" calendar, event per session (`google_event_id` + content hash; PATCH, recreate on 404/410, delete when unscheduled), free/busy from primary. `sync.py`: debounced (5 s) background sync after progress/schedule/prefs changes, atomic DB claim, failures recorded as `sync_status=failed` (settings shows "calendar sync failed, retry"). Disconnect optionally deletes the calendar, then revokes.
  - Push (`push.py`, `pywebpush`): subscriptions per user, reminder 15 min before a session with Done / Snooze 1h / Skip; actions call `POST /push/action` with a 12 h HS256 token (key derived from the VAPID private key); quiet hours (23:00-08:00) and 3/day cap per user; `push_log` PK prevents duplicates across workers. `reminders.loop` runs every minute from the lifespan (`BACKGROUND_LOOP=false` disables it).
  - Endpoints: `GET /me/integrations`, `PUT /me/prefs`, `POST /integrations/google/{connect,sync,disconnect}`, `GET /integrations/google/callback`, `POST /push/{subscriptions,unsubscribe,test,action}`. Tables: `user_prefs`, `oauth_states`, `google_accounts`, `study_sessions`, `push_subscriptions`, `push_log`.
  - Web: `public/sw.js` + `manifest.webmanifest`, `lib/push.ts`, `IntegrationsSection` on /settings (study window, quiet hours, cap, next sessions, Google connect/retry/disconnect, push on/off/test).
  - Keys (one command each):
    - `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` -> `TOKEN_ENCRYPTION_KEY`
    - `npx web-push generate-vapid-keys` -> `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` (base64url raw keys; public key also as `NEXT_PUBLIC_VAPID_PUBLIC_KEY`)
  - Google Cloud OAuth client: authorized redirect URI `http://localhost:8000/integrations/google/callback` (= `GOOGLE_REDIRECT_URI`); scopes `calendar.app.created` + `calendar.freebusy` (`calendar.events` cannot create the "Coverly study" calendar).
- Production P0 (`docs/PRODUCTION_PLAN.md`, deploy steps in `docs/DEPLOY.md`):
  - LLM router (`llm.py`): `LLM_PROVIDERS` chain (groq, gemini, openrouter; per-tier order), fallthrough on 429/5xx/missing model, 401/403 key drop, retry without `response_format` on 400. Legacy Groq env still works.
  - Queue (`worker.py`, `jobs.py`): DB claim (`SKIP LOCKED` on Postgres), heartbeat, stale requeue (3 attempts), `RUN_MODE=inline|api`; global one-job lock removed; leader lock for reminders. Per-user limits `MAX_PLANS_PER_DAY`, `MAX_CONCURRENT_RUNS_PER_USER`; YouTube quota reserved at enqueue (429 codes `quota_full_today`, `daily_plan_limit`, `too_many_concurrent_runs`).
  - Identity (`identity.py`): proxy-aware client IP (`TRUSTED_PROXIES`), key `user:<id>`/`ip:<addr>` for rate limits and quotas. `ENV=production` forces auth, disables docs, rejects `*` hosts/CORS.
  - Transcripts: `RequestBlocked` flagged (`Transcript.blocked`), not cached, reported in `ResultOut.warnings`; optional `TRANSCRIPT_PROXY_URL`.
  - Ops: `schema_version` + `db.MIGRATIONS`, Sentry (`SENTRY_DSN`, sentry-sdk 2.78), `LOG_FORMAT=json`, `/health/ready`, `deploy/` compose (api + worker + Caddy) for Oracle A1, GitHub Actions CI, `/privacy` + `/terms` pages, web shows limit codes, login redirect on 401, result warnings.
  - Not verified: Postgres paths (SKIP LOCKED, migrations, leader lock), live Gemini/OpenRouter, ARM64 build, CI on GitHub, live deploy. Follow-ups: web Sentry, legal contact (`TODO-contact`), P1 items.
- Production P1 + follow-ups:
  - Shared caches: normalized search cache key (`search.cache_key`), `tag_cache` (segment, topic hash incl. `TAG_PROMPT_VERSION` + model, text hash; negatives cached).
  - Curated channel index (`pipeline/channels.py`, `api/data/channels.json`): BM25 local search first, one `search.list` fallback; refresh CLI + daily leader refresh (`CHANNEL_INDEX_REFRESH_HOUR_UTC`, `maintenance_runs`). Handles in channels.json are unreviewed.
  - Home transcript worker: `TRANSCRIPT_MODE=local|remote|auto`, `transcript_tasks` queue, `python -m worker --role transcripts` (docs/DEPLOY.md §7).
  - Live token count per tag batch; merged transcript warnings; 429 `too_many_concurrent_runs` carries `plan_id` (web links it); undo Done reverts calibration when unchanged since; footer/legal link to GitHub repo/issues; web Sentry (`NEXT_PUBLIC_SENTRY_DSN`); prd.md §9/§10.1 synced.
  - Migrations 1-7; runner applies every unrecorded version. Postgres integration tests (`TEST_PG_URL`, 16 tests) pass on Postgres 16 and run in CI.
  - Not verified: Supabase pooler/sslmode specifics, live Gemini/OpenRouter, real YouTube channel refresh, live deploy, Sentry with a real DSN.

## In progress
- Nothing; v0 + Supabase Postgres + Supabase Auth complete pending `SUPABASE_URL` / `NEXT_PUBLIC_SUPABASE_URL` / `NEXT_PUBLIC_SUPABASE_ANON_KEY` in `.env` files and a live run.

## Next
- Wave 4 (needs user): add `SUPABASE_URL` in `api/.env` and `NEXT_PUBLIC_SUPABASE_URL` + `NEXT_PUBLIC_SUPABASE_ANON_KEY` in `web/.env.local`, configure `/auth/callback` redirect URL in Supabase Auth, run the Backend syllabus end-to-end, and record coverage/minutes/run time/quota/tokens in README.

## Known issues
- Phase 2: not yet tested against live Google or a real push service (all mocked). A resync while a session is running can move that session's start to "now". The daily push cap is checked per tick, so two workers sending in the same second could exceed it by one. Snooze only re-sends the reminder; the calendar event keeps its time.
- Study tracking: undo of a Done does not roll back the calibration sample; minutes of a split item are attributed to the day of its last log; the date-mode daily cap is a fixed 4 h.
- Keyword pre-filter does not expand spelled-out acronyms when the short form is absent from the topic name (e.g. "jwt" vs "JSON web tokens").
- Tags are recomputed on every run (LLM tokens spent on reruns); YouTube search, metadata, and transcripts are cached.
- Tagging progress is per stage, not per batch.
- YouTube frequently rate-limits or blocks `youtube-transcript-api` from cloud/datacenter IPs (falls back to description/metadata with capped confidence).
- Image input is a proposed future feature, not part of the current product requirements.
