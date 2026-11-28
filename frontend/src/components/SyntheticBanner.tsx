import { Activity } from 'lucide-react';
import { CurrencyCode } from '../types';

export default function SyntheticBanner({
  scenarioId,
  currency,
}: {
  scenarioId: string;
  currency: CurrencyCode;
}) {
  return (
    <div className="synthetic-banner">
      <div className="banner-icon">
        <Activity size={17} />
      </div>
      <div>
        <b>SYNTHETIC DATA — DEMONSTRATION ONLY</b>
        <span>
          All repair orders, supplier offers, events and {currency} ledger values are simulated. No live Tekion / ARC
          connection. Local demo header identity only.
        </span>
      </div>
      <span className={`currency-pill ${currency.toLowerCase()}`}>
        {currency === 'INR' ? 'INR ₹ ONLY' : 'USD $ ONLY'}
      </span>
      <span className="scenario-tag">{scenarioId || 'S-MATH-01'}</span>
    </div>
  );
}
