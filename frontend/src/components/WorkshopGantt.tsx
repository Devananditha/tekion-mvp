import { useMemo, useState } from 'react';
import { Eye, Layers, ZoomIn } from 'lucide-react';
import { Operation, Order, Proposal, State } from '../types';
import { formatTime } from '../lib/format';

type ZoomWindow = 2 | 4 | 8;

export default function WorkshopGantt({
  state,
  proposal,
  recommendedActions,
  onSelectOrder,
  compact = false,
}: {
  state: State;
  proposal: Proposal | null;
  recommendedActions?: any[];
  onSelectOrder: (order: Order) => void;
  compact?: boolean;
}) {
  const [zoomHours, setZoomHours] = useState<ZoomWindow>(8);
  const [showOverlay, setShowOverlay] = useState<boolean>(true);
  const [showAllBays, setShowAllBays] = useState<boolean>(!compact);

  const bays = state.bays || [];
  const ordersById = useMemo(
    () => new Map((state.repair_orders || []).map((o) => [o.id, o])),
    [state.repair_orders]
  );
  const readinessByRo = useMemo(
    () => new Map((state.readiness || []).map((r) => [r.repair_order_id, r])),
    [state.readiness]
  );
  const proposedList = proposal?.actions?.length ? proposal.actions : recommendedActions || [];
  const propByOp = useMemo(
    () => new Map(proposedList.map((a: any) => [a.operation_id, a])),
    [proposedList]
  );
  const propByRo = useMemo(() => {
    const m = new Map<string, any[]>();
    for (const a of proposedList) {
      const list = m.get(a.repair_order_id) || [];
      list.push(a);
      m.set(a.repair_order_id, list);
    }
    return m;
  }, [proposedList]);

  const nowMin = state.scenario_id === 'BLR-HERO-01' ? 675 : 795; // 11:15 AM IST or 1:15 PM
  const openMin = state.operating_calendar?.open_min ?? (state.scenario_id === 'BLR-HERO-01' ? 480 : 720);
  const closeMin = state.operating_calendar?.overtime_close_min ?? state.operating_calendar?.close_min ?? 1080;

  const { viewStart, viewEnd } = useMemo(() => {
    const span = zoomHours * 60;
    if (zoomHours === 8) {
      return { viewStart: openMin, viewEnd: Math.max(openMin + span, closeMin) };
    }
    const start = Math.max(openMin, Math.min(nowMin - 60, closeMin - span));
    return { viewStart: start, viewEnd: start + span };
  }, [zoomHours, openMin, closeMin, nowMin]);

  const totalMin = Math.max(60, viewEnd - viewStart);
  const toPct = (m: number) => Math.max(0, Math.min(100, ((m - viewStart) / totalMin) * 100));
  const nowPct = toPct(nowMin);

  const ticks = useMemo(() => {
    const step = zoomHours === 2 ? 30 : 60;
    const result: number[] = [];
    for (let t = Math.ceil(viewStart / step) * step; t <= viewEnd; t += step) {
      result.push(t);
    }
    return result;
  }, [viewStart, viewEnd, zoomHours]);

  // Unified items grouped by bay (supports both multi-op operations[] and single-op repair_orders[]).
  const itemsByBay = useMemo(() => {
    const map = new Map<string, any[]>();
    const ops: Operation[] = state.operations || [];
    if (ops.length > 0) {
      for (const op of ops) {
        const order = ordersById.get(op.repair_order_id);
        if (!order) continue;
        const prop = propByOp.get(op.operation_id);
        const bayId = showOverlay && prop ? prop.bay_id : op.bay_id;
        const list = map.get(bayId) || [];
        list.push({
          key: op.operation_id,
          label: `${op.repair_order_id} · ${op.name}`,
          shortLabel: op.operation_id,
          order,
          baseStart: op.start_min,
          baseEnd: op.end_min,
          propStart: prop?.start_min,
          propEnd: prop?.end_min,
          status: op.status,
          readiness: readinessByRo.get(order.id)?.readiness,
          replanned: prop && (prop.start_min !== op.start_min || prop.bay_id !== op.bay_id),
        });
        map.set(bayId, list);
      }
    } else {
      for (const o of state.repair_orders || []) {
        const prop = (propByRo.get(o.id) || [])[0];
        const bayId = showOverlay && prop ? prop.bay_id : o.bay_id;
        const list = map.get(bayId) || [];
        list.push({
          key: o.id,
          label: `${o.id} · ${o.concern}`,
          shortLabel: o.id,
          order: o,
          baseStart: o.start_min,
          baseEnd: o.end_min,
          propStart: prop?.start_min,
          propEnd: prop?.end_min,
          status: o.status,
          readiness: readinessByRo.get(o.id)?.readiness,
          replanned: prop && (prop.start_min !== o.start_min || prop.bay_id !== o.bay_id),
        });
        map.set(bayId, list);
      }
    }
    return map;
  }, [state.operations, state.repair_orders, ordersById, propByOp, propByRo, readinessByRo, showOverlay]);

  const visibleBays = useMemo(() => {
    if (showAllBays || bays.length <= 6) return bays;
    // Always prioritize disrupted/heavy bays first when compact.
    const scored = [...bays].sort((a, b) => {
      const aItems = itemsByBay.get(a.id) || [];
      const bItems = itemsByBay.get(b.id) || [];
      const aDisr = aItems.some((x) => x.readiness === 'BLOCKED' || x.readiness === 'AT_RISK') ? 0 : 1;
      const bDisr = bItems.some((x) => x.readiness === 'BLOCKED' || x.readiness === 'AT_RISK') ? 0 : 1;
      if (aDisr !== bDisr) return aDisr - bDisr;
      return bItems.length - aItems.length;
    });
    return scored.slice(0, 6);
  }, [bays, showAllBays, itemsByBay]);

  const disruptionDelayWindow = useMemo(() => {
    const d = (state.disruptions || []).find((x) => x.type === 'PARTS_DELAY');
    if (!d) return null;
    return {
      start: Number(d.original_eta_min || 0),
      end: Number(d.revised_eta_min || 0),
      target: d.target,
    };
  }, [state.disruptions]);

  return (
    <div className="gantt-wrap" data-testid="workshop-gantt">
      <div className="gantt-controls">
        <div className="gantt-control-group">
          <button
            type="button"
            className={`gantt-toggle ${showOverlay ? 'active' : ''}`}
            onClick={() => setShowOverlay((v) => !v)}
          >
            <Layers size={13} />
            {showOverlay ? 'Proposed overlay ON' : 'Baseline only'}
          </button>
          {bays.length > 6 && (
            <button
              type="button"
              className="gantt-toggle"
              onClick={() => setShowAllBays((v) => !v)}
            >
              <Eye size={13} />
              {showAllBays ? `All ${bays.length} bays` : `Show all ${bays.length} bays`}
            </button>
          )}
        </div>
        <div className="gantt-zoom" role="group" aria-label="Gantt zoom window">
          <ZoomIn size={13} />
          {([2, 4, 8] as ZoomWindow[]).map((h) => (
            <button
              key={h}
              type="button"
              className={zoomHours === h ? 'active' : ''}
              onClick={() => setZoomHours(h)}
            >
              {h}H
            </button>
          ))}
        </div>
      </div>

      <div className="gantt-grid">
        <div className="gantt-now-track">
          <div className="gantt-bay-col-head" />
          <div className="gantt-now-lane">
            <div className="gantt-now-badge" style={{ left: `${nowPct}%` }}>
              Now · {formatTime(nowMin)}
            </div>
          </div>
        </div>
        <div className="gantt-axis-row">
          <div className="gantt-bay-col-head">BAY / LIFT</div>
          <div className="gantt-timeline-head">
            {ticks.map((t) => (
              <span key={t} style={{ left: `${toPct(t)}%` }}>
                {formatTime(t)}
              </span>
            ))}
          </div>
        </div>

        <div className="gantt-rows">
          <div className="gantt-now-line" style={{ left: `calc(132px + (100% - 132px) * ${nowPct / 100})` }} />
          {visibleBays.map((bay) => {
            const items = itemsByBay.get(bay.id) || [];
            return (
              <div className="gantt-row" key={bay.id}>
                <div className="gantt-bay-label">
                  <b>{bay.id}</b>
                  <small>{bay.bay_type || bay.name}</small>
                </div>
                <div className="gantt-lane">
                  {disruptionDelayWindow &&
                    items.some((x) => x.order.id === disruptionDelayWindow.target) && (
                      <div
                        className="gantt-delay-hatch"
                        style={{
                          left: `${toPct(disruptionDelayWindow.start)}%`,
                          width: `${Math.max(2, toPct(disruptionDelayWindow.end) - toPct(disruptionDelayWindow.start))}%`,
                        }}
                        title={`Parts delay window: ${formatTime(disruptionDelayWindow.start)} – ${formatTime(disruptionDelayWindow.end)}`}
                      />
                    )}
                  {items.map((item) => {
                    const useProp = showOverlay && item.propStart !== undefined;
                    const s = useProp ? item.propStart : item.baseStart;
                    const e = useProp ? item.propEnd : item.baseEnd;
                    const left = toPct(s);
                    const width = Math.max(3.5, toPct(e) - left);
                    const baseLeft = toPct(item.baseStart);
                    const baseWidth = Math.max(3.5, toPct(item.baseEnd) - baseLeft);

                    let tone = 'green';
                    if (item.replanned && showOverlay) tone = 'violet';
                    else if (item.readiness === 'BLOCKED' || item.status === 'WAITING_PARTS') tone = 'red';
                    else if (item.readiness === 'AT_RISK') tone = 'amber';

                    return (
                      <div key={item.key}>
                        {showOverlay && item.replanned && (
                          <div
                            className="gantt-ghost"
                            style={{ left: `${baseLeft}%`, width: `${baseWidth}%` }}
                            title={`Baseline ghost: ${formatTime(item.baseStart)}–${formatTime(item.baseEnd)}`}
                          />
                        )}
                        <button
                          type="button"
                          className={`gantt-bar ${tone}`}
                          style={{ left: `${left}%`, width: `${width}%` }}
                          onClick={() => onSelectOrder(item.order)}
                          title={`${item.shortLabel} · ${item.label} (${formatTime(s)} – ${formatTime(e)}) · Bay ${bay.id}`}
                        >
                          <span className="sr-only">{item.shortLabel}</span>
                          <span className="gantt-bar-text" aria-hidden="true">
                            {item.shortLabel.replace(/^OP-BLR-0*/, 'RO-')}
                          </span>
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="gantt-legend">
        <span>
          <i className="dot green" /> On Schedule
        </span>
        <span>
          <i className="dot amber" /> At Risk
        </span>
        <span>
          <i className="dot red" /> Blocked / Disrupted
        </span>
        <span>
          <i className="dot violet" /> Replanned
        </span>
        <span>
          <i className="dot hatch" /> Delay Window
        </span>
        <span>
          <i className="dot ghost" /> Baseline Ghost
        </span>
      </div>
    </div>
  );
}
