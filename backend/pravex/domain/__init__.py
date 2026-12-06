"""Pure domain models, enums, proposals, events, and named exceptions."""

from pravex.domain.errors import (
    DeliveryRejectedError,
    DeliveryTimeoutError,
    EntityNotFoundError,
    IllegalTransitionError,
    PolicyDeniedError,
    PravexError,
    ProposalExpiredError,
    ScopeMismatchError,
    StaleReadSetError,
    VerificationFailedError,
)
from pravex.domain.events import DisruptionEvent, DisruptionType
from pravex.domain.models import (
    AutonomyLevel,
    Bay,
    OperatingCalendar,
    Operation,
    OperationState,
    PartInventory,
    PartRequirement,
    Principal,
    ReadinessState,
    RepairOrder,
    Role,
    RooftopSnapshot,
    SupplierOffer,
    Technician,
    VehiclePhysicalState,
)
from pravex.domain.proposals import (
    Action,
    ActionType,
    ApprovalInput,
    CommitResult,
    CommitStatus,
    OutboxStatus,
    Proposal,
    ProposalStatus,
    ReadSetEntry,
    VerificationReport,
    Violation,
)
