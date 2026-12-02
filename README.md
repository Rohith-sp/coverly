# Coverly

**Turn a syllabus into the shortest useful YouTube watch plan.**

Coverly is a study-planning tool concept: give it a syllabus and your target level, and it finds YouTube video segments that cover the topics you need to learn. Instead of watching several full courses or searching topic by topic, Coverly aims to give you an ordered plan of timestamped clips, show what each clip covers, and call out topics it could not cover.

> **Project status:** **v0 is implemented, hardened, and deploy-ready** (supporting both SQLite for local dev and PostgreSQL/Supabase for hosted deployments). Add your YouTube Data API v3 key, Groq API key(s), and optional Supabase `DB_URL` in `api/.env` to run live plans.
>
> The product requirements document was originally drafted under the working title **MinWatch** and has since been renamed to **Coverly**.

## The problem Coverly solves

A syllabus can contain many overlapping topics. Watching complete playlists often wastes time, while picking isolated search results can leave important topics out. Coverly is designed to treat the syllabus as a coverage problem:

1. Turn the study plan into an editable, ordered topic list.
2. Find candidate YouTube videos for those topics.
3. Inspect transcripts or available chapter information and divide videos into segments.
4. Estimate which topics each segment teaches, and at what depth.
5. Select and order a small set of useful segments.
6. Report uncovered topics instead of implying that every topic was found.

The goal is not to host or download videos. Recommendations link to YouTube at the relevant timestamp.

## Inputs and roadmap

Input support is planned in stages. **“Any input” is not a current capability or an unbounded promise**: each format needs its own extraction, validation, size limits, and review flow.

| Input | Planned availability | Notes |
|---|---|---|
| Pasted syllabus, chat message, or plain text | Phase 1 | The initial input. Paste a syllabus or study-topic list. |
| PDF or TXT file | Phase 2 | Extract text, then let the user review and correct the resulting topics. |
| Photo or screenshot of a schedule/syllabus | Phase 3 | A proposed extension using OCR or image understanding. Images are not in the current v0/v1 requirements. |
| Other formats | Not committed | Add formats individually only when there is a clear extraction and validation path. For example, audio transcription is currently out of scope. |

## How a study plan is produced

The intended workflow is:

1. **Submit a plan:** paste study-plan text and choose a learning level, language, and optional time budget.
2. **Review topics:** the parser proposes modules and topics; edit the list before starting.
3. **Find videos:** search YouTube for candidate videos and deduplicate results shared across topics.
4. **Inspect learning material:** fetch metadata and available transcripts. Prefer manual captions, then auto-generated captions; use description chapters or lower-confidence metadata when transcripts are unavailable.
5. **Tag segments:** split videos at description chapters where possible, otherwise use roughly four-minute windows. Tag each segment only against topics in the reviewed plan.
6. **Build the watch plan:** rank useful segments, remove redundant selections, merge adjacent ranges from the same video, and order by syllabus position.
7. **Show the result:** present timestamp links, topics and depth covered, total watch time, and topics that remain uncovered.

### Coverage and selection

Coverly is intended to use a greedy weighted set-cover algorithm, not an LLM directly choosing a final playlist. A segment counts as covering a topic only when its estimated depth meets the selected level and its confidence clears the configured threshold.

The planned levels map to required depth as follows:

| Level | Required depth |
|---|---:|
| Beginner | 1 — introduces or mentions the topic |
| Interview | 2 — explains it with an example |
| Deep | 3 — explores internals, edge cases, or advanced details |

Candidates are ranked by newly covered topics relative to estimated cost. Cost incorporates segment duration, a quality score, and a penalty for switching to a new video. The algorithm then prunes redundant segments, merges adjacent ranges from the same video, and restores syllabus order. A time budget can stop selection early; remaining topics are reported as uncovered.

This is an approximation, not a guarantee of the mathematically smallest or pedagogically perfect plan. Tagging quality and transcript availability affect results.

## Four-phase roadmap

The first two phases follow the current product requirements. The later phases include proposed work, especially image input and deployment; they are not features of the current MVP.

### Phase 1 — Text-based MVP

- Accept pasted text or a chat-style syllabus.
- Let the user choose level, language, and an optional watch-time budget.
- Parse the input into an editable module/topic tree.
- Search YouTube, inspect metadata and available transcripts, segment and tag content.
- Generate an ordered timestamped plan, including uncovered topics.
- Track job progress and cache video metadata and transcripts.

**Milestone:** a user can paste a study plan, correct its topics, run the analysis, and receive a usable watch plan.

### Phase 2 — Documents and saved plans

- Add PDF and TXT uploads with file-size/type limits and text-extraction error handling.
- Preview extracted content and require topic review before analysis.
- Improve candidate discovery with playlist search and curated sources.
- Add plan export and saved plans/authentication.
- Move to hosted PostgreSQL and a proper job queue as needed.

**Milestone:** users can bring in common syllabus documents and return to or export their plans.

### Phase 3 — Visual schedules and study workflow

