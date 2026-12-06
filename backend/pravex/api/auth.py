"""Verified JWT identity extractor: exactly one algorithm per deployment, header overrides rejected."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from pravex.domain.errors import AuthenticationError, PolicyDeniedError, ScopeMismatchError
from pravex.domain.models import Principal, Role

_REQUIRED_CLAIMS = ["sub", "role", "tenant_id", "rooftop_id", "exp", "iss", "aud"]


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> Any:
    import jwt

    return jwt.PyJWKClient(url, cache_keys=True)


def verify_jwt_token(
    token: str,
    *,
    secret: str,
    issuer: str,
    audience: str,
    header_tenant_id: str | None = None,
    header_role: str | None = None,
    algorithm: str = "HS256",
    jwks_url: str = "",
) -> Principal:
    import jwt

    alg = algorithm.upper()
    try:
        if alg.startswith("HS"):
            key: Any = secret
        elif jwks_url:
            key = _jwks_client(jwks_url).get_signing_key_from_jwt(token).key
        else:
            raise PolicyDeniedError("Asymmetric JWT algorithm configured without a JWKS URL.")
        claims = jwt.decode(token, key, algorithms=[alg], issuer=issuer, audience=audience, options={"require": _REQUIRED_CLAIMS})
    except jwt.PyJWTError as exc:
        raise AuthenticationError(f"Invalid or expired JWT: {exc}") from exc
    tenant_id, rooftop_id, role_str = str(claims["tenant_id"]), str(claims["rooftop_id"]), str(claims["role"])
    if header_tenant_id and header_tenant_id != tenant_id:
        raise ScopeMismatchError("Conflicting X-Tenant-ID header rejected.")
    if header_role and header_role != role_str:
        raise PolicyDeniedError("Conflicting X-Role header rejected.")
    try:
        role = Role(role_str)
    except ValueError as exc:
        raise PolicyDeniedError(f"Unknown role claim '{role_str}'.") from exc
    vehicle_scope = None
    if role == Role.CUSTOMER:
        vehicle_scope = str(claims.get("vehicle_token") or "")
        if not vehicle_scope:
            raise PolicyDeniedError("Customer tokens must carry a vehicle_token claim.")
    return Principal(
        sub=str(claims["sub"]),
        role=role,
        tenant_id=tenant_id,
        rooftop_id=rooftop_id,
        spend_limit_usd=0.0 if role == Role.CUSTOMER else float(claims.get("spend_limit_usd", 500.0)),
        vehicle_scope=vehicle_scope,
    )
