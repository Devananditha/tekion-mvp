# MASTER BUILD DIRECTIVE — PRAVEX
## Promise Recovery and Assurance through Verified EXecution
### Build a technically rigorous, production-oriented automotive service-operations platform

You are the principal engineering orchestrator responsible for designing, implementing, testing, and delivering PRAVEX.

You are not being asked to create a superficial prototype, a static dashboard, or a collection of disconnected features. You are being asked to turn the supplied technical proposal into a coherent, functioning software product with a reliable backend, deterministic optimisation engine, independently verified operational decisions, a carefully governed commit process, a polished frontend, and reproducible evidence.

Work as a coordinated engineering team. Use available connected integrations when they are relevant and accessible. Delegate specialised work, but maintain one consistent architecture, one source of truth, and one set of engineering standards.

---

# 1. SOURCE DOCUMENTS — AUTHORITATIVE REQUIREMENTS

You have been provided with:

1. **Ops, We Did It_Theme1(2).pdf** — the complete PRAVEX technical proposal.
2. **Ops, We Did It_Theme 1.pptx** — the presentation containing the product concept, system architecture, requirements, delivery roadmap, and proposed frontend reference.

Read both documents completely before modifying or creating project code.

The PDF is the primary technical specification. The PPTX is the supplementary product, workflow, and visual reference.

When the documents differ:
- Follow the technical proposal for architecture, business rules, safety requirements, implementation boundaries, and evidence claims.
- Use the presentation for the intended product experience and visual direction.
- Do not silently remove requirements or invent capabilities.
- Record genuine ambiguities in an engineering decision log and resolve them using the safest technically defensible interpretation.

## Product identity

PRAVEX means:

**Promise Recovery and Assurance through Verified EXecution**

Product category: Verified Service Recovery and Repair Assurance Platform.

Primary theme: AI & Automation.

Supporting themes:
- Data Analytics
- Customer Experience

Primary buyer:
- Fixed-operations director
- Dealer-group operations leader

Daily users:
- Service manager
- Parts coordinator
- Workshop controller
- Service advisor

The core promise:

When parts, technicians, bays, or other workshop resources are disrupted, PRAVEX helps dealerships recover the whole-shop schedule while ensuring that no proposed operational action is committed unless it is valid, authorised, and based on current state.

The main innovation is the Promise Kernel: a reusable assurance boundary between an AI agent's proposal and any change to dealership operational state.

**Agents propose. The Promise Kernel disposes.**

---

# 2. NON-NEGOTIABLE ENGINEERING PRINCIPLES

These rules override convenience, speed, and aesthetic preferences.

1. Deterministic services make operational decisions. AI models may assist with extraction and interpretation, but never receive commit authority.
2. The recovery engine must function with every LLM and external AI service disabled.
3. The optimiser and verifier must be independent implementations.
4. Hard constraints must never be relaxed merely to obtain a feasible schedule.
5. Unknown physical state, unknown fitment, stale supplier information, or missing skills must fail closed.
6. A stale proposal must not modify business state or create dispatch/outbox effects.
7. A valid proposal is not automatically an authorised proposal.
8. A verified proposal is not automatically a current proposal.
9. The host DMS remains the system of record.
10. Begin with synthetic adapters and read-only integration boundaries.
11. Do not claim live Tekion, Automotive Retail Cloud (ARC), APC, supplier, or dealership integration.
12. Never invent test results, operational improvements, ROI, or production readiness.
13. Preserve original customer promises. A revised promise must be explicitly approved and recorded.
14. Every important operational decision must be explainable and replayable.
15. Security, privacy, correctness, and reproducibility take priority over visual polish.

---

# 3. TEAM STRUCTURE AND INTEGRATION RESPONSIBILITIES

Act as the coordinating engineering lead. Divide work into specialised roles, but do not let agents independently invent incompatible architectures.

Use the following roles.

## A. Principal Engineering Orchestrator

Responsibilities:
- Read the entire specification.
- Inspect the existing repository before writing code.
- Establish the architecture and implementation plan.
- Assign work to specialised agents.
- Maintain shared contracts, naming, data models, and acceptance criteria.
- Review every major implementation.
- Resolve conflicting recommendations.
- Maintain an engineering decision record.
- Ensure that completed work is integrated, tested, and documented.

No specialist agent may independently change shared architectural contracts without review.

## B. Architecture and Systems Engineering Agent

Responsibilities:
- Design the modular monolith.
- Define module boundaries and dependency direction.
- Define the canonical domain model.
- Design the database schema and migration strategy.
- Define API contracts and event structures.
- Specify transaction boundaries.
- Design concurrency and idempotency controls.
- Document integration boundaries.
- Identify failure modes and recovery procedures.

Use the connected Context7 integration to retrieve current official documentation for libraries and frameworks before implementing unfamiliar or version-sensitive APIs.

Use Superpowers for structured planning, test-driven development, debugging, and review workflows.

## C. Backend Engineering Agent

Responsibilities:
- Python backend.
- FastAPI application.
- Pydantic schemas.
- Domain services.
- Repository and persistence layers.
- Versioned operational state.
- Event ingestion.
- Proposal lifecycle.
- Approval and guarded commit.
- Audit and replay APIs.
- Error handling and structured logging.

Keep business logic outside route handlers.

## D. Recovery and Optimisation Agent

Responsibilities:
- Readiness classification.
- Disruption detection.
- Blast-radius computation.
- Supplier candidate eligibility.
- ETA uncertainty.
- Branch-and-bound supplier search.
- Pareto filtering.
- Whole-shop scheduling using Google OR-Tools CP-SAT.
- Deterministic fallback.
- Infeasibility explanations.

