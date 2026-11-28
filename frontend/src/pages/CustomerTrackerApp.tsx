import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, Lock, RefreshCw, ShieldAlert } from 'lucide-react';
import HandoverScreen from '../components/customer/HandoverScreen';
import PromiseCardScreen from '../components/customer/PromiseCardScreen';
import VehicleStatusScreen from '../components/customer/VehicleStatusScreen';
import { api } from '../lib/api';
import { CurrencyCode, CustomerTrackerProjection, CustomerVehiclesResponse } from '../types';

type CustomerScreen = 'status' | 'promise' | 'handover';

export default function CustomerTrackerApp({
  scenarioId,
  currency,
  onBackToManager,
}: {
  scenarioId: string;
  currency: CurrencyCode;
  onBackToManager: () => void;
}) {
  const [vehiclesData, setVehiclesData] = useState<CustomerVehiclesResponse | null>(null);
  const [selectedToken, setSelectedToken] = useState<string>('');
  const [tracker, setTracker] = useState<CustomerTrackerProjection | null>(null);
  const [screen, setScreen] = useState<CustomerScreen>('status');
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState('');
  const reqSeqRef = useRef(0);

  const loadCustomerProjection = useCallback(async (preferredToken?: string) => {
    const seq = ++reqSeqRef.current;
    setLoading(true);
    setErr('');
    try {
      const list = await api<CustomerVehiclesResponse>('/api/v1/customer/vehicles');
      if (seq !== reqSeqRef.current) return;
      setVehiclesData(list);
      const tokenExists = preferredToken && list.vehicles.some((v) => v.vehicle_token === preferredToken);
      const nextToken =
        (tokenExists ? preferredToken : '') ||
        list.vehicles.find((v) => v.is_hero)?.vehicle_token ||
        list.vehicles[0]?.vehicle_token ||
        '';
      if (nextToken) {
        setSelectedToken(nextToken);
        const detail = await api<CustomerTrackerProjection>(`/api/v1/customer/tracker/${nextToken}`);
        if (seq !== reqSeqRef.current) return;
        setTracker(detail);
      } else {
        setTracker(null);
      }
    } catch (e: any) {
      if (seq === reqSeqRef.current) {
        setErr(e?.message || 'Unable to load customer promise projection');
      }
    } finally {
      if (seq === reqSeqRef.current) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadCustomerProjection(selectedToken || undefined);
  }, [scenarioId]);

  const handleSelectToken = async (token: string) => {
    const seq = ++reqSeqRef.current;
    setSelectedToken(token);
    setLoading(true);
    setErr('');
    try {
      const detail = await api<CustomerTrackerProjection>(`/api/v1/customer/tracker/${token}`);
      if (seq !== reqSeqRef.current) return;
      setTracker(detail);
    } catch (e: any) {
      if (seq === reqSeqRef.current) {
        setErr(e?.message || 'Unable to load vehicle projection');
      }
    } finally {
      if (seq === reqSeqRef.current) {
        setLoading(false);
      }
    }
  };

  return (
    <div className="cust-shell">
      <div className="cust-phone-frame">
        <header className="cust-topbar">
          <button
            type="button"
            className="btn btn-quiet btn-compact"
            aria-label="Back to Manager Console"
            onClick={onBackToManager}
          >
            <ArrowLeft size={13} />
            Manager
          </button>
          <div className="cust-badges">
            <span className="cust-readonly-badge">
              <Lock size={10} /> READ-ONLY LEDGER PROJECTION
            </span>
            <span className={`currency-chip ${currency.toLowerCase()}`}>
              {currency === 'INR' ? 'INR ₹' : 'USD $'}
            </span>
          </div>
        </header>

        <div className="synthetic-banner cust-synth-banner" role="note" aria-label="Synthetic data disclosure">
          <ShieldAlert size={14} />
          <div>
            <strong>SYNTHETIC DATA — DEMONSTRATION ONLY</strong>
            <span>
              Same SQLite ledger · Commit authority: None · Zero real PII ({tracker?.scenario_id || scenarioId})
            </span>
          </div>
        </div>

        <div className="cust-selector-row">
          <label htmlFor="cust-vehicle-select">Tokenised vehicle</label>
          <div className="cust-selector-controls">
            <select
              id="cust-vehicle-select"
              aria-label="Tokenised vehicle selector"
              value={selectedToken}
              onChange={(e) => void handleSelectToken(e.target.value)}
            >
              {(vehiclesData?.vehicles || []).map((v) => (
                <option key={v.vehicle_token} value={v.vehicle_token}>
                  {v.vehicle_token} · {v.archetype} ({v.ro_id})
                </option>
              ))}
            </select>
            <button
              type="button"
              className="icon-button"
              aria-label="Refresh customer projection"
              title="Refresh read-only projection"
              onClick={() => void loadCustomerProjection(selectedToken || undefined)}
              disabled={loading}
            >
              <RefreshCw size={15} />
            </button>
          </div>
        </div>

        {err && (
          <div className="alert error" role="alert">
            <span>{err}</span>
          </div>
        )}

        <nav className="cust-tabs" role="tablist" aria-label="Customer tracker screens">
          <button
            type="button"
            role="tab"
            aria-selected={screen === 'status'}
            className={screen === 'status' ? 'active' : ''}
            onClick={() => setScreen('status')}
          >
            My vehicle status
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={screen === 'promise'}
            className={screen === 'promise' ? 'active' : ''}
            onClick={() => setScreen('promise')}
          >
            Promise card
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={screen === 'handover'}
            className={screen === 'handover' ? 'active' : ''}
            onClick={() => setScreen('handover')}
          >
            Handover
          </button>
        </nav>

        <main className="cust-main">
          {!tracker ? (
            <div className="cust-card">Loading read-only projection…</div>
          ) : screen === 'status' ? (
            <VehicleStatusScreen tracker={tracker} />
          ) : screen === 'promise' ? (
            <PromiseCardScreen tracker={tracker} />
          ) : (
            <HandoverScreen tracker={tracker} />
          )}
        </main>

        <footer className="cust-footer">
          Read-only projection · v{tracker?.state_version ?? vehiclesData?.state_version ?? '—'} · No commit authority
        </footer>
      </div>
    </div>
  );
}
