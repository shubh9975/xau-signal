# Phase 4: Deployment & Launch Checklist

## 0. Before you charge anyone: three blockers

1. **Regulatory review (India).** SEBI treats buy/sell calls and trading signals as investment advice even
   when they're labelled "education", and requires registration as an Investment Adviser or Research Analyst
   for paid recommendations. It has recently barred unregistered paid Telegram signal channels. The RBI warns
   residents against entities that promote or give training/advisory for forex trading on unauthorised
   platforms, and many offshore brokers that offer XAUUSD are on its Alert List. How these rules apply to an
   XAUUSD signal SaaS needs a securities lawyer **before launch**; the app's disclaimer is unlikely to be enough
   on its own. (This is not legal advice.)
2. **Real-data backtest.** Confidence shows "uncalibrated" until you run `make download && make backtest && make calibrate`
   on 24 months of Twelve Data XAU/USD M5 and commit `calibration.json`. Don't market accuracy figures before that.
3. **A paid Twelve Data plan (Grow or higher).** The free Basic plan is limited to 800 requests/day and its licence
   covers internal, non-display use only. Showing prices and signals to subscribers needs a paid plan; for
   commercial redistribution, confirm the licence with Twelve Data. Production refuses `TWELVEDATA_PLAN=basic`.

## 1. Architecture

```
                         ┌──────────────── Vercel (CDN) ────────────────┐
 browser / phone ───────►│  app.yourdomain.com   static React build     │
     │                   └───────────────────────────────────────────────┘
     │  HTTPS + WSS
     ▼
 ┌──────────── Render (Singapore) ─────────────────────────────────────────────┐
 │  xau-api  ×N  (ROLE=api)   REST + WebSocket hub, stateless, autoscalable     │
 │        ▲ pub/sub + snapshots                                                 │
 │  xau-cache  (Key Value / Redis, internal only)                               │
 │        ▼                                                                     │
 │  xau-worker ×1 (ROLE=worker)  Twelve Data → candles → engine → alerts        │
 └──────────────────────────────────────────────────────────────────────────────┘
          │ outbound only
          ▼  Twelve Data REST poll (Grow) / WebSocket (Pro) + true-OHLC bar sync · FMP calendar
```

- **Starter** (first users, ~hundreds of connections): one web service with `ROLE=all`, `numInstances: 1`, no Redis.
- **Scalable** (`render.yaml` as shipped): **exactly one worker**, which holds the broker stream and produces every
  signal; **N API instances** that only read Redis and fan out over WebSockets. Never run two workers: you would
  open two broker streams and double-publish.

Singapore is the closest Render region to India.

## 2. Deploy the backend

### Render (recommended)
1. Push the repo to GitHub (CI in `.github/workflows/ci.yml` runs the secret scan, backend tests and frontend build).
2. Render → **Blueprints → New Blueprint Instance** → select the repo. It reads `render.yaml` and creates
   `xau-cache` (Key Value, internal only), `xau-worker` and `xau-api`.
3. When prompted, enter the `sync: false` secrets: `TWELVEDATA_API_KEY` and `FMP_API_KEY` (worker). Leave the `JWT_*`
   values empty until login launches. `TWELVEDATA_PLAN` is `grow` in `render.yaml`. On Pro, set it to `pro` and
   `FEEDS=["twelvedata_ws","twelvedata_poll"]`.
   `xau-api` has `CLIENT_IP_HEADER=true-client-ip`, which is required: Render doesn't strip client-sent
   `X-Forwarded-For`.
4. In `render.yaml` (or the dashboard), set `CORS_ORIGINS` to your real app origin, e.g. `["https://app.yourdomain.com"]`.
   Production refuses to start with `*` or `http://` origins.
5. Custom domain: `xau-api` → Settings → Custom Domains → `api.yourdomain.com` (Render issues TLS).
6. Verify:
   - `https://api.yourdomain.com/healthz` → `{"ok":true}`
   - `https://api.yourdomain.com/readyz` → `"ready": true`, `"feed": "LIVE"` (during market hours)
   - worker logs: `history ready`, then `feed switch None -> twelvedata_poll`