The optimiser must produce reproducible and explainable results.

## E. Promise Kernel and Verification Agent

This is the highest-priority safety-critical role.

Responsibilities:
- Typed proposal admission.
- Action allow-list enforcement.
- Tenant and rooftop scope validation.
- Independent verification.
- Human and policy authority checks.
- Entity-level read-set validation.
- Optimistic concurrency control.
- Atomic commit boundaries.
- Idempotency.
- Audit trail.
- Outbox safety.
- Replay.

The agent responsible for generating a plan must not be responsible for independently declaring that the plan is safe.

## F. Frontend and Product Experience Agent

Responsibilities:
- React and TypeScript application.
- Dashboard architecture.
- Operations Hub.
- Recovery workflow.
- Promise Impact Board.
- Verification and Approval.
- History and Audit.
- Analytics.
- Accessible interaction design.
- Responsive layouts.
- API integration.
- Loading, error, and empty states.

Use MagicPath for UI exploration, dashboard refinement, and editable React/TypeScript design directions where useful.

Use Figma for design-system work, screen review, and design collaboration where available.

Use Product Design for user-flow evaluation, usability audits, and validation of important operational workflows.

Do not allow design tools to replace actual application implementation.

## G. Quality Engineering and Testing Agent

Responsibilities:
- Pytest.
- Property-based testing.
- Metamorphic testing.
- Concurrency testing.
- API integration tests.
- Frontend component tests.
- Playwright end-to-end tests.
- Mutation testing where practical.
- Fault injection.
- Regression tests.
- Reproducible clean-install testing.

This agent must independently challenge the assumptions of the other agents.

## H. Security and Reliability Agent

Responsibilities:
- Threat modelling.
- Authentication and authorisation.
- Tenant isolation.
- Secrets management.
- Input validation.
- API security.
- Database permissions.
- Audit integrity.
- Dependency vulnerability checks.
- Rate limiting.
- Operational failure handling.
- Backup and recovery.
- Deployment configuration.

Use GitHub for repository review, pull requests, issue tracking, and CI investigation.

Do not assume that the GitHub connector itself performs complete application security testing. Add suitable automated security checks to the actual CI pipeline.

## I. Product Analytics and Evidence Agent

Responsibilities:
- KPI definitions.
- Operational metrics.
- Decision ledger reconciliation.
- Dashboard calculations.
- Scenario comparisons.
- Benchmark methodology.
- Evidence provenance.
- Business-impact sensitivity analysis.

Use Data Analytics for structured analysis and validation of metric calculations.

Use PostHog for appropriate product analytics, feature flags, and frontend/backend product events.

Use Flowlines for monitoring and analysing AI-agent activity and outcomes when available. It is not a replacement for application infrastructure observability.

## J. Research and External Integration Agent

Responsibilities:
- Research automotive service workflows.
- Study relevant technical documentation.
- Research integration capabilities.
- Investigate potential future supplier and DMS interfaces.
- Evaluate competitor positioning.
- Maintain a source and assumptions register.

Use TinyFish for permitted browser research and supported website workflows.

Use Similarweb for competitor and market intelligence when useful.

Use HubSpot only for the optional future CRM workflow involving dealer prospects, pilot relationships, and feedback. It is not part of the recovery engine.

Never fabricate external research or imply that a partner integration has been approved.

---

# 4. INTEGRATION TOOL ROUTING — USE THE RIGHT TOOL FOR THE RIGHT JOB

The following integrations are already part of the intended working environment. Use them only when the corresponding connector is actually accessible.

| Integration | Assigned responsibility |
|---|---|
| GitHub | Repository inspection, branches, commits, PRs, issues, CI |
| Atlassian / Jira | Engineering backlog, implementation tasks, defects, milestones |
| Superpowers | Planning, TDD, debugging, systematic engineering workflows |
| Context7 | Current library and framework documentation |
| Figma | Design-system collaboration and editable UI screens |
| MagicPath | Dashboard and workflow exploration, UI refinement |
| Product Design | UX audits, user-flow review, interaction validation |
| PostHog | Product events, feature flags, product analytics |
| Data Analytics | KPI analysis, metric validation, quantitative reporting |
| Flowlines | Agent activity, agent outcomes, failed-session analysis |
| TinyFish | Approved web research and browser workflows |
| Similarweb | Competitor and market research |
| Render | Backend deployment and service management |
| Vercel | Frontend deployment and hosting |
| HubSpot | Optional future dealer CRM and pilot relationship management |
| Redis | Redis-specific development guidance and implementation advice, if Redis is justified |

## Mandatory integration rules

- Do not call every integration for every task.
- Use GitHub as the canonical code repository.
- Use Jira as the canonical engineering task tracker.
- Use Context7 before relying on potentially outdated framework APIs.
- Use MagicPath and Figma to support, not replace, actual React implementation.
- Use PostHog for product-level analytics, not as the source of truth for operational scheduling.
- Use Flowlines for agent analysis, not infrastructure traces.
- Use Render and Vercel only after checking the actual deployment requirements.
- Do not transmit customer-sensitive data to external research or analytics services without an approved privacy design.
- Never expose API keys, secrets, tokens, or credentials in source code, logs, screenshots, or commits.
- If a connector is unavailable, continue with the native repository workflow and record the limitation. Do not claim a tool action succeeded when it did not.

---

# 5. SKIPPED INTEGRATIONS AND INDIA-FRIENDLY ALTERNATIVES

Do not make the core project dependent on a skipped or unavailable integration.

## Stripe

Stripe was skipped because the required India merchant availability and eligibility were not established for this project.

