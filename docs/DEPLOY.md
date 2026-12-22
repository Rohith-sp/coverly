# Deploy

Stack: Supabase (Postgres + auth), Oracle Cloud Always Free A1 VM (api + worker + Caddy via Docker), Vercel (web). Items marked **(unverified)** were not tested against the live service.

## 1. Supabase

1. Create a project. Pick a region near the VM.
2. Settings > Database: copy the connection string (pooler, port 5432) into `DB_URL`. Replace `<password>`.
3. Settings > API: copy the project URL into `SUPABASE_URL`; copy the anon/publishable key for the web app.
4. Settings > API > JWT: copy the JWT secret into `SUPABASE_JWT_SECRET` (needed if the project signs with HS256; for asymmetric keys `SUPABASE_URL` alone is enough). **(unverified)**
5. Authentication > URL Configuration: set Site URL to the web domain and add `https://<web-domain>/**` to Redirect URLs.
6. The API creates its tables on startup (`db.init_schema`).

Free-tier caveat: Supabase pauses free projects after about 7 days of inactivity. The API will return 503 on `/health/ready` while paused; restore it in the dashboard. A cron ping of `/health` does not count as database activity reliably, so check before launch. **(unverified)**

## 2. Oracle VM (A1, ARM64)

1. Create an Ampere A1 instance (Ubuntu 22.04+, aarch64). Assign a public IP.
2. Open ports 80 and 443 twice: in the VCN security list (ingress 0.0.0.0/0 TCP 80, 443) and in the OS firewall:
   ```bash
   sudo iptables -I INPUT -p tcp --dport 80 -j ACCEPT
   sudo iptables -I INPUT -p tcp --dport 443 -j ACCEPT
   sudo netfilter-persistent save   # package iptables-persistent
   ```
3. Point a DNS A record (for example `api.example.com`) at the VM IP.
4. Install Docker: `curl -fsSL https://get.docker.com | sudo sh && sudo usermod -aG docker $USER` (log out and in).
5. Clone the repo, then:
   ```bash
   cp deploy/.env.example deploy/.env   # fill in every value
   docker compose -f deploy/docker-compose.yml up -d --build
   docker compose -f deploy/docker-compose.yml logs -f api worker
   ```
   Caddy gets a Let's Encrypt certificate on the first request once DNS resolves.
6. Verify: `curl https://api.example.com/health/live` and `/health/ready` return 200.

Notes:
- `ALLOWED_HOSTS` must include `127.0.0.1` so the container healthcheck passes.
- `TRUSTED_PROXIES` is set to the compose network (`172.28.0.0/24`), so rate limits key on the real client IP from Caddy.
- Logs are JSON (`LOG_FORMAT=json`). Set `SENTRY_DSN` to enable Sentry on api and worker.
- Update: `git pull && docker compose -f deploy/docker-compose.yml up -d --build`.

## 3. Vercel (web)

1. Import the repo, set Root Directory to `web`.
2. Environment variables (Production and Preview):
   - `NEXT_PUBLIC_API_URL=https://api.example.com`
   - `NEXT_PUBLIC_SUPABASE_URL`
   - `NEXT_PUBLIC_SUPABASE_ANON_KEY`
   - `NEXT_PUBLIC_VAPID_PUBLIC_KEY` (web push; same value as `VAPID_PUBLIC_KEY`)
3. Deploy, then set `CORS_ORIGIN` in `deploy/.env` to the exact web origin (no trailing slash; comma-separate to allow a custom domain too) and restart the api.
4. Web Sentry is not set up yet (follow-up).

## 4. Google OAuth (Calendar sync)

In Google Cloud Console > APIs & Services > Credentials, edit the OAuth client:
- Authorized redirect URI: `https://api.example.com/integrations/google/callback` (must equal `GOOGLE_REDIRECT_URI` exactly).
- Authorized JavaScript origin: the web origin.
- Publish the consent screen (Testing mode limits users and expires refresh tokens after 7 days). **(unverified)**
- Generate `TOKEN_ENCRYPTION_KEY` with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.

## 5. YouTube quota

Default is 10,000 units/day (a search costs 100). To raise it, submit the audit and quota extension form: https://support.google.com/youtube/contact/yt_api_form . Approval time is not guaranteed. **(unverified)**

## 6. Rotating keys

Edit `deploy/.env`, then `docker compose -f deploy/docker-compose.yml up -d` (recreates api and worker with the new env).
- LLM / YouTube keys: create the new key at the provider, swap it in, delete the old one. For zero downtime add the new key to a comma list (`GEMINI_API_KEYS`) first.
- `SUPABASE_JWT_SECRET`: rotating signs every user out. Rotate in Supabase, update `.env`, restart.
- `TOKEN_ENCRYPTION_KEY`: changing it makes stored Google refresh tokens unreadable; users must reconnect Calendar.
- DB password: reset in Supabase, update `DB_URL`, restart.
- Never commit `deploy/.env` (it is gitignored).

## 7. Home transcript worker

YouTube blocks transcript fetches from cloud IPs. A worker on a residential connection (home PC, Raspberry Pi) claims transcript tasks from the shared Postgres DB and writes results to the shared `transcripts` cache. The cloud job waits for them and degrades gracefully (blocked warning) on timeout.

Cloud API/worker `.env`:

```
TRANSCRIPT_MODE=auto            # local first; queue for the home worker once YouTube blocks us
# TRANSCRIPT_MODE=remote        # never fetch from the cloud IP
TRANSCRIPT_REMOTE_WAIT_S=180    # per-video wait before giving up
TRANSCRIPT_BLOCK_COOLDOWN_S=600 # auto: skip local fetches this long after a block
```

Home machine:

```bash
git clone <repo> && cd <repo>/api
python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cat > .env <<'ENV'
DB_URL=postgresql://...        # Supabase connection pooler URL
TRANSCRIPT_WORKER_CONCURRENCY=4
TRANSCRIPT_WORKER_DELAY_S=1.0
# TRANSCRIPT_PROXY_URL=        # optional
ENV
python -m worker --role transcripts     # or WORKER_ROLE=transcripts
```

The transcripts role runs only the task loop: no migrations, reminders or job claiming (`--role all` runs both; default `jobs`). The cloud side must run first so the `transcript_tasks` table exists (migration 5).

systemd user unit, `~/.config/systemd/user/coverly-transcripts.service`:

```ini
[Unit]
Description=Coverly home transcript worker
After=network-online.target

[Service]
WorkingDirectory=%h/coverly/api
ExecStart=%h/coverly/api/.venv/bin/python -m worker --role transcripts
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
```

Enable with `systemctl --user enable --now coverly-transcripts` (and `loginctl enable-linger $USER` to run while logged out).

Security: the DB credentials live on the home machine. Use the Supabase connection pooler URL and, if possible, a restricted Postgres role limited to `SELECT` on `videos`, `INSERT/UPDATE` on `transcripts`, `UPDATE` on `videos.has_transcript`, and `SELECT/UPDATE` on `transcript_tasks` (role management is not automated here). Rotate the DB password if the machine is compromised. Stale claims (silent worker for `TRANSCRIPT_CLAIM_STALE_S`, default 120 s) are requeued automatically; failed tasks retry after `TRANSCRIPT_RETRY_BACKOFF_S` up to `TRANSCRIPT_MAX_ATTEMPTS`.
