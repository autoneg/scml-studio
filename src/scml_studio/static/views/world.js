// The World view: who trades with whom, what is going wrong, and run controls.
import { useEffect, useMemo, useRef, useState } from '../vendor/preact-htm.js';
import { html, api, go, fmt, shortType, typeColors, PALETTE, mean, sum, LineChart, Legend, StatusChip, Icon, ErrorBox, Modal } from '../lib.js';
import { useView, ViewControls, describeView, nodeMetric, edgeMetric, edgeValues, ramp, RAMP_CSS, fmtMetric } from './graphview.js';

const SPEEDS = [['Slow', 1.0], ['Normal', 0.3], ['Fast', 0.05], ['Max', 0]];
const EXO_IN = '#1D4ED8', EXO_OUT = '#B45309';
const money = (v) => (v === null || v === undefined || Number.isNaN(v) ? '–' : Math.round(v).toLocaleString('en-US'));

// colours of a measure's bar above / under the name (exogenous bars keep EXO_IN / EXO_OUT)
const PROF_C = '#6D28D9', UNDER_C = '#0F766E';
// The profile factors a factory carries (scml OneShotProfile). `unit` says what the number is measured in.
const PROFILE = [
  { k: 'shortfall_penalty_mean', name: 'Shortfall penalty', dev: 'shortfall_penalty_dev', unit: '× unit price, per unit not delivered', d: 2 },
  { k: 'disposal_cost_mean', name: 'Disposal cost', dev: 'disposal_cost_dev', unit: '× unit price, per unit left over', d: 2 },
  { k: 'storage_cost_mean', name: 'Storage cost', dev: 'storage_cost_dev', unit: '× unit price, per unit per step held', d: 2 },
  { k: 'cost', name: 'Production cost', unit: 'per unit made', d: 1 },
  { k: 'n_lines', name: 'Production lines', unit: 'units per step at most', d: 0 },
  { k: 'idle_line_cost', name: 'Idle line cost', unit: 'per idle line per step', d: 2 },
];
const profOf = (a) => (a && a.profile) || null;
const fmtProf = (f, v) => (v === null || v === undefined ? '–' : fmt(v, f.d));

// exogenous quantity and value of one factory at a step: {inQ, inV, outQ, outV}
function exoAt(data, id, step) {
  const g = (k) => ((data[k] || {})[id] || [])[step] || 0;
  return { inQ: g('exo_in'), inV: g('exo_in_value'), outQ: g('exo_out'), outV: g('exo_out_value') };
}
// can this factory get exogenous contracts at all (std middle levels never do)
function hasExo(data, id) {
  const lvl = data.agents.find((a) => a.id === id)?.level;
  return lvl === null || lvl === undefined || data.n_levels <= 2 || lvl === 0 || lvl === data.n_levels - 1;
}

export function WorldView({ path, liveId }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [t, setT] = useState(null); // viewed step index (0-based); null = follow the latest
  const [sel, setSel] = useState(null);
  const [negId, setNegId] = useState(null);
  const [mode, setMode] = useState('step'); // step | cumulative
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(null);
  const pending = useRef(false);
  const [meta, setMeta] = useState(null);
  const liveKey = data?.live ? `${data.live.kind}|${data.live.year ?? ''}` : null;
  useEffect(() => {
    if (!liveKey) return;
    const [track, year] = liveKey.split('|');
    api('/api/agents', { params: year ? { track, year } : { track } }).then(setMeta, () => {});
  }, [liveKey]);

  const load = async () => {
    if (pending.current) return;
    pending.current = true;
    try {
      const d = liveId ? await api(`/api/live/${liveId}/summary`) : await api('/api/world', { params: { path } });
      setData(d);
      setError(null);
    } catch (e) { setError(e); } finally { pending.current = false; }
  };
  useEffect(() => { load(); }, [path, liveId]);

  // live worlds: follow server events and refetch when something changed
  useEffect(() => {
    if (!liveId) return undefined;
    const es = new EventSource(`/api/live/${liveId}/events`);
    let timer = null;
    es.onmessage = () => { if (!timer) timer = setTimeout(() => { timer = null; load(); }, 250); };
    return () => { es.close(); if (timer) clearTimeout(timer); };
  }, [liveId]);

  if (error && !data) return html`<main class="page"><${ErrorBox} error=${error} /><a href="#/">Back to the library</a></main>`;
  if (!data) return html`<main class="page"><div class="empty">Loading world…</div></main>`;

  const T = data.steps_done;
  const step = T === 0 ? 0 : Math.min(t ?? T - 1, T - 1);
  const live = data.live;
  const factories = data.agents.filter((a) => !a.system);
  const focus = (data.focus || []).find((f) => factories.some((a) => a.id === f));
  const selected = sel && factories.find((a) => a.id === sel) ? sel : focus || factories[0]?.id;

  const act = async (action, body = {}, quiet = false) => {
    setBusy(true); setNote(null);
    try {
      const r = await api(`/api/live/${liveId}/${action}`, { method: 'POST', body });
      if (action === 'fork') { go('/live', { id: r.id }); return; }
      if (action === 'checkpoint') setNote(`Checkpoint saved at step ${r.current_step}.`);
      await load();
      return r;
    } catch (e) { if (quiet) throw e; setNote(String(e.message || e)); } finally { setBusy(false); }
  };
  const resume = async (fork) => {
    setBusy(true);
    try {
      const r = await api('/api/live/resume', { method: 'POST', body: { path, fork, step: fork ? step + 1 : null } });
      go('/live', { id: r.id });
    } catch (e) { setNote(String(e.message || e)); setBusy(false); }
  };

  const playing = live?.status === 'running';
  const canControl = live && live.status !== 'external' && live.status !== 'finished' && live.status !== 'error';
  const forward = () => {
    if (step < T - 1) setT(step + 1);
    else if (canControl && !playing) { setT(null); act('step'); }
  };
  const back = () => setT(Math.max(0, step - 1));

  return html`
    <section class="runbar" aria-label="Run controls">
      <div style="display:flex;gap:6px">
        <button class="btn icon" aria-label="Previous step" onClick=${back} disabled=${step <= 0}><${Icon} name="back" /></button>
        ${live && html`<button class="btn primary" onClick=${() => { setT(null); act(playing ? 'pause' : 'play'); }} disabled=${busy || !canControl}>
          <${Icon} name=${playing ? 'pause' : 'play'} size=${14} /> ${playing ? 'Pause' : 'Play'}</button>`}
        <button class="btn icon" aria-label=${step < T - 1 ? 'Next step' : 'Run one step'} onClick=${forward} disabled=${busy || (step >= T - 1 && (!canControl || playing))}><${Icon} name="fwd" /></button>
        ${canControl && html`<button class="btn" onClick=${async () => { setT(null); await api(`/api/live/${liveId}/speed`, { method: 'POST', body: { delay: 0 } }); act('play'); }} disabled=${busy || playing} title="Run to the last step as fast as possible"><${Icon} name="end" size=${14} /> To end</button>`}
      </div>
      <div class="scrub">
        <label for="step-range">
          <span>Step <b class="mono" style="color:var(--ink)">${T ? step + 1 : 0}</b> of ${data.n_steps}${T < data.n_steps ? html` · ${T} run so far` : ''}</span>
          ${live && html`<span style="display:flex;gap:8px;align-items:center"><${StatusChip} status=${live.status} />${t !== null && step < T - 1 && html`<button class="linkish" onClick=${() => setT(null)}>follow latest</button>`}</span>`}
        </label>
        <input id="step-range" type="range" min="0" max=${Math.max(0, T - 1)} value=${step} disabled=${T <= 1}
          onInput=${(e) => setT(+e.target.value)} />
        <${ShortfallTicks} data=${data} />
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        ${canControl && html`<label class="field" style="flex-direction:row;align-items:center;gap:6px"><span class="muted" style="font-size:12px">Speed</span>
          <select class="input" style="height:44px;width:auto" value=${live.delay} onChange=${(e) => act('speed', { delay: +e.target.value })}>
            ${SPEEDS.map(([n, v]) => html`<option value=${v} selected=${Math.abs(live.delay - v) < 1e-6}>${n}</option>`)}
          </select></label>`}
        ${live && live.status !== 'external' && html`<button class="btn" onClick=${() => act('checkpoint')} disabled=${busy || playing}>Save checkpoint</button>`}
        ${live && live.status !== 'external' && html`<button class="btn" onClick=${() => act('fork', { step: step + 1 })} disabled=${busy || playing || !live.checkpoints.length}
          title="Start a copy of this world from the last checkpoint at or before the viewed step">Fork from here</button>`}
        ${!live && data.checkpoints?.length > 0 && html`
          ${T < data.n_steps && html`<button class="btn primary" onClick=${() => resume(false)} disabled=${busy}>Continue this run</button>`}
          <button class="btn" onClick=${() => resume(true)} disabled=${busy}>Fork from step ${step + 1}</button>`}
      </div>
      ${note && html`<div class="muted" role="status" style="flex-basis:100%;font-size:13px">${note}</div>`}
      ${live?.error && html`<div class="error" style="flex-basis:100%">${live.error}</div>`}
    </section>
    ${T === 0
      ? html`<main class="page"><div class="card empty">Nothing has happened yet. Press Play or step forward to start the world.</div></main>`
      : html`<${WorldBody} data=${data} step=${step} selected=${selected} onSelect=${setSel} mode=${mode} setMode=${setMode} onNeg=${setNegId}
          switcher=${live && live.switchable && live.status === 'paused' && T < data.n_steps ? { act, busy, kind: live.kind, agents: switchOptions(meta) } : null} />`}
    ${negId && html`<${NegotiationModal} id=${negId} path=${path} liveId=${liveId} data=${data} onClose=${() => setNegId(null)} />`}
  `;
}