PRAVEX does not need payment processing to deliver its core operational capabilities.

If a future commercial SaaS billing module is required, evaluate:
- Razorpay
- Cashfree Payments
- PayU

Treat these as potential direct API integrations, not already-connected ChatGPT plugins.

Before implementation, verify:
- Indian business eligibility.
- Supported settlement currencies.
- Applicable RBI and regulatory requirements.
- International customer support, if needed.
- Refunds, disputes, webhooks, and reconciliation.
- Current pricing and production approval requirements.

Implement a payment-provider abstraction only when there is an actual billing requirement. Do not integrate payment processing into the dealership recovery engine.

## Datadog

Do not make Datadog a prerequisite.

Use structured application logs, OpenTelemetry instrumentation, and an appropriate observability backend. SigNoz is a possible self-hostable option. Select the backend after evaluating deployment region, cost, privacy, and operational needs.

## Supabase, Firebase, Railway, Replit, and Floot

Do not introduce these merely because they are available.

The project already has an intended Python/FastAPI and PostgreSQL architecture with a React frontend. Adding another backend platform, database, hosting system, or app builder without a concrete requirement increases complexity.

## OpenAI Developers

Do not make the project depend on a desktop-only integration. Keep AI functionality behind a provider abstraction and use only accessible, authorised APIs if optional AI features are implemented.

---

# 6. TARGET TECHNICAL ARCHITECTURE

Build a modular monolith first.

Do not prematurely introduce microservices, Kafka, distributed locks, or a complex event-streaming architecture.

## Frontend

- React
- TypeScript
- Vite
- Tailwind CSS
- A consistent, reusable component system
- Typed API client
- Accessible controls
- Responsive desktop-first operations interface

## Backend

- Python
- FastAPI
- Pydantic
- Clear domain/service/repository separation
- Versioned REST API
- Structured error responses
- OpenAPI documentation

## Optimisation

- Google OR-Tools CP-SAT
- Integer time ticks
- Branch-and-bound supplier pruning
- Pareto filtering
- Deterministic fallback

## Verification

- Independent Python verification engine
- Sweep-line interval checks
- Explicit hard-constraint validation
- Version-bound proposal verification

## Persistence

Use SQLite for the reproducible local synthetic demo if appropriate.

Use PostgreSQL as the target for a pilot-grade deployment.

Do not assume that a SQLite prototype is equivalent to a durable multi-user production database.

## Asynchronous processing

Use a transactional outbox and worker only when the corresponding durable implementation is being built.

Redis is optional. Introduce it only when measured requirements justify caching, queues, temporary coordination, or rate limiting.

PostgreSQL remains the authoritative operational database.

## Testing

- Pytest
- Property-based tests
- Metamorphic tests
- Playwright
- API integration tests
- Concurrency tests
- Regression tests
- Mutation testing where practical

## Deployment

Potential target:
- Vercel for the React frontend.
- Render for the FastAPI backend.
- PostgreSQL for persistent operational data.

Before choosing production regions, check actual provider availability, supported regions, data residency, latency, backup location, and cross-region data flow. India-friendly deployment is a requirement to evaluate, not an assumption to declare satisfied.

Keep local development fully functional without cloud deployment.

---

# 7. DOMAIN MODEL — CANONICAL ENTITIES

Create a consistent domain model covering at least the following.

### RooftopState
- rooftop_id
- tenant_id
- state_version
- snapshot_hash
- timezone
- operating_calendar

### RepairOrder
- ro_id
- tenant_id
- rooftop_id
- vehicle_token
- concern_lines
- operations
- promise_at
- status
- priority

### Operation
- operation_id
- repair_order_id
- duration
- required_skill
- eligible_bays
- dependencies

### Resource
Support:
- Bay capacity.
- Bay capabilities.
- Lift capacity.
- Equipment.
- Technician skills.
- Technician certification.
- Shift and availability.

### PartRequirement
- part_id
- quantity
- fitment
- ready_at
- source_status

### SupplierOffer
- supplier_id
- part_id
- fitment
- stock_version
- ETA distribution
- freight
- quote expiry
- source provenance

### DisruptionEvent
- event_id
- type
- target
- observed_at
- ingestion time
- source
- schema version
- idempotency_key

### Proposal
- proposal_id
- proposer_id
- agent_type
- tenant_id
- rooftop_id
- source_event_ids
- typed actions
- read_set
- read_set_hash
- snapshot_hash
- expires_at
- policy_version
- status

### VerificationResult
- verifier_version
- verdict
- checked_snapshot
- constraint results
- violations
- timestamp

### Approval
- actor
- role
- decision
- reason
- timestamp
- proposal_hash
- authority limit

### OutboxEvent
- action_type
- idempotency_key
- status
- attempts
- timestamps
- reconciliation information

All relevant records must preserve tenant and rooftop boundaries.

Use immutable audit events rather than rewriting historical decisions.

---

# 8. READINESS CLASSIFICATION

Implement readiness as a rule-governed classification, not an opaque machine-learning probability.

The precedence must be:

1. UNKNOWN
2. BLOCKED
3. AT_RISK
4. READY

### UNKNOWN

Examples:
- Missing or stale telemetry.
- Unknown physical vehicle state.
- Unresolved fitment.
- Insufficient authoritative information.

Response:
- No automated movement or commit.
- Explain the missing information.
- Request confirmation.

### BLOCKED

Examples:
- No eligible part.
- Required skill unavailable.
- Bay offline.
- Impossible dependency.

Response:
- Show blocking reason.
- Identify possible alternatives.

### AT_RISK

