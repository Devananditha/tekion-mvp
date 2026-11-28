import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../lib/api';
import {
  ArenaResult,
  BaselineComparison,
  BenchmarkReport,
  BlastRadiusGraph,
  ChainVerification,
  CommitResult,
  CurrencyCode,
  DatagenDistributions,
  DecisionExplanation,
  DisruptionTrend,
  ImpactCalculation,
  InfeasibleDetail,
  IntakeConfirmResult,
  IntakeExtractionResult,
  IntakeSamplesResponse,
  Metrics,
  Proposal,
  ReplayTrace,
  ScenariosPayload,
  State,
  Tab,
} from '../types';
import { detectCurrency } from '../lib/format';

export function usePravexConsole() {
  const [tab, setTab] = useState<Tab>('Overview');
  const [scenarios, setScenarios] = useState<ScenariosPayload | null>(null);
  const [state, setState] = useState<State | null>(null);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [infeasibleDetail, setInfeasibleDetail] = useState<InfeasibleDetail | null>(null);
  const [commitResult, setCommitResult] = useState<CommitResult | null>(null);
  const [replay, setReplay] = useState<ReplayTrace | null>(null);
  const [arena, setArena] = useState<ArenaResult | null>(null);
  const [chainVerification, setChainVerification] = useState<ChainVerification | null>(null);
  const [blastRadius, setBlastRadius] = useState<BlastRadiusGraph | null>(null);
  const [baselineCompare, setBaselineCompare] = useState<BaselineComparison | null>(null);
  const [trend, setTrend] = useState<DisruptionTrend | null>(null);
  const [analyticsMode, setAnalyticsMode] = useState<CurrencyCode>('USD');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [approvalReason, setApprovalReason] = useState(
    'Reviewed the recovered schedule and verified constraints.'
  );
  const [showApprove, setShowApprove] = useState(false);
  const [aiIntakeEnabled, setAiIntakeEnabled] = useState(true);
  const [intakeSamples, setIntakeSamples] = useState<IntakeSamplesResponse | null>(null);
  const [intakeExtraction, setIntakeExtraction] = useState<IntakeExtractionResult | null>(null);
  const [intakeConfirmResult, setIntakeConfirmResult] = useState<IntakeConfirmResult | null>(null);
  const [explanation, setExplanation] = useState<DecisionExplanation | null>(null);
  const [benchmarkReport, setBenchmarkReport] = useState<BenchmarkReport | null>(null);
  const [benchmarkError, setBenchmarkError] = useState('');
  const [distributions, setDistributions] = useState<DatagenDistributions | null>(null);
  const [impactData, setImpactData] = useState<ImpactCalculation | null>(null);
  const [impactReference, setImpactReference] = useState<ImpactCalculation | null>(null);
  const [plannerStrategy, setPlannerStrategy] = useState<'baseline' | 'v4_ensemble' | 'v4_heuristic' | 'v4_cpsat'>('baseline');
  const [shadowCompare, setShadowCompare] = useState<any>(null);
  const inFlightRef = useRef<Set<string>>(new Set());
  const loadSeqRef = useRef(0);
  const replaySeqRef = useRef(0);
  const impactSeqRef = useRef(0);

  const refreshBenchmarkReport = useCallback(async () => {
    if (inFlightRef.current.has('benchmark')) return;
    inFlightRef.current.add('benchmark');
    setBenchmarkError('');
    try {
      const bench = await api<BenchmarkReport>('/api/v1/benchmark/report');
      setBenchmarkReport(bench);
    } catch (e) {
      setBenchmarkError((e as Error).message || 'Failed to load persisted 90-seed benchmark report.');
    } finally {
      inFlightRef.current.delete('benchmark');
    }
  }, []);

  const load = useCallback(async (): Promise<State | null> => {
    const seq = ++loadSeqRef.current;
    setError('');
    try {
      const [scens, s, m, tr] = await Promise.all([
        api<ScenariosPayload>('/api/v1/scenarios'),
        api<State>('/api/v1/state'),
        api<Metrics>('/api/v1/metrics'),
        api<DisruptionTrend>('/api/v1/disruptions/trend'),
      ]);
      if (seq !== loadSeqRef.current) return null;
      setScenarios(scens);
      setState(s);
      setMetrics(m);
      setTrend(tr);
      const cur = detectCurrency(s.currency || m.currency || s.scenario_id);
      setAnalyticsMode(cur);
      return s;
    } catch (e) {
      if (seq === loadSeqRef.current) {
        setError((e as Error).message);
      }
      return null;
    }
  }, []);

  const refreshReplay = useCallback(
    async (explicitScenarioId?: string) => {
      const seq = ++replaySeqRef.current;
      try {
        const sid = explicitScenarioId || state?.scenario_id || 'S-MATH-01';
        const data = await api<ReplayTrace>(`/api/v1/replay/${sid}`);
        if (seq !== replaySeqRef.current) return;
        setReplay(data);
      } catch (e) {
        if (seq === replaySeqRef.current) {
          setError((e as Error).message);
        }
      }
    },
    [state?.scenario_id]
  );

  const refreshBlastRadius = useCallback(async () => {
    if (inFlightRef.current.has('blast')) return;
    inFlightRef.current.add('blast');
    try {
      setBlastRadius(await api<BlastRadiusGraph>('/api/v1/blast-radius'));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      inFlightRef.current.delete('blast');
    }
  }, []);

  const refreshBaselines = useCallback(async () => {
    if (inFlightRef.current.has('baselines')) return;
    inFlightRef.current.add('baselines');
    try {
      setBaselineCompare(await api<BaselineComparison>('/api/v1/baselines/compare'));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      inFlightRef.current.delete('baselines');
    }
  }, []);

  const refreshIntakeSamples = useCallback(async () => {
    if (inFlightRef.current.has('samples')) return;
    inFlightRef.current.add('samples');
    try {
      setIntakeSamples(await api<IntakeSamplesResponse>('/api/v1/intake/samples'));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      inFlightRef.current.delete('samples');
    }
  }, []);

  const refreshExplanation = useCallback(async () => {
    if (inFlightRef.current.has('explain')) return;
    inFlightRef.current.add('explain');
    try {
      setExplanation(await api<DecisionExplanation>('/api/v1/explain/latest'));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      inFlightRef.current.delete('explain');
    }
  }, []);

  const loadAnalyticsBundle = useCallback(async () => {
    if (inFlightRef.current.has('analytics')) return;
    inFlightRef.current.add('analytics');
    const impSeq = ++impactSeqRef.current;
    setBenchmarkError('');
    try {
      const [bench, dist, w1Base, stage2Ref] = await Promise.all([
        api<BenchmarkReport>('/api/v1/benchmark/report').catch((e) => {
          setBenchmarkError((e as Error).message || 'Failed to load persisted benchmark report.');
          return null;
        }),
        api<DatagenDistributions>('/api/v1/datagen/distributions'),
        api<ImpactCalculation>('/api/v1/impact/calculate', {
          method: 'POST',
          body: JSON.stringify({ preset: 'w1_base' }),
        }),
        api<ImpactCalculation>('/api/v1/impact/calculate', {
          method: 'POST',
          body: JSON.stringify({ preset: 'stage2_reference' }),
        }),
      ]);
      if (bench) setBenchmarkReport(bench);
      setDistributions(dist);
      if (impSeq === impactSeqRef.current) {
        setImpactData(w1Base);
      }
      setImpactReference(stage2Ref);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      inFlightRef.current.delete('analytics');
    }
  }, []);

  const recalculateImpact = useCallback(async (payload: Record<string, unknown>) => {
    const impSeq = ++impactSeqRef.current;
    try {
      const res = await api<ImpactCalculation>('/api/v1/impact/calculate', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      if (impSeq === impactSeqRef.current) {
        setImpactData(res);
      }
    } catch (e) {
      if (impSeq === impactSeqRef.current) {
        setError((e as Error).message);
      }
    }
  }, []);

  const verifyHashChain = useCallback(async () => {
    setBusy('chain');
    setError('');
    try {
      const res = await api<ChainVerification>('/api/v1/audit/verify-chain');
      setChainVerification(res);
      setNotice(
        res.valid
          ? `Hash chain verified (${res.scope}): ${res.checked_records} records valid.`
          : `Hash chain broken at record #${res.broken_at_id}!`
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  }, []);

  useEffect(() => {
    void load();
    void refreshBenchmarkReport();
  }, [load, refreshBenchmarkReport]);

  useEffect(() => {
    window.scrollTo(0, 0);
    setNotice('');
    setError('');
  }, [tab]);

  useEffect(() => {
    if (busy || !state) return;
    if (tab === 'Disruptions' && !blastRadius) {
      void refreshBlastRadius();
    }
    if (tab === 'Disruptions' && !intakeSamples) {
      void refreshIntakeSamples();
    }
    if (tab === 'Recovery' && !baselineCompare) {
      void refreshBaselines();
    }
    if (tab === 'Recovery' && proposal && !explanation) {
      void refreshExplanation();
    }
    if (tab === 'Analytics' && ((!benchmarkReport && !benchmarkError) || !distributions || !impactData)) {
      void loadAnalyticsBundle();
    }
    if ((tab === 'History & audit' || tab === 'Recovery' || tab === 'Agent Arena') && !replay) {
      void refreshReplay(state.scenario_id);
    }
  }, [
    busy,
    tab,
    state,
    blastRadius,
    intakeSamples,
    baselineCompare,
    proposal,
    explanation,
    benchmarkReport,
    benchmarkError,
    refreshBenchmarkReport,
    distributions,
    impactData,
    replay,
    refreshBlastRadius,
    refreshIntakeSamples,
    refreshBaselines,
    refreshExplanation,
    loadAnalyticsBundle,
    refreshReplay,
  ]);

  const switchScenario = async (targetScenarioId: string) => {
    loadSeqRef.current += 1;
    replaySeqRef.current += 1;
    setBusy('reset');
    setError('');
    setNotice('');
    try {
      const res = await api<{ status: string; scenario_id: string; state_version: number; state?: State }>(
        `/api/v1/demo/reset?scenario_id=${encodeURIComponent(targetScenarioId)}`,
        { method: 'POST' }
      );
      if (res.state) setState(res.state);
      setProposal(null);
      setInfeasibleDetail(null);
      setCommitResult(null);
      setArena(null);
      setChainVerification(null);
      setBlastRadius(null);
      setBaselineCompare(null);
      setReplay(null);
      setIntakeExtraction(null);
      setIntakeConfirmResult(null);
      setExplanation(null);
      setShowApprove(false);
      await load();
      if (tab === 'Disruptions') await refreshBlastRadius();
      if (tab === 'Recovery') await refreshBaselines();
      if (tab === 'History & audit') await refreshReplay(res.scenario_id);
      setNotice(`Active rooftop switched to clean ${res.scenario_id} baseline (v${res.state_version}).`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const resetDemo = async () => {
    const activeId = state?.scenario_id || 'S-MATH-01';
    await switchScenario(activeId);
  };

  const runRecovery = async (navigateToRecovery = true) => {
    setBusy('recovery');
    setError('');
    setNotice('');
    setCommitResult(null);
    setInfeasibleDetail(null);
    try {
      const p = await api<Proposal>(`/api/v1/recovery/proposals?planner_strategy=${encodeURIComponent(plannerStrategy)}`, { method: 'POST' });
      const v = await api<any>(`/api/v1/proposals/${p.proposal_id}/verify`, { method: 'POST' });
      setProposal({ ...p, verification: v, status: v.verdict === 'PASS' ? 'VERIFIED' : 'REJECTED' });
      setNotice(`Recovery plan (${plannerStrategy}) generated and independently checked against C1–C7.`);
      if (navigateToRecovery) setTab('Recovery');
      void refreshBaselines();
      void refreshExplanation();
    } catch (e: any) {
      if (e?.detail?.code === 'RECOVERY_INFEASIBLE') {
        setInfeasibleDetail(e.detail);
      }
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const approve = async () => {
    if (!proposal) return;
    setBusy('approve');
    setError('');
    try {
      const res = await api<CommitResult>(`/api/v1/proposals/${proposal.proposal_id}/approve`, {
        method: 'POST',
        body: JSON.stringify({
          decision: 'APPROVE',
          reason: approvalReason,
          idempotency_key: `ui-approve-${proposal.proposal_id}`,
        }),
      });
      setCommitResult(res);
      setProposal((prev) =>
        prev ? { ...prev, status: 'COMMITTED', committed_state_version: res.state_version } : prev
      );
      setNotice(
        `Proposal committed locally (v${res.state_version}). Recorded ${res.outbox_count} simulated outbox intents; no external DMS or supplier action was dispatched.`
      );
      setShowApprove(false);
      const fresh = await load();
      await refreshReplay(fresh?.scenario_id);
      await refreshExplanation();
    } catch (e) {
      const msg = (e as Error).message;
      setError(msg);
      setShowApprove(false);
      if (msg.includes('STALE_READ_SET') || msg.includes('OCC_VERSION_MISMATCH')) {
        setProposal((prev) => (prev ? { ...prev, status: 'STALE' } : prev));
      }
      const fresh = await load();
      await refreshReplay(fresh?.scenario_id);
      await refreshExplanation();
    } finally {
      setBusy('');
    }
  };

  const reject = async () => {
    if (!proposal) return;
    setBusy('reject');
    try {
      await api(`/api/v1/proposals/${proposal.proposal_id}/approve`, {
        method: 'POST',
        body: JSON.stringify({ decision: 'REJECT', reason: approvalReason }),
      });
      setProposal({ ...proposal, status: 'REJECTED' });
      setNotice('Proposal rejected and recorded in the audit trail.');
      await refreshReplay();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const simulateEvent = async () => {
    setBusy('event');
    setError('');
    try {
      const targetRo = state?.disruptions?.[0]?.target || state?.repair_orders?.[0]?.id || 'RO-104';
      await api('/api/v1/events', {
        method: 'POST',
        body: JSON.stringify({
          event_type: 'PARTS_DELAY_RECHECK',
          target: targetRo,
          source: 'operations-hub-demo',
          idempotency_key: `demo-${crypto.randomUUID()}`,
          payload: { note: 'Operator initiated synthetic event' },
        }),
      });
      setNotice('Synthetic disruption event ingested. State version advanced; existing proposals will now be stale.');
      const fresh = await load();
      await refreshReplay(fresh?.scenario_id);
      await refreshExplanation();
      if (tab === 'Disruptions') await refreshBlastRadius();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const runArena = async (targetTab: Tab = 'Agent Arena') => {
    setBusy('arena');
    setError('');
    try {
      const res = await api<ArenaResult>('/api/v1/agent-arena/run', { method: 'POST' });
      await Promise.all([load(), refreshReplay(res.scenario_id)]);
      setArena(res);
      setNotice('Agent Arena completed: first writer committed; stale contender rejected with zero side effects.');
      setTab(targetTab);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const runIntakeExtract = async (rawText: string) => {
    setBusy('intake-extract');
    setError('');
    setIntakeConfirmResult(null);
    try {
      const res = await api<IntakeExtractionResult>('/api/v1/intake/extract', {
        method: 'POST',
        body: JSON.stringify({ raw_text: rawText }),
      });
      setIntakeExtraction(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const confirmIntakeEvent = async (rawText: string, extraction: IntakeExtractionResult) => {
    if (extraction.status !== 'EXTRACTED' || !extraction.candidate_event) return;
    setBusy('intake-confirm');
    setError('');
    try {
      const res = await api<IntakeConfirmResult>('/api/v1/intake/confirm', {
        method: 'POST',
        body: JSON.stringify({
          raw_text: rawText,
          idempotency_key: `intake-${crypto.randomUUID()}`,
          candidate_event: extraction.candidate_event,
          human_edits: {},
        }),
      });
      setIntakeConfirmResult(res);
      setNotice(
        `Supplier intake confirmed and ingested via Promise Kernel (state v${res.state_version}). Existing un-committed proposals are now stale.`
      );
      const fresh = await load();
      await refreshReplay(fresh?.scenario_id);
      if (tab === 'Disruptions') await refreshBlastRadius();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const reconcileOutbox = async () => {
    setBusy('reconcile');
    setError('');
    try {
      const res = await api<any>('/api/v1/outbox/reconcile', { method: 'POST' });
      await refreshReplay();
      setNotice(`Outbox reconciled: ${res.reconciled_count} uncertain intent(s) restored cleanly.`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  const runShadowCompare = async () => {
    setBusy('shadow');
    setError('');
    try {
      const strat = plannerStrategy === 'baseline' ? 'v4_ensemble' : plannerStrategy;
      const res = await api<any>(`/api/v1/recovery/shadow-compare?planner_strategy=${encodeURIComponent(strat)}`);
      setShadowCompare(res);
      setNotice('Shadow comparison completed on identical immutable snapshot (no state mutation).');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  };

  return {
    tab,
    setTab,
    plannerStrategy,
    setPlannerStrategy,
    shadowCompare,
    runShadowCompare,
    scenarios,
    state,
    metrics,
    proposal,
    infeasibleDetail,
    commitResult,
    replay,
    arena,
    chainVerification,
    blastRadius,
    baselineCompare,
    trend,
    analyticsMode,
    setAnalyticsMode,
    busy,
    error,
    setError,
    notice,
    setNotice,
    approvalReason,
    setApprovalReason,
    showApprove,
    setShowApprove,
    aiIntakeEnabled,
    setAiIntakeEnabled,
    intakeSamples,
    intakeExtraction,
    setIntakeExtraction,
    intakeConfirmResult,
    explanation,
    benchmarkReport,
    benchmarkError,
    refreshBenchmarkReport,
    distributions,
    impactData,
    impactReference,
    load,
    refreshReplay,
    refreshBlastRadius,
    refreshBaselines,
    refreshIntakeSamples,
    refreshExplanation,
    loadAnalyticsBundle,
    recalculateImpact,
    runIntakeExtract,
    confirmIntakeEvent,
    verifyHashChain,
    switchScenario,
    resetDemo,
    runRecovery,
    approve,
    reject,
    simulateEvent,
    runArena,
    reconcileOutbox,
  };
}