- Explore OCR/image understanding for schedule photos, screenshots, and scanned syllabi.
- Show extracted text/topics for correction before creating a plan.
- Add a study tracker so users can mark segments complete and re-plan what remains.
- Build evaluation data to measure topic coverage, tagging accuracy, and watch-time savings.

**Milestone:** support selected visual inputs reliably, with user confirmation and clear extraction failures. This phase does not imply support for arbitrary files or audio.

### Phase 4 — Free-tier deployment and hardening

- Deploy the Next.js frontend and FastAPI API as separate services.
- Use a persistent database suitable for hosted operation; do not rely on an ephemeral container filesystem for SQLite data.
- Keep API keys on the backend, restrict CORS, validate uploads, and add rate limits and operational logging.
- Test cold starts, free-tier sleep/quotas, long-running jobs, backup/export options, and provider limits.

**Milestone:** a public demo can be operated within the selected providers’ free allowances, with documented limitations and no surprise paid resources enabled.

## Free deployment approach

Free deployment is a goal, not a guarantee. Provider plans, quotas, and availability change, and external APIs can have independent limits. Check current terms and billing settings immediately before deployment.

A possible starting arrangement is:

- **Frontend:** a provider with a free static/Next.js hosting tier (for example, Vercel).
- **API:** a provider with a free container/web-service tier (for example, Render, if its current plan fits the workload).
- **Database:** a managed PostgreSQL free tier (for example, Neon), after the planned SQLite-to-PostgreSQL migration.

These are candidates, not required vendors or assurances that the whole service will remain free. Free API services may sleep, impose request/runtime limits, or lack persistent local storage. The current v0 design uses SQLite; that is suitable for local development, but hosted SQLite requires a persistent volume. If the chosen free API host does not provide one, use the planned PostgreSQL migration rather than storing user data in an ephemeral filesystem.

The application also depends on YouTube Data API quota and a third-party LLM provider’s rate limits. Image extraction may require a separate OCR service or model and could exceed free allowances. Set usage alerts, limit plan size, and never enable billing or paid resources without reviewing their costs.

## Planned technology

| Area | Planned choice |
|---|---|
| Web app | Next.js App Router, TypeScript (strict), Tailwind CSS |
| API | Python 3.12, FastAPI, Uvicorn |
| Local / test database | SQLite (default fallback) |
| Hosted / production database | PostgreSQL (Supabase / Neon via `psycopg` + `psycopg-pool`, with PgBouncer transaction-pooler support) |
| Background work | FastAPI background tasks initially; a queue/worker in a later phase |
| Language model | Groq API, with model identifiers supplied through environment variables |
| Video discovery | YouTube Data API v3 |
| Transcript access | `youtube-transcript-api`, isolated behind the transcript module |
| Tests | pytest for API; Vitest where web logic warrants it |

The architecture separates input parsing, search, transcript retrieval, segmentation, tagging, scoring, and coverage selection. Coverage selection is intended to remain a pure, testable function. API keys and model calls stay on the server; the web app talks to the API through one typed client.

## Repository layout

```text
api/
  main.py               # FastAPI app, security/rate-limit/GZip/CORS middleware, lifespan
  routes/               # plans.py, jobs.py, results.py, health.py (/health, /health/live)
  pipeline/
    parse.py            # syllabus -> topic tree (Groq large)
    search.py           # YouTube Data API v3 search + videos.list batching
    transcripts.py      # youtube-transcript-api + chapter parsing
    segment.py          # chapters first, ~240 s windows fallback
    tag.py              # batched LLM tagging, closed vocabulary (Groq small)
    score.py            # quality score q(s)
    cover.py            # greedy set cover + prune/merge/order
  jobs.py               # async job runner, batch persistence, heartbeats
  db.py                 # unified SQLite & PostgreSQL/Supabase pool + schema
  llm.py                # Groq client, per-(key, tier) rate limiters, cooldown rotation
  schemas.py            # Pydantic contracts
  config.py             # typed settings
  Dockerfile
  tests/                # 166 mocked/fixture tests
web/
  app/                  # /, /plans/[id]/review, /plans/[id]/run, /plans/[id]
  components/           # NewPlanForm, ReviewEditor, ResultActions, StepIndicator, UI helpers
  lib/api.ts            # typed API client
  Dockerfile
docker-compose.yml
render.yaml
```

## Local development

### Prerequisites
- Python 3.12+, Node.js 22+
- A YouTube Data API v3 key and at least one Groq API key
- Optional for production/hosting: a Supabase PostgreSQL connection string

### 1. Configure environment files

Copy the examples and fill in your credentials (never commit `.env` files):

```bash
cp api/.env.example api/.env
cp web/.env.local.example web/.env.local
```