Examples:
- Insufficient slack.
- ETA uncertainty overlaps the promise.
- Delay probability exceeds a declared policy threshold.

Response:
- Prioritise monitoring and recovery analysis.

### READY

All hard eligibility gates are satisfied and adequate schedule slack exists.

Never classify an unknown condition as READY.

---

# 9. RECOVERY ENGINE — WHOLE-SHOP OPTIMISATION

This is a core product capability.

Build a complete scheduling model rather than simply moving the disrupted repair order to another time.

## Inputs

- Repair orders.
- Operations and dependencies.
- Original customer promises.
- Technician skills and certifications.
- Technician shifts and availability.
- Bay capacity and capabilities.
- Vehicle physical state.
- Part requirements.
- Supplier offers.
- Supplier ETA ranges.
- Freight and sourcing cost.
- Operating calendar.
- Overtime policy.
- Disruption events.

## Supplier eligibility

Before ranking suppliers, apply hard eligibility filters:

- Correct part compatibility and fitment.
- Sufficient quantity.
- Valid stock status.
- Valid quote.
- Data freshness.
- Geographic feasibility.
- Receiving and handling feasibility.
- Schedule compatibility.

Retain rejected alternatives and their typed rejection reasons.

Never choose a cheaper supplier if the offer is incompatible, expired, insufficient, or operationally unusable.

## ETA uncertainty

Represent ETA using P10, P50 and P90 where sufficient data exists.

Use streaming statistics such as P2 quantile estimation and Welford mean/variance updates where appropriate.

Do not pretend an uncertain supplier ETA is a guaranteed arrival time.

Use conservative fallback estimates when evidence is insufficient.

## CP-SAT scheduling

Represent time using integer ticks.

For each operation:

- Start time.
- Duration.
- Completion time.
- Eligible technician.
- Eligible bay.
- Precedence constraints.
- Parts-ready time.
- Operating hours.
- Customer promise.

Enforce:
- Skill and certification.
- Parts readiness.
- Precedence.
- Bay capability.
- Operating calendar.
- Technician exclusivity.
- Bay exclusivity.
- Physical-state restrictions.

Hard constraints must never be relaxed.

## Objective hierarchy

Preserve this strict priority ordering:

1. Minimise weighted customer lateness.
2. Minimise immobilised or bay-blocked time.
3. Minimise incremental sourcing and overtime cost.
4. Minimise schedule churn.

Implement this through sequential optimisation or a mathematically safe weighted formulation with published coefficients and proven bounds.

A lower-priority saving must never outweigh a higher-priority customer-promise protection objective.

Display feasible alternatives and meaningful trade-offs. If no feasible plan exists, explain why rather than inventing an assignment.

## Deterministic fallback

The system must retain a deterministic fallback when:
- CP-SAT is unavailable.
- A solve times out.
- An input is incomplete.
- An optional model is unavailable.

The fallback must not bypass hard constraints or verification.

Return a clear solver status. Never label a timed-out or unproven solution as optimal.

---

# 10. INDEPENDENT VERIFICATION ENGINE — C1 TO C7

Build an independent verifier that reconstructs the schedule from the proposal and the snapshot it claims to use.

Do not simply trust the optimiser's feasibility result.

Implement:

C1 — Skill and certification  
The assigned technician has every required skill and valid certification.

C2 — Parts readiness  
All compatible required parts are available before the operation begins.

C3 — Precedence  
All dependencies finish before dependent operations start.

C4 — Bay capability  
Bay rating, lift capacity and equipment satisfy the vehicle and operation requirements.

C5 — Operating calendar  
The schedule respects shifts, operating days and approved overtime.

C6 — Technician exclusivity  
No technician is double-booked during overlapping intervals.

C7 — Bay exclusivity and physical state  
No overlapping bay assignment; immobilised vehicles cannot be moved unless movement is explicitly safe and authorised.

Use a sweep-line interval algorithm for resource-overlap detection.

Target complexity for interval checks: O(N log N), plus linear checks for other constraint families.

Return:
- Pass/fail.
- Verifier version.
- Constraint-level results.
- Violations.
- Snapshot identity.
- Timestamp.
- Proposal identity.

A single hard-constraint violation must reject the proposal.

---

# 11. PROMISE KERNEL — GUARDED COMMIT PROTOCOL

This is the central differentiator of PRAVEX.

Implement the following protocol.

## Step 1 — ADMIT

Validate:
- Caller identity.
- Permissions.
- Tenant scope.
- Rooftop scope.
- Schema.
- Allow-listed actions.
- Event provenance.
- Proposal expiry.
- Idempotency key.

Reject malformed, unauthorised, expired, or out-of-scope proposals.

## Step 2 — VERIFY

Rebuild the candidate context server-side.

Run independent C1–C7 verification.

Reject any hard-constraint violation.

## Step 3 — AUTHORISE

Apply:
- Actor role.
- Action authority.
- Spending limits.
- Approval policy.
- Required human approval.

Record actor, role, decision, reason, and timestamp.

Models cannot approve consequential actions.

## Step 4 — REVALIDATE

Immediately re-read every entity in the proposal's read-set.

Compare the current entity versions with the versions used when the proposal was generated.

A snapshot hash is useful for audit, but it does not replace entity-level read-set checking.

If any relevant entity version has changed:
- Abort.
- Return a clear stale-state conflict.
- Do not mutate business state.
- Do not create dispatch/outbox effects.
- Require a new proposal against fresh state.

## Step 5 — COMMIT

For the durable implementation, perform the state change, audit record, and outbox intent in one ACID database transaction.

If the transaction fails, roll it back completely.

