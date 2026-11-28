from __future__ import annotations

from app.services.ledger import scenario_currency


def _fmt_money(amount: float, currency: str) -> str:
    if currency == "INR":
        return f"₹{amount:,.0f}"
    return f"${amount:,.2f}"


def _fmt_signed(amount: float, currency: str) -> str:
    sign = "+" if amount >= 0 else "-"
    val = abs(amount)
    if currency == "INR":
        return f"{sign}₹{val:,.0f}"
    return f"{sign}${val:,.2f}"


def _fmt_time(minutes: int) -> str:
    h = int(minutes) // 60
    m = int(minutes) % 60
    return f"{h % 12 or 12}:{m:02d} {'PM' if h >= 12 else 'AM'}"


def explain_proposal(proposal: dict | None, state: dict) -> dict:
    """Build deterministic, template-based, field-traceable explanation for a recovery proposal."""
    scenario_id = state.get("scenario_id", "S-MATH-01")
    currency = scenario_currency(state)
    state_version = int(state.get("state_version", 1))

    if not proposal:
        return {
            "scenario_id": scenario_id,
            "currency": currency,
            "state_version": state_version,
            "proposal_id": None,
            "proposal_status": None,
            "template_version": "pravex-explainer/1.0.0",
            "llm_used": False,
            "summary": "No recovery proposal has been generated for the active rooftop snapshot yet.",
            "sentences": [],
        }

    recovery = proposal.get("recovery") or {}
    verification = proposal.get("verification") or {}
    selected = recovery.get("selected_supplier")
    rejected = recovery.get("rejected_offers") or []
    ledger = recovery.get("ledger") or {}
    delta = ledger.get("delta") or {}
    metrics = recovery.get("metrics") or {}

    engine = proposal.get("engine") or recovery.get("engine") or "UNKNOWN"
    solver_status = proposal.get("solver_status") or recovery.get("solver_status") or "UNKNOWN"
    term_reason = proposal.get("termination_reason") or recovery.get("termination_reason") or "UNKNOWN"
    fallback_reason = proposal.get("fallback_reason") or recovery.get("fallback_reason")
    runtime_ms = recovery.get("solver_runtime_ms")

    sentences: list[dict] = []

    runtime_note = f" in {runtime_ms} ms" if runtime_ms is not None else ""
    fallback_note = f" (fallback: {fallback_reason})" if fallback_reason else ""
    sentences.append(
        {
            "id": "solver_status",
            "label": "Solver execution",
            "text": (
                f"Recovery schedule computed by {engine} with status {solver_status} "
                f"({term_reason}){runtime_note}{fallback_note}."
            ),
            "field_ref": "proposal.solver_status",
            "source_value": f"engine={engine}, status={solver_status}, reason={term_reason}",
        }
    )

    crit_ro = metrics.get("critical_ro_id") or ("RO-BLR-014" if currency == "INR" else "RO-104")
    crit_end = metrics.get("critical_completion_min")
    promise_min = metrics.get("customer_promise_min")
    if crit_end is not None and promise_min is not None:
        margin = int(promise_min) - int(crit_end)
        margin_phrase = (
            f"{margin} min ahead of the {_fmt_time(int(promise_min))} promise"
            if margin >= 0
            else f"{abs(margin)} min past the {_fmt_time(int(promise_min))} promise"
        )
        sentences.append(
            {
                "id": "critical_completion",
                "label": "Customer promise impact",
                "text": f"Critical repair order {crit_ro} finishes at {_fmt_time(int(crit_end))} ({margin_phrase}).",
                "field_ref": "proposal.recovery.metrics.critical_completion_min",
                "source_value": f"{crit_ro}: {crit_end} min vs {promise_min} min promise",
            }
        )

    if selected:
        freight_val = (
            float(selected.get("freight_inr", selected.get("freight", 0.0)))
            if currency == "INR"
            else float(selected.get("freight", 0.0))
        )
        sentences.append(
            {
                "id": "supplier_selection",
                "label": "Selected supplier quote",
                "text": (
                    f"Selected {selected.get('supplier_name') or selected.get('supplier_id')} "
                    f"({selected.get('supplier_id')}) delivering by {_fmt_time(int(selected.get('eta_p50', 0)))} P50 "
                    f"with {_fmt_money(freight_val, currency)} freight."
                ),
                "field_ref": "proposal.recovery.selected_supplier",
                "source_value": f"{selected.get('supplier_id')} · P50={selected.get('eta_p50')} · freight={_fmt_money(freight_val, currency)}",
            }
        )
    else:
        sentences.append(
            {
                "id": "supplier_selection",
                "label": "Resource re-allocation",
                "text": "Recovered schedule via whole-shop technician and bay re-allocation without external part expediting.",
                "field_ref": "proposal.recovery.selected_supplier",
                "source_value": "null (internal bay/tech reallocation)",
            }
        )

    if rejected:
        rej_summary = "; ".join(
            f"{r.get('supplier_id')}: {', '.join(str(x).lower().replace('_', ' ') for x in (r.get('rejection_reasons') or ['excluded']))}"
            for r in rejected[:4]
        )
        sentences.append(
            {
                "id": "rejected_offers",
                "label": "Excluded supplier quotes",
                "text": f"Excluded {len(rejected)} alternative offer(s): {rej_summary}.",
                "field_ref": "proposal.recovery.rejected_offers",
                "source_value": f"{len(rejected)} excluded ({', '.join(str(r.get('supplier_id')) for r in rejected[:4])})",
            }
        )
    else:
        sentences.append(
            {
                "id": "rejected_offers",
                "label": "Excluded supplier quotes",
                "text": "Zero competing supplier offers were excluded on this snapshot.",
                "field_ref": "proposal.recovery.rejected_offers",
                "source_value": "0 rejected",
            }
        )

    verdict = verification.get("verdict") or "NOT_VERIFIED"
    constraints = verification.get("constraints") or []
    passed_count = sum(1 for c in constraints if c.get("passed"))
    violations = verification.get("violations") or []
    sentences.append(
        {
            "id": "verifier_gates",
            "label": "Independent C1–C7 verification",
            "text": (
                f"Independent sweep-line verifier returned {verdict} "
                f"({passed_count}/{len(constraints) or 7} hard constraints passed; {len(violations)} violation(s))."
            ),
            "field_ref": "proposal.verification.verdict",
            "source_value": f"{verdict} ({passed_count}/{len(constraints) or 7} C1–C7)",
        }
    )

    net_delta = (
        float(delta.get("net_objective_delta_inr", 0.0))
        if currency == "INR"
        else float(delta.get("net_objective_delta_usd", (proposal.get("recovery") or {}).get("objective", {}).get("delta_usd", 0.0)))
    )
    avoided_blocked = int(metrics.get("heavy_bay_blocked_avoided_min", delta.get("heavy_bay_blocked_avoided_min", 0)))
    sentences.append(
        {
            "id": "objective_ledger",
            "label": "Canonical objective ledger",
            "text": (
                f"Reconciled objective delta {_fmt_signed(net_delta, currency)} ({currency}) "
                f"with {avoided_blocked} min blocked bay wait eliminated against immutable baseline."
            ),
            "field_ref": "proposal.recovery.ledger.delta",
            "source_value": f"{_fmt_signed(net_delta, currency)} · {avoided_blocked} min bay-blocked avoided",
        }
    )

    return {
        "scenario_id": scenario_id,
        "currency": currency,
        "state_version": state_version,
        "proposal_id": proposal.get("proposal_id"),
        "proposal_status": proposal.get("status"),
        "template_version": "pravex-explainer/1.0.0",
        "llm_used": False,
        "summary": f"{len(sentences)} field-traceable decision facts derived strictly from verifier and objective outputs.",
        "sentences": sentences,
    }
