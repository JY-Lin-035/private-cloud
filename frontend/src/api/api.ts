import axios from 'axios';
import { API_BASE_URL } from '../config/api';
import { purgeMediaCache } from '../utils/mediaCache';

export const api = axios.create({
  baseURL: API_BASE_URL,
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Response interceptor for error handling
const publicPaths = ['/', '/login', '/forget-password', '/register'];
const PASSWORD_MUTATION_PATHS = [
  '/api/accounts/register',
  '/api/accounts/resetPW',
  '/api/accounts/modifyPW',
  '/api/accounts/modifyPassword',
];
const WAF_PASSWORD_REJECT_MSG =
  '此密碼曾出現在公開外洩資料庫或觸發安全防護規則，為保護帳號安全請更換一組更獨特的密碼！';

function isPasswordMutationUrl(url?: string): boolean {
  if (!url) return false;
  return PASSWORD_MUTATION_PATHS.some((p) => url === p || url.endsWith(p));
}

function isWafHtml403(error: any): boolean {
  if (error?.response?.status !== 403) return false;
  const ct = String(error.response.headers?.['content-type'] || '').toLowerCase();
  if (ct.includes('text/html')) return true;
  return typeof error.response.data === 'string' && /<html|cloudflare/i.test(error.response.data);
}

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const reqUrl: string | undefined = error?.config?.url;

    // 1. Same-origin password mutation blocked directly by Cloudflare WAF (e.g. Password Leaked -> 403 HTML)
    if (isPasswordMutationUrl(reqUrl) && isWafHtml403(error)) {
      const wafErr: Error & { status?: number } = new Error(WAF_PASSWORD_REJECT_MSG);
      wafErr.status = 403;
      return Promise.reject(wafErr);
    }

    // 2. Cross-origin password mutation (e.g. /modifyPW with host-only API cookie) where Cloudflare 403
    //    lacks CORS headers and surfaces as `!error.response`: probe /health to separate WAF block from offline.
    if (isPasswordMutationUrl(reqUrl) && !error?.response) {
      try {
        const probeUrl = `${API_BASE_URL || ''}/health`;
        const ctrl = new AbortController();
        const timer = window.setTimeout(() => ctrl.abort(), 3000);
        const probe = await fetch(probeUrl, { cache: 'no-store', signal: ctrl.signal });
        window.clearTimeout(timer);
        if (probe.ok) {
          const wafErr: Error & { status?: number } = new Error(WAF_PASSWORD_REJECT_MSG);
          wafErr.status = 403;
          return Promise.reject(wafErr);
        }
      } catch {
        // Genuine network / server outage
      }
      return Promise.reject(new Error('網路連線異常，請檢查網路後再試'));
    }

    if (error.response?.status === 401) {
      if (publicPaths.includes(window.location.pathname) && error.response?.data?.detail && error.response?.data?.detail !== "Unauthorized") {
        return Promise.reject(new Error(error.response?.data?.message ?? error.response?.data?.detail));
      }
      else if (!publicPaths.includes(window.location.pathname)) {
        // Unauthorized - drop cached media, clear localStorage, redirect to login
        purgeMediaCache();
        localStorage.clear();
        window.location.href = '/';
      }
      else {
        return Promise.reject(new Error("發生未預期的錯誤請稍後再試"));
      }
    }

    const message =
      error.response?.status === 400 ? error.response?.data?.error ?? error.response?.data?.detail ?? "發生錯誤，請稍後再試" :
        error.response?.status === 429 ? "請求過多，請稍後再試" :
          error.response?.status >= 500 ? "伺服器錯誤，請稍後再試" :
            error.response?.data?.detail ?? "發生錯誤，請稍後再試";

    const wrapped: Error & { status?: number } = new Error(message);
    wrapped.status = error.response?.status;
    return Promise.reject(wrapped);
  }
);