The production checks refuse to boot if mock data could reach users, if no live feed key is set, or if a split
deploy is missing `REDIS_URL`.

### Railway (alternative)
Create three services from the repo: **Redis** (plugin), **worker** (root `backend`, start command
`python -m app.worker_main`, `ROLE=worker`), and **api** (root `backend`, Dockerfile, `ROLE=api`). Reference the
Redis URL with `${{Redis.REDIS_URL}}`. Keep the worker at 1 replica.

### AWS (alternative, for larger scale)
ECS Fargate: one service for the worker (desired count 1) and one for the API behind an **ALB** (no sticky
sessions needed: API instances are stateless; raise the ALB idle timeout to ≥ 120 s for WebSockets). ElastiCache Redis in private subnets; secrets in
**AWS Secrets Manager**, injected as container secrets. Health check path `/healthz`.

## 3. Deploy the frontend (Vercel)

1. Vercel → **Add New Project** → import the repo → **Root Directory: `frontend`** (framework auto-detected: Vite;
   `vercel.json` sets build/output, SPA rewrites, caching and security headers).
2. Environment variable: `VITE_API_URL=https://api.yourdomain.com` (Production and Preview).
   This is a **public** value baked into the bundle, which is fine for a URL and never OK for a key.
3. Edit `frontend/vercel.json` → `Content-Security-Policy` → `connect-src` to your real API host (`https://` **and** `wss://`).
4. Domain: `app.yourdomain.com`. Make sure the same origin is in the backend's `CORS_ORIGINS`.
5. Verify: the header shows **LIVE**, there is **no DEMO DATA** badge, and `/?replay=reference` still works for demos.

## 4. Environment variables & secrets

| Variable | Service | Secret | Notes |
|---|---|---|---|
| `TWELVEDATA_API_KEY` | worker | **yes** | Live feed + history. Worker only |
| `TWELVEDATA_PLAN` | worker | no | `grow` / `pro`: sets the poll rate and credit pacing |
| `CLIENT_IP_HEADER` | api | no | `true-client-ip` on Render (per-IP limits) |
| `FMP_API_KEY` | worker | **yes** | News calendar |
| `REDIS_URL` | worker, api | yes | Wired automatically by `fromService`, internal network |
| `JWT_HS_SECRET` (Supabase legacy only) | api | **yes** | Prefer JWKS so no secret is needed |
| `JWT_JWKS_URL`, `JWT_ISSUER`, `JWT_AUDIENCE`, `REQUIRED_PLANS`, `PLAN_CLAIM` | api | no | Public identifiers |
| `CORS_ORIGINS`, rate limits, `FEEDS`, `ENVIRONMENT` | all | no | Config |
| `VITE_API_URL` | Vercel | no (public) | **Only** non-secret values may start with `VITE_` |

Rules:
- Secrets live only in the host's secret store (Render env vars with `sync: false`, AWS Secrets Manager). Never in
  git, never in the frontend, never in logs (the app logs no keys; WebSocket tokens are sent in the first message,
  not the URL).
- Separate Twelve Data keys for staging and production, so a staging bug can't burn production credits.
- `.env` is git-ignored; CI runs **gitleaks** on every push and fails on a leaked key.
- Rotate every 90 days and immediately if someone with access leaves: create the new key → update it on Render →
  redeploy the worker → revoke the old key.
- The API never needs broker or data keys (in the split layout only the worker has them), which limits damage if an API instance is compromised.

## 5. Rate limiting & WebSocket security

Implemented in this release:

