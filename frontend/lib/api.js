// Thin client for the NeuroScan FastAPI service. There is deliberately NO offline
// fallback: if the backend is unavailable the UI says so instead of inventing results.
export const API_BASE = (process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');

async function req(path, opts = {}) {
  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, opts);
  } catch (e) {
    throw new Error(`Cannot reach the inference service at ${API_BASE}. Is the backend running?`);
  }
  const ct = res.headers.get('content-type') || '';
  const body = ct.includes('application/json') ? await res.json() : await res.text();
  if (!res.ok) throw new Error(typeof body === 'object' ? body.detail || JSON.stringify(body) : body);
  return body;
}

export const api = {
  health: () => req('/api/v1/health'),
  modelCard: () => req('/api/v1/model-card'),
  studies: () => req('/api/v1/studies'),
  study: (id) => req(`/api/v1/studies/${id}`),
  deleteStudy: (id) => req(`/api/v1/studies/${id}`, { method: 'DELETE' }),
  feedback: () => req('/api/v1/feedback/summary'),
  review: (id, payload) =>
    req(`/api/v1/studies/${id}/review`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  analyze: (file, { force = false, reference = '' } = {}) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('force', String(force));
    if (reference) fd.append('reference', reference);
    return req('/api/v1/analyze', { method: 'POST', body: fd });
  },
};

export const fmt = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v) ? 'n/a' : Number(v).toFixed(d));
export const pct = (v, d = 1) => (v === null || v === undefined ? 'n/a' : `${(v * 100).toFixed(d)}%`);
