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

## In progress
- Nothing; v0 + Supabase Postgres + Supabase Auth complete pending `SUPABASE_URL` / `NEXT_PUBLIC_SUPABASE_URL` / `NEXT_PUBLIC_SUPABASE_ANON_KEY` in `.env` files and a live run.

## Next
- Wave 4 (needs user): add `SUPABASE_URL` in `api/.env` and `NEXT_PUBLIC_SUPABASE_URL` + `NEXT_PUBLIC_SUPABASE_ANON_KEY` in `web/.env.local`, configure `/auth/callback` redirect URL in Supabase Auth, run the Backend syllabus end-to-end, and record coverage/minutes/run time/quota/tokens in README.

## Known issues
- Study tracking: undo of a Done does not roll back the calibration sample; minutes of a split item are attributed to the day of its last log; the date-mode daily cap is a fixed 4 h.
- Keyword pre-filter does not expand spelled-out acronyms when the short form is absent from the topic name (e.g. "jwt" vs "JSON web tokens").
- Tags are recomputed on every run (LLM tokens spent on reruns); YouTube search, metadata, and transcripts are cached.
- Tagging progress is per stage, not per batch.
- YouTube frequently rate-limits or blocks `youtube-transcript-api` from cloud/datacenter IPs (falls back to description/metadata with capped confidence).
- Image input is a proposed future feature, not part of the current product requirements.
