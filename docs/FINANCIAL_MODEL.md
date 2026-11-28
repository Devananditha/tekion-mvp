# PRAVEX W7 — Reconciled Financial Model & Operational Impact

> **Modelled opportunity value (unvalidated)** — Lead with operational outcomes (**broken promises prevented per day** and **weighted late minutes avoided**). No field validation or realised dealer cash profit/ROI is claimed without partner pilot measurement (W9).

---

## 1. Accounting Discipline & Anti-Double-Counting Rules

1. **Operational Outcomes Come First:** Every scenario and annual calculation reports broken promises prevented (`per_day`, `per_year`), blocked heavy-bay minutes/hours avoided, and weighted late minutes avoided separately from financial proxies.
2. **Zero Paid Backfill Rule:** Recovered bay hours are valued at **₹0** unless `paid_work_backfill_pct > 0` provides evidence that freed capacity can be filled with paid customer work.
3. **One Lever Per Recovered Hour:** Bay recovery (`recovery_only`) and secondary levers (`tech_absence`, `other_levers`) represent disjoint, non-overlapping workshop hours (`double_counting_check: ONE_LEVER_PER_RECOVERED_HOUR`).
4. **Recurring vs. One-Time Costs:** Any recurring software/support cost (`recurring_software_cost_inr`) is subtracted **before** computing `net_modelled_opportunity_value_inr`. One-time implementation/setup cost (`one_time_setup_cost_inr`) is displayed separately and never blended. No Tekion subscription price, install base, or dealer willingness-to-pay is fabricated.
5. **Reusable Guard Upside:** The Promise Kernel (read-set OCC, independent C1–C7 verification, hash-chained audit, abstaining AI intake) is recorded strictly as **unquantified upside**.

---

## 2. Parameter Registry & Evidence Tags

| Parameter | Stage 2 Reference | W1 Base (Whitefield) | W1 Low | W1 High | Evidence Tag | Basis / Source ID |
|---|---:|---:|---:|---:|---|---|
| Annual ROs / rooftop | `15,000` | **`12,000`** | `8,000` | `15,000` | `ASSUMPTION` | `acpro_oem_workshops` (~1,000 cars/mo; Stage 2 high-volume bound) |
| Working days / year | `300` | `300` | `300` | `300` | `ASSUMPTION` | Mon–Sat minus Karnataka closures |
| Technicians / Bays | `10 / 8` | **`16 / 10`** | `12 / 8` | `20 / 12` | `ASSUMPTION` | `motorindia_pl` (1.5–2.0 techs/bay) |
| Parts-stall prior | `5.0%` (`750/yr`) | **`3.5%`** (`420/yr`) | `2.0%` (`160/yr`) | `6.0%` (`900/yr`) | `DERIVED` | `jdp_us_csi_2025` (12% × 28% = 3.36% US prior; NOT India observed) |
| Sellable bay-hour contribution | `₹800/hr` | `₹800/hr` | `₹650/hr` | `₹900/hr` | `ASSUMPTION` | Workshop contribution proxy |
| Expedite / handling per stall | `₹1,500` | `₹1,500` | `₹1,500` | `₹1,500` | `ASSUMPTION` | Hotshot courier / local runner band (₹800–2,500) |
| Recovered hrs / stall | `2.3683 hr` | `2.3683 hr` | `2.3683 hr` | `2.3683 hr` | `SYNTHETIC` | Derived from baseline vs recovered heavy-bay blockage |
| Paid-work backfill assumption | `100%` | **`50%`** (adjustable `0–100%`) | `25%` | `85%` | `ASSUMPTION` | Gated by whether shop demand backfills freed bay time |

---

## 3. Exact Formulas

Let:
- $N_{\text{stall}} = \text{round}(\text{RO}_{\text{yr}} \times r_{\text{stall}})$
- $\text{PromisesProtected}_{\text{yr}} = \text{round}(N_{\text{stall}} \times 0.90)$
- $b = \text{clamp}(\text{paid\_work\_backfill\_pct}, 0, 100) / 100$

Then:
1. **Capacity opportunity value:**
   $$\text{CapacityValue}_{\text{INR}} = \text{round}\big(N_{\text{stall}} \times h_{\text{stall}} \times c_{\text{bay\_hr}} \times b\big)$$
   When $b = 0$, $\text{CapacityValue}_{\text{INR}} = \text{₹0}$ and all secondary capacity levers equal **₹0**.
2. **Recovery-only net (handling deducted):**
   $$\text{RecoveryOnlyNet}_{\text{INR}} = \text{round}\!\left(\frac{\text{CapacityValue}_{\text{INR}} - N_{\text{stall}} \times c_{\text{handling}} \times b}{1000}\right) \times 1000$$
3. **All non-overlapping modelled levers:**
   $$\text{AllLeversGross}_{\text{INR}} = \text{RecoveryOnlyNet}_{\text{INR}} + \text{TechAbsenceValue}_{\text{INR}} + \text{OtherLeversValue}_{\text{INR}}$$
4. **Net modelled opportunity value:**
   $$\text{NetModelled}_{\text{INR}} = \text{AllLeversGross}_{\text{INR}} - \text{RecurringSoftwareCost}_{\text{INR}}$$

---

## 4. What Changed Since Stage 2 and Why

| Dimension | Stage 2 Illustrative Model | W1 Base Case (Stage 3 Honest Calibration) | Why It Changed |
|---|---|---|---|
| **Annual ROs** | `15,000` (`50/day`) | **`12,000`** (`~40/day` / `~1,000/mo`) | `acpro_oem_workshops` benchmark places a typical urban OEM workshop near 1,000 cars/month; `15,000` is kept only as `w1_high` / Stage 2 sensitivity. |
| **Parts Stall Rate** | `5.0%` (`750` stalls/yr) | **`3.5%`** (`420` stalls/yr, `1.4/day`) | Explicit US-derived prior (`jdp_us_csi_2025`: `12% × 28% = 3.36%`), strictly labelled **not** India observed. |
| **Technician Headcount** | `10` techs on `8–10` bays | **`16` techs on `10` bays** | `motorindia_pl` (`1.5–2.0` techs/bay); Stage 2's 10 techs was flagged low for 10 bays. |
| **Paid-Work Backfill** | Implicit `100%` | **Configurable `0–100%`** (`50%` default) | Recovered bay hours generate `₹0` cash value if bays sit idle without paid backfill work. |
| **Stage 2 Reference Preservation** | `₹2.96L` recovery / `₹3.91L` + tech / `₹6.24L` all | Exact match preserved as `stage2_reference` preset (~`₹395` recovery value/event) | Judges can inspect both side-by-side (`15k / 5% / 100% backfill` vs `12k / 3.5% / 50% backfill`) without silent overwriting. |
| **Stage 2 `S-MATH-01` Ledger** | `+$300.50 USD` | **Untouched** in USD-only scenario view | USD scenario arithmetic never mixes into INR planning tables. |