function totalShortfall(data, i) {
  return sum(Object.values(data.per).map((p) => (p.shortfall_quantity || [])[i] || 0));
}

function ShortfallTicks({ data }) {
  const T = data.steps_done;
  if (T < 2) return html`<div style="height:6px"></div>`;
  const tot = [...Array(T).keys()].map((i) => totalShortfall(data, i));
  const thr = Math.max(1, mean(tot) * 1.5);
  return html`<svg viewBox="0 0 300 6" preserveAspectRatio="none" style="width:100%;height:6px" aria-hidden="true">
    ${tot.map((v, i) => v > thr && html`<rect x=${(i * 297 / (T - 1)).toFixed(1)} y="0" width="3" height="6" fill="#C2410C" />`)}
  </svg>`;
}

function WorldBody({ data, step, selected, onSelect, mode, setMode, onNeg, switcher }) {
  const factories = data.agents.filter((a) => !a.system);
  const allTypes = [...factories.map((a) => a.type), ...(data.switches || []).flatMap((x) => [x.from, x.to])];
  const typeKey = allTypes.join('|');
  const colors = useMemo(() => typeColors(allTypes), [data.name, typeKey]);
  const [view, setView, presets] = useView();
  const [showView, setShowView] = useState(false);
  const hasProfiles = factories.some((a) => profOf(a));
  const hasNeg = Object.keys(data.neg_edges || {}).length > 0;
  // measures that need data this world lacks fall back to the default
  const usable = (k, dflt) => { const m = nodeMetric(k); return m && m.profile && !hasProfiles ? dflt : k; };
  const v = { ...view, nodeColor: usable(view.nodeColor, 'type'), nodeSize: usable(view.nodeSize, 'score'), topBar: usable(view.topBar, 'none'), bars: usable(view.bars, 'none') };
  const cm = nodeMetric(v.nodeColor);
  return html`<main class="page">
    <div class="row" style="align-items:flex-start">
      <section class="card grow" aria-label="Supply chain">
        <div style="display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 18px;margin-bottom:8px">
          <h1 style="font-size:18px">Who trades with whom at step ${step + 1}</h1>
          <span class="muted" style="font-size:13px">${describeView(v, hasNeg)}
            <${BarCaption} k=${v.topBar} where="above" color=${PROF_C} /><${BarCaption} k=${v.bars} where="under" color=${UNDER_C} /> Click a factory to see its profile.</span>
          <div style="margin-left:auto;display:flex;gap:6px;align-items:center" role="group" aria-label="Edges and view">
            <button class=${'btn small' + (mode === 'step' ? ' primary' : '')} onClick=${() => setMode('step')}>This step</button>
            <button class=${'btn small' + (mode === 'cumulative' ? ' primary' : '')} onClick=${() => setMode('cumulative')}>Up to this step</button>
            <button class=${'btn small' + (showView ? ' primary' : '')} aria-expanded=${showView} onClick=${() => setShowView(!showView)} title="Choose what colours, sizes, labels and lines show; save it by name">View…</button>
          </div>
        </div>
        ${showView && html`<${ViewControls} view=${view} setView=${setView} presets=${presets} hasProfiles=${hasProfiles} hasNeg=${hasNeg} />`}
        <${Graph} data=${data} step=${step} selected=${selected} onSelect=${onSelect} colors=${colors} mode=${mode} view=${v} />
        ${v.nodeColor === 'type' || v.edgeColor === 'seller' ? html`<${Legend} items=${Object.entries(colors).map(([name, color]) => ({ name: shortType(name), color }))} />` : null}
        ${v.nodeColor === 'level' && html`<${Legend} items=${[...Array(Math.max(1, data.n_levels)).keys()].map((l) => ({ name: `level ${l}`, color: PALETTE[l % PALETTE.length] }))} />`}
        ${cm && html`<${RampLegend} label=${cm.name} />`}
      </section>
      <aside class="side stack" aria-label="Insights">
        <${Insights} data=${data} step=${step} />
        <${SwitchLog} data=${data} onSelect=${onSelect} />
        <${AgentPanel} data=${data} step=${step} id=${selected} onNeg=${onNeg} switcher=${switcher} colors=${colors} />
      </aside>
    </div>
    <${Charts} data=${data} step=${step} colors=${colors} />
    <${WorldInfo} data=${data} />
  </main>`;
}

function BarCaption({ k, where, color }) {
  if (k === 'exo') return html` Bars ${where} the name = exogenous quantity (<span style="color:${EXO_IN}">■</span> bought from SELLER, <span style="color:${EXO_OUT}">■</span> sold to BUYER).`;
  const m = nodeMetric(k);
  return m ? html` <span style="color:${color}">■</span> ${where[0].toUpperCase() + where.slice(1)} the name = ${m.name.toLowerCase()}${m.unit ? ` (${m.unit})` : ''}.` : null;
}

function RampLegend({ label }) {
  return html`<div class="muted" style="display:flex;gap:8px;align-items:center;font-size:12px;margin-top:6px">
    <span>${label}: low</span><span style=${`display:inline-block;width:120px;height:8px;border-radius:4px;background:${RAMP_CSS}`}></span><span>high (this world)</span></div>`;
}