| Control | Where | Default | Response |
|---|---|---|---|
| REST rate limit per IP (token bucket) | `RateLimitMiddleware` | 120/min, burst 30 | 429 + `Retry-After` |
| Real client IP | uvicorn `--proxy-headers` | — | `X-Forwarded-For` is never parsed by the app (spoofable) |
| WebSocket **Origin allow-list** (CORS doesn't cover WebSockets) | `/ws/v1/stream` | = `CORS_ORIGINS` | close 1008 |
| Connections per IP / per instance | hub | 5 / 5000 | close 1013 |
| Client → server message rate | per connection | 20 per 10 s | close 1008 |
| Frame size | uvicorn `--ws-max-size` + app | 64 KB / 4 KB | close |
| Slow consumers | bounded queue (200) | — | close 1013, never slows other users |
| Ticks per client | coalesced | ≤ 10/s | — |
| Auth (when enabled) | first message `{"action":"auth","token"}` within 5 s | — | close 4401; no subscription 4402 |
| Token expiry on long connections | re-auth message before `exp` + 60 s | — | close 4401; client refreshes every 45 s |
| Security headers | API: nosniff, no-referrer, DENY framing; Vercel: CSP, HSTS, Permissions-Policy | — | — |

Recommended on top:
- **Cloudflare** in front of `api.yourdomain.com` (proxied DNS; WebSockets are supported). Add a rate rule for
  `/ws/v1/stream` handshakes (e.g. 20 per minute per IP) and bot protection on the API host.
- At more than one API instance, the per-IP limits are **per instance**. That's acceptable at launch; move the token
  bucket to Redis or enforce limits at Cloudflare when you scale.
- Capacity: each API instance comfortably holds a few thousand idle WebSockets; scale `numInstances` on Render
  (or autoscaling by CPU). The worker load does not grow with users.

## 6. Login & subscriptions blueprint (Supabase or Clerk + Stripe)

The backend already verifies tokens and gates on a plan claim; switching it on is configuration, not new code.

```
 Sign up / log in ──► Supabase Auth or Clerk ──► session JWT (sub, exp, plan claim)
                                                   │ Authorization: Bearer … (REST)
                                                   │ {"action":"auth","token":…} (WebSocket)
                                                   ▼
                                    FastAPI verifies locally (JWKS) and checks plan ∈ REQUIRED_PLANS
 Checkout ──► Stripe Checkout ──► webhook ──► billing endpoint writes plan to the user's metadata
```

### A. Identity
**Supabase** (new projects use asymmetric signing keys):
```env
AUTH_MODE=jwt
JWT_JWKS_URL=https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json
JWT_ISSUER=https://<project-ref>.supabase.co/auth/v1
JWT_AUDIENCE=authenticated
PLAN_CLAIM=app_metadata.plan          # only the service role can write app_metadata
REQUIRED_PLANS=["pro"]
```
(Legacy projects without asymmetric keys: set `JWT_HS_SECRET` instead of `JWT_JWKS_URL`.)

**Clerk** (session tokens live ~60 s; the frontend refreshes them automatically):
```env
AUTH_MODE=jwt
JWT_JWKS_URL=https://<your-frontend-api>/.well-known/jwks.json
JWT_AUTHORIZED_PARTIES=["https://app.yourdomain.com"]    # checks the azp claim
PLAN_CLAIM=plan                       # Dashboard → Sessions → customize token: {"plan": "{{user.public_metadata.plan}}"}
REQUIRED_PLANS=["pro"]
```

Frontend, one line at startup (`src/lib/auth.ts` is already wired into REST and the WebSocket):
```ts
setTokenProvider(async () => (await supabase.auth.getSession()).data.session?.access_token ?? null); // Supabase
// Clerk: const { getToken } = useAuth(); useEffect(() => setTokenProvider(() => getToken()), [getToken]);
```
Add a sign-in page and route guard. The dashboard already shows **SIGN IN** / **SUBSCRIBE** states when the server
answers 4401 / 4402.

### B. Billing (Stripe)
1. Create a Product "XAUUSD Terminal Pro" with monthly/annual Prices; enable the **Customer Portal**.
2. "Subscribe" button → your backend creates a **Checkout Session** (`mode=subscription`,
   `client_reference_id=<user id>`, success/cancel URLs) → redirect.
3. **Webhook** (`/billing/stripe-webhook`, a small separate service or a Vercel/Supabase function): verify the
   `Stripe-Signature` header with the endpoint secret, then handle:
   - `checkout.session.completed` → store `customer ↔ user` (from `client_reference_id`);
   - `customer.subscription.created|updated|deleted` → plan = `pro` if status ∈ {`active`, `trialing`}, else `free`;
   - `invoice.payment_failed` → optional grace period, then `free`.
4. Write the plan where the token reads it:
   - Supabase: `PUT /auth/v1/admin/users/{id}` with the **service-role key** (server only), body `{"app_metadata":{"plan":"pro"}}`;
   - Clerk: `PATCH https://api.clerk.com/v1/users/{id}/metadata` with the secret key, body `{"public_metadata":{"plan":"pro"}}`.
5. Make webhook handling **idempotent** (store processed `event.id`) and log every plan change.

Webhook skeleton (FastAPI):
```python
@app.post("/billing/stripe-webhook")
async def stripe_webhook(request: Request):
    payload, sig = await request.body(), request.headers.get("stripe-signature", "")
    try:
        event = stripe.Webhook.construct_event(payload, sig, STRIPE_WEBHOOK_SECRET)
    except (ValueError, stripe.error.SignatureVerificationError):
        raise HTTPException(400, "bad signature")
    if already_processed(event["id"]):
        return {"ok": True}
    obj = event["data"]["object"]
    if event["type"] == "checkout.session.completed":
        link_customer(user_id=obj["client_reference_id"], customer_id=obj["customer"])
    elif event["type"].startswith("customer.subscription."):
        plan = "pro" if obj["status"] in ("active", "trialing") else "free"
        set_user_plan(user_for_customer(obj["customer"]), plan)       # Supabase app_metadata / Clerk public_metadata
    mark_processed(event["id"])
    return {"ok": True}
```

Things to know:
- **Plan changes reach users at the next token refresh** (Clerk ~1 minute; Supabase up to the access-token lifetime,
  ~1 h by default). For instant cut-off on cancellation, shorten the Supabase JWT expiry or force a session refresh.
- Never trust a plan sent by the browser: it must come from the signed token.
- Apple/Google in-app purchases are a separate system if you later ship mobile apps.

## 7. Launch checklist

**Before launch**
- [ ] Legal review done (§0.1); terms of service, privacy policy and risk disclosure published and linked in the footer
- [ ] Real-data backtest run; `make calibrate` output committed (auto-loaded); confidence shows calibrated
- [ ] Twelve Data Grow/Pro key in the worker only; `make check-feed` OK with the production key
- [ ] `ENVIRONMENT=production`, `ALLOW_MOCK_FALLBACK=false`, `FEEDS=["twelvedata_poll"]` (Pro: ws → poll)
- [ ] `CORS_ORIGINS` and the Vercel CSP `connect-src` point at the real domains
- [ ] `/readyz` ready; header shows LIVE with no DEMO DATA badge; `/?replay=reference` renders
- [ ] Failover drill: set a wrong key in staging → `/api/v1/status` shows STALE "data provider unavailable" + ERROR log → fix key → LIVE
- [ ] Stale drill: stop the worker in staging and confirm the dashboard shows "Signals paused" within 30 s
- [ ] CI green (secret scan, 113 backend tests, pip-audit, npm audit, frontend build, Docker build + Trivy)
- [ ] Security checklist done: [SECURITY_CHECKLIST.md](SECURITY_CHECKLIST.md)

**Monitoring (day one)**
- [ ] Uptime monitor on `https://api.yourdomain.com/readyz` (1-minute interval)
- [ ] Alert when `feed` is `STALE` for > 5 minutes during market hours (worker logs + `/readyz`)
- [ ] Track alert `latency_ms` (logged with every signal); investigate if p95 > 2 s
- [ ] Render log streams to a log service (logs are JSON)

**Incident quick reference**
| Symptom | Cause | Action |
|---|---|---|
| DEGRADED, source `twelvedata_poll` (Pro) | Twelve Data WebSocket down | Automatic; it retries the WebSocket every 2 min |
| STALE "data provider unavailable" | Bad/expired Twelve Data key, plan lapsed, or outage | Worker ERROR log has the provider message; `make check-feed` with the key |
| STALE | All feeds down or worker crashed | Restart worker; snapshots stay served, marked stale |
| API 503 "warming up" | Worker hasn't published yet / Redis down | Check worker and Key Value status |
| Many 4401s | JWT config mismatch (issuer/audience/JWKS) | Compare token claims with the `JWT_*` env vars |
