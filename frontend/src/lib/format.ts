import { CurrencyCode } from '../types';

export const formatTime = (n: number): string => {
  const h = Math.floor(n / 60);
  const m = n % 60;
  return `${h % 12 || 12}:${String(m).padStart(2, '0')} ${h >= 12 ? 'PM' : 'AM'}`;
};

export const detectCurrency = (scenarioOrCurrency?: string | null): CurrencyCode => {
  if (!scenarioOrCurrency) return 'USD';
  const upper = scenarioOrCurrency.toUpperCase();
  if (upper.includes('INR') || upper.startsWith('BLR')) return 'INR';
  return 'USD';
};

export const formatMoney = (n: number, currency: CurrencyCode = 'USD'): string => {
  const abs = Math.abs(n);
  if (currency === 'INR') {
    const formatted = abs.toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
    return n < 0 ? `-₹${formatted}` : `₹${formatted}`;
  }
  const formatted = abs.toFixed(2);
  return n < 0 ? `-$${formatted}` : `$${formatted}`;
};

export const formatSignedMoney = (n: number, currency: CurrencyCode = 'USD'): string => {
  const prefix = n >= 0 ? '+' : '-';
  const abs = Math.abs(n);
  if (currency === 'INR') {
    return `${prefix}₹${abs.toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: 2 })}`;
  }
  return `${prefix}$${abs.toFixed(2)}`;
};