// [lo, hi] of values, ignoring missing ones
function span(values) {
  const xs = values.filter((x) => x !== undefined && x !== null && Number.isFinite(x));
  return xs.length ? [Math.min(...xs), Math.max(...xs)] : [0, 0];
}
const norm = ([lo, hi], v) => (hi > lo ? (v - lo) / (hi - lo) : 0.5);

function Graph({ data, step, selected, onSelect, colors, mode, view }) {
  const factories = data.agents.filter((a) => !a.system);
  const L = Math.max(1, data.n_levels);
  const byLevel = [...Array(L).keys()].map((l) => factories.filter((a) => (a.level ?? 0) === l));
  const most = Math.max(1, ...byLevel.map((x) => x.length));
  const W = 760, H = Math.max(360, 60 + most * 46);
  const left = 220, right = W - 220;
  const pos = {};
  byLevel.forEach((list, l) => {
    const x = L === 1 ? W / 2 : left + (right - left) * l / (L - 1);
    list.forEach((a, i) => { pos[a.id] = { x, y: list.length === 1 ? H / 2 : 50 + i * ((H - 80) / (list.length - 1)) }; });
  });
  const val = (arr) => (mode === 'step' ? arr[step] || 0 : sum(arr.slice(0, step + 1)));
  const em = edgeMetric(view.edgeMetric);
  const edges = edgeValues(data, em, val).filter(([[s, b], q]) => q > 0 && pos[s] && pos[b]);
  const eSpan = [0, Math.max(...edges.map((e) => e[1]), 0)];
  const exoIn = sum(Object.values(data.exo_in).map((a) => val(a)));
  const exoOut = sum(Object.values(data.exo_out).map((a) => val(a)));
  const exoInV = sum(Object.values(data.exo_in_value || {}).map((a) => val(a)));
  const exoOutV = sum(Object.values(data.exo_out_value || {}).map((a) => val(a)));
  // per-factory exogenous quantity (step or cumulative), one shared scale for every bar
  const exoQ = {};
  factories.forEach((a) => { exoQ[a.id] = { in: val((data.exo_in || {})[a.id] || []), out: val((data.exo_out || {})[a.id] || []) }; });
  const maxQx = Math.max(1, ...Object.values(exoQ).flatMap((v) => [v.in, v.out]));
  const BAR = 52;
  // node measures: value per factory and the range over this world
  const measure = (k) => {
    const m = nodeMetric(k);
    if (!m) return null;
    const vals = Object.fromEntries(factories.map((a) => [a.id, m.get(data, a, step, val)]));
    return { m, vals, span: span(Object.values(vals)) };
  };
  const sizeM = measure(view.nodeSize), colorM = measure(view.nodeColor), topM = measure(view.topBar), underM = measure(view.bars);
  // the bars of one slot for a factory: [[value, width, colour, text]]
  const barsOf = (k, M, color, a) => {
    if (k === 'exo') {
      const ev = exoQ[a.id];
      return [[ev.in, EXO_IN], [ev.out, EXO_OUT]].filter(([q]) => q > 0).map(([q, c]) => [Math.max(2, BAR * q / maxQx), c, String(q)]);
    }
    const v = M ? M.vals[a.id] : undefined;
    if (v === undefined || v === null) return [];
    return [[Math.max(1, BAR * norm([Math.min(0, M.span[0]), M.span[1]], v)), color, fmtMetric(M.m, v)]];
  };
  const radius = (a) => {
    if (!sizeM) return 12;
    const v = sizeM.vals[a.id];
    if (v === undefined || v === null) return 7;
    if (sizeM.m.k === 'score') return 7 + Math.max(0, Math.min(1.6, v)) * 9; // scores are around 1: an absolute scale
    return 7 + 14 * norm(sizeM.span, v);
  };
  const fill = (a) => {
    if (colorM) return ramp(norm(colorM.span, colorM.vals[a.id]));
    if (view.nodeColor === 'level') return PALETTE[(a.level ?? 0) % PALETTE.length];
    return colors[typeAt(data, a, step)];
  };
  const typeOf = (id) => { const a = factories.find((x) => x.id === id); return a ? typeAt(data, a, step) : '?'; };
  const edgeStroke = (s, q) => (view.edgeColor === 'metric' ? ramp(0.25 + 0.75 * norm(eSpan, q)) : view.edgeColor === 'seller' ? colors[typeOf(s)] : '#1D4ED8');
  const label = (a) => ({ id: a.id, type: shortType(typeAt(data, a, step)), id_type: `${a.id} ${shortType(typeAt(data, a, step))}`, none: '' }[view.nodeLabel] ?? a.id);
  const midY = H / 2;
  const headers = byLevel.map((_, l) => ({ x: L === 1 ? W / 2 : left + (right - left) * l / (L - 1), text: `LEVEL ${l}` }));
  return html`<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block" class="svg-text" role="img" aria-label=${`Production graph: lines show ${em.name.toLowerCase()} between factories`}>
    <text x="60" y="18" text-anchor="middle" font-size="11" fill="#5A5E68" letter-spacing=".08em">SUPPLY</text>
    <text x=${W - 60} y="18" text-anchor="middle" font-size="11" fill="#5A5E68" letter-spacing=".08em">DEMAND</text>
    ${headers.map((h) => html`<text x=${h.x} y="18" text-anchor="middle" font-size="11" fill="#5A5E68" letter-spacing=".08em">${h.text}</text>`)}
    ${byLevel[0].map((a) => html`<line x1="100" y1=${midY} x2=${pos[a.id].x} y2=${pos[a.id].y} stroke="#B9BCC6" stroke-width="1.2" stroke-dasharray="3 4" />`)}
    ${byLevel[L - 1].map((a) => html`<line x1=${pos[a.id].x} y1=${pos[a.id].y} x2=${W - 100} y2=${midY} stroke="#B9BCC6" stroke-width="1.2" stroke-dasharray="3 4" />`)}
    ${edges.map(([[s, b], q]) => {
      const touch = s === selected || b === selected;
      const width = view.edgeWidth === 'fixed' ? 2.5 : 1 + 7 * norm([0, eSpan[1]], q);
      const colored = view.edgeColor !== 'fixed';
      return html`<line x1=${pos[s].x} y1=${pos[s].y} x2=${pos[b].x} y2=${pos[b].y} stroke=${touch && !colored ? '#16181D' : edgeStroke(s, q)} stroke-opacity=${touch ? 0.9 : colored ? 0.6 : 0.25} stroke-width=${(touch && colored ? width + 1.5 : width).toFixed(1)} stroke-linecap="round"><title>${s} → ${b}: ${em.name.toLowerCase()} ${fmt(q, em.d)}</title></line>`;
    })}
    <g><rect x="20" y=${midY - 50} width="80" height="100" rx="10" fill="#EEF2FF" stroke="#7DA2FF" />
    <title>SELLER supplied ${exoIn} units worth ${money(exoInV)} ${mode === 'step' ? 'this step' : 'so far'}</title>
    <text x="60" y=${midY - 22} text-anchor="middle" font-size="12" font-weight="600" fill="#16181D">SELLER</text>
    <text x="60" y=${midY - 2} text-anchor="middle" font-size="12" class="mono" fill="#16181D">${exoIn} u</text>
    <text x="60" y=${midY + 18} text-anchor="middle" font-size="10" fill="#5A5E68">${mode === 'step' ? 'this step' : 'so far'}</text></g>
    <g><rect x=${W - 100} y=${midY - 50} width="80" height="100" rx="10" fill="#FFF4EC" stroke="#F59E5B" />
    <title>BUYER bought ${exoOut} units worth ${money(exoOutV)} ${mode === 'step' ? 'this step' : 'so far'}</title>
    <text x=${W - 60} y=${midY - 22} text-anchor="middle" font-size="12" font-weight="600" fill="#16181D">BUYER</text>
    <text x=${W - 60} y=${midY - 2} text-anchor="middle" font-size="12" class="mono" fill="#16181D">${exoOut} u</text>
    <text x=${W - 60} y=${midY + 18} text-anchor="middle" font-size="10" fill="#5A5E68">${mode === 'step' ? 'this step' : 'so far'}</text></g>
    ${factories.map((a) => {
      const p = pos[a.id]; if (!p) return null;
      const sc = (data.per[a.id]?.score || [])[step] ?? 0, r = radius(a);
      const sf = (data.per[a.id]?.shortfall_quantity || [])[step] || 0;
      const bankrupt = (data.per[a.id]?.bankrupt || [])[step];
      const isSel = a.id === selected;
      const leftSide = (a.level ?? 0) < (L - 1) / 2 || (L === 1);
      // bars sit around the label and grow outwards, away from the edges
      const ev = exoQ[a.id];
      const bx = leftSide ? p.x - r - 9 : p.x + r + 9, dir = leftSide ? -1 : 1;
      const under = barsOf(view.bars, underM, UNDER_C, a), above = barsOf(view.topBar, topM, PROF_C, a);
      const bar = ([w, c, txt], y) => html`<rect x=${dir < 0 ? bx - w : bx} y=${y} width=${w.toFixed(1)} height="4" rx="1" fill=${c} fill-opacity="0.85" />
        <text x=${bx + dir * (w + 4)} y=${y + 4.5} text-anchor=${leftSide ? 'end' : 'start'} font-size="9" class="mono" fill=${c}>${txt}</text>`;
      const exoTxt = hasExo(data, a.id) ? ` · exogenous ${mode === 'step' ? 'this step' : 'so far'}: in ${ev.in} u, out ${ev.out} u` : ' · no exogenous contracts';
      const extra = [sizeM, colorM, topM, underM].filter((x) => x && x.m.k !== 'score' && x.vals[a.id] !== undefined).map((x) => ` · ${x.m.name.toLowerCase()} ${fmtMetric(x.m, x.vals[a.id])}`);
      return html`<g style="cursor:pointer" onClick=${() => onSelect(a.id)} role="button" tabindex="0" aria-label=${`Select ${a.id}`}
          onKeyDown=${(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(a.id); } }}>
        ${view.ring === 'shortfall' && sf > 0 && html`<circle cx=${p.x} cy=${p.y} r=${r + 5} fill="none" stroke="#C2410C" stroke-width="3" />`}
        <circle cx=${p.x} cy=${p.y} r=${r} fill=${bankrupt ? '#B9BCC6' : fill(a)} stroke=${isSel ? '#16181D' : '#fff'} stroke-width=${isSel ? 3 : 1.5} />
        ${view.nodeLabel !== 'none' && html`<text x=${bx} y=${p.y + (under.length ? 1 : 4)} text-anchor=${leftSide ? 'end' : 'start'} font-size="11" class="mono" fill="#16181D">${label(a)}</text>`}
        ${under.map((x, i) => bar(x, p.y + 5 + i * 6))}
        ${above.map((x, i) => bar(x, p.y - 14 - i * 6))}
        ${switchesOf(data, a.id).length > 0 && html`<text x=${leftSide ? p.x + r + 3 : p.x - r - 3} y=${p.y - r + 3} text-anchor=${leftSide ? 'start' : 'end'} font-size="11" font-weight="700" fill="#C2410C" aria-hidden="true">⇄</text>`}
        <title>${a.id} (${typeAt(data, a, step)}) · score ${fmt(sc)}${sf ? ` · short ${sf}` : ''}${exoTxt}${extra.join('')}${switchesOf(data, a.id).map((x) => ` · ${shortType(x.from)} → ${shortType(x.to)} from step ${x.step + 1}`).join('')}</title>
      </g>`;
    })}
  </svg>`;
}

