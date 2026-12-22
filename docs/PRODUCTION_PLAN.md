# Coverly: free public production plan

Status: proposal (2026-12-22). Sources: three read-only research/audit passes. Free-tier numbers change often; re-check before launch.

## 1. What actually limits a free public Coverly

| Limit | Today | Why it matters |
|---|---|---|
| YouTube search quota | 10,000 units/day, search.list = 100 units, 1 search per topic | ~100 searches/day, about 2-3 full plans/day for the whole site. This is the real ceiling, not the LLM. |
| Transcripts from cloud IPs | `youtube-transcript-api` from server IP | YouTube blocks most datacenter IPs (RequestBlocked/IpBlocked). Errors are swallowed into empty transcripts (`api/pipeline/transcripts.py:96`), so coverage silently collapses. |
| One job at a time, globally | `api/routes/plans.py:254` returns 429 if any job runs | One user blocks everyone. |
| In-process jobs | `BackgroundTasks` (`plans.py:274`), reminder loop in lifespan, `--workers 1` | Restart kills the job; two instances double-send reminders. |
| LLM provider | Groq hardwired (`api/llm.py:20`, `config.py:19-22`) | One free tier = one point of failure. |
| Auth optional | `auth.py:115` returns None without Supabase; IP rate limit in memory, behind proxy all users share one IP | Open to abuse. |

## 2. Target architecture ($0)

```
Browser (Next.js on Vercel Hobby, non-commercial)
   |  Supabase Auth JWT
FastAPI API (Oracle Cloud Always Free A1 VM, Docker)
   |  enqueue
Postgres on Supabase free  <- jobs table, FOR UPDATE SKIP LOCKED, shared caches
   |  claim
Worker process(es)
   - search + metadata  (cloud worker)
   - transcripts        (home/residential worker; pulls from the same queue)
   - tagging            (LLM router)
   - cover              (pure, unchanged)
```

### 2.1 LLM router (provider-agnostic)
- One OpenAI-compatible client, providers defined in env: `LLM_PROVIDERS=groq,gemini,openrouter` with `{name}_BASE_URL`, `{name}_API_KEYS`, `{name}_MODEL_SMALL/LARGE`, `{name}_RPM/RPD`.
- Per-key token bucket and daily counters in Postgres (not memory), so several workers share limits.
- Order: tagging = Groq small → Gemini Flash-Lite → OpenRouter `:free`; parsing = Gemini Flash → Groq large → OpenRouter `:free`.
- On 429/5xx: cool down that key, move to the next provider. Existing schema validation and retry-once stay.
- Gemini free tier uses prompts to improve Google products: say so in the privacy page; send only public video transcript text and syllabus text.
- Verify before coding: Gemini OpenAI-compatible endpoint and JSON mode, Groq free-tier RPD/TPD.

### 2.2 Make YouTube quota go 10-50x further
1. **Shared caches across users** (already per-query; make topic-normalized keys so "Binary search" and "binary search algorithm" hit the same entry).
2. **Shared tag cache** keyed by `(segment_id, topic_text_hash, level)`: a popular video tagged once serves every later user.
3. **Curated channel index:** keep a list of strong educational channels; refresh their uploads via `playlistItems.list` (1 unit per 50 videos) and search locally first (BM25 over titles/descriptions/chapters). Only fall back to `search.list` for topics with no local hit. Needs a change to the "exactly one search.list per topic" rule in `docs/CLAUDE.md` §5.6.
4. **Quota reservation:** reserve `topics x 100` units at job start, release unused at end; reject new runs when the day is full and show "back tomorrow" instead of failing mid-run.
5. Apply for the YouTube API quota extension early (audit takes weeks).

### 2.3 Transcripts
- No free, ToS-safe server-side fix exists. Plan: a transcript worker on a residential connection (home machine / Raspberry Pi) claiming transcript tasks from the Postgres queue, results cached permanently and shared.
- Raise the error: `RequestBlocked` must be logged and counted per job, not turned into an empty transcript silently.
- Fallback stays: chapters -> metadata-only (confidence cap 0.5).
- Paid option if needed later: residential proxy (library supports it).

### 2.4 Multi-user safety
- Auth required in production (`REQUIRE_AUTH=true`; startup fails if Supabase unset).
- Per-user limits in Postgres: e.g. 3 plans/day, 1 concurrent run, 40 topics max. Remove the global one-job lock.
- Rate limit by user id; trust `X-Forwarded-For` only from the configured proxy.
- Reminder loop and scheduler: single leader via Postgres advisory lock.
- Restart safety: jobs resumable per stage (stage outputs already cached), worker heartbeat, stale-claim requeue.

### 2.5 Ops
- Postgres only in production; numbered SQL migration files run at startup under an advisory lock (no new dependency).
- GitHub Actions CI: the existing quality gate on every push.
- Sentry free tier (API + web) and structured JSON logs; `/health/ready` checks DB.
- `ALLOWED_HOSTS` and `CORS_ORIGIN` set explicitly; docs disabled in prod.
- Supabase free pauses after ~7 days idle: the reminder loop touches the DB, so normal traffic keeps it alive.
- Privacy policy + terms pages (Google OAuth verification needs them anyway).

## 3. Phases

**P0: safe to open (must-have)**
1. LLM router + Gemini/OpenRouter providers.
2. Postgres job queue + separate worker process; drop global lock; leader lock for reminders.
3. Required auth, per-user quotas, correct client IP.
4. YouTube quota reservation + "full for today" UX.
5. Transcript block detection and reporting.
6. Migrations, CI, Sentry, privacy/terms.
7. Deploy: Vercel (web), Oracle A1 (api + worker), Supabase (DB). Google OAuth consent screen to production.

**P1: stretch the free tier**
1. Shared tag cache + normalized search cache.
2. Curated channel index with local search first.
3. Home transcript worker.
4. YouTube quota extension request.

**P2: optional**
- Bring-your-own-key (user's own Groq/Gemini/YouTube key, encrypted like the Google refresh token) for unlimited personal runs.
- Public "popular plans" gallery (a cached plan costs 0 quota to reuse).

## 4. Decisions needed from the owner
1. Hosting: Vercel Hobby + Oracle A1 + Supabase free? (Vercel Hobby forbids commercial use: no ads/donations.)
2. Transcripts: run a home worker, or pay for a residential proxy, or accept reduced coverage?
3. Spend $10 once on OpenRouter credits (free-model cap 50 -> 1,000 requests/day)?
4. Allow the curated-channel index (changes the one-search-per-topic rule in `docs/CLAUDE.md` and `docs/prd.md`)?
5. Offer bring-your-own-key?
