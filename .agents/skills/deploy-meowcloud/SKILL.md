---
name: deploy-meowcloud
description: >-
  Interactive end-to-end production deployment runbook for MeowCloud (private-cloud).
  Activate this skill whenever the user asks to deploy, install, stand up, migrate,
  or configure MeowCloud on a new server or host — covering pre-flight checks,
  interactive configuration prompts, Docker MySQL 8.4 + Redis 7.4, backend/frontend
  .env generation, Alembic migrations, admin bootstrap, atomic Nginx static SPA
  releases, CSP security headers, systemd user service, and Cloudflare Tunnel / reverse proxy.
---

# Deploy MeowCloud (Production Architecture Runbook)

This skill deploys MeowCloud onto a Linux host matching the reference production architecture:

- **Database & Cache**: Docker Compose running `mysql:8.4` (`127.0.0.1:3306`) and `redis:7.4-alpine` (`127.0.0.1:6379`, password-protected).
- **Backend Runtime (`uv`)**:
  1. FastAPI + Uvicorn (`127.0.0.1:8000`) — REST API, TUS resumable uploads, and Yjs collaborative WebSockets.
  2. Celery email worker (`app.tasks.email_tasks`).
  3. Celery beat + cleanup worker (`app.tasks.cleanup_tasks`, trash retention GC).
- **Static Frontend + Atomic Symlink Releases**: Built via `pnpm build` (generates `version.json` + WASM/Office `render.js` + Vite SPA) into `/srv/meowcloud/releases/<timestamp>-<sha>`, atomically linked at `/srv/meowcloud/current` (retaining the latest 6 releases for instant rollback).
- **Local Nginx (`127.0.0.1:5173`)**: Serves `/srv/meowcloud/current` with immutable asset caching, strict CSP headers, and reverse-proxies `/api/` and `/ws/` to `127.0.0.1:8000`.
- **Public Ingress**: Cloudflare Tunnel (`cloudflared`) or a custom HTTPS reverse proxy mapping `<SPA_DOMAIN> -> 127.0.0.1:5173` and `<API_DOMAIN> -> 127.0.0.1:8000`.
- **Process Supervision**: User-level `systemd` unit (`~/.config/systemd/user/meowcloud.service`) with `loginctl enable-linger` so services auto-start on boot without root privileges for app code.

---

## Security & Secret-Handling Rules (Mandatory)

1. **Never echo raw secrets in chat or logs**: Auto-generate strong CSPRNG secrets (`openssl rand -hex 24` or Python `secrets.token_urlsafe(32)`) directly into `0600` files for `MYSQL_ROOT_PASSWORD`, `MYSQL_PASSWORD`, `REDIS_PASSWORD`, and `SHARE_TICKET_SECRET`.
2. **Strict file permissions**: Set `chmod 600` on `db/.env`, `backend/.env`, `frontend/.env`, and `redis.conf`. Never commit `.env` files to Git.
3. **Sudo boundaries**: If passwordless `sudo` is unavailable for `/srv/meowcloud`, `/etc/nginx`, `loginctl`, or `/etc/systemd/system/cloudflared.service`, stage the rendered files in a temporary directory and give the user a single copy-pasteable `sudo` command block to run, then verify the result before continuing.

---

## Phase 1: Silent Pre-Flight Inspection (Do This Before Asking Questions)

Inspect the host automatically so you only ask the user for decisions you cannot detect:

1. **Locate repo root & user identity**:
   - Confirm `REPO_DIR` (directory containing `backend/`, `frontend/`, `db/`).
   - Detect `$USER`, `UID_GID="$(id -u):$(id -g)"`, and OS distro (`/etc/os-release`).
   - Detect Nginx worker group (`NGINX_GROUP`): check `/etc/nginx/nginx.conf` or `/etc/passwd` (`http` on Arch Linux, `www-data` on Debian/Ubuntu, `nginx` on RHEL/Fedora).
2. **Check required binaries & versions**:
   - Verify `docker` + `docker compose`, `nginx`, `uv`, `node` (`v20+`, ideally `v24`), `pnpm`, and (if needed) `cloudflared`.
   - Record `SERVICE_PATH` combining the `dirname` of `uv`, `pnpm`, and `node` so `systemd` finds all three tools in non-interactive shells.
   - Report any missing prerequisite packages upfront and offer to install them (or provide the exact `pacman` / `apt` / `dnf` command).

---

## Phase 2: Interactive User Interview

