import { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, XCircle } from 'lucide-react';
import ApprovalModal from './components/ApprovalModal';
import ClaimBoundaryModal from './components/ClaimBoundaryModal';
import EnginePanel from './components/EnginePanel';
import OperationsHub from './components/OperationsHub';
import OrderDrawer from './components/OrderDrawer';
import Sidebar from './components/Sidebar';
import SyntheticBanner from './components/SyntheticBanner';
import Topbar from './components/Topbar';
import { usePravexConsole } from './hooks/usePravexConsole';
import { detectCurrency } from './lib/format';
import AgentArenaPage from './pages/AgentArenaPage';
import AnalyticsPage from './pages/AnalyticsPage';
import CustomerTrackerApp from './pages/CustomerTrackerApp';
import DisruptionsPage from './pages/DisruptionsPage';
import HistoryAuditPage from './pages/HistoryAuditPage';
import OverviewPage from './pages/OverviewPage';
import PromiseTrackerPage from './pages/PromiseTrackerPage';
import RecoveryPage from './pages/RecoveryPage';
import VerificationPage from './pages/VerificationPage';
import WorkshopPage from './pages/WorkshopPage';
import { Order } from './types';

function readInitialPersona(): 'manager' | 'customer' {
  if (typeof window === 'undefined') return 'manager';
  const params = new URLSearchParams(window.location.search);
  return params.get('persona') === 'customer' ? 'customer' : 'manager';
}

