"""Authentication & subscription gating (off by default: AUTH_MODE=none).

AUTH_MODE=jwt verifies the provider's session JWT locally (no network call per request):
  * Supabase (new asymmetric signing keys): JWT_JWKS_URL=https://<ref>.supabase.co/auth/v1/.well-known/jwks.json
                                            JWT_ISSUER=https://<ref>.supabase.co/auth/v1   JWT_AUDIENCE=authenticated
  * Supabase (legacy shared secret):        JWT_HS_SECRET=<project JWT secret>             (HS256)
  * Clerk:                                  JWT_JWKS_URL=https://<frontend-api>/.well-known/jwks.json
                                            JWT_AUTHORIZED_PARTIES=["https://app.example.com"]  (checks `azp`)
Subscription gate: REQUIRED_PLANS=["pro"] with PLAN_CLAIM pointing at where your billing sync writes the
plan, e.g. "app_metadata.plan" (Supabase) or "plan" (a Clerk custom session claim from public_metadata).
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jwt
from fastapi import HTTPException, Request
from jwt import PyJWKClient

from app.config import Settings


class AuthError(Exception):
    def __init__(self, message: str, status: int = 401):
        super().__init__(message)
        self.status = status            # 401 = not signed in / bad token, 402 = no active subscription


@dataclass(slots=True)
class Principal:
    sub: str
    exp: float
    plan: str | None
    claims: dict[str, Any]


ANONYMOUS = Principal("anonymous", float("inf"), None, {})


@lru_cache(maxsize=4)
def _jwks(url: str) -> PyJWKClient:
    return PyJWKClient(url, cache_keys=True, lifespan=3600, timeout=5)


def _claim(claims: dict, path: str) -> Any:
    cur: Any = claims
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def verify_sync(token: str, s: Settings) -> Principal:
    if not token or len(token) > 8192:
        raise AuthError("missing token")
    try:
        opts = {"require": ["exp", "sub"], "verify_aud": bool(s.jwt_audience)}
        kw: dict[str, Any] = {"options": opts, "leeway": 10}
        if s.jwt_audience:
            kw["audience"] = s.jwt_audience
        if s.jwt_issuer:
            kw["issuer"] = s.jwt_issuer
        if s.jwt_hs_secret:
            claims = jwt.decode(token, s.jwt_hs_secret, algorithms=["HS256"], **kw)
        elif s.jwt_jwks_url:
            key = _jwks(s.jwt_jwks_url).get_signing_key_from_jwt(token)
            claims = jwt.decode(token, key.key, algorithms=["RS256", "ES256", "EdDSA"], **kw)
        else:
            raise AuthError("server auth is not configured", 500)
    except AuthError:
        raise
    except jwt.ExpiredSignatureError as e:
        raise AuthError("token expired") from e
    except (jwt.PyJWTError, ValueError) as e:
        raise AuthError("invalid token") from e
    azp = claims.get("azp")
    if s.jwt_authorized_parties and azp is not None and azp not in s.jwt_authorized_parties:
        raise AuthError("token issued for another site")
    plan = _claim(claims, s.plan_claim) if s.plan_claim else None
    if s.required_plans and plan not in s.required_plans:
        raise AuthError("an active subscription is required", 402)
    return Principal(str(claims["sub"]), float(claims["exp"]), plan, claims)


async def verify(token: str, s: Settings) -> Principal:
    # JWKS may need one network fetch (then cached), so never block the event loop
    return await asyncio.to_thread(verify_sync, token, s)


async def require_user(request: Request) -> Principal:
    """FastAPI dependency for REST routes."""
    s: Settings = request.app.state.settings
    if s.auth_mode == "none":
        return ANONYMOUS
    h = request.headers.get("authorization", "")
    token = h[7:].strip() if h.lower().startswith("bearer ") else ""
    try:
        return await verify(token, s)
    except AuthError as e:
        raise HTTPException(e.status, str(e)) from e


def expired(p: Principal, grace_s: float) -> bool:
    return time.time() > p.exp + grace_s
