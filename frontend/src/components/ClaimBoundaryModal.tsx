import { AlertTriangle, CheckCircle2, FileWarning, Lock, ShieldCheck, X } from 'lucide-react';

export default function ClaimBoundaryModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  if (!open) return null;

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div
        className="modal-card claim-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Claim Boundary and Provenance"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-head">
          <div>
            <span className="eyebrow">W8 HONESTY BOUNDARY · LOCAL PROTOTYPE</span>
            <h2>Claim Boundary &amp; Provenance</h2>
          </div>
          <button type="button" className="icon-button" aria-label="Close claim boundary modal" onClick={onClose}>
            <X size={17} />
          </button>
        </div>

        <p className="fine-print">
          PRAVEX is a Stage 3 decision &amp; assurance prototype overlay. The host DMS remains authoritative; zero real
          customer/vehicle PII and zero external production write-backs occur.
        </p>

        <div className="claim-grid">
          <div className="claim-box ok">
            <h3>
              <CheckCircle2 size={15} /> Implemented (Verified Local)
            </h3>
            <ul>
              <li>OR-Tools CP-SAT lexicographic solver + fail-closed verified fallback</li>
              <li>Independent C1–C7 sweep-line verifier</li>
              <li>OCC read-set revalidation (<code>409 STALE_READ_SET</code>) &amp; Agent Arena v2</li>
              <li>Hash-chained SQLite audit (<code>GET /api/v1/audit/verify-chain</code>)</li>
              <li>Read-only 3-screen Customer Tracker (0 mutation routes)</li>
              <li>Mode 1 deterministic AI Intake (OFF switch keeps core 100% live)</li>
              <li>120-seed paired benchmark, 30-day carryover sim &amp; reconciled INR calculator</li>
            </ul>
          </div>

          <div className="claim-box info">
            <h3>
              <ShieldCheck size={15} /> Synthetic &amp; Simulated
            </h3>
            <ul>
              <li>BLR-HERO-01 (Whitefield, INR, 31 multi-op ROs) + S-MATH-01 (USD)</li>
              <li>120 synthetic supplier intake samples (<code>pravex-intake-eval-v2</code>: 30 dev / 90 held-out)</li>
              <li>120 paired synthetic benchmark days &amp; 30-day carryover trace (<code>benchmark_results.json</code>, <code>carryover_results.json</code>)</li>
              <li>300 working-day generator distribution calibration (~9,900 synthetic ROs)</li>
              <li>Simulated SQLite outbox (<code>SIMULATED_PENDING</code> only — no SMS/POs sent)</li>
              <li>Tokenised vehicles (<code>veh-*</code>) and synthetic tech initials only</li>
            </ul>
          </div>

          <div className="claim-box warn">
            <h3>
              <FileWarning size={15} /> Assumed / US Prior
            </h3>
            <ul>
              <li>3.5% parts stall prior derived from US J.D. Power 2025 (12% × 28%)</li>
              <li>20-min customer handover from India CSI 2023 is a design target only</li>
              <li>Supply lane ETAs, ₹800/hr bay contribution &amp; ₹1,500 handling are assumptions</li>
              <li>All financial calculator outputs are unvalidated modelled opportunity values</li>
            </ul>
          </div>

          <div className="claim-box risk">
            <h3>
              <Lock size={15} /> Not Integrated (Blockers)
            </h3>
            <ul>
              <li>No live Tekion ARC/APC/DMS write-back or partner credentials</li>
              <li>Local demo header adapter (<code>X-Role</code>) is not OIDC/RBAC production auth</li>
              <li>Single-node SQLite store (PostgreSQL RLS &amp; durable queue pending P3/P4)</li>
              <li>W9 five-dealer Bengaluru discovery (n = 0 calls completed; human task)</li>
            </ul>
          </div>
        </div>

        <div className="modal-actions claim-footer">
          <span className="claim-note">
            <AlertTriangle size={14} /> Synthetic demonstration environment · Host DMS remains authoritative
          </span>
          <button type="button" className="btn btn-primary" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