Ask the user for the deployment parameters below (use `ask_question` for structured choices, plus a concise prompt for text values). Present defaults clearly so they can accept defaults quickly:

1. **Ingress Mode & Domains (Required)**:
   - **Mode**:
     - `(Recommended) Cloudflare Tunnel`: Public traffic enters via Cloudflare (`CF-Connecting-IP` trusted; `TRUST_REAL_IP=false`).
     - `Custom HTTPS Reverse Proxy (Nginx / Caddy on VPS)`: Direct public proxy (`TRUST_REAL_IP=true`).
   - **Frontend SPA Domain** (`SPA_DOMAIN`), e.g. `meowcloud.example.com` -> `https://<SPA_DOMAIN>`
   - **Backend API & WS Domain** (`API_DOMAIN`), e.g. `meowcloud-api.example.com` -> `https://<API_DOMAIN>` and `wss://<API_DOMAIN>`
     *(Note: Keep both subdomains under the same registrable domain `eTLD+1` so `COOKIE_SAMESITE=lax` works; if using two unrelated domains, set `COOKIE_SAMESITE=none` in `backend/.env`.)*
   - **Cloudflare Tunnel Token** (if Cloudflare Tunnel mode): Ask if `cloudflared` is already running or if they want to provide `--token` to set up `/etc/systemd/system/cloudflared.service`.
2. **Initial Admin Account (Required)**:
   - `ADMIN_USERNAME` (5–100 alphanumeric chars, e.g. `admin01`)
   - `ADMIN_EMAIL`
   - Password choice: auto-generate a compliant strong password (written to a `0600` bootstrap note or shown once on request) vs user-supplied password (must be 12–100 chars with upper, lower, digit, and 3+ distinct symbols).
3. **Runtime & Persistent Data Directories (Defaults provided, customizable by user)**:
   - Ask where to store persistent runtime files outside the repo (default base `<DATA_DIR>`: `$HOME/.local/share/meowcloud`):
     - Uploaded user files (`<STORAGE_DIR>`): default `<DATA_DIR>/storage` (symlinked from `backend/storage/app/private/files`)
     - Redis config (`<REDIS_CONF_PATH>`): default `<DATA_DIR>/redis/redis.conf`
     - Startup script & service logs: default `<DATA_DIR>/bin/meowcloud-up.sh` and `<DATA_DIR>/logs`
     - Static web release directory (`<DEPLOY_BASE>`): default `/srv/meowcloud`
