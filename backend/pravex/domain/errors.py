"""Named domain exceptions — zero blind `except Exception` in business code."""

from __future__ import annotations

from typing import Any


class PravexError(Exception):
    http_status: int = 500
    code: str = "INTERNAL_ERROR"

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class IllegalTransitionError(PravexError):
    http_status = 409
    code = "ILLEGAL_TRANSITION"


class ScopeMismatchError(PravexError):
    http_status = 403
    code = "SCOPE_MISMATCH"


class PolicyDeniedError(PravexError):
    http_status = 403
    code = "POLICY_DENIED"


class AuthenticationError(PolicyDeniedError):
    """The caller could not be authenticated (bad, expired or forged token): HTTP 401, not 403."""

    http_status = 401
    code = "UNAUTHENTICATED"


class ProposalExpiredError(PravexError):
    http_status = 410
    code = "EXPIRED"


class StaleReadSetError(PravexError):
    http_status = 409
    code = "STALE_READ_SET"


class VerificationFailedError(PravexError):
    http_status = 422
    code = "VERIFIER_REJECTED"


class EntityNotFoundError(PravexError):
    http_status = 404
    code = "NOT_FOUND"


class DeliveryTimeoutError(PravexError):
    http_status = 504
    code = "DELIVERY_TIMEOUT"


class DeliveryRejectedError(PravexError):
    http_status = 502
    code = "DELIVERY_REJECTED"


class ProposalContractError(PravexError):
    """The proposal is malformed against the kernel contract (write-set, TTL, required target ids)."""

    http_status = 422
    code = "PROPOSAL_CONTRACT"