function rankAt(data, step) {
  return Object.keys(data.per).map((id) => [id, (data.per[id].score || [])[step] ?? -Infinity]).sort((a, b) => b[1] - a[1]);
}

function Insights({ data, step }) {
  const factories = data.agents.filter((a) => !a.system);
  const rank = rankAt(data, step);
  if (!rank.length) return null;
  const leader = rank[0], laggard = rank[rank.length - 1];
  const sfNow = factories.map((a) => [a.id, (data.per[a.id]?.shortfall_quantity || [])[step] || 0]).sort((a, b) => b[1] - a[1]);
  const g = data.glob;
  const at = (k) => (g[k] || [])[step];
  const ok = at('n_negotiation_successful'), bad = at('n_negotiation_failed');
  const byType = {};
  factories.forEach((a) => { (byType[typeAt(data, a, step)] = byType[typeAt(data, a, step)] || []).push((data.per[a.id]?.score || [])[step] ?? 0); });
  const types = Object.entries(byType).map(([k, v]) => [k, mean(v)]).sort((a, b) => b[1] - a[1]);
  const mid = Math.max(1, Math.floor(data.n_levels / 2));
  const pkey = `trading_price_${mid}`;
  const p = g[pkey] || [];
  const back = Math.max(0, step - 5);
  const dp = p.length ? p[step] - p[back] : null;
  const bankrupt = factories.filter((a) => (data.per[a.id]?.bankrupt || [])[step]).map((a) => a.id);
  const items = [
    { dot: '#1D4ED8', title: `Leading: ${leader[0]} (${fmt(leader[1])})`, body: types.length > 1 ? `Best type so far: ${shortType(types[0][0])} at ${fmt(types[0][1])} mean score; worst: ${shortType(types[types.length - 1][0])} at ${fmt(types[types.length - 1][1])}.` : '' },
    { dot: '#C2410C', title: `Struggling: ${laggard[0]} (${fmt(laggard[1])})`, body: sfNow[0] && sfNow[0][1] > 0 ? `Largest shortfall now: ${sfNow[0][0]} is ${sfNow[0][1]} units short of what it promised.` : 'Nobody is short of what they promised this step.' },
  ];
  if (ok !== undefined) items.push({ dot: '#7DA2FF', title: `Negotiations: ${ok} agreed, ${bad ?? 0} failed`, body: `Agreement rate this step ${Math.round(100 * ok / ((ok + (bad || 0)) || 1))}%.${at('n_contracts_signed') !== undefined ? ` ${at('n_contracts_signed')} contracts signed.` : ''}` });
  if (dp !== null && !Number.isNaN(dp)) items.push({ dot: '#B45309', title: `Product ${mid} price ${dp >= 0 ? 'up' : 'down'} ${fmt(Math.abs(dp))}`, body: `Now ${fmt(p[step])}, compared with step ${back + 1}.` });
  if (bankrupt.length) items.push({ dot: '#16181D', title: `${bankrupt.length} bankrupt`, body: bankrupt.join(', ') });
  return html`<div class="card"><div class="label" style="margin-bottom:6px">What is happening</div>
    ${items.map((i) => html`<div class="insight"><span class="dot" style="background:${i.dot}"></span><div><b>${i.title}</b><span>${i.body}</span></div></div>`)}
  </div>`;
}

