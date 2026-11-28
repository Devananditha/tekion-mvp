import { X } from 'lucide-react';
import { Operation, Order, Readiness } from '../types';
import { formatTime } from '../lib/format';

export default function OrderDrawer({
  order,
  operations,
  readiness,
  proposedActions,
  technicians,
  onClose,
}: {
  order: Order | null;
  operations: Operation[];
  readiness?: Readiness;
  proposedActions: any[];
  technicians: any[];
  onClose: () => void;
}) {
  if (!order) return null;
  const techMap = new Map(technicians.map((t) => [t.id, t]));
  const roOps = operations.filter((op) => op.repair_order_id === order.id);
  const propByOp = new Map(proposedActions.map((a) => [a.operation_id, a]));

  return (
    <div
      className="drawer-backdrop"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside className="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title">
        <div className="drawer-head">
          <div>
            <span className="eyebrow">{order.priority} REPAIR ORDER</span>
            <h2 id="drawer-title">
              {order.id} · {order.vehicle_nameplate || order.concern}
            </h2>
          </div>
          <button className="icon-button" aria-label="Close detail drawer" onClick={onClose}>
            <X size={16} />
          </button>
        </div>

        <div className="drawer-meta-grid">
          <div>
            <small>READINESS</small>
            <b>{readiness?.readiness || order.status}</b>
          </div>
          <div>
            <small>PHYSICAL STATE</small>
            <b>{order.physical_state}</b>
          </div>
          <div>
            <small>CUSTOMER PROMISE</small>
            <b>{formatTime(order.promise_min)}</b>
          </div>
          <div>
            <small>WINDOW</small>
            <b>
              {formatTime(order.start_min)} – {formatTime(order.end_min)}
            </b>
          </div>
        </div>

        {readiness?.reasons && readiness.reasons.length > 0 && (
          <div className="drawer-reasons">
            <span className="eyebrow">READINESS SIGNALS</span>
            <ul>
              {readiness.reasons.map((r, i) => (
                <li key={i}>{r}</li>
              ))}
            </ul>
          </div>
        )}

        <div className="drawer-ops">
          <span className="eyebrow">
            {roOps.length > 0 ? `OPERATION CHAIN (${roOps.length})` : 'SINGLE OPERATION'}
          </span>
          {(roOps.length > 0
            ? roOps
            : [
                {
                  operation_id: `OP-${order.id}`,
                  repair_order_id: order.id,
                  sequence: 1,
                  name: order.concern,
                  start_min: order.start_min,
                  end_min: order.end_min,
                  duration_min: order.end_min - order.start_min,
                  technician_id: order.technician_id,
                  bay_id: order.bay_id,
                  status: order.status,
                  required_parts: order.required_parts || [],
                  dependencies: [],
                },
              ]
          ).map((op) => {
            const prop = propByOp.get(op.operation_id);
            const tech = techMap.get(prop?.technician_id || op.technician_id);
            return (
              <div className="drawer-op-card" key={op.operation_id}>
                <div className="drawer-op-top">
                  <b>
                    {op.operation_id} · {op.name}
                  </b>
                  <span className="status-pill info">{op.status}</span>
                </div>
                <small>
                  Baseline: {formatTime(op.start_min)}–{formatTime(op.end_min)} · Bay {op.bay_id} · Tech{' '}
                  {tech?.name || op.technician_id}
                </small>
                {prop && (
                  <small className="text-green">
                    Proposed: {formatTime(prop.start_min)}–{formatTime(prop.end_min)} · Bay {prop.bay_id} · Tech{' '}
                    {prop.technician_id}
                  </small>
                )}
                {op.dependencies && op.dependencies.length > 0 && (
                  <small>Depends on: {op.dependencies.join(', ')}</small>
                )}
                {op.required_parts && op.required_parts.length > 0 && (
                  <small>Required parts: {op.required_parts.join(', ')}</small>
                )}
              </div>
            );
          })}
        </div>
      </aside>
    </div>
  );
}
