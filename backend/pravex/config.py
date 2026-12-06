"""Centralised configuration for PRAVEX."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

DEV_JWT_SECRET = "dev-only-hs256-secret-replace-with-jwks"  # noqa: S105 - refused outside dev by assert_safe_for_environment
DEV_HMAC_KEY = "dev-only-tenant-hmac-key"


class UnsafeConfigurationError(RuntimeError):
    """Raised at startup when a non-dev environment still carries development secrets."""


@dataclass(frozen=True)
class Settings:
    env: str = field(default_factory=lambda: os.getenv("PRAVEX_ENV", "dev").lower())
    database_url: str = field(default_factory=lambda: os.getenv("PRAVEX_DATABASE_URL", "sqlite:///pravex.db"))
    jwt_algorithm: str = field(default_factory=lambda: os.getenv("PRAVEX_JWT_ALGORITHM", "HS256"))
    jwt_jwks_url: str = field(default_factory=lambda: os.getenv("PRAVEX_JWT_JWKS_URL", ""))
    jwt_secret: str = field(default_factory=lambda: os.getenv("PRAVEX_JWT_SECRET", DEV_JWT_SECRET))
    jwt_issuer: str = field(default_factory=lambda: os.getenv("PRAVEX_JWT_ISSUER", "https://auth.pravex.local"))
    jwt_audience: str = field(default_factory=lambda: os.getenv("PRAVEX_JWT_AUDIENCE", "pravex-api"))
    hmac_key: str = field(default_factory=lambda: os.getenv("PRAVEX_HMAC_KEY", DEV_HMAC_KEY))
    enable_ai_intake: bool = field(default_factory=lambda: os.getenv("PRAVEX_ENABLE_AI_INTAKE", "true").lower() == "true")
    enable_dms_writeback: bool = field(default_factory=lambda: os.getenv("PRAVEX_ENABLE_DMS_WRITEBACK", "false").lower() == "true")
    web_dist: str = field(default_factory=lambda: os.getenv("PRAVEX_WEB_DIST", ""))  # built hub, served at / when set
    enable_demo_routes: bool = field(default_factory=lambda: os.getenv("PRAVEX_ENABLE_DEMO_ROUTES", "true").lower() == "true")
    # planner runs allowed at once per API process; the rest queue, so CPU-bound recoveries never starve screen reads
    planner_slots: int = field(default_factory=lambda: int(os.getenv("PRAVEX_PLANNER_SLOTS", "0")) or max(1, (os.cpu_count() or 2) // 2))
    autonomy_level: str = field(default_factory=lambda: os.getenv("PRAVEX_AUTONOMY_LEVEL", "A2"))
    solver_timeout_s: float = field(default_factory=lambda: float(os.getenv("PRAVEX_SOLVER_TIMEOUT_S", "2.0")))
    outbox_poll_s: float = field(default_factory=lambda: float(os.getenv("PRAVEX_OUTBOX_POLL_S", "2.0")))
    gross_per_bay_hour_usd: float = field(default_factory=lambda: float(os.getenv("PRAVEX_GROSS_PER_BAY_HOUR_USD", "110")))
    overnight_cost_usd: float = field(default_factory=lambda: float(os.getenv("PRAVEX_OVERNIGHT_COST_USD", "90")))
    policy_version: str = field(default_factory=lambda: os.getenv("PRAVEX_POLICY_VERSION", "1.0.0"))
    llm_base_url: str = field(default_factory=lambda: os.getenv("PRAVEX_LLM_BASE_URL", ""))
    llm_api_key: str = field(default_factory=lambda: os.getenv("PRAVEX_LLM_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: os.getenv("PRAVEX_LLM_MODEL", ""))
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(o.strip() for o in os.getenv("PRAVEX_CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip())
    )

    def assert_safe_for_environment(self) -> None:
        """Fail closed: only PRAVEX_ENV=dev/test may run with development secrets or demo routes."""
        if self.env in ("dev", "test"):
            return
        problems: list[str] = []
        if self.jwt_algorithm.upper().startswith("HS") and self.jwt_secret == DEV_JWT_SECRET:
            problems.append("PRAVEX_JWT_SECRET is the development default")
        if self.jwt_algorithm.upper().startswith("RS") and not self.jwt_jwks_url:
            problems.append("RS* JWT algorithm requires PRAVEX_JWT_JWKS_URL")
        if self.hmac_key == DEV_HMAC_KEY:
            problems.append("PRAVEX_HMAC_KEY is the development default")
        if self.enable_demo_routes:
            problems.append("PRAVEX_ENABLE_DEMO_ROUTES must be false outside dev")
        if "*" in self.cors_origins:
            problems.append("wildcard CORS origin")
        if problems:
            raise UnsafeConfigurationError(f"Refusing to start in env={self.env!r}: " + "; ".join(problems))


def get_settings() -> Settings:
    return Settings()
