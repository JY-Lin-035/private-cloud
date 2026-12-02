export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '';
export const WS_BASE_URL = import.meta.env.VITE_WS_BASE_URL || '';
// Contact email for the homepage mail button; empty => hide the button.
// Configure via frontend/.env VITE_CONTACT_EMAIL (never hardcoded in components).
export const CONTACT_EMAIL = import.meta.env.VITE_CONTACT_EMAIL || '';

// Optional Polygon (PoS) wallet address (0x + 40 hex chars) for the homepage coffee button;
// empty or malformed => hide the button. Configure via frontend/.env VITE_DONATE_POLYGON_ADDRESS.
const rawDonatePolygon = (import.meta.env.VITE_DONATE_POLYGON_ADDRESS || '').trim();
export const DONATE_POLYGON_ADDRESS = /^0x[0-9a-fA-F]{40}$/.test(rawDonatePolygon) ? rawDonatePolygon : '';

const rawDonateBtc = (import.meta.env.VITE_DONATE_BTC_ADDRESS || '').trim();
export const DONATE_BTC_ADDRESS = /^(bc1[ac-hj-np-z02-9]{11,71}|[13][a-km-zA-HJ-NP-Z1-9]{25,34})$/.test(rawDonateBtc)
  ? rawDonateBtc
  : '';

const rawAadsId = (import.meta.env.VITE_AADS_UNIT_ID || '').trim();
export const AADS_UNIT_ID = /^\d{4,12}$/.test(rawAadsId) ? rawAadsId : '';

export function buildWebSocketUrl(path: string): string {
  const baseUrl = WS_BASE_URL || API_BASE_URL || window.location.origin;
  const base = new URL(baseUrl, window.location.origin);
  if (base.protocol === 'https:') {
    base.protocol = 'wss:';
  } else if (base.protocol === 'http:') {
    base.protocol = 'ws:';
  }
  const basePath = base.pathname.replace(/\/$/, '');
  return new URL(`${basePath}/${path.replace(/^\//, '')}`, base).toString();
}
