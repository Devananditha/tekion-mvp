import { LockKeyhole } from 'lucide-react';
import { CurrencyCode, Proposal } from '../types';
import { formatMoney } from '../lib/format';

export default function ApprovalModal({
  open,
  proposal,
  currency,
  approvalReason,
  onChangeReason,
  onClose,
  onConfirm,
  busy,
}: {
  open: boolean;
  proposal: Proposal | null;
  currency: CurrencyCode;
  approvalReason: string;
  onChangeReason: (value: string) => void;
  onClose: () => void;
  onConfirm: () => void;
  busy: string;
}) {
  if (!open || !proposal) return null;
  const sup = proposal.recovery?.selected_supplier;
  const freight = currency === 'INR' ? Number(sup?.freight_inr ?? sup?.freight ?? 0) : Number(sup?.freight ?? 0);
  const limit = currency === 'INR' ? 12000 : 500;

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="approve-title">
        <div className="modal-icon">
          <LockKeyhole size={21} />
        </div>
        <h2 id="approve-title">Approve recovery proposal?</h2>
        <p>
          Revalidates entity versions v{proposal.read_set?.state_version}, writes local simulated outbox intents, and
          does not contact Tekion, suppliers, or customers.
        </p>
        <div className="modal-meta">
          <div>
            <span>Demo identity</span>
            <b>demo-manager · service_manager (local header adapter)</b>
          </div>
          <div>
            <span>Spend check</span>
            <b>
              {formatMoney(freight, currency)} / {formatMoney(limit, currency)} authority limit
            </b>
          </div>
        </div>
        <label htmlFor="approval-reason">Approval reason</label>
        <textarea
          id="approval-reason"
          value={approvalReason}
          onChange={(e) => onChangeReason(e.target.value)}
          rows={3}
        />
        <div className="modal-actions">
          <button className="btn btn-quiet" onClick={onClose}>
            Cancel
          </button>
          <button
            className="btn btn-primary"
            onClick={onConfirm}
            disabled={!!busy || approvalReason.trim().length < 8}
          >
            {busy === 'approve' ? 'Committing…' : 'Confirm guarded commit'}
          </button>
        </div>
      </div>
    </div>
  );
}