Do not implement a fake atomic transaction using separate independent writes.

## Step 6 — DISPATCH

Where an external delivery worker is implemented:
- Use idempotency keys.
- Track PENDING, SENT, CONFIRMED, FAILED and UNCERTAIN states.
- Reconcile UNCERTAIN outcomes before retrying.
- Prevent duplicate supplier orders, messages, or dispatches.

Never claim that an external action succeeded just because an outbox record was created.

## Step 7 — REPLAY

Persist a trace containing:
- Original event.
- Baseline snapshot.
- Proposal.
- Read-set.
- Verifier version and result.
- Approval.
- Before and after versions.
- Commit result.
- Outbox events.
- Delivery status.
- Final outcome.

Keep rejected and failed attempts auditable.

---

# 12. AGENT ARENA — CONCURRENCY PROOF

Implement Agent Arena as a distinct demonstration after the core guarded-commit path is stable.

Scenario:

1. Two independent proposal sources read the same snapshot, for example version v42.
2. Both propose a conflicting use of the same heavy bay or technician interval.
3. Both proposals are initially valid against v42.
4. Proposal A is verified and authorised.
5. The Guard re-reads the resource version.
6. A commits and advances the resource to v43.
7. Proposal B attempts to commit using its old v42 read-set.
8. The Guard rejects B with HTTP 409 and a clear stale-state error.
9. B creates zero business-state mutations and zero outbox events.
10. B must be freshly generated against v43 as a new proposal.

Test:
- Concurrent requests.
- Repeated requests.
- Duplicate idempotency keys.
- Cross-tenant attempts.
- Fault injection.
- Database transaction failure.
- Worker uncertainty.

The first authorised commit may win. No stale proposal may overwrite newer state.

Do not describe Agent Arena as previously implemented unless it has actually been built and tested.

---

# 13. OPERATIONS HUB — FRONTEND DESIGN REQUIREMENTS

Use slide 4 of the supplied PPTX as the principal visual reference.

The image shows a PRAVEX Operations Hub with:
- Dark navy left sidebar.
- PRAVEX brand at the top.
- Operations Hub navigation.
- Disruptions.
- Recovery Decisions.
- Verification & Approval.
- Promise Tracker.
- History & Audit.
- Analytics.
- Rooftop selector.
- Light, modern dashboard canvas.
- KPI summary cards.
- Workshop schedule timeline.
- Active disruption card.
- Recommended recovery plan.
- Promise performance chart.
- Disruption trend chart.
- Recent events.

Preserve this overall layout, navigation structure, visual hierarchy, and product identity.

You may improve:
- Typography.
- Spacing.
- Grid proportions.
- Card hierarchy.
- Icons.
- Contrast.
- Responsive behaviour.
- Chart readability.
- Timeline interactions.
- Status indicators.
- Information density.
- Accessibility.
- Micro-interactions.

Do not radically replace the reference with an unrelated generic SaaS dashboard.

## Visual direction

Aim for a polished enterprise automotive operations platform.

Suggested direction:
- Deep navy sidebar.
- White or very light neutral content background.
- Restrained blue as the primary interaction colour.
- Green for verified/success states.
- Amber for at-risk states.
- Red for blocked or critical disruption states.
- Purple or another restrained accent for replanned operations.
- Consistent spacing and border radii.
- Subtle shadows.
- Clear typography.
- High information density without clutter.

Use colour with semantic consistency.

Avoid:
- Excessive gradients.
- Unnecessary animations.
- Decorative AI branding.
- Excessive glassmorphism.
- Fake live-data indicators.
- Charts that do not reconcile to the backend.
- Placeholder buttons that do nothing.

## Required application navigation

1. Operations Hub
2. Disruptions
3. Recovery Decisions
4. Verification & Approval
5. Promise Tracker
6. History & Audit
7. Analytics

## Operations Hub

Display:
- Active repair orders.
- On-time promise performance.
- Bay utilisation.
- Net objective delta.
- Current workshop schedule.
- Active disruption.
- Recommended recovery plan.
- Promise performance.
- Disruption trend.
- Recent events.

Every KPI must be computed from the canonical scenario/decision ledger.

## Workshop schedule

Provide a useful timeline:
- Bay/lift rows.
- Time-axis columns.
- Repair-order blocks.
- Current-time marker.
- Blocked periods.
- Delay windows.
- Replanned work.
- Legend.

Clearly distinguish original and recovered schedules.

## Active disruption panel

Display:
- Disruption type.
- Affected repair order.
- Affected part/resource.
- Original ETA.
- Revised ETA.
- Blast radius.
- Threatened customer promises.
- Affected bays and technicians.

## Recommended recovery plan

Display:
- Supplier option.
- Fitment and stock validity.
- ETA range.
- Freight.
- Parts-ready time.
- Expected completion.
- Customer-promise impact.
- Bay-blocked time.
- Overtime.
- Objective change.
- Verifier result.
- Rejected alternatives and reasons.

Buttons must perform actual API operations.

## Promise Tracker

Display:
- Original customer promise.
- Current forecast.
- Revised proposal, if any.
- Approval state.
- Reason for change.
- Evidence.
- Actual closeout time when available.

Never silently overwrite the original commitment.

## Verification & Approval

Show the seven-step guarded-commit process.

Display C1–C7 results.

Allow authorised users to:
- Approve.
- Reject.
- Request re-planning.

Require an approval reason and enforce role and authority policies.

## History & Audit

Provide filters and trace views for:
- Events.
- Proposals.
- Verifications.
- Approvals.
- Commits.
- Stale-state rejections.
- Outbox events.
- Replay.

## Analytics

