export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

export async function api(path, opts = {}) {
  let res;
  try {
    res = await fetch(path, { ...opts, headers: { 'Content-Type': 'application/json', ...(opts.headers || {}) } });
  } catch (e) {
    throw new ApiError('Sunucuya ulaşılamıyor', 0);
  }
  if (res.status === 401) throw new ApiError('Yetkisiz erişim (401): kullanıcı adı/şifre', 401);
  if (!res.ok) {
    let detail = res.statusText;
    try { const j = await res.json(); if (j && j.detail) detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch (_) {}
    throw new ApiError(detail, res.status);
  }
  const type = res.headers.get('content-type') || '';
  return type.includes('json') ? res.json() : res.text();
}

export const command = (action, extra = {}) =>
  api('/api/command', { method: 'POST', body: JSON.stringify({ action, ...extra }) });

export const getState = () => api('/api/state');
export const getClasses = () => api('/api/classes');
export const getMedia = () => api('/api/media');
export const getModels = () => api('/api/models');
export const selectModel = (id, prompts) =>
  api('/api/model', { method: 'POST', body: JSON.stringify({ id, prompts }) });
export const getSummary = () => api('/api/summary');
export const getLogs = (q, limit, offset) =>
  api(`/api/logs?q=${encodeURIComponent(q || '')}&limit=${limit}&offset=${offset}`);
export const wipeAll = () => api('/api/wipe', { method: 'DELETE' });
export const notifyTest = () => api('/api/notify/test', { method: 'POST' });
