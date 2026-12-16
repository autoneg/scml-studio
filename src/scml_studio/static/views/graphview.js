// What the World graph shows: which measure drives node colour, size, label, ring and bars, and edge
// width and colour. The current choice lives in the browser; named presets are saved by the server.
import { useEffect, useState } from '../vendor/preact-htm.js';
import { html, api, fmt, sum } from '../lib.js';

// ---- node measures ---------------------------------------------------------
// get(data, a, step, val) -> number | undefined; `val` sums a series over the edges' time window.
const series = (data, id, k) => (data.per[id] || {})[k] || [];
const at = (k) => (data, a, step) => series(data, a.id, k)[step] ?? undefined;
const prof = (k) => (data, a) => (a.profile || {})[k];
const traded = (data, a, val) => sum(Object.entries(data.edges).filter(([k]) => k.split('|').includes(a.id)).map(([, v]) => val(v)));

export const NODE_METRICS = [
  { k: 'score', name: 'Score (now)', get: at('score'), d: 2 },
  { k: 'balance', name: 'Balance (now)', get: at('balance'), d: 0 },
  { k: 'shortfall', name: 'Shortfall quantity', get: (data, a, step, val) => val(series(data, a.id, 'shortfall_quantity')), d: 0, windowed: true },
  { k: 'traded', name: 'Quantity traded with factories', get: (data, a, step, val) => traded(data, a, val), d: 0, windowed: true },
  { k: 'exo_in', name: 'Exogenous quantity in', get: (data, a, step, val) => val((data.exo_in || {})[a.id] || []), d: 0, windowed: true },
  { k: 'exo_out', name: 'Exogenous quantity out', get: (data, a, step, val) => val((data.exo_out || {})[a.id] || []), d: 0, windowed: true },
  { k: 'inventory_input', name: 'Input inventory (now)', get: at('inventory_input'), d: 0 },
  { k: 'inventory_output', name: 'Output inventory (now)', get: at('inventory_output'), d: 0 },
  { k: 'productivity', name: 'Productivity (now)', get: at('productivity'), d: 2 },
  { k: 'shortfall_penalty_mean', name: 'Profile: shortfall penalty', get: prof('shortfall_penalty_mean'), d: 2, profile: true, unit: '× unit price, per unit not delivered' },
  { k: 'disposal_cost_mean', name: 'Profile: disposal cost', get: prof('disposal_cost_mean'), d: 2, profile: true, unit: '× unit price, per unit left over' },
  { k: 'storage_cost_mean', name: 'Profile: storage cost', get: prof('storage_cost_mean'), d: 2, profile: true, unit: '× unit price, per unit per step held' },
  { k: 'cost', name: 'Profile: production cost', get: prof('cost'), d: 1, profile: true, unit: 'per unit made' },
  { k: 'n_lines', name: 'Profile: production lines', get: prof('n_lines'), d: 0, profile: true, unit: 'units per step at most' },
];

// ---- edge measures (per seller|buyer, summed or averaged over the time window) -----------------
export const EDGE_METRICS = [
  { k: 'quantity', name: 'Quantity signed', src: 'edges', d: 0 },
  { k: 'value', name: 'Total price (quantity × unit price)', src: 'edge_value', d: 0 },
  { k: 'unit_price', name: 'Unit price (average)', d: 1, ratio: ['edge_value', 'edges'] },
  { k: 'count', name: 'Contracts signed', src: 'edge_count', d: 0 },
  { k: 'negotiations', name: 'Negotiations', src: 'neg_edges', d: 0, negotiations: true },
  { k: 'failed', name: 'Failed negotiations', src: 'neg_failed', d: 0, negotiations: true },
];

// edge values for the window: [[seller, buyer], value]
export function edgeValues(data, metric, val) {
  if (metric.ratio) {
    const [num, den] = metric.ratio;
    return Object.entries(data[den] || {}).map(([k, q]) => {
      const n = val(q);
      return [k.split('|'), n > 0 ? val((data[num] || {})[k] || []) / n : 0];
    });
  }
  return Object.entries(data[metric.src] || {}).map(([k, v]) => [k.split('|'), val(v)]);
}

