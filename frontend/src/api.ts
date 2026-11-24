const BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set('Content-Type', 'application/json');
  headers.set('X-Tenant-ID', 'tenant-demo');
  headers.set('X-Rooftop-ID', 'roof-demo');
  headers.set('X-Actor-ID', 'demo-manager');
  headers.set('X-Role', 'service_manager');
  const response = await fetch(`${BASE}${path}`, { ...init, headers });
  const data = await response.json().catch(() => ({ detail: { message: 'Unexpected server response' } }));
  if (!response.ok) {
    const detail = data.detail || {};
    const codeTag = detail.occ_code ? `${detail.occ_code} / ${detail.code}` : detail.code;
    const msg = detail.message || detail.code || `Request failed (${response.status})`;
    throw new Error(codeTag && !msg.includes(codeTag) ? `${msg} (${codeTag})` : msg);
  }
  return data as T;
}