```dotenv
# api/.env
YOUTUBE_API_KEY=
GROQ_API_KEY_1=
GROQ_API_KEY_2=
LLM_MODEL_LARGE=openai/gpt-oss-120b
LLM_MODEL_SMALL=openai/gpt-oss-20b
# Use SQLite locally, or paste your Supabase Transaction/Session Pooler URI:
# DB_URL=postgresql://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:6543/postgres
DB_URL=sqlite:///./coverly.db
# Optional Supabase Auth (JWT verification + per-user plan ownership):
# SUPABASE_URL=https://<project-ref>.supabase.co
MAX_TOPICS=40
SEARCH_RESULTS_PER_TOPIC=10
SEGMENT_WINDOW_SECONDS=240
SEGMENT_TEXT_MAX_CHARS=1500
TAG_VIDEOS_PER_TOPIC=5
TAG_BATCH_SIZE=8
TAG_CONFIDENCE_MIN=0.6
CORS_ORIGIN=http://localhost:3000
ALLOWED_HOSTS=*
ENABLE_DOCS=true
RATE_LIMIT_WRITE_RPM=30
RATE_LIMIT_RUN_RPM=10
DAILY_QUOTA_LIMIT=10000
```

```dotenv
# web/.env.local
NEXT_PUBLIC_API_URL=http://localhost:8000
# Optional Supabase Auth (login, signup, email verification):
# NEXT_PUBLIC_SUPABASE_URL=https://<project-ref>.supabase.co
# NEXT_PUBLIC_SUPABASE_ANON_KEY=<your-anon-or-publishable-key>
```

### 2. Run API and Web locally

```bash
# Terminal 1 — API (http://localhost:8000)
cd api
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000

# Terminal 2 — Web (http://localhost:3000)
cd web
npm install
npm run dev
```

### 3. Run checks and tests

```bash
cd api && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy --strict . && .venv/bin/pytest -W ignore
cd web && npm run lint && npm run build
```

## Deployment (Supabase + Docker / Render + Vercel)

1. **Database & Auth (Supabase):**
   - Copy your Supabase **Transaction Pooler** (port `6543`) or **Session Pooler** (port `5432`) URI into `DB_URL`. The API automatically enables `sslmode=require`, disables `psycopg` prepared statements (`prepare_threshold=None`) for PgBouncer compatibility, and creates/migrates all tables/indexes on startup.
   - To enable per-user login & email verification, set `SUPABASE_URL` in `api/.env` and `NEXT_PUBLIC_SUPABASE_URL` + `NEXT_PUBLIC_SUPABASE_ANON_KEY` in `web/.env.local`, and add `http://localhost:3000/auth/callback` (plus your production `/auth/callback` URL) under **Authentication → URL Configuration → Redirect URLs** in Supabase.
2. **Backend (`api/Dockerfile` or `render.yaml`):**
   - Run with **`--workers 1 --proxy-headers`** (required because LLM rate limiters, per-IP rate limiting, and background jobs are in-process in v0).
   - Set `CORS_ORIGIN` to your frontend origin(s), `ALLOWED_HOSTS` to your API domain, and `ENABLE_DOCS=false`.
   - Health probes: `/health/live` (process liveness) and `/health` (DB readiness + daily quota).
3. **Frontend (`web/Dockerfile` or Vercel):**
   - Set `NEXT_PUBLIC_API_URL` at **build time** (and runtime) to your public API URL.
   - If running behind Docker/compose where SSR fetches over an internal network, also set `API_INTERNAL_URL=http://api:8000`.
4. **Full-stack containers:**

```bash
docker compose up --build
```

Do not put secrets in `NEXT_PUBLIC_*` variables; those values are exposed to the browser.

## Limits and safety considerations

- A plan is capped at 40 topics in the initial design to control YouTube quota usage.
- YouTube search quota is scarce; the intended design searches once per topic, batches metadata lookups, caches search results for seven days, and reuses stored metadata/transcripts.
- Some videos have no accessible transcript. Chapter/metadata fallbacks are less reliable and should be labeled accordingly.
- Transcript retrieval depends on an unofficial library that may break or be rate-limited. Keep the service private until its terms and operational risks are understood.
- LLM tagging can be wrong. Use a closed topic vocabulary, schema validation, confidence thresholds, and user-reviewed topics; report incomplete coverage.
- Never store provider credentials in the frontend or commit `.env` files, API keys, or a local database.

## Validation goals

Before calling the MVP complete, validate:

- A representative syllabus becomes a reviewable topic tree.
- Every topic is either covered by a recommended segment at the requested depth or explicitly listed as uncovered.
- Each recommendation opens the correct YouTube video at the correct timestamp.
- Partial transcript, quota, and LLM failures do not silently appear as complete coverage.
- The optimizer handles full coverage, impossible topics, time-budget cutoffs, pruning, merging, and syllabus ordering.
- Automated tests use mocked/recorded responses; they must not call live YouTube or LLM APIs.

The product specification defines further evaluation metrics, including topic coverage, tagging precision/recall, and watch-time savings against a baseline.

## Project documents

- [`CLAUDE.md`](./docs/CLAUDE.md) — project conventions, architecture constraints, and development workflow.
- [`prd.md`](./docs/prd.md) — detailed product requirements and algorithm specification.
- [`PROGRESS.md`](./docs/PROGRESS.md) — short implementation status and next steps.