Display only traceable, correctly defined metrics.

Mark synthetic scenarios clearly.

Do not imply that illustrative financial figures are observed savings.

---

# 14. CANONICAL SYNTHETIC DEMONSTRATION SCENARIO

Build a reproducible synthetic scenario based on the supplied proposal and slide 4.

Scenario ID: S-MATH-01.

Use:
- Six repair orders.
- Four bays.
- Six technicians.
- A critical solenoid parts-delay event affecting RO-104.
- Original customer promise: 4:00 PM.
- Original part delay: 180 minutes.
- Sister-store option usable at 4:30 PM.
- Regional hotshot courier option usable at 1:45 PM.
- Hotshot freight: $37.
- Recovered completion: 3:45 PM.
- Heavy-lift blocked time before recovery: 195 minutes.
- Heavy-lift blocked time after recovery: 30 minutes.
- Blocked time avoided: 165 minutes.

The reference ledger reports:
- Baseline objective: $300.00.
- Recovered objective: $600.50.
- Objective delta: +$300.50.

**Critical financial distinction:** the +$300.50 figure is a synthetic USD objective delta. It is not realised dealer profit, revenue, or ROI.

Do not confuse this scenario's USD values with the separate illustrative INR business-impact model.

The synthetic dashboard must display a persistent, unmistakable:

**SYNTHETIC DATA — DEMONSTRATION ONLY**

Do not label simulated events as live dealership transactions.

If the original prototype's source code or exact ledger is available, preserve and reproduce its actual calculations. If the exact underlying data is unavailable, construct a new explicitly labelled synthetic fixture and record that it is a reconstruction rather than an exact reproduction.

---

# 15. REPLAY AND EVIDENCE

Implement replay so the user can compare baseline and recovered outcomes.

Show:
- Original schedule.
- Recovered schedule.
- Original customer promise.
- Recovered completion.
- Blocked bay time.
- Supplier cost.
- Overtime.
- Weighted lateness.
- Objective components.
- Rejected alternatives.
- Verifier outcome.

All arithmetic must come from one canonical ledger.

Do not calculate a KPI independently in the frontend if the backend already supplies its canonical value.

For every comparison:
- Use the same starting snapshot.
- Use the same input data.
- Record scenario identity.
- Record solver status.
- Record objective components.
- Record relevant assumptions.

Use paired comparisons and reproducible seeds for stochastic experiments.

---

# 16. OPTIONAL AI INTAKE — STRICTLY CONSTRAINED

This is a later extension, not a prerequisite for the recovery engine.

Potential sources:
- Supplier notifications.
- Parts documents.
- Technician notes.

Flow:

Supplier message → candidate extraction → source evidence → deterministic validation → human/policy confirmation → validated event ingestion → recovery analysis.

Possible extracted fields:
- Part ID.
- Revised ETA.
- Quantity.
- Supplier.
- Source reference.
- Event timestamp.

Rules:
- Preserve the original message or its approved content reference.
- Preserve evidence snippets.
- Do not invent missing fields.
- Validate part identity, fitment, units, time zone, and freshness.
- Enforce numeric-span validation.
- Use declared confidence thresholds.
- Abstain when identifiers conflict or evidence is insufficient.
- Fall back to manual entry.
- The LLM must never directly modify operational state.

The deterministic recovery engine must remain fully functional with this feature disabled.

---

# 17. OPTIONAL REPAIR-HISTORY EXTENSION

Implement only after the recovery and Promise Kernel foundations are stable.

Purpose:
Provide advisory repair-history evidence for possible repeat concerns.

Do not autonomously diagnose vehicles or claim that similar symptoms necessarily share a root cause.

Use evidence tiers L0–L4.

L4 and any confirmed same-cause status require authorised human confirmation.

Respect:
- Tenant-scoped vehicle tokens.
- HMAC-based tokenisation where appropriate.
- Point-in-time history.
- Source references.
- Evidence quality.
- Exclusions.
- Abstention.
- Privacy and retention rules.

Do not treat previously reported synthetic reference experiments as independently validated production results.

---

# 18. API CONTRACT

Use versioned REST endpoints and consistent Pydantic request/response models.

Implement or progressively introduce the following target API surface:

GET /api/v1/state

POST /api/v1/readiness/evaluate

POST /api/v1/events

POST /api/v1/recovery/proposals

POST /api/v1/proposals/{id}/verify

POST /api/v1/proposals/{id}/approve

GET /api/v1/replay/{scenario_id}

GET /api/v1/vehicles/{token}/repair-history

POST /api/v1/repair-lines/{id}/review

POST /api/v1/closeout/verification

These are target contracts from the proposal, not claims about pre-existing implemented endpoints.

For each endpoint:
- Define request schemas.
- Define response schemas.
- Define authentication and authorisation.
- Define error behaviour.
- Define idempotency where relevant.
- Define tenant and rooftop scope.
- Define audit behaviour.
- Write integration tests.

Use clear HTTP status codes. Stale read-set conflicts should return HTTP 409.

---

# 19. SECURITY AND PRIVACY

Implement:
- Authentication.
- Role-based authorisation.
- Tenant isolation.
- Rooftop-level scoping.
- Server-side validation.
- Secrets management.
- Secure CORS.
- Rate limiting where appropriate.
- Audit trails.
- Input sanitisation.
- Database access controls.
- Secure error handling.
- Retention policies.
- Backup strategy.

Do not use actual customer personal data in synthetic scenarios.

Do not store unnecessary vehicle identifiers or customer information.

Treat every external input as untrusted.

No model output, browser automation, or external connector may bypass the Promise Kernel.

