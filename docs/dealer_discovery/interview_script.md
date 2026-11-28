# Bengaluru Workshop Field Discovery — 10-Question Interview Script (W9)

> **Human Fieldwork Kit Status:** Script prepared for W9 interviews. **Do NOT fabricate responses.** Update `results_log.md` only after real conversations (`n = X dealer conversations`) with role/name redacted as requested.

## Target Interviewees (Minimum 5 Contacts — Bengaluru First)
- Service Managers / Workshop Controllers
- Spare Parts Coordinators / Store In-Charge

## Opening (20 seconds)
*"We are researching how multi-bay Bengaluru service workshops recover schedules when critical parts slip or technicians call out unexpectedly. This is strictly product research — zero sales pitch, no personal or customer data collected."*

---

## 10 Focused Questions

1. **Daily Volume & Bay Footprint:** How many active mechanical/diagnostic bays and technicians work on an average weekday, and roughly how many ROs close per day? *(Calibrates `10 bays`, `16 techs`, `33 RO/day` assumption.)*
2. **Parts-Delay Frequency:** In a typical week, how many repair orders stall *after* diagnosis or teardown because a required part isn't on hand? *(Tests whether India stall rate is near our `3.5%` US-derived prior, higher, or lower.)*
3. **Bay Blocking Impact:** When a vehicle is immobilised mid-repair awaiting a part (e.g., on a 2-post lift or EV bay), how many hours does that bay typically sit blocked, and what triggers towing/pushing it off the bay?
4. **Supplier Lanes & Lead Times:** Which sourcing tiers do you actually use when stock is out (OEM regional depot, central warehouse, sister dealership, local market runner, hotshot courier), and what are realistic cut-offs and delivery times (`P50` vs worst-case)?
5. **Expediting Freight & Approvals:** What does a same-day local rush courier typically cost (`₹`), and up to what spend limit can a controller or parts coordinator approve vs needing the Service Manager? *(Calibrates `₹800–2,500` freight & `ROLE_FREIGHT_LIMITS_INR`.)*
6. **Technician Absence & Bay Outages:** How often does a key certified technician (EV/diagnostics/brake specialist) call in absent mid-shift, or a heavy lift go down, and how many downstream jobs usually slip?
7. **Promise Revision & Customer Calls:** When a same-day promise (`4:00 PM` / `5:00 PM`) looks at risk, at what time do advisors proactively call the customer, and how is a goodwill rebate or pickup/drop delay handled?
8. **Handover Time at Delivery:** At vehicle collection, roughly how long does final billing + key handover take on average vs peak evening rush? *(Tests realism of our `20-min` `jdp_india_csi_2023` target.)*
9. **Current Replanning Workflow:** How do you reshuffle bays and technicians today when two disruptions hit the same morning (whiteboard, DMS notes, WhatsApp groups, Excel)? What breaks most often?
10. **Overlay Trust Requirement:** If an automated planner proposed a shop reshuffle plus an expedite quote inside your DMS flow, what single safety check or proof would you insist on seeing before clicking Approve?