4. **SMTP Mail Configuration (Optional at bootstrap, required for email verification / reset / alerts)**:
   - `SMTP_HOST` (default `smtp.gmail.com`), `SMTP_PORT` (default `587`), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`.
   - If skipped now, fill placeholders; remind the user that `enable_verification_email` / `allow_registration` in Admin Function Control should stay off until SMTP is configured.
5. **Optional Contact, Sponsorship & Ad Monetization (`frontend/.env`)**:
   - `VITE_CONTACT_EMAIL` (shown in UI contact prompts)
   - **Crypto Coffee Modal** (optional, leave blank to auto-hide):
     - `VITE_DONATE_POLYGON_ADDRESS` (`0x...`)
     - `VITE_DONATE_BTC_ADDRESS` (`bc1...`)
   - **A-Ads Banner** (optional, leave blank to disable):
     - `VITE_AADS_UNIT_ID` (numeric unit ID, e.g. `1234567`).

---

## Phase 3: Docker Database & Redis Setup (`db/`)

Templates live in `./resources/` relative to this `SKILL.md`:

1. **Generate CSPRNG secrets** (in shell variables, never printed to stdout) for `MYSQL_ROOT_PASSWORD`, `MYSQL_PASSWORD`, `REDIS_PASSWORD`, and `SHARE_TICKET_SECRET`.
2. **Render Redis config** from [redis.conf.template](./resources/redis.conf.template) to `<DATA_DIR>/redis/redis.conf` (`chmod 600`, parent dir `chmod 755` so Redis container user can read it).
3. **Check UID/GID in `db/docker-compose.yaml`**:
   - Update the `user:` field under `redis:` to match `"$(id -u):$(id -g)"` so the container can read `redis.conf` and write `/data`.
4. **Create `db/.env` (`chmod 600`)**:
   ```env
   MYSQL_ROOT_PASSWORD=<generated>
   MYSQL_PASSWORD=<generated>
   REDIS_CONF=<DATA_DIR>/redis/redis.conf
   ```
5. **Start & verify containers**:
   ```bash
   cd "$REPO_DIR/db" && docker compose up -d
   ```
   Wait until `docker exec -e MYSQL_PWD=... mysql_service mysqladmin -u mysql ping` and `docker exec redis_service redis-cli -a ... PING` both succeed (`PONG`).

---

## Phase 4: Backend `.env`, Storage Symlink, Migrations & Admin Bootstrap

1. **Create `backend/.env` (`chmod 600`)**:
   ```env
   APP_URL=https://<API_DOMAIN>
   ALLOWED_ORIGINS=https://<SPA_DOMAIN>,https://<API_DOMAIN>
   COOKIE_SAMESITE=lax
   TRUST_REAL_IP=<false for Cloudflare Tunnel | true for direct reverse proxy>

   TOKEN_EXPIRE_TIME=30
   MAIL_VAL_EXPIRE_TIME=30
   RESET_PW_CODE_EXPIRE_TIME=5
   DOWNLOAD_TOKEN_EXPIRE_SECONDS=30
   SHARE_TICKET_SECRET=<generated>

   DB_HOST=127.0.0.1
   DB_PORT=3306
   DB_NAME=my_database
   DB_USER=mysql
   DB_PASSWORD=<same as MYSQL_PASSWORD>

   REDIS_HOST=127.0.0.1
   REDIS_PORT=6379
   REDIS_DB=0
   REDIS_PASSWORD=<same as REDIS_PASSWORD>

   SMTP_HOST=<SMTP_HOST>
   SMTP_PORT=<SMTP_PORT>
   SMTP_USER=<SMTP_USER>
   SMTP_PASSWORD=<SMTP_PASSWORD>
   SMTP_FROM=<SMTP_FROM>

   STORAGE_BASE_PATH=storage/app/private/files
   ```
2. **Create persistent storage directory & symlink**:
   ```bash
   mkdir -p "<STORAGE_DIR>" "$REPO_DIR/backend/storage/app/private"
   rm -rf "$REPO_DIR/backend/storage/app/private/files"
   ln -sfn "<STORAGE_DIR>" "$REPO_DIR/backend/storage/app/private/files"
   ```
3. **Install Python dependencies, migrate DB, and create initial admin**:
   ```bash
   cd "$REPO_DIR/backend"
   uv sync
   uv run alembic upgrade head
   uv run alembic current   # Verify "(head)"
   uv run python -m app.cli.create_admin --username "<ADMIN_USERNAME>" --email "<ADMIN_EMAIL>" --generate
   ```

---

## Phase 5: Frontend `.env` & Static Release Directory (`/srv/meowcloud`)

**Important**: Vite embeds `VITE_*` variables into the static JS bundle at `pnpm build` time, so `frontend/.env` MUST be written before building!

1. **Create `frontend/.env` (`chmod 600`)**:
   ```env
   VITE_API_BASE_URL=https://<API_DOMAIN>
   VITE_WS_BASE_URL=wss://<API_DOMAIN>
   VITE_CONTACT_EMAIL=<CONTACT_EMAIL>
   VITE_DONATE_POLYGON_ADDRESS=<POLYGON_OR_EMPTY>
   VITE_DONATE_BTC_ADDRESS=<BTC_OR_EMPTY>
   VITE_AADS_UNIT_ID=<AADS_ID_OR_EMPTY>
   ```
2. **Prepare `/srv/meowcloud` static release root**:
   ```bash
   sudo mkdir -p /srv/meowcloud/releases
   sudo chown -R "$USER:$NGINX_GROUP" /srv/meowcloud
   sudo chmod 755 /srv/meowcloud /srv/meowcloud/releases
   ```
3. **Install frontend packages & verify clean build**:
   ```bash
   cd "$REPO_DIR/frontend"
   pnpm install
   pnpm build
   ```

---

## Phase 6: Startup Orchestrator & User Systemd Service

1. **Render `meowcloud-up.sh`** from [meowcloud-up.sh.template](./resources/meowcloud-up.sh.template) to `<DATA_DIR>/bin/meowcloud-up.sh` (`chmod 755`), substituting:
   - `{{LOG_DIR}}` -> `<DATA_DIR>/logs`
   - `{{REPO_DIR}}` -> `$REPO_DIR`
   - `{{DEPLOY_BASE}}` -> `<DEPLOY_BASE>` (default `/srv/meowcloud`)
2. **Render `meowcloud.service`** from [meowcloud.service.template](./resources/meowcloud.service.template) to `$HOME/.config/systemd/user/meowcloud.service`, substituting:
   - `{{UP_SCRIPT_DIR}}` -> `<DATA_DIR>/bin`
   - `{{SERVICE_PATH}}` -> colon-separated `PATH` containing `uv`, `pnpm`, and `node` directories.
3. **Enable boot linger & start `meowcloud.service`**:
   ```bash
   sudo loginctl enable-linger "$USER"
   systemctl --user daemon-reload
   systemctl --user enable --now meowcloud.service
   ```
4. **Verification Gate**:
   - Wait until `curl -fsS http://127.0.0.1:8000/health` returns `{"status":"healthy"}`.
   - Confirm `readlink -f /srv/meowcloud/current` resolves to a populated release directory containing `index.html`, `version.json`, and `office/render.js`.