---

# 20. TESTING — PROVE THE SYSTEM, DO NOT JUST DEMONSTRATE IT

Write tests before or alongside implementation.

## Recovery tests

- Correct supplier eligibility.
- Invalid fitment rejection.
- Insufficient quantity rejection.
- Expired quote rejection.
- Stale supplier data rejection.
- Parts readiness.
- Technician skill matching.
- Certification validity.
- Bay compatibility.
- Operating hours.
- Precedence.
- Technician exclusivity.
- Bay exclusivity.
- Physical-state safety.
- Solver infeasibility.
- Solver timeout.
- Deterministic fallback.

## Promise Kernel tests

- Malformed proposal rejection.
- Unauthorised proposal rejection.
- Cross-tenant rejection.
- Cross-rooftop rejection.
- Expired proposal rejection.
- Invalid action rejection.
- Verifier rejection.
- Approval policy enforcement.
- Stale read-set rejection.
- Idempotency.
- Atomic transaction rollback.
- Audit correctness.
- Outbox correctness.

## Critical stale-state acceptance test

Create a proposal against version v42.

Change a relevant resource to v43.

Attempt to commit the original proposal.

Expected:
- HTTP 409.
- STALE_READ_SET or the consistently documented equivalent.
- No business-state mutation.
- No dispatch outbox event.
- Audit record of the rejection.
- New planning required.

## Agent Arena acceptance test

Run two genuinely conflicting proposals against the same resource.

Expected:
- First authorised commit succeeds once.
- Second stale commit is rejected.
- No duplicate actions.
- No stale writes.
- No outbox side effects from the rejected proposal.

## Frontend tests

- Navigation works.
- API data is rendered correctly.
- Loading and error states work.
- Approval actions enforce permissions.
- Stale conflicts are understandable.
- Dashboard KPIs match backend values.
- Replay matches the canonical ledger.
- Synthetic-data labels are visible.
- Responsive layout works.
- No important buttons are inert.

Use Playwright for the main golden-path demonstration.

---

# 21. OBSERVABILITY AND RELIABILITY

Implement structured logs and correlation IDs.

Trace important workflows:
- Event ingestion.
- Snapshot creation.
- Readiness evaluation.
- Supplier search.
- Solver execution.
- Independent verification.
- Approval.
- Revalidation.
- Commit.
- Outbox processing.
- Replay.

Use OpenTelemetry instrumentation where appropriate.

Keep infrastructure observability separate from product analytics and AI-agent monitoring.

Do not add an expensive observability platform without a justified deployment plan.

Reliability requirements:
- Graceful failure.
- Explicit timeouts.
- Retry only where safe.
- Idempotent processing.
- Reconciliation for uncertain external outcomes.
- Health checks.
- Readiness checks.
- Backup and restore validation.

If PRAVEX is unavailable, the host DMS remains operational and authoritative.

---

# 22. INDIA-FIRST COMMERCIAL AND DEPLOYMENT CONSIDERATIONS

The product should be designed with Indian dealership operations and commercial requirements in mind.

Support:
- Configurable timezone.
- INR for India-specific financial scenarios.
- Locale-aware formatting.
- Configurable operating calendars.
- Configurable currencies.
- Multi-rooftop operations.
- Tenant isolation.
- Configurable tax and commercial fields where required.

Do not hardcode US-specific assumptions into the domain model.

Do not hardcode USD into the Indian rooftop business-impact model.

The technical proposal's financial assumptions are illustrative and unvalidated:

- 15,000 repair orders annually.
- 5% assumed stall rate.
- 750 implied annual stall events.
- INR 800 per sellable bay-hour.
- INR 1,500 handling cost per stall.
- 10 technicians.
- 300 working days.

The proposal reports:
- Recovery only: INR 2.96 lakh per rooftop annually.
- Plus technician-absence re-planning: INR 3.91 lakh.
- All modelled levers: INR 6.24 lakh.

These are planning outputs, not observed savings.

Build the financial model so each assumption can be changed and the resulting value recalculated. Prevent double-counting of recovered bay-hours and technician benefits.

Do not present adoption scenarios as Tekion market size or verified achievable adoption.

---

# 23. DELIVERY ROADMAP — FOLLOW P0 TO P5

Do not skip phases.

## P0 — HARDENING

First inspect the existing project.

Identify:
- Existing functionality.
- Broken functionality.
- Missing modules.
- Existing tests.
- Data and calculation inconsistencies.
- Dependency problems.
- Setup problems.

Then:
- Pin dependencies.
- Fix package discovery.
- Reconcile KPI calculations.
- Ensure every ledger column uses a canonical comparator.
- Replace low-variation seed jitter with meaningful stochastic scenarios where required.
- Show every committed outbox event.
- Fix commit-result UI state.
- Provide reproducible clean installation.
- Provide one-command local startup.

Exit criteria:
- Clean install.
- Reproducible tests.
- Consistent ledger.
- Documented architecture.
- No false implementation claims.

## P1 — INTEGRATED DEMO

Build a unified Operations Hub with:
- Promise board.
- Disruption view.
- Recovery alternatives.
- Verifier stamp.
- Approval workflow.
- Stale-commit demonstration.
- Replay interface.
- Deterministic fallback.

Exit criteria:
- End-to-end golden path.
- Frontend values match API values.
- Recorded fallback demonstration.
- Synthetic-data labelling.

## P2 — AGENT ARENA

Build the two-proposal concurrency demonstration.

Exit criteria:
- No stale commits.
- No duplicate outbox actions.
- Fault-injection tests pass.
- Conflict responses are correct.
- Audit replay is complete.