// what the switch form offers: scml's built-ins, the user's own agents and scml-agents' strategies
function switchOptions(m) {
  if (!m) return [];
  return [
    ...(m.builtin || []).map((a) => ({ value: a.name, label: a.path })),
    ...(m.my_agents || []).map((a) => ({ value: a.path, label: `mine · ${a.name}` })),
    ...(m.scml_agents?.agents || []).map((a) => ({ value: a.path, label: [a.name, a.team, a.year].filter(Boolean).join(' · ') })),
  ];
}

// strategy switches: a switch logged at step S first plays in step index S (shown as step S+1)
function switchesOf(data, id) {
  return (data.switches || []).filter((x) => id === undefined || x.agent === id);
}
// the type a factory played at a (0-based) step: walk its switches back from the latest
function typeAt(data, a, step) {
  let t = a.type;
  const mine = switchesOf(data, a.id);
  for (let i = mine.length - 1; i >= 0; i--) if (step < mine[i].step) t = mine[i].from;
  return t;
}
function switchMarks(list) {
  return list.map((x) => ({ at: x.step - 0.5, title: `${x.agent}: ${shortType(x.from)} → ${shortType(x.to)} from step ${x.step + 1}` }));
}

function SwitchLog({ data, onSelect }) {
  const list = switchesOf(data);
  if (!list.length) return null;
  const groups = [];
  list.forEach((x) => {
    const g = groups.find((y) => y.step === x.step && y.from === x.from && y.to === x.to);
    if (g) g.agents.push(x.agent); else groups.push({ step: x.step, from: x.from, to: x.to, agents: [x.agent] });
  });
  return html`<div class="card"><div class="label" style="margin-bottom:6px">Strategy switches (${list.length})</div>
    <div class="muted" style="font-size:12px;margin-bottom:6px">Scores of switched factories mix strategies; orange dashes on the charts mark each switch.</div>
    <div style="max-height:180px;overflow:auto">
    ${groups.map((g) => html`<div style="padding:6px 0;border-top:1px solid var(--line-soft);font-size:13px">
      <div>Step ${g.step + 1}: ${shortType(g.from)} → <b>${shortType(g.to)}</b></div>
      <div style="display:flex;flex-wrap:wrap;gap:4px 10px">${g.agents.map((a) => html`<button class="linkish mono" style="font-size:12px" onClick=${() => onSelect(a)}>${a}</button>`)}</div>
    </div>`)}
    </div></div>`;
}