export default function App() {
  const consoleState = usePravexConsole();
  const [selectedOrder, setSelectedOrder] = useState<Order | null>(null);
  const [showBoundary, setShowBoundary] = useState(false);
  const [persona, setPersona] = useState<'manager' | 'customer'>(readInitialPersona);

  useEffect(() => {
    const onPopState = () => setPersona(readInitialPersona());
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  const {
    tab,
    setTab,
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
    plannerStrategy,
    setPlannerStrategy,
    shadowCompare,
    runShadowCompare,
    load,
    refreshReplay,
    refreshBlastRadius,
    runIntakeExtract,
    confirmIntakeEvent,
    recalculateImpact,
    verifyHashChain,
    switchScenario,
    resetDemo,
    runRecovery,
    approve,
    reject,
    simulateEvent,
    runArena,
    reconcileOutbox,
  } = consoleState;

  const activeScenarioId = state?.scenario_id || scenarios?.active_scenario_id || 'S-MATH-01';
  const currency = detectCurrency(state?.currency || metrics?.currency || activeScenarioId);
  const riskCount =
    state?.readiness?.filter(
      (x) => x.readiness === 'AT_RISK' || x.readiness === 'BLOCKED' || x.readiness === 'UNKNOWN'
    ).length ?? 0;

  const switchPersona = (nextPersona: 'manager' | 'customer') => {
    setPersona(nextPersona);
    const url = new URL(window.location.href);
    if (nextPersona === 'customer') {
      url.searchParams.set('persona', 'customer');
    } else {
      url.searchParams.delete('persona');
      void load();
    }
    window.history.pushState({}, '', `${url.pathname}${url.search}`);
  };

  if (persona === 'customer') {
    return (
      <CustomerTrackerApp
        scenarioId={activeScenarioId}
        currency={currency}
        onBackToManager={() => switchPersona('manager')}
      />
    );
  }

  return (
    <div className="app-shell">
      <Sidebar
        tab={tab}
        onSelectTab={setTab}
        riskCount={riskCount}
        scenarios={scenarios}
        activeScenarioId={activeScenarioId}
        onSwitchScenario={(sid) => void switchScenario(sid)}
        onOpenBoundary={() => setShowBoundary(true)}
        busy={busy}
      />

      <main className="main-area">
        <Topbar
          tab={tab}
          scenarioId={activeScenarioId}
          currency={currency}
          stateVersion={state?.state_version}
          busy={busy}
          onReset={() => void resetDemo()}
          onRefresh={() => void load()}
          persona={persona}
          onSwitchPersona={switchPersona}
          aiIntakeEnabled={aiIntakeEnabled}
          onToggleAiIntake={() => setAiIntakeEnabled((prev) => !prev)}
          onOpenBoundary={() => setShowBoundary(true)}
        />

        <div className="content-wrap">
          <SyntheticBanner scenarioId={activeScenarioId} currency={currency} />

          {error && (
            <div className="alert error" role="alert">
              <AlertTriangle size={17} />
              <span>{error}</span>
              <button aria-label="Dismiss error" onClick={() => setError('')}>
                <XCircle size={16} />
              </button>
            </div>
          )}
          {notice && (
            <div className="alert success" role="status">
              <CheckCircle2 size={17} />
              <span>{notice}</span>
              <button aria-label="Dismiss notice" onClick={() => setNotice('')}>
                <XCircle size={16} />
              </button>
            </div>
          )}

          {tab === 'Overview' && (
            <OverviewPage
              state={state}
              metrics={metrics}
              proposal={proposal}
              trend={trend}
              currency={currency}
              busy={busy}
              onSimulateEvent={() => void simulateEvent()}
              onRunRecovery={(nav) => void runRecovery(nav)}
              onSelectTab={setTab}
              onSelectOrder={setSelectedOrder}
            />
          )}

          {tab === 'Workshop' && (
            <WorkshopPage
              state={state}
              proposal={proposal}
              recommendedActions={metrics?.recommended_plan?.actions}
              busy={busy}
              onRunRecovery={(nav) => void runRecovery(nav)}
              onSelectOrder={setSelectedOrder}
            />
          )}

          {tab === 'Disruptions' && (
            <DisruptionsPage
              state={state}
              metrics={metrics}
              blastRadius={blastRadius}
              aiIntakeEnabled={aiIntakeEnabled}
              intakeSamples={intakeSamples}
              intakeExtraction={intakeExtraction}
              intakeConfirmResult={intakeConfirmResult}
              busy={busy}
              onSimulateEvent={() => void simulateEvent()}
              onRefreshBlastRadius={() => void refreshBlastRadius()}
              onExtractIntake={(txt) => void runIntakeExtract(txt)}
              onConfirmIntake={(txt, ext) => void confirmIntakeEvent(txt, ext)}
              onClearIntake={() => setIntakeExtraction(null)}
            />
          )}

          {tab === 'Recovery' && (
            <RecoveryPage
              state={state}
              proposal={proposal}
              infeasibleDetail={infeasibleDetail}
              commitResult={commitResult}
              replay={replay}
              baselineCompare={baselineCompare}
              explanation={explanation}
              currency={currency}
              busy={busy}
              plannerStrategy={plannerStrategy}
              onChangeStrategy={setPlannerStrategy}
              shadowCompare={shadowCompare}
              onRunShadowCompare={() => void runShadowCompare()}
              onRunRecovery={(nav) => void runRecovery(nav)}
              onReject={() => void reject()}
              onOpenApprove={() => setShowApprove(true)}
            />
          )}

          {tab === 'Promise tracker' && (
            <PromiseTrackerPage state={state} proposal={proposal} replay={replay} metrics={metrics} />
          )}

          {tab === 'Verification' && (
            <VerificationPage
              state={state}
              proposal={proposal}
              arena={arena}
              currency={currency}
              busy={busy}
              onRunArena={(t) => void runArena(t)}
              onOpenApprove={() => setShowApprove(true)}
            />
          )}

          {tab === 'Agent Arena' && (
            <AgentArenaPage state={state} arena={arena} busy={busy} onRunArena={(t) => void runArena(t)} />
          )}

          {tab === 'History & audit' && (
            <HistoryAuditPage
              replay={replay}
              metrics={metrics}
              chainVerification={chainVerification}
              currency={currency}
              busy={busy}
              onRefreshReplay={() => void refreshReplay()}
              onVerifyChain={() => void verifyHashChain()}
              onReconcileOutbox={() => void reconcileOutbox()}
            />
          )}

          {tab === 'Analytics' && (
            <AnalyticsPage
              metrics={metrics}
              currency={currency}
              analyticsMode={analyticsMode}
              onChangeMode={setAnalyticsMode}
              benchmarkReport={benchmarkReport}
              benchmarkError={benchmarkError}
              onRetryBenchmark={() => void refreshBenchmarkReport()}
              distributions={distributions}
              impactData={impactData}
              impactReference={impactReference}
              onRecalculateImpact={(payload) => void recalculateImpact(payload)}
            />
          )}

          {tab === 'Engine & Benchmarks' && (
            <div>
              <div className="page-heading">
                <div>
                  <div className="eyebrow">ENGINE EVIDENCE · PLANNER V3</div>
                  <h1>Engine &amp; Benchmarks</h1>
                  <p>Measured synthetic performance: EDD-PF, CP-SAT, gap-filling calendar, independent verifier</p>
                </div>
              </div>
              <EnginePanel />
            </div>
          )}

          {tab === 'Operations Hub' && (
            <div>
              <div className="page-heading">
                <div>
                  <div className="eyebrow">V2 ROOFTOP ENGINE</div>
                  <h1>Operations Hub</h1>
                  <p>Live Planner v3 rooftop session — plan, disrupt, recover, approve, audit</p>
                </div>
              </div>
              <OperationsHub />
            </div>
          )}

          <footer className="app-footer">
            <span>PRAVEX · Promise Recovery and Assurance through Verified Execution</span>
            <span>
              Host DMS remains authoritative <i /> Local synthetic environment · Identity: local demo header adapter
            </span>
          </footer>
        </div>
      </main>

      <OrderDrawer
        order={selectedOrder}
        operations={state?.operations || []}
        readiness={state?.readiness?.find((r) => r.repair_order_id === selectedOrder?.id)}
        proposedActions={proposal?.actions || metrics?.recommended_plan?.actions || []}
        technicians={state?.technicians || []}
        onClose={() => setSelectedOrder(null)}
      />

      <ApprovalModal
        open={showApprove}
        proposal={proposal}
        currency={currency}
        approvalReason={approvalReason}
        onChangeReason={setApprovalReason}
        onClose={() => setShowApprove(false)}
        onConfirm={() => void approve()}
        busy={busy}
      />

      <ClaimBoundaryModal open={showBoundary} onClose={() => setShowBoundary(false)} />
    </div>
  );
}
