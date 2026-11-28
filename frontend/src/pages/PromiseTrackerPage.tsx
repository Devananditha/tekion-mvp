import SectionTitle from '../components/SectionTitle';
import { Proposal, State } from '../types';
import { formatTime } from '../lib/format';

export default function PromiseTrackerPage({
  state,
  proposal,
  replay,
  metrics,
}: {
  state: State | null;
  proposal: Proposal | null;
  replay: any;
  metrics: any;
}) {
  const replayLedger = replay?.ledger || metrics?.ledger;
  const critId = replayLedger?.recovered?.critical_ro_id || (state?.scenario_id === 'BLR-HERO-01' ? 'RO-BLR-014' : 'RO-104');

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">CUSTOMER COMMITMENT CONTROL</span>
          <h1>Promise tracker</h1>
          <p>Original customer promises remain immutable; revised forecasts require guarded approval.</p>
        </div>
      </div>
      <section className="panel">
        <SectionTitle eyebrow="PROMISE REGISTER" title="Customer commitments" />
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Repair order</th>
                <th>Original promise</th>
                <th>Baseline forecast</th>
                <th>Recovery forecast</th>
                <th>State</th>
              </tr>
            </thead>
            <tbody>
              {(state?.repair_orders || []).map((o) => {
                const baseOrder = replayLedger?.baseline?.per_order?.find((x: any) => x.repair_order_id === o.id);
                const recOrder = replayLedger?.recovered?.per_order?.find((x: any) => x.repair_order_id === o.id);
                const propOps = (proposal?.actions || []).filter((a: any) => a.repair_order_id === o.id);
                const actEnd = propOps.length > 0 ? Math.max(...propOps.map((a: any) => a.end_min)) : undefined;
                const baseEnd = baseOrder?.end_min ?? o.end_min;
                const recEnd = actEnd ?? recOrder?.end_min;
                const changed = recEnd !== undefined && recEnd !== baseEnd;
                const isCrit = o.id === critId;
                return (
                  <tr key={o.id}>
                    <td>
                      <b>{o.id}</b>
                      <small className="table-sub">{o.concern}</small>
                    </td>
                    <td>{formatTime(o.promise_min)}</td>
                    <td className={baseEnd > o.promise_min ? 'text-danger' : ''}>{formatTime(baseEnd)}</td>
                    <td className={recEnd !== undefined && recEnd <= o.promise_min ? 'text-green' : ''}>
                      {recEnd !== undefined ? formatTime(recEnd) : '—'}
                    </td>
                    <td>
                      <span
                        className={`status-pill ${
                          proposal?.status === 'COMMITTED' && isCrit
                            ? 'success'
                            : isCrit
                              ? 'warning'
                              : changed
                                ? 'info'
                                : 'success'
                        }`}
                      >
                        {proposal?.status === 'COMMITTED' && isCrit
                          ? 'PROMISE PROTECTED'
                          : isCrit
                            ? 'APPROVAL REQUIRED'
                            : changed
                              ? 'RESCHEDULED'
                              : 'UNCHANGED'}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