---

## Phase 7: Nginx Static SPA + Reverse Proxy + CSP Headers

1. **Install Nginx configs**:
   - Copy [nginx-00-logformat.conf](./resources/nginx-00-logformat.conf) -> `/etc/nginx/api-gw/00-logformat.conf`
   - Render [nginx-spa.conf.template](./resources/nginx-spa.conf.template) -> `/etc/nginx/api-gw/spa.conf` (`{{DEPLOY_BASE}}` -> `/srv/meowcloud`)
   - Render [nginx-security-headers.conf.template](./resources/nginx-security-headers.conf.template) -> `/etc/nginx/snippets/meow_security_headers.conf`:
     - `{{API_ORIGIN}}` -> `https://<API_DOMAIN>`
     - `{{WS_ORIGIN}}` -> `wss://<API_DOMAIN>`
     - `{{AADS_FRAME_ORIGINS}}` -> if `VITE_AADS_UNIT_ID` is non-empty, set to ` https://acceptable.a-ads.com https://ad.a-ads.com` (note leading space); if empty, set to `""`.
   - Ensure `/etc/nginx/nginx.conf` includes `/etc/nginx/api-gw/*.conf;` inside `http { ... }`.
2. **Validate & reload Nginx**:
   ```bash
   sudo nginx -t
   sudo systemctl enable --now nginx
   sudo systemctl reload nginx
   ```
3. **Verification Gate**:
   - `curl -fsSI http://127.0.0.1:5173/version.json` -> `200 OK`, includes `Content-Security-Policy` header and `Cache-Control: no-store`.
   - `curl -fsS http://127.0.0.1:5173/api/accounts/settings/public` -> returns JSON feature flags via Nginx upstream proxy.

---

## Phase 8: Public Ingress (Cloudflare Tunnel or Custom HTTPS) & Final Smoke Test

1. **If Cloudflare Tunnel**:
   - If user supplied a token, render [cloudflared.service.template](./resources/cloudflared.service.template) -> `/etc/systemd/system/cloudflared.service` (`chmod 600`!), then `sudo systemctl daemon-reload && sudo systemctl enable --now cloudflared.service`.
   - Instruct / verify the two **Public Hostnames** in Cloudflare Zero Trust Dashboard:
     - `<SPA_DOMAIN>` -> `http://127.0.0.1:5173`
     - `<API_DOMAIN>` -> `http://127.0.0.1:8000`
   - **Split-brain warning**: If migrating from an old host sharing the same Tunnel Token, remind the user to stop `cloudflared` on the old host before starting it on the new host.
2. **End-to-End Public Verification**:
   - `curl -fsS https://<API_DOMAIN>/health` -> `{"status":"healthy"}`
   - `curl -fsS https://<SPA_DOMAIN>/version.json` -> `{"v":"..."}`
3. **Post-Deploy Operations Cheatsheet (Share Briefly with User)**:
   - **Frontend-only zero-downtime update** (no backend/Celery restart):
     ```bash
     cd "$REPO_DIR/frontend" && pnpm build && STAMP="$(date +%Y%m%d-%H%M%S)-$(git rev-parse --short HEAD)" && DEST="/srv/meowcloud/releases/$STAMP" && mkdir -p "$DEST" && cp -a dist/. "$DEST/" && ln -sfn "$DEST" /srv/meowcloud/.current.tmp && mv -Tf /srv/meowcloud/.current.tmp /srv/meowcloud/current
     ```
   - **Full backend + frontend restart**: `systemctl --user restart meowcloud.service`
   - **Zero-lock MySQL hot backup**:
     `docker exec -e MYSQL_PWD="$DB_PASSWORD" mysql_service mysqldump -u mysql --single-transaction --no-tablespaces my_database > backup.sql`