function SwitchControl({ data, id, type, switcher, colors }) {
  const [to, setTo] = useState('');
  const [all, setAll] = useState(false);
  const [msg, setMsg] = useState(null); // { ok, text }
  const same = data.agents.filter((x) => !x.system && x.type === type).length;
  const listId = `switch-agents-${id}`;
  const submit = (e) => {
    e.preventDefault();
    if (!to.trim()) return;
    setMsg(null);
    const before = (data.switches || []).length;
    switcher.act('switch', { agent: id, to: to.trim(), all: all && same > 1 }, true).then((r) => {
      const done = r.switches.slice(before);
      setTo(''); setAll(false);
      setMsg({ ok: true, text: `${done.map((x) => x.agent).join(', ')} ${done.length > 1 ? 'play' : 'plays'} ${shortType(done[0]?.to)} from step ${r.current_step + 1}. Earlier scores stay as they were.` });
    }, (e) => setMsg({ ok: false, text: String(e.message || e) }));
  };
  return html`<form class="stack" style="gap:8px;margin-top:12px;padding-top:12px;border-top:1px solid var(--line, #E4E2DA)" onSubmit=${submit}>
    <div style="font-weight:600">Switch strategy</div>
    <div class="field"><label for=${listId + '-in'}>New agent: a built-in name or an import path</label>
      <input id=${listId + '-in'} class="input mono" list=${listId} value=${to} placeholder="e.g. GreedySyncAgent or mypkg.MyAgent"
        onInput=${(e) => setTo(e.target.value)} autocomplete="off" />
      <datalist id=${listId}>${switcher.agents.filter((a) => a.value !== type).map((a) => html`<option value=${a.value}>${a.label}</option>`)}</datalist>
    </div>
    ${same > 1 && html`<label style="display:flex;gap:8px;align-items:center;font-size:13px">
      <input type="checkbox" checked=${all} onChange=${(e) => setAll(e.target.checked)} />
      <span>All ${same} factories using <span style="background:${colors?.[type] || '#B9BCC6'};display:inline-block;width:9px;height:9px;border-radius:50%;margin:0 3px 0 2px"></span>${shortType(type)}</span></label>`}
    <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
      <button class="btn small primary" type="submit" disabled=${switcher.busy || !to.trim()}>Switch${all && same > 1 ? ` ${same} factories` : ''}</button>
      <span class="muted" style="font-size:12px">Takes effect from step ${data.steps_done + 1}.</span>
    </div>
    ${switcher.kind === 'std' && html`<div role="note" style="font-size:12px;padding:6px 8px;border-radius:6px;background:#FFF4EC;color:#8A3B0A">
      In a std world the new strategy takes over this factory's signed future contracts, inventory and balance. It can see them through its AWI but did not negotiate them, and it starts without anything the old strategy remembered (partner models, plans).</div>`}
    ${msg && html`<div role=${msg.ok ? 'status' : 'alert'} class=${msg.ok ? 'muted' : 'error'} style="font-size:12px">${msg.text}</div>`}
  </form>`;
}

function AgentPanel({ data, step, id, onNeg, switcher, colors }) {
  if (!id) return null;
  const a = data.agents.find((x) => x.id === id);
  const p = data.per[id] || {};
  const rank = rankAt(data, step).findIndex((r) => r[0] === id) + 1;
  const sf = (p.shortfall_quantity || [])[step] || 0;
  const deals = [];
  Object.entries(data.edges).forEach(([k, v]) => {
    const [s, b] = k.split('|');
    if (v[step] > 0 && (s === id || b === id)) deals.push({ dir: s === id ? 'sold to' : 'bought from', partner: s === id ? b : s, q: v[step], price: (data.prices[k] || [])[step] });
  });
  const exo = exoAt(data, id, step);
  const exoIn = exo.inQ, exoOut = exo.outQ;
  const anyExo = hasExo(data, id);
  const unit = (q, v) => (q ? ` @ ${fmt(v / q, 1)}` : '');
  const negs = useStepNegotiations(data, step, id);
  const nFactories = data.agents.filter((x) => !x.system).length;
  const mine = switchesOf(data, id);
  const marks = switchMarks(mine);
  return html`<div class="card">
    <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px">
      <h2><span class="mono">${id}</span> · ${shortType(a ? typeAt(data, a, step) : '?')}</h2><span class="muted" style="font-size:12px">level ${a?.level ?? '?'}</span>
    </div>
    <div class="kpis">
      <div><div class="k">Score now</div><div class="v">${fmt((p.score || [])[step])}</div></div>
      <div><div class="k">Rank</div><div class="v">${rank}/${nFactories}</div></div>
      <div><div class="k">Shortfall</div><div class="v" style="color:${sf > 0 ? '#C2410C' : 'inherit'}">${sf}</div></div>
    </div>
    <div class="label">Score</div>
    ${mine.length > 0 && html`<div role="note" style="font-size:12px;margin:-4px 0 8px;padding:6px 8px;border-radius:6px;background:#FFF4EC;color:#8A3B0A">
      Strategy switched: ${mine.map((x, i) => html`${i ? '; ' : ''}${shortType(x.from)} → <b>${shortType(x.to)}</b> from step ${x.step + 1}${x.future_sales || x.future_supplies ? `, taking over ${x.future_sales} units to sell and ${x.future_supplies} to buy that the old strategy had agreed` : ''}`)}. This score mixes ${mine.length + 1} strategies (orange dashes).</div>`}
    <${LineChart} series=${[{ values: p.score || [], color: '#1D4ED8' }]} height=${60} cursor=${step} label=${`Score of ${id}`} marks=${marks} />
    ${p.balance && html`<div class="label" style="margin-top:8px">Balance</div><${LineChart} series=${[{ values: p.balance, color: '#0F766E' }]} height=${50} cursor=${step} label=${`Balance of ${id}`} marks=${marks} />`}
    <${ProfileBox} a=${a} data=${data} />
    <div style="font-weight:600;margin:12px 0 4px">At step ${step + 1}</div>
    ${exoIn > 0 && html`<div class="deal" title="Exogenous supply bought from SELLER (value = quantity × unit price)"><span><span class="exo-dot" style="background:${EXO_IN}"></span>exogenous supply</span><span>${exoIn} u${unit(exoIn, exo.inV)} = ${money(exo.inV)}</span></div>`}
    ${exoOut > 0 && html`<div class="deal" title="Exogenous sale to BUYER (value = quantity × unit price)"><span><span class="exo-dot" style="background:${EXO_OUT}"></span>exogenous sale</span><span>${exoOut} u${unit(exoOut, exo.outV)} = ${money(exo.outV)}</span></div>`}
    ${anyExo && !exoIn && !exoOut && html`<div class="deal muted"><span>exogenous</span><span>none this step</span></div>`}
    ${!anyExo && html`<div class="deal muted"><span>exogenous</span><span>none (middle of the chain)</span></div>`}
    ${deals.map((d) => html`<div class="deal"><span>${d.dir} ${d.partner}</span><span>${d.q} u${d.price !== null && d.price !== undefined ? ` @ ${fmt(d.price, 1)}` : ''}</span></div>`)}
    ${!deals.length && html`<div class="muted" style="font-size:12px">No contracts with other factories this step.</div>`}
    ${negs.length > 0 && html`<div style="font-weight:600;margin:12px 0 4px">Negotiations (${negs.length})</div>
      <div style="max-height:180px;overflow:auto">
      ${negs.map((n) => html`<div class="deal"><button class="linkish mono" style="font-size:12px" onClick=${() => onNeg(n.id)}>${n.buyer === id ? 'buy from ' + n.seller : 'sell to ' + n.buyer}</button>
        <span style="color:${n.failed ? '#C2410C' : 'inherit'}">${n.failed ? 'failed' : n.agreement || 'agreed'} · ${n.rounds} rounds</span></div>`)}
      </div>`}
    ${!negs.length && data.log_level === 'summary' && html`<div class="muted" style="font-size:12px;margin-top:10px">Negotiations are not recorded at the summary log level.</div>`}
    ${switcher && html`<${SwitchControl} key=${id} data=${data} id=${id} type=${a?.type} switcher=${switcher} colors=${colors} />`}
  </div>`;
}

function useStepNegotiations(data, step, agent) {
  const [negs, setNegs] = useState([]);
  const live = data.live?.id;
  const key = `${data.path || live}|${step}|${agent}|${data.n_negotiations}`;
  useEffect(() => {
    let alive = true;
    const req = live ? api(`/api/live/${live}/negotiations`, { params: { step, agent } }) : api('/api/world/negotiations', { params: { path: data.path, step, agent } });
    req.then((r) => alive && setNegs(r), () => alive && setNegs([]));
    return () => { alive = false; };
  }, [key]);
  return negs;
}

function Charts({ data, step, colors }) {
  const g = data.glob;
  const prods = Object.keys(g).filter((k) => k.startsWith('trading_price_')).sort();
  const T = data.steps_done;
  const tot = [...Array(T).keys()].map((i) => totalShortfall(data, i));
  const factories = data.agents.filter((a) => !a.system);
  const types = Object.keys(colors);
  const typeSeries = types.map((ty) => {
    return { name: shortType(ty), color: colors[ty], values: [...Array(T).keys()].map((i) => { const ids = factories.filter((a) => typeAt(data, a, i) === ty).map((a) => a.id); return ids.length ? mean(ids.map((id) => (data.per[id]?.score || [])[i] ?? 0)) : null; }) };
  });
  const supply = Object.keys(g).filter((k) => k.startsWith('exogenous_quantity_')).sort()[0];
  const cards = [
    { title: 'Trading price', sub: 'per product', series: prods.map((k, i) => ({ name: 'product ' + k.split('_').pop(), color: PALETTE[i % PALETTE.length], values: g[k] })) },
    { title: 'Negotiation outcomes', sub: 'per step, all factories', zero: true, series: [{ name: 'agreed', color: '#1D4ED8', values: g.n_negotiation_successful || [] }, { name: 'failed', color: '#C2410C', values: g.n_negotiation_failed || [] }] },
    { title: 'Raw supply vs total shortfall', sub: 'units per step', zero: true, series: [{ name: 'supply', color: '#1D4ED8', values: supply ? g[supply] : [] }, { name: 'shortfall', color: '#C2410C', values: tot }] },
    { title: 'Score by agent type', sub: switchesOf(data).length ? 'mean score so far of the factories playing each type at that step; dashes mark switches' : 'mean score so far', series: typeSeries, marks: switchMarks(switchesOf(data)) },
  ];
  return html`<section class="charts" aria-label="Market over time">
    ${cards.map((c) => html`<div class="card">
      <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px"><h3 style="font-size:14px">${c.title}</h3>
        <span class="mono" style="font-size:12px">${c.series.slice(0, 2).map((s) => fmt(s.values[step])).join(' / ')}</span></div>
      <div class="muted" style="font-size:12px;margin:2px 0 6px">${c.sub}</div>
      <${LineChart} series=${c.series} cursor=${step} label=${c.title} zero=${c.zero} marks=${c.marks} />
      <${Legend} items=${c.series} />
    </div>`)}
  </section>`;
}

// A factory's profile, each factor shown against the range of the other factories in this world.
// A factory's profile, each factor shown against the whole world and against its competitors (the other factories of its level).
function ProfileBox({ a, data }) {
  const pr = profOf(a);
  if (!pr) return html`<div class="muted" style="font-size:12px;margin-top:10px">Profile not recorded for this world (runs started in the studio record it).</div>`;
  const all = data.agents.filter((x) => !x.system && profOf(x));
  const rivals = all.filter((x) => x.id !== a.id && (x.level ?? 0) === (a.level ?? 0));
  const span = (list, k) => { const xs = list.map((x) => profOf(x)[k]).filter((x) => x !== undefined && x !== null); return xs.length ? [Math.min(...xs), Math.max(...xs)] : null; };
  const rows = PROFILE.filter((f) => pr[f.k] !== undefined);
  return html`<details open style="margin-top:12px"><summary style="cursor:pointer;font-weight:600">Profile</summary>
    <div style="display:grid;grid-template-columns:auto 1fr auto;gap:4px 8px;align-items:center;font-size:12px;margin-top:6px">
      ${rows.map((f) => {
        const v = pr[f.k];
        const dev = f.dev && pr[f.dev] ? ` ± ${fmt(pr[f.dev], f.d)}` : '';
        // the track is the world's range (this factory included); light band = world, dark band = competitors
        const [wlo, whi] = span(all, f.k) || [v, v];
        const comp = span(rivals, f.k);
        const x = (t) => 4 + 92 * (whi > wlo ? (t - wlo) / (whi - wlo) : 0.5);
        const band = ([lo, hi], fill, h) => html`<rect x=${x(lo) - 1} y=${5 - h / 2} width=${Math.max(2, x(hi) - x(lo) + 2)} height=${h} rx=${h / 2} fill=${fill} />`;
        const range = `world ${fmtProf(f, wlo)} – ${fmtProf(f, whi)}; ${comp ? `competitors ${fmtProf(f, comp[0])} – ${fmtProf(f, comp[1])}` : 'no competitors at this level'}`;
        return html`<span title=${f.unit}>${f.name}</span>
          <svg viewBox="0 0 100 10" preserveAspectRatio="none" style="width:100%;height:10px" role="img" aria-label=${`${f.name}: ${fmtProf(f, v)}; ${range}`}>
            <title>${range}</title>
            ${band([wlo, whi], '#E4E6EC', 4)}
            ${comp && band(comp, '#8B909C', 4)}
            <circle cx=${x(v).toFixed(1)} cy="5" r="4" fill=${PROF_C} />
          </svg>
          <span class="mono" title=${`${f.unit}; ${range}`} style="text-align:right">${fmtProf(f, v)}${dev}</span>`;
      })}
    </div>
    <div class="muted" style="font-size:11px;margin-top:4px">${rivals.length
      ? html`<span style="color:${PROF_C}">●</span> this factory · <span style="color:#8B909C">■</span> its ${rivals.length} competitor${rivals.length > 1 ? 's' : ''} (other factories at level ${a.level ?? 0}) · <span style="color:#C9CCD4">■</span> all factories of the world, lowest to highest.`
      : html`<span style="color:${PROF_C}">●</span> this factory · <span style="color:#C9CCD4">■</span> all factories of the world (no other factory at level ${a.level ?? 0}).`} Penalties and costs marked × are multiples of the product's unit price.</div>
  </details>`;
}

function WorldInfo({ data }) {
  const info = Object.entries(data.info || {});
  if (!info.length) return null;
  return html`<details class="card"><summary style="cursor:pointer;font-weight:600">World parameters</summary>
    <div class="tbl-wrap" style="margin-top:10px"><table class="t"><thead><tr><th scope="col" style="width:40%">Parameter</th><th scope="col" style="width:60%">Value</th></tr></thead>
    <tbody>${info.map(([k, v]) => html`<tr><th scope="row" class="mono" style="font-weight:400">${k}</th><td class="mono">${typeof v === 'object' ? JSON.stringify(v) : String(v)}</td></tr>`)}</tbody></table></div>
  </details>`;
}

// What each side of a negotiation must buy from SELLER / sell to BUYER at that step.
function ExoSides({ data, n }) {
  if (!data || !n) return null;
  const step = n.step ?? 0;
  const sides = [[n.seller, 'seller'], [n.buyer, 'buyer']].filter(([id]) => data.per[id] !== undefined || (data.exo_in || {})[id]);
  if (!sides.length) return null;
  const rows = sides.map(([id, role]) => ({ id, role, any: hasExo(data, id), ...exoAt(data, id, step) }));
  const maxQ = Math.max(1, ...rows.flatMap((r) => [r.inQ, r.outQ]));
  const cell = (q, v, color, what) => html`<div class="exo-cell" title=${q ? `${what}: ${q} units × ${fmt(v / q, 1)} = ${money(v)}` : `no ${what} this step`}>
    <div class="exo-track"><div class="exo-bar" style=${`width:${q ? Math.max(2, 100 * q / maxQ) : 0}%;background:${color}`}></div></div>
    <span class="mono">${q ? html`${q} u <span class="muted">@ ${fmt(v / q, 1)}</span>` : html`<span class="muted">–</span>`}</span></div>`;
  return html`<div class="exo-sides" aria-label="Exogenous contracts of each side">
    <div class="label" style="margin-bottom:4px">Exogenous contracts at step ${step + 1} (quantity)</div>
    <div class="exo-grid">
      <span></span><span class="exo-h"><span class="exo-dot" style="background:${EXO_IN}"></span>in · from SELLER</span><span class="exo-h"><span class="exo-dot" style="background:${EXO_OUT}"></span>out · to BUYER</span>
      ${rows.map((r) => html`<span class="mono exo-who" title=${r.role}>${r.id} <span class="muted">${r.role}</span></span>
        ${r.any ? html`${cell(r.inQ, r.inV, EXO_IN, 'exogenous supply')}${cell(r.outQ, r.outV, EXO_OUT, 'exogenous sale')}`
          : html`<span class="muted exo-none">no exogenous contracts (middle of the chain)</span>`}`)}
    </div>
  </div>`;
}

function NegotiationModal({ id, path, liveId, data, onClose }) {
  const [n, setN] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    (liveId ? api(`/api/live/${liveId}/negotiation/${encodeURIComponent(id)}`) : api('/api/world/negotiation', { params: { path, id } })).then(setN, setErr);
  }, [id]);
  const issues = Array.isArray(n?.issues) ? n.issues.map((s) => String(s).split(':')[0]) : ['quantity', 'time', 'unit_price'];
  const who = n ? [...new Set(n.trace.map((x) => x.by))] : [];
  const pi = issues.findIndex((s) => s.includes('price'));
  const qi = issues.findIndex((s) => s.includes('quantity'));
  const ti = issues.findIndex((s) => s.includes('time'));
  const rounds = n ? Math.max(0, ...n.trace.map((x) => x.round ?? 0)) + 1 : 0;
  const seriesFor = (k) => who.map((w, i) => ({ name: w, color: PALETTE[i % PALETTE.length], values: [...Array(rounds).keys()].map((r) => { const o = n.trace.find((x) => x.by === w && x.round === r); return o && o.offer ? o.offer[k] : null; }) }));
  const [view, setView] = useState('offers');
  // utilities of every offer to both partners (absent when the world did not record ufuns)
  const u = n?.utility || null;
  const sides = ['seller', 'buyer'];
  const colorOf = (a) => { const i = who.indexOf(a); return PALETTE[(i < 0 ? who.length : i) % PALETTE.length]; };
  const fmtU = (v) => (v === null || v === undefined ? '–' : Number(v).toFixed(1));
  const uCell = (x, r) => {
    const v = x['u_' + r], rv = u[r].reserved, mine = x.by === u[r].id, c = colorOf(u[r].id);
    const d = v != null && rv != null ? v - rv : null;
    const delta = d === null ? null : html`<div style=${`font-size:10px;font-weight:400;color:${d >= 0 ? '#0F766E' : '#C2410C'}`}>${d >= 0 ? '+' : ''}${d.toFixed(1)} vs no deal</div>`;
    return html`<td class="num mono" title=${`${u[r].id} (${r})${mine ? ', sender' : ''}: ${fmtU(v)}; no deal ${fmtU(rv)}`}
      style=${(mine ? `font-weight:600;background:${c}1f;box-shadow:inset 3px 0 0 ${c}` : 'color:#8A8F99') + ';white-space:nowrap'}>${fmtU(v)}${delta}</td>`;
  };
  const utilSeries = () => sides.flatMap((r) => {
    const a = u[r].id, i = who.indexOf(a) < 0 ? who.length : who.indexOf(a);
    const own = [...Array(rounds).keys()].map((k) => { const o = n.trace.find((x) => x.by === a && x.round === k); return o && o['u_' + r] != null ? o['u_' + r] : null; });
    return [{ name: a, color: colorOf(a), values: own }, ...(u[r].reserved != null ? [{ name: `${a} no deal`, color: PALETTE[(i + 2) % PALETTE.length], values: own.map(() => u[r].reserved) }] : [])];
  });
  return html`<${Modal} title="Negotiation" onClose=${onClose} wide=${view === 'utility'}>
    <${ErrorBox} error=${err} />
    ${!n && !err && html`<div class="empty">Loading…</div>`}
    ${n && html`<div class="stack">
      <div class="mono" style="font-size:13px">${n.seller} sells to ${n.buyer} · step ${(n.step ?? 0) + 1} · ${n.failed ? html`<b style="color:#C2410C">failed</b>` : html`agreement <b>${n.agreement}</b>`}</div>
      <${ExoSides} data=${data} n=${n} />
      ${n.trace.length > 0 && html`<div class="toggles" role="group" aria-label="View">
        <button type="button" class=${'toggle' + (view === 'offers' ? ' on' : '')} aria-pressed=${view === 'offers'} onClick=${() => setView('offers')}>Offers</button>
        <button type="button" class=${'toggle' + (view === 'utility' ? ' on' : '')} aria-pressed=${view === 'utility'} onClick=${() => setView('utility')}
          title=${n.has_utility ? 'Plot the offers in the two partners\' utility space (negmas)' : 'Utility functions were not recorded for this world'}>Utility space</button></div>`}
      ${view === 'utility' && html`<${UtilityPlot} id=${id} path=${path} liveId=${liveId} />`}
      ${n.trace.length === 0 && html`<div class="muted">No offers were recorded for this negotiation.</div>`}
      ${view === 'offers' && n.trace.length > 0 && html`<div class="row" style="gap:16px">
        ${pi >= 0 && html`<div style="flex:1 1 300px"><div class="label">Unit price offered</div><${LineChart} series=${seriesFor(pi)} height=${80} dots=${true} label="Price offers by round" /></div>`}
        ${qi >= 0 && html`<div style="flex:1 1 300px"><div class="label">Quantity offered</div><${LineChart} series=${seriesFor(qi)} height=${80} dots=${true} label="Quantity offers by round" /></div>`}
        ${u && html`<div style="flex:1 1 300px"><div class="label" title="Utility of each agent's own offers to itself; the light line is its no-deal value">Utility of own offers</div><${LineChart} series=${utilSeries()} height=${80} dots=${true} label="Each agent's utility for its own offers by round" /><div class="muted" style="font-size:11px">Light line: that agent's no-deal value.</div></div>`}
      </div>
      <${Legend} items=${who.map((w, i) => ({ name: w, color: PALETTE[i % PALETTE.length] }))} />
      <div class="tbl-wrap" style="max-height:320px;overflow:auto"><table class="t">
        <thead><tr><th scope="col" style="width:10%" class="num">Round</th><th scope="col" style="width:22%">By</th>${issues.map((s) => html`<th scope="col" class="num">${s}</th>`)}
          ${u && sides.map((r) => html`<th scope="col" class="num" style="text-transform:none" title=${`Utility to ${u[r].id} (${r}): its profit if this offer were its only contract that day`}>
            <span class="dot" style=${`display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:4px;background:${colorOf(u[r].id)}`}></span><span class="mono">${u[r].id}</span><div class="muted" style="font-weight:400;font-size:11px">${r} · no deal ${fmtU(u[r].reserved)}</div></th>`)}</tr></thead>
        <tbody>${n.trace.map((x) => html`<tr><td class="num">${x.round}</td><td class="mono" style="white-space:nowrap"><span class="dot" style=${`display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;background:${colorOf(x.by)}`}></span>${x.by}</td>${(x.offer || []).map((v) => html`<td class="num">${v === null ? '–' : v}</td>`)}
          ${u && sides.map((r) => uCell(x, r))}</tr>`)}</tbody>
      </table></div>
      ${u && html`<div class="muted" style="font-size:12px">Utility = the agent's profit if that offer were its only contract that day (exogenous contracts included); the sender's own utility is highlighted, with the difference to its no-deal value (${sides.map((r) => `${u[r].id} ${fmtU(u[r].reserved)}`).join(', ')}).
        ${!n.failed && u.seller.agreement != null && html` Agreement: <b class="mono" style=${`color:${colorOf(u.seller.id)}`}>${fmtU(u.seller.agreement)}</b> to ${u.seller.id}, <b class="mono" style=${`color:${colorOf(u.buyer.id)}`}>${fmtU(u.buyer.agreement)}</b> to ${u.buyer.id}.`}</div>`}
      ${u && ti >= 0 && n.trace.some((x) => x.offer && x.offer[ti] !== n.step) && html`<div class="muted" style="font-size:12px">Offers for another day (time ≠ ${n.step}) do not count in this day's utility function (scml ignores them), so they show the no-deal value.</div>`}
      ${!u && n.utility_note && html`<div class="muted" style="font-size:12px">No utilities: ${n.utility_note}</div>`}`}
    </div>`}
  <//>`;
}