export const DEFAULT_VIEW = {
  nodeColor: 'type', // 'type' | 'level' | a node measure
  nodeSize: 'score', // a node measure | 'fixed'
  nodeLabel: 'id', // 'id' | 'type' | 'id_type' | 'none'
  ring: 'shortfall', // 'shortfall' | 'none'
  // bars under and above the name: 'exo' (exogenous quantity in and out) | a node measure | 'none'
  bars: 'exo',
  topBar: 'shortfall_penalty_mean',
  edgeMetric: 'quantity',
  edgeWidth: 'variable', // 'variable' | 'fixed'
  edgeColor: 'fixed', // 'fixed' | 'metric' | 'seller'
};
const LABELS = [['id', 'Factory id'], ['type', 'Strategy'], ['id_type', 'Id and strategy'], ['none', 'None']];

export const nodeMetric = (k) => NODE_METRICS.find((m) => m.k === k);
export const edgeMetric = (k) => EDGE_METRICS.find((m) => m.k === k) || EDGE_METRICS[0];

// a sequential colour from light to dark blue, t in [0, 1]
const LO = [219, 234, 254], HI = [30, 58, 138];
export function ramp(t) {
  const x = Math.max(0, Math.min(1, Number.isFinite(t) ? t : 0));
  return `rgb(${LO.map((l, i) => Math.round(l + (HI[i] - l) * x)).join(',')})`;
}
export const RAMP_CSS = `linear-gradient(90deg, ${ramp(0)}, ${ramp(1)})`;

const VIEW_KEY = 'scml-studio.view';
function stored() {
  try { return { ...DEFAULT_VIEW, ...JSON.parse(localStorage.getItem(VIEW_KEY) || '{}') }; } catch { return { ...DEFAULT_VIEW }; }
}

// [view, setView, presets api]
export function useView() {
  const [view, setV] = useState(stored);
  const [presets, setPresets] = useState({});
  const [error, setError] = useState(null);
  useEffect(() => { api('/api/view-presets').then((r) => setPresets(r.presets || {})).catch((e) => setError(e.message)); }, []);
  const setView = (v) => { setV(v); try { localStorage.setItem(VIEW_KEY, JSON.stringify(v)); } catch { /* private mode */ } };
  const call = (p) => p.then((r) => { setPresets(r.presets || {}); setError(null); }).catch((e) => setError(e.message));
  return [view, setView, {
    presets, error,
    save: (name) => call(api(`/api/view-presets/${encodeURIComponent(name)}`, { method: 'PUT', body: view })),
    remove: (name) => call(api(`/api/view-presets/${encodeURIComponent(name)}`, { method: 'DELETE' })),
    load: (name) => presets[name] && setView({ ...DEFAULT_VIEW, ...presets[name] }),
  }];
}

// One sentence per encoding, for the caption over the graph.
export function describeView(view, hasNeg) {
  const nm = (k) => nodeMetric(k)?.name.toLowerCase();
  const em = edgeMetric(view.edgeMetric);
  const parts = [];
  parts.push(view.edgeWidth === 'variable' ? `Line width = ${em.name.toLowerCase()}` : `Lines = ${em.name.toLowerCase()} > 0`);
  if (view.edgeColor === 'metric') parts.push(`line colour = ${em.name.toLowerCase()}`);
  if (view.edgeColor === 'seller') parts.push('line colour = seller strategy');
  if (em.negotiations && !hasNeg) parts.push('(no negotiations recorded in this world)');
  parts.push(`Circle colour = ${view.nodeColor === 'type' ? 'strategy' : view.nodeColor === 'level' ? 'level' : nm(view.nodeColor)}`);
  parts.push(view.nodeSize === 'fixed' ? 'all circles the same size' : `circle size = ${nm(view.nodeSize)}`);
  if (view.ring === 'shortfall') parts.push('orange ring = shortfall this step');
  return parts.map((x) => x[0] === '(' ? x : x[0].toUpperCase() + x.slice(1)).join('. ').replace('. (', ' (') + '.';
}

