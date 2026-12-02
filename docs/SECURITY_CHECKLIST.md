# Production Security Checklist (Step 3)

**Verified** = tested in this repo (automated test or a probe against a production-mode server, 18–19 Nov).
**You** = an action only the owner can do.

## Findings fixed in Step 3

| ID | Severity | Issue | Fix | Test |
|---|---|---|---|---|
| S1 | **High** | The Dockerfile trusted forwarded headers from any IP (`--forwarded-allow-ips='*'`). Render appends to client-sent `X-Forwarded-For` without clearing it, so anyone could rotate a fake IP and bypass the per-IP rate limit and WebSocket cap | Client IP comes from `CLIENT_IP_HEADER` (Render: `true-client-ip`, set by the Cloudflare edge) or from the socket peer. Production refuses to start without one of the two, because a missing setting would put every user behind one shared IP | `test_s1_*`, live probe |
| S2 | Medium | Unsafe settings were accepted: rate limit 0 (crashed with ZeroDivisionError), WebSocket cap 0 (blocks everyone), failure drill on, short JWT secret | Limits must be > 0. Production refuses the drill and HS secrets under 32 characters | `test_s2_*` |
| S3 | Low | `/openapi.json` was public in production | Disabled with `/docs` | `test_s3_*` |
| S4 | Medium | A wrong data key showed "Starting up" forever, so a launch-day outage looked like a slow start | `STALE · data provider unavailable` plus an ERROR log. Provider details stay out of public responses | `test_s4_*`, live probe |
| S5 | Low | No HSTS on the API; `X-Request-ID` was echoed back unchecked; API responses could be cached by proxies | HSTS (2 y) in production; request ID limited to `[A-Za-z0-9_-]`; `Cache-Control: no-store` | `test_s5_*` |
| S6 | Medium | Starlette 0.50 had 10 advisories, including Host-header and URL-path handling | FastAPI 0.164 / Starlette 1.10 pinned; pip-audit and npm audit come back clean | CI `pip-audit`, `npm audit` |
| S7 | **High** (supply chain) | The CI action pin `trivy-action@0.33.1` falls in the tag range that was force-pushed to a credential stealer in March 2026 (CVE-2026-33634), and it also has a command-injection bug | Every action pinned to a full commit SHA (trivy-action v0.35.0 `57a97c7e…`, Trivy binary v0.69.3); `permissions: contents: read`; Dependabot proposes updates | review `ci.yml` |
| S8 | Medium | A Vercel build without `VITE_API_URL` silently shipped a bundle pointing at `localhost`, so every user would see OFFLINE | Hosted builds fail unless `VITE_API_URL` is `https://`. No public source maps | CI step |
| S9 | Low | Docker CMD: signals didn't reach uvicorn and the `server:` header was exposed | `exec uvicorn`, graceful shutdown in 20 s, `--no-server-header` | live probe |
| S10 | Medium | Twelve Data credit exhaustion would leave the feed rate-limited | A shared per-key limiter keeps all calls under the plan's per-minute credits. Production refuses the basic plan, WebSocket without Pro, and poll rates over budget | `test_twelvedata_plan.py` |

## Verified against a production-mode server

- **Boot guards:** startup is refused for mock feed or mock fallback, no live key, `CORS_ORIGINS=*` or `http://`, dev tools on, split deploy without Redis, `AUTH_MODE=jwt` without keys, drill on, short HS secret, no client-IP source, Twelve Data basic plan, or WebSocket on a non-Pro plan. Each is refused with a message naming the setting.
- **Hidden endpoints:** `/docs`, `/redoc`, `/openapi.json` and `/api/v1/dev/*` all return 404.
- **CORS:** a preflight from a foreign origin gets no `Access-Control-Allow-Origin`. The app's origin is allowed for GET only, with no POST in production.
- **Rate limit:** 25 requests with rotating fake `X-Forwarded-For` from one real client gave 15 OK, then 429 with `Retry-After`. Another client was unaffected.
- **WebSocket:**
  - A foreign origin is closed with 1008.
  - The third connection from one IP is refused.
  - A 40-message flood is closed with 1008, and a 200 KB frame with 1009.
  - A forged auth message is ignored while auth is off.
- **Errors:** bad query values get a 422 with no stack trace. `TRACE` returns 405. A bad feed key never falls back to mock (`is_mock: false`).
- **Headers:** `x-content-type-options`, `x-frame-options: DENY`, `referrer-policy`, HSTS, `cache-control: no-store`; no `server` header.
- **Secrets:** no keys in the repo or the frontend bundle. The frontend reads only `VITE_API_URL`. Data keys are read from the environment only.

**Not verified here:** building the Docker image. This sandbox can't pull the base image from Docker Hub, so the new CI `docker` job builds it, checks it runs as non-root (uid 10001), checks it refuses an unsafe config, and runs a Trivy scan on every push. Treat the first green CI run as that check.

## Your actions before launch

- [ ] **Keys:** a Twelve Data **Grow or Pro** key for production and a separate key for staging, stored only as Render secrets (`sync: false`) on `xau-worker`. Run `make check-feed` with each. Never paste a key into chats, tickets or screenshots.
- [ ] **Rotate on exposure:** if a key was ever shared outside the secret store, regenerate it on the Twelve Data dashboard.
- [ ] **GitHub:**
  - Enable branch protection on `main`, requiring the CI jobs `secrets-scan`, `backend`, `frontend` and `docker`.
  - Enable Dependabot alerts.
  - Enable 2FA for every account with access.
- [ ] **Render:**
  - Enable 2FA.
  - Keep `xau-cache` internal (no `ipAllowList`).
  - Set `CORS_ORIGINS` to your real domain.
  - `CLIENT_IP_HEADER=true-client-ip` is already in the blueprint; leave it.
- [ ] **Vercel:** set `VITE_API_URL=https://api.yourdomain.com` and change the CSP `connect-src` in `frontend/vercel.json` to your API host (both `https://` and `wss://`).
- [ ] **Auth before charging:** `AUTH_MODE=none` makes the signal stream public, and the API logs a warning. Switch to `jwt` (§6 of DEPLOYMENT.md) before paid plans.
- [ ] **Monitoring:**
  - An uptime check on `/readyz`.
  - An alert on any ERROR log line from the worker.
  - An alert on `/api/v1/status` showing `STALE` for more than 5 minutes during market hours.
- [ ] **Licence and legal:** confirm Twelve Data's licence covers displaying prices to paying users, and complete the legal review (DEPLOYMENT.md §0).
- [ ] **Optional hardening:** pin the Docker base image by digest (`python:3.13-slim@sha256:…`; Dependabot will keep it updated).
