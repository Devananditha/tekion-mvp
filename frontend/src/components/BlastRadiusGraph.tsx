import { useMemo, useState } from 'react';
import { BlastRadiusGraph } from '../types';

const COLUMN_ORDER = [
  'disruption',
  'repair_order',
  'operation',
  'part',
  'bay',
  'technician',
  'promise',
] as const;

const COLUMN_TITLES: Record<string, string> = {
  disruption: 'Disruption',
  repair_order: 'Repair Orders',
  operation: 'Operations',
  part: 'Parts',
  bay: 'Bays',
  technician: 'Technicians',
  promise: 'Promises',
};

export default function BlastRadiusGraphView({ graph }: { graph: BlastRadiusGraph }) {
  const [selectedId, setSelectedId] = useState<string | null>(graph.nodes[0]?.id ?? null);
  const [showAllNodes, setShowAllNodes] = useState(false);

  const criticalNodeIds = useMemo(() => {
    const seeds = new Set<string>();
    const warnStatuses = new Set(['ACTIVE', 'BLOCKED', 'AT_RISK', 'DELAYED', 'WAITING_PARTS', 'ABSENT', 'OUTAGE']);
    for (const n of graph.nodes) {
      if (n.kind === 'disruption' || warnStatuses.has(n.status)) {
        seeds.add(n.id);
      }
    }
    // Expand 2 hops along cascade edges so critical RO -> ops -> parts/bay/tech -> promise stay visible.
    const expanded = new Set(seeds);
    for (let hop = 0; hop < 2; hop += 1) {
      for (const e of graph.edges) {
        if (expanded.has(e.source)) expanded.add(e.target);
        if (expanded.has(e.target) && e.relation === 'IMPACTS_RO') expanded.add(e.source);
      }
    }
    return expanded.size > 0 ? expanded : new Set(graph.nodes.map((n) => n.id));
  }, [graph.nodes, graph.edges]);

  const nodesByKind = useMemo(() => {
    const grouped: Record<string, BlastRadiusGraph['nodes']> = {};
    for (const k of COLUMN_ORDER) grouped[k] = [];
    for (const n of graph.nodes) {
      if (!showAllNodes && !criticalNodeIds.has(n.id)) continue;
      if (grouped[n.kind]) grouped[n.kind].push(n);
    }
    return grouped;
  }, [graph.nodes, showAllNodes, criticalNodeIds]);

  const connectedEdges = useMemo(() => {
    if (!selectedId) return new Set<string>();
    const s = new Set<string>([selectedId]);
    for (const e of graph.edges) {
      if (e.source === selectedId) s.add(e.target);
      if (e.target === selectedId) s.add(e.source);
    }
    return s;
  }, [graph.edges, selectedId]);

  const selectedNode = graph.nodes.find((n) => n.id === selectedId) || graph.nodes[0];

  return (
    <div className="blast-wrap" data-testid="blast-radius-graph">
      <div className="blast-toolbar">
        <div className="w7-family-pills" role="group" aria-label="Blast radius filter">
          <button
            type="button"
            className={`btn btn-compact ${!showAllNodes ? 'btn-primary' : 'btn-quiet'}`}
            onClick={() => setShowAllNodes(false)}
          >
            Critical path / Impacted only ({criticalNodeIds.size})
          </button>
          <button
            type="button"
            className={`btn btn-compact ${showAllNodes ? 'btn-primary' : 'btn-quiet'}`}
            onClick={() => setShowAllNodes(true)}
          >
            Show all nodes ({graph.nodes.length})
          </button>
        </div>
      </div>

      <div className="impact-strip blast-summary">
        <div>
          <small>IMPACTED / CONTENDING ROs</small>
          <b>{graph.summary.disrupted_ro_count}</b>
        </div>
        <div>
          <small>AFFECTED OPERATIONS</small>
          <b>{graph.summary.blocked_operation_count}</b>
        </div>
        <div>
          <small>AT-RISK PROMISES</small>
          <b>{graph.summary.at_risk_promise_count}</b>
        </div>
        <div>
          <small>SHARED BAYS / TECHS</small>
          <b>
            {graph.summary.affected_bay_count} bays · {graph.summary.affected_technician_count} techs
          </b>
        </div>
      </div>

      <div className="blast-columns">
        {COLUMN_ORDER.map((kind) => {
          const items = nodesByKind[kind] || [];
          return (
            <div className="blast-col" key={kind}>
              <span className="eyebrow">
                {COLUMN_TITLES[kind]} ({items.length})
              </span>
              <div className="blast-node-list">
                {items.map((n) => {
                  const isActive = n.id === selectedId;
                  const isConnected = connectedEdges.has(n.id);
                  const isWarn = ['ACTIVE', 'BLOCKED', 'AT_RISK', 'DELAYED', 'WAITING_PARTS', 'ABSENT', 'OUTAGE'].includes(
                    n.status
                  );
                  const isContended = !isWarn && n.status === 'CONTENDED';
                  return (
                    <button
                      type="button"
                      key={n.id}
                      className={`blast-node ${isActive ? 'selected' : ''} ${isConnected ? 'connected' : ''} ${
                        isWarn ? 'warn' : isContended ? 'contended' : ''
                      }`}
                      onClick={() => setSelectedId(n.id)}
                    >
                      <b>{n.label}</b>
                      <small>{n.status}</small>
                    </button>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>

      {selectedNode && (
        <div className="blast-inspector">
          <div>
            <span className="eyebrow">SELECTED NODE · {selectedNode.kind.toUpperCase()}</span>
            <b>{selectedNode.label}</b>
          </div>
          <div className="blast-links">
            {graph.edges
              .filter((e) => e.source === selectedNode.id || e.target === selectedNode.id)
              .slice(0, 6)
              .map((e) => (
                <span className="status-pill info" key={e.id}>
                  {e.relation}: {e.source === selectedNode.id ? e.target : e.source}
                </span>
              ))}
          </div>
        </div>
      )}
    </div>
  );
}