function Pick({ label, value, onChange, options }) {
  return html`<label class="view-pick"><span>${label}</span>
    <select value=${value} onChange=${(e) => onChange(e.target.value)}>${options.map(([v, n]) => html`<option value=${v}>${n}</option>`)}</select></label>`;
}

// The settings panel: one select per encoding, plus named presets.
export function ViewControls({ view, setView, presets: P, hasProfiles, hasNeg }) {
  const [name, setName] = useState('');
  const [chosen, setChosen] = useState('');
  const set = (k) => (v) => setView({ ...view, [k]: v });
  const metrics = NODE_METRICS.filter((m) => hasProfiles || !m.profile).map((m) => [m.k, m.name]);
  const names = Object.keys(P.presets).sort();
  const barOptions = [['exo', 'Exogenous quantities (in and out)'], ...metrics, ['none', 'None']];
  return html`<div class="view-controls" role="group" aria-label="What the graph shows">
    <div class="view-grid">
      <${Pick} label="Circle colour" value=${view.nodeColor} onChange=${set('nodeColor')} options=${[['type', 'Strategy'], ['level', 'Level'], ...metrics]} />
      <${Pick} label="Circle size" value=${view.nodeSize} onChange=${set('nodeSize')} options=${[...metrics, ['fixed', 'Same size']]} />
      <${Pick} label="Label" value=${view.nodeLabel} onChange=${set('nodeLabel')} options=${LABELS} />
      <${Pick} label="Bars above the label" value=${view.topBar} onChange=${set('topBar')} options=${barOptions} />
      <${Pick} label="Bars under the label" value=${view.bars} onChange=${set('bars')} options=${barOptions} />
      <${Pick} label="Ring" value=${view.ring} onChange=${set('ring')} options=${[['shortfall', 'Shortfall this step'], ['none', 'None']]} />
      <${Pick} label="Lines show" value=${view.edgeMetric} onChange=${set('edgeMetric')} options=${EDGE_METRICS.map((m) => [m.k, m.name + (m.negotiations && !hasNeg ? ' (not recorded)' : '')])} />
      <${Pick} label="Line width" value=${view.edgeWidth} onChange=${set('edgeWidth')} options=${[['variable', 'By the measure'], ['fixed', 'Fixed']]} />
      <${Pick} label="Line colour" value=${view.edgeColor} onChange=${set('edgeColor')} options=${[['fixed', 'Fixed'], ['metric', 'By the measure'], ['seller', 'Seller strategy']]} />
    </div>
    <div class="view-presets">
      <label class="view-pick"><span>Saved views</span>
        <select value=${chosen} onChange=${(e) => { setChosen(e.target.value); P.load(e.target.value); }}>
          <option value="">${names.length ? 'Choose a saved view…' : 'No saved views yet'}</option>
          ${names.map((n) => html`<option value=${n}>${n}</option>`)}
        </select></label>
      ${chosen && html`<button class="btn small" onClick=${() => { P.remove(chosen); setChosen(''); }}>Delete “${chosen}”</button>`}
      <form style="display:flex;gap:6px;align-items:end" onSubmit=${(e) => { e.preventDefault(); if (name.trim()) { P.save(name.trim()); setChosen(name.trim()); setName(''); } }}>
        <label class="view-pick"><span>Save this view as</span><input value=${name} onInput=${(e) => setName(e.target.value)} placeholder="name" /></label>
        <button class="btn small primary" type="submit" disabled=${!name.trim()}>${P.presets[name.trim()] ? 'Replace' : 'Save'}</button>
      </form>
      <button class="btn small" onClick=${() => { setView({ ...DEFAULT_VIEW }); setChosen(''); }}>Default view</button>
      ${P.error && html`<span role="alert" style="color:#C2410C;font-size:12px">${P.error}</span>`}
    </div>
  </div>`;
}

export const fmtMetric = (m, v) => (v === null || v === undefined || Number.isNaN(v) ? '–' : fmt(v, m?.d ?? 2));