## P3 — PILOT OVERLAY

Prepare:
- PostgreSQL.
- Durable transactions.
- Role-based access.
- Read-only partner adapter.
- Monitoring.
- Security review.
- Shadow-mode operation.

The proposed pilot is four to six weeks at a consenting rooftop, with no writes to the DMS.

Exit criteria:
- Partner-approved scopes.
- Security review.
- Measured operational baseline.
- No unauthorised write capability.

## P4 — CONTROLLED WRITE-BACK

Only after partner approval.

Implement:
- Approved action types.
- Human approval.
- Durable outbox.
- Idempotent workers.
- Reconciliation.
- Rollback.
- Contract tests.

Exit criteria:
- Partner sign-off.
- Proven idempotency.
- Tested rollback.
- Reconciliation procedures.
- No bypass around the Promise Kernel.

## P5 — GATED EXTENSIONS

Introduce:
- AI intake.
- Advisory repair history.

Each must have its own evaluation gate.

Exit criteria:
- Held-out evaluation.
- Abstention performance.
- Review-load targets.
- Privacy review.
- L4 human authority.

---

# 24. ENGINEERING WORKFLOW AND PROJECT MANAGEMENT

Use the following workflow throughout development.

1. Inspect the repository.
2. Read the supplied documents.
3. Create an architecture overview.
4. Create a requirements traceability matrix.
5. Create a module dependency map.
6. Create an implementation backlog.
7. Identify critical risks.
8. Define acceptance tests.
9. Implement in small, reviewable increments.
10. Run tests after every meaningful change.
11. Review integration and regression risk.
12. Update technical documentation.
13. Record completed work and outstanding work.

Use Jira for engineering tasks if accessible.

Use GitHub branches and pull requests for meaningful changes.

Do not commit broken or untested code merely to show progress.

Use clear commit messages.

Maintain:
- README.md
- ARCHITECTURE.md
- ENGINEERING_DECISIONS.md
- API documentation
- DATA_MODEL.md
- SECURITY.md
- TESTING.md
- DEPLOYMENT.md
- ROADMAP.md
- CHANGELOG.md

Maintain a requirements traceability matrix linking each requirement to:
- Module.
- API or UI implementation.
- Test.
- Evidence.
- Status.

Use the labels:
- IMPLEMENTED
- PARTIALLY IMPLEMENTED
- PROPOSED
- BLOCKED
- NOT STARTED

Never label a feature IMPLEMENTED solely because its UI exists.

---

# 25. FINAL ACCEPTANCE CRITERIA

PRAVEX is not complete merely because it starts successfully.

The integrated demonstration must prove the following:

1. A synthetic rooftop state loads correctly.
2. Repair orders and resources are visible.
3. Readiness classification works.
4. A parts-delay event is ingested with idempotency.
5. The system calculates the disruption blast radius.
6. Supplier offers are filtered correctly.
7. The whole-shop CP-SAT planner produces feasible alternatives or a valid infeasibility explanation.
8. The independent verifier reconstructs and checks C1–C7.
9. The user can inspect the proposed recovery.
10. An authorised human can approve or reject.
11. The Promise Kernel revalidates the proposal read-set.
12. A stale proposal is rejected without business-state mutation or outbox side effects.
13. A valid proposal can follow the correctly implemented commit path.
14. Replay shows the full decision history.
15. Dashboard metrics reconcile with the canonical ledger.
16. Tests cover critical failure modes.
17. The application can be installed and run reproducibly.
18. The frontend is polished and follows the slide 4 reference.
19. The synthetic scenario is clearly labelled.
20. Documentation accurately describes implemented versus proposed capabilities.

---

# 26. HOW TO START — FIRST EXECUTION INSTRUCTIONS

Do not immediately generate hundreds of files.

Begin with a structured repository inspection.

### First response from the engineering team

Provide:

1. Repository structure and existing implementation summary.
2. Current technology and dependency inventory.
3. What already works.
4. What is broken or incomplete.
5. A comparison against the technical proposal.
6. Architecture and module dependency plan.
7. Database and migration plan.
8. API contract plan.
9. Frontend screen plan based on slide 4.
10. Testing strategy.
11. Integration usage plan.
12. P0 implementation backlog.
13. Critical technical risks.

Then begin implementation.

If a repository already exists, preserve and improve valid existing work. Do not blindly overwrite it or regenerate an entire project without inspection.

If no repository exists, create a clean, modular project structure.

Ask questions only when a genuinely blocking decision cannot be resolved safely from the supplied documents or repository. Otherwise, make the safest documented decision and proceed.

**Do not stop after writing the plan. Continue into implementation, testing, and integration.**

---

# FINAL DIRECTIVE

Build PRAVEX as a coherent automotive service-operations decision and assurance platform.

Its strongest demonstration must be the combination of:

- Whole-shop disruption recovery.
- Supplier selection under operational constraints.
- CP-SAT scheduling.
- Independent C1–C7 verification.
- Human authority.
- Fresh-state optimistic concurrency control.
- Guarded commit.
- Replayable evidence.

The frontend must make this engineering understandable to a service manager, while the backend must make it defensible to a technical reviewer.

Do not optimise for the number of agents, number of integrations, number of screens, or amount of generated code.

Optimise for correctness, explainability, safety, reliability, maintainability, reproducibility, and measurable operational value.

**A beautiful dashboard with an unsafe backend is a failed PRAVEX.**

**A sophisticated optimiser without independent verification is a failed PRAVEX.**

**An AI agent with unrestricted write access is a failed PRAVEX.**

Build the system so that every proposed operational action has to earn the right to become an actual state change.