// plotly.js is big (~4 MB): load it the first time a utility plot is opened
let plotlyLoading = null;
function loadPlotly() {
  if (window.Plotly) return Promise.resolve(window.Plotly);
  if (!plotlyLoading) {
    plotlyLoading = new Promise((ok, fail) => {
      const el = document.createElement('script');
      el.src = '/vendor/plotly.min.js';
      el.onload = () => ok(window.Plotly);
      el.onerror = () => { plotlyLoading = null; fail(new Error('Could not load plotly.js')); };
      document.head.appendChild(el);
    });
  }
  return plotlyLoading;
}

function UtilityPlot({ id, path, liveId }) {
  const ref = useRef(null);
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(true);
  useEffect(() => {
    let alive = true;
    setBusy(true); setErr(null);
    const req = liveId ? api(`/api/live/${liveId}/negotiation/${encodeURIComponent(id)}/utility`) : api('/api/world/negotiation/utility', { params: { path, id } });
    Promise.all([req, loadPlotly()]).then(([r, Plotly]) => {
      if (!alive || !ref.current) return;
      const layout = { ...r.figure.layout, autosize: true, height: 560, width: undefined };
      Plotly.newPlot(ref.current, r.figure.data, layout, { responsive: true, displaylogo: false });
      setBusy(false);
    }, (e) => { if (alive) { setErr(e); setBusy(false); } });
    return () => { alive = false; if (ref.current && window.Plotly) window.Plotly.purge(ref.current); };
  }, [id]);
  return html`<div class="stack" style="gap:6px">
    <${ErrorBox} error=${err} />
    ${busy && html`<div class="empty">Computing utilities…</div>`}
    <div ref=${ref} style=${err ? 'display:none' : 'min-height:40px'}></div>
    ${!err && !busy && html`<div class="muted" style="font-size:12px">Utility of each offer to each side if it were that agent's only contract that day (all its other negotiations failing), exogenous contracts included. Plotted by negmas.</div>`}
  </div>`;
}
