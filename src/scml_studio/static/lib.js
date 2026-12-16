// Shared helpers: API calls, routing, formatting and small SVG charts.
import { html, useEffect, useRef, useState } from './vendor/preact-htm.js';

export { html };

// ---- API ---------------------------------------------------------------
export async function api(path, { method = 'GET', body, params } = {}) {
  let url = path;
  if (params) url += '?' + new URLSearchParams(params).toString();
  const res = await fetch(url, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch (e) { /* not json */ }
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
  }
  return res.json();
}

// fetch on mount and whenever deps change; `every` (ms) keeps polling
export function useApi(fn, deps, every = 0) {
  const [state, set] = useState({ data: null, error: null, loading: true });
  const tick = useRef(0);
  useEffect(() => {
    let alive = true;
    const run = () => fn().then(
      (data) => alive && set({ data, error: null, loading: false }),
      (error) => alive && set((s) => ({ data: s.data, error, loading: false })),
    );
    run();
    const id = every ? setInterval(run, every) : null;
    return () => { alive = false; if (id) clearInterval(id); };
  }, [...deps, every, tick.current]);
  return [state, () => { tick.current += 1; set((s) => ({ ...s })); }];
}

// ---- routing -------------------------------------------------------------
export function parseHash() {
  const h = location.hash.replace(/^#/, '') || '/';
  const [path, q] = h.split('?');
  return { path, params: Object.fromEntries(new URLSearchParams(q || '')) };
}
export function href(path, params) {
  const q = params ? '?' + new URLSearchParams(params).toString() : '';
  return '#' + path + q;
}
export function go(path, params) { location.hash = href(path, params); }

// ---- formatting ----------------------------------------------------------
export const fmt = (v, d = 2) => (v === null || v === undefined || Number.isNaN(v) ? '–' : Number(v).toFixed(d));
// `pkg.module.GreedyOneShotAgent` -> `Greedy`, but a name that would become too short stays whole (`MyAgent`)
export const shortType = (t) => {
  const name = (t || '?').split('.').pop();
  const short = name.replace(/(OneShotAgent|StdAgent|Agent)$/, '');
  return short.length > 2 ? short : name;
};
export const baseName = (p) => (p || '').split(/[\\/]/).filter(Boolean).pop() || p;
export const sum = (a) => a.reduce((s, x) => s + (x || 0), 0);
export const mean = (a) => (a.length ? sum(a) / a.length : null);

// Categorical palette for agent types: neighbours differ in lightness too.
export const PALETTE = ['#1D4ED8', '#B45309', '#7DA2FF', '#F5B97A', '#0F766E', '#7C3AED', '#64748B', '#DB2777', '#65A30D', '#0891B2'];
export function typeColors(types) {
  const uniq = [...new Set(types)].sort();
  return Object.fromEntries(uniq.map((t, i) => [t, PALETTE[i % PALETTE.length]]));
}

// ---- SVG charts ----------------------------------------------------------
export function path(values, w, h, lo, hi, pad = 4) {
  const pts = values.map((v, i) => [i, v]).filter(([, v]) => v !== null && v !== undefined && !Number.isNaN(v));
  if (!pts.length) return '';
  const vs = pts.map((p) => p[1]);
  const mn = lo ?? Math.min(...vs), mx = hi ?? Math.max(...vs), span = (mx - mn) || 1;
  const n = Math.max(1, values.length - 1);
  return pts.map(([i, v], k) => (k ? 'L' : 'M') + (i * w / n).toFixed(1) + ' ' + (h - pad - (v - mn) / span * (h - 2 * pad)).toFixed(1)).join(' ');
}

// A small multi-series line chart with a step cursor.
// marks: optional vertical markers [{ at, title }] at a (fractional) step index, e.g. strategy switches
export function LineChart({ series, height = 90, cursor = null, label = 'chart', zero = false, dots = false, marks = null }) {
  const W = 300;
  const all = series.flatMap((s) => s.values.filter((v) => v !== null && v !== undefined));
  if (!all.length) return html`<div class="muted" style="height:${height}px;display:flex;align-items:center;justify-content:center;font-size:12px">no data yet</div>`;
  let lo = Math.min(...all), hi = Math.max(...all);
  if (zero) lo = Math.min(0, lo);
  const n = Math.max(1, Math.max(...series.map((s) => s.values.length)) - 1);
  const cx = cursor === null ? null : (cursor * W / n).toFixed(1);
  return html`<svg viewBox="0 0 ${W} ${height}" preserveAspectRatio="none" style="width:100%;height:${height}px;display:block" role="img" aria-label=${label}>
    ${series.map((s) => html`<path d=${path(s.values, W, height, lo, hi)} fill="none" stroke=${s.color} stroke-width="2" vector-effect="non-scaling-stroke" />`)}
    ${dots && series.map((s) => s.values.map((v, i) => (v === null || v === undefined ? null : html`<rect x=${(n === 0 ? W / 2 : i * W / n) - 3} y=${height - 4 - (v - lo) / ((hi - lo) || 1) * (height - 8) - 3} width="6" height="6" fill=${s.color} />`)))}
    ${(marks || []).map((m) => { const mx = (Math.max(0, Math.min(n, m.at)) * W / n).toFixed(1); return html`<g><line x1=${mx} x2=${mx} y1="0" y2=${height} stroke="#C2410C" stroke-width="1.5" stroke-dasharray="4 3" vector-effect="non-scaling-stroke" /><line x1=${mx} x2=${mx} y1="0" y2=${height} stroke="transparent" stroke-width="8" vector-effect="non-scaling-stroke"><title>${m.title || ''}</title></line></g>`; })}
    ${cx !== null && html`<line x1=${cx} x2=${cx} y1="0" y2=${height} stroke="#16181D" stroke-dasharray="2 3" vector-effect="non-scaling-stroke" />`}
  </svg>
  <div style="display:flex;justify-content:space-between;font-size:10px;color:#5A5E68" class="mono"><span>${fmt(lo)}</span><span>${fmt(hi)}</span></div>`;
}

export function Legend({ items }) {
  return html`<div class="legend">${items.map((i) => html`<span><span class="dot" style="background:${i.color}"></span>${i.name}</span>`)}</div>`;
}

export function StatusChip({ status }) {
  const cls = { finished: 'ok', running: 'run', external: 'run', paused: 'warn', stopped: 'warn', error: 'warn', new: 'idle' }[status] || 'idle';
  const text = { finished: 'Finished', running: 'Running', external: 'Live (your code)', paused: 'Paused', stopped: 'Stopped', error: 'Error', new: 'Not started' }[status] || status;
  return html`<span class=${'chip ' + cls}>${text}</span>`;
}

export function Icon({ name, size = 16, color = 'currentColor' }) {
  const p = {
    back: html`<path d="M11 3L5 8l6 5" stroke=${color} stroke-width="2" fill="none" />`,
    fwd: html`<path d="M5 3l6 5-6 5" stroke=${color} stroke-width="2" fill="none" />`,
    play: html`<path d="M3 2l11 6-11 6z" fill=${color} />`,
    pause: html`<g fill=${color}><rect x="3" y="2" width="3.5" height="12" /><rect x="9.5" y="2" width="3.5" height="12" /></g>`,
    end: html`<g fill=${color}><path d="M2 2l9 6-9 6z" /><rect x="11.5" y="2" width="2.5" height="12" /></g>`,
    close: html`<path d="M3 3l10 10M13 3L3 13" stroke=${color} stroke-width="2" />`,
  }[name];
  return html`<svg width=${size} height=${size} viewBox="0 0 16 16" aria-hidden="true">${p}</svg>`;
}

export function Logo() {
  return html`<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><circle cx="5" cy="13" r="3.5" fill="#7DA2FF"></circle><circle cx="13" cy="6" r="3.5" fill="#F4F3EE"></circle><circle cx="13" cy="20" r="3.5" fill="#F4F3EE"></circle><circle cx="21" cy="13" r="3.5" fill="#F59E5B"></circle><path d="M5 13L13 6M5 13L13 20M13 6L21 13M13 20L21 13" stroke="#F4F3EE" stroke-width="1.2" opacity=".6"></path></svg>`;
}

export function ErrorBox({ error }) {
  if (!error) return null;
  return html`<div class="error" role="alert">${String(error.message || error)}</div>`;
}

export function Modal({ title, onClose, children, wide = false }) {
  useEffect(() => {
    const k = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', k);
    return () => window.removeEventListener('keydown', k);
  }, []);
  return html`<div class="scrim" onClick=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div class=${'modal' + (wide ? ' wide' : '')} role="dialog" aria-modal="true" aria-label=${title}>
      <header><h2 style="font-size:18px">${title}</h2><button class="btn icon" aria-label="Close" onClick=${onClose}><${Icon} name="close" /></button></header>
      ${children}
    </div>
  </div>`;
}
