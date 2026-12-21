// Accès à l'API locale. La clé Gemini reste côté serveur : le navigateur ne la voit jamais.
const WRITE_HEADERS = { 'Content-Type': 'application/json', 'X-Requested-With': 'EnglishCoach' };

export class ApiError extends Error {
  constructor(status, info) {
    super((info && info.message) || 'Erreur inattendue');
    this.status = status;
    this.info = info || {};
    this.isAI = this.info.type === 'ai';
    this.code = this.info.code;
  }
}

export async function api(path, { method = 'GET', body, signal } = {}) {
  let res;
  try {
    res = await fetch('/api' + path, {
      method,
      headers: method === 'GET' ? {} : WRITE_HEADERS,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch (e) {
    if (e.name === 'AbortError') throw e;
    throw new ApiError(0, { message: "Le serveur local d'English Coach ne répond plus. Fermez la fenêtre et relancez l'application." });
  }
  let data = null;
  try { data = await res.json(); } catch { /* corps vide */ }
  if (!res.ok) throw new ApiError(res.status, data && data.error);
  return data;
}

export const get = (p, opts) => api(p, opts);
export const post = (p, body, opts) => api(p, { ...opts, method: 'POST', body: body || {} });
export const del = (p) => api(p, { method: 'DELETE', body: {} });
