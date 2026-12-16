// Experiments: what does my agent do in a given situation, compared with a baseline?
import { useEffect, useState } from '../vendor/preact-htm.js';
import { html, api, useApi, go, href, fmt, shortType, StatusChip, ErrorBox } from '../lib.js';
import { LogLevelField } from './forms.js';
import { ParamsEditor, changedParams, useParams } from './params.js';
import { AddAgentFromDisk } from './myagents.js';

// decided by the placement (see experiments.py)
const PLACED = ['agent_params', 'agent_processes', 'random_agent_types', 'n_agents_per_process', 'n_processes', 'name', 'id'];
const ROLES = ['random', 'test', 'baseline'];
const ROLE_LOOK = { test: ['#1D4ED8', '#1D4ED8', '#fff'], baseline: ['#FFF4EC', '#F59E5B', '#16181D'], random: ['#fff', '#CFCDC4', '#5A5E68'] };
const SLIDERS = [
  ['exo_quantity', 'Exogenous quantity', 0.25, 2, 0.05],
  ['exo_price', 'Exogenous price', 0.5, 1.5, 0.05],
  ['shortfall_penalty', 'Shortfall penalty', 0, 3, 0.1],
  ['disposal_cost', 'Disposal cost', 0, 3, 0.1],
  ['storage_cost', 'Storage cost', 0, 3, 0.1],
];
const DEFAULT_OPP = { oneshot: ['GreedyOneShotAgent', 'RandDistOneShotAgent', 'EqualDistOneShotAgent', 'SyncRandomOneShotAgent'], std: ['GreedyStdAgent', 'RandomStdAgent', 'SyncRandomStdAgent'] };

export function ExperimentBuilder({ preset }) {
  const [{ data: meta, error: metaErr }] = useApi(() => api('/api/meta'), []);
  const [{ data: mine }, reloadMine] = useApi(() => api('/api/my-agents'), []);
  const [adding, setAdding] = useState(false);
  const [world, setWorld] = useState(preset.world || 'oneshot');
  const [year, setYear] = useState(preset.year ? +preset.year : null);
  const [test, setTest] = useState(preset.test || '');
  const [baseline, setBaseline] = useState(preset.baseline || (world === 'std' ? 'GreedyStdAgent' : 'GreedyOneShotAgent'));
  const [context, setContext] = useState(world === 'std' ? 'StrongSupplierStdContext' : 'StrongSupplierContext');
  const [slots, setSlots] = useState([['test', 'random', 'random', 'random'], ['random', 'random', 'random', 'random']]);
  const [opponents, setOpponents] = useState(DEFAULT_OPP[world]);
  const [profile, setProfile] = useState({});
  const [extra, setExtra] = useState({});
  const [{ data: specs }] = useParams(world, year);
  // the default year comes from the server, and most scml contexts only build 2024 worlds
  useEffect(() => { if (meta && year === null) pickYear(meta, world, meta.new_year[world], context); }, [meta]);
  const [sweepVar, setSweepVar] = useState('');
  const [sweepVals, setSweepVals] = useState('');
  const [seeds, setSeeds] = useState(5);
  const [steps, setSteps] = useState(50);
  const [level, setLevel] = useState('full');
  const [jobs, setJobs] = useState('');
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);

  function pickYear(m, w, y, ctx) {
    setYear(y);
    const cs = m.contexts[w] || [];
    if (ctx && y !== 2024 && !cs.find((c) => c.cls === ctx)?.any_year) setContext('');
  }

  if (metaErr) return html`<main class="page"><${ErrorBox} error=${metaErr} /></main>`;
  if (!meta || year === null) return html`<main class="page"><div class="empty">Loading…</div></main>`;
  const agents = meta.agents[world] || [];
  const contexts = meta.contexts[world] || [];
  // experiments need OneShot or 2024+ Std worlds (scml contexts and agent swapping do not support the SCML2020-style world)
  const years = meta.tracks.filter((t) => t.track === world && t.style !== 'scml2020').map((t) => t.year).sort((a, b) => b - a);
  const ctxOk = (c) => c.any_year || year === 2024;
  const values = sweepVals.split(',').map((s) => s.trim()).filter(Boolean).map((s) => (Number.isNaN(+s) ? s : +s));
  const nCells = sweepVar && values.length ? values.length : 1;
  const nRuns = nCells * seeds * 2;
  const changeWorld = (w) => {
    setWorld(w); setOpponents(DEFAULT_OPP[w]);
    const ys = meta.tracks.filter((t) => t.track === w && t.style !== 'scml2020').map((t) => t.year);
    const ctx = w === 'std' ? 'StrongSupplierStdContext' : 'StrongSupplierContext';
    setContext(ctx); pickYear(meta, w, ys.includes(year) ? year : meta.new_year[w], ctx);
    setBaseline(w === 'std' ? 'GreedyStdAgent' : 'GreedyOneShotAgent');
  };
  const cycle = (l, i) => { const s = slots.map((r) => r.slice()); s[l][i] = ROLES[(ROLES.indexOf(s[l][i]) + 1) % 3]; setSlots(s); };
  const resize = (l, d) => { const s = slots.map((r) => r.slice()); if (d > 0 && s[l].length < 10) s[l].push('random'); if (d < 0 && s[l].length > 2) s[l].pop(); setSlots(s); };

  const submit = async (e) => {
    e.preventDefault();
    setErr(null); setBusy(true);
    const spec = {
      world, year, log_level: level, test: test.trim(), baseline: baseline.trim(), n_steps: +steps, seeds: +seeds,
      context: context || null,
      placement: context ? null : Object.fromEntries(slots.map((r, l) => [String(l), r])),
      opponents: context ? null : opponents,
      profile: Object.fromEntries(Object.entries(profile).filter(([, v]) => v !== 1)),
      extra: changedParams(extra, specs?.world || []),
      sweep: sweepVar && values.length ? { var: sweepVar.trim(), values } : null,
      jobs: jobs ? +jobs : null,
    };
    try {
      const r = await api('/api/experiments', { method: 'POST', body: spec });
      go('/experiment', { path: r.path });
    } catch (ex) { setErr(ex); setBusy(false); }
  };

  return html`<main class="page"><form class="stack" style="gap:20px" onSubmit=${submit}>
    <section style="display:flex;flex-wrap:wrap;gap:12px 24px;align-items:flex-end">
      <div style="flex:1 1 520px"><h1 style="font-size:24px;margin-bottom:4px">What does my agent do when…</h1>
        <p class="muted" style="margin:0">Pick a situation, place the agent, adjust its profile, then run identical worlds with the baseline in its place.</p></div>
      <button class="btn primary" type="submit" disabled=${busy || !test.trim() || !baseline.trim()}>Run ${nRuns} worlds</button>
    </section>
    <${ErrorBox} error=${err} />
    <datalist id="agent-list">${agents.map((a) => html`<option value=${a.name}>${a.path}</option>`)}
      ${(mine?.agents || []).flatMap((e) => e.classes.filter((c) => c.family === 'oneshot')).map((c) => html`<option value=${c.path}>My agent: ${c.name}</option>`)}</datalist>
    <div class="row" style="gap:18px">
      <section class="stack" style="flex:1 1 340px;min-width:0">
        <div class="card stack" style="gap:10px"><h2>1 · Agent under test</h2>
          <label class="field"><span>World</span><select class="input" onChange=${(e) => changeWorld(e.target.value)}>
            ${meta.worlds.map((w) => html`<option value=${w} selected=${w === world}>${w === 'oneshot' ? 'OneShot' : 'Standard'}</option>`)}</select></label>
          <label class="field"><span>SCML year</span><select class="input" onChange=${(e) => pickYear(meta, world, +e.target.value, context)}>
            ${years.map((y) => html`<option value=${y} selected=${y === year}>${y}</option>`)}</select></label>
          <label class="field"><span>Agent: a built-in name, one of your agents (see the Library) or an import path like mypkg.MyAgent</span>
            <input class="input mono" list="agent-list" value=${test} onInput=${(e) => setTest(e.target.value)} placeholder="mypkg.MyAgent" required /></label>
          ${!adding && html`<button type="button" class="linkish" style="font-size:12px;align-self:flex-start" onClick=${() => setAdding(true)}>+ add an agent from disk</button>`}
          ${adding && html`<${AddAgentFromDisk} compact=${true} onCancel=${() => setAdding(false)} onAdded=${(e) => { setAdding(false); reloadMine(); const c = e.classes.find((x) => x.family === 'oneshot'); if (c) setTest(c.path); }} />`}
          <label class="field"><span>Baseline to compare against</span>
            <input class="input mono" list="agent-list" value=${baseline} onInput=${(e) => setBaseline(e.target.value)} required /></label>
        </div>
        <div class="card"><h2>2 · Situation</h2><p class="sub">Presets are scml contexts: they decide the market around the agent and where it sits.</p>
          <div class="stack" style="gap:8px">
            ${contexts.map((c) => html`<button type="button" class=${'toggle' + (context === c.cls ? ' on' : '')} aria-pressed=${context === c.cls} disabled=${!ctxOk(c)} title=${ctxOk(c) ? '' : 'This scml context only builds SCML 2024 worlds'} onClick=${() => setContext(c.cls)}>
              <div style="font-weight:600">${c.name}${!ctxOk(c) ? html` <span class="muted" style="font-weight:400;font-size:12px">· SCML 2024 only</span>` : ''}</div><div class="mono muted" style="font-size:11px">${c.cls}</div></button>`)}
            <button type="button" class=${'toggle' + (!context ? ' on' : '')} aria-pressed=${!context} onClick=${() => setContext('')}>
              <div style="font-weight:600">Custom placement</div><div class="muted" style="font-size:11px">Choose the slots and opponents yourself</div></button>
          </div></div>
      </section>
      <section class="stack" style="flex:1 1 440px;min-width:0">
        <div class="card"><h2>3 · Placement</h2>
          ${context ? html`<p class="sub" style="margin:0">Set by ${context}. Choose “Custom placement” to place the agent yourself.</p>` : html`
          <p class="sub">Click a slot to cycle: <b>test</b> → <b>baseline</b> → <b>random</b> opponent. Each world also runs with the baseline in the test slots.</p>
          <div style="display:grid;grid-template-columns:repeat(${slots.length},minmax(0,1fr));gap:14px">
            ${slots.map((row, l) => html`<div>
              <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px"><span class="muted" style="font-size:12px">${l === 0 ? 'Level 0 (buys raw material)' : 'Level 1 (sells to market)'}</span>
                <span><button type="button" class="btn small" aria-label="Remove a slot" onClick=${() => resize(l, -1)}>−</button> <button type="button" class="btn small" aria-label="Add a slot" onClick=${() => resize(l, 1)}>+</button></span></div>
              <div class="stack" style="gap:6px">${row.map((role, i) => { const [bg, bd, fg] = ROLE_LOOK[role]; return html`<button type="button" class="btn" style="justify-content:space-between;background:${bg};border-color:${bd};color:${fg};font-weight:600" onClick=${() => cycle(l, i)}><span class="mono" style="font-size:12px">slot ${i + 1}</span><span>${role}</span></button>`; })}</div>
            </div>`)}
          </div>
          <div class="field" style="margin-top:12px"><span class="muted" style="font-size:12px">Random opponents are drawn from</span>
            <div class="toggles">${agents.map((a) => html`<button type="button" class=${'toggle' + (opponents.includes(a.name) ? ' on' : '')} aria-pressed=${opponents.includes(a.name)}
              onClick=${() => setOpponents(opponents.includes(a.name) ? opponents.filter((x) => x !== a.name) : [...opponents, a.name])}>${shortType(a.name)}</button>`)}</div></div>`}
        </div>
        <div class="card"><h2>4 · Profile adjustments for the tested agent</h2><p class="sub">Multipliers applied after the world is generated; everything else stays as sampled.</p>
          <div class="stack">${SLIDERS.map(([k, name, min, max, st]) => html`<div>
            <label for=${'sl-' + k} style="display:flex;justify-content:space-between;font-size:13px"><span>${name}</span><span class="mono">× ${fmt(profile[k] ?? 1)}</span></label>
            <input id=${'sl-' + k} type="range" min=${min} max=${max} step=${st} value=${profile[k] ?? 1} onInput=${(e) => setProfile({ ...profile, [k]: +e.target.value })} />
          </div>`)}</div></div>
      </section>
      <section class="stack" style="flex:1 1 340px;min-width:0">
        <div class="card stack" style="gap:10px"><h2>5 · Sweep and repeat</h2>
          <p class="sub" style="margin:0">Optionally vary one world parameter. Leave empty to run one setting.</p>
          <datalist id="param-list">${(specs?.world || []).filter((p) => !p.fixed).map((p) => html`<option value=${p.name}>${p.group}</option>`)}</datalist>
          <label class="field"><span>Parameter</span><input class="input mono" list="param-list" value=${sweepVar} onInput=${(e) => setSweepVar(e.target.value)} placeholder="exogenous_supply_predictability" /></label>
          <label class="field"><span>Values, comma separated</span><input class="input mono" value=${sweepVals} onInput=${(e) => setSweepVals(e.target.value)} placeholder="0.5, 0.7, 0.9" /></label>
          <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px">
            <label class="field"><span>Seeds</span><input class="input" type="number" min="1" value=${seeds} onInput=${(e) => setSeeds(Math.max(1, +e.target.value || 1))} /></label>
            <label class="field"><span>Steps</span><input class="input" type="number" min="5" value=${steps} onInput=${(e) => setSteps(+e.target.value)} /></label>
            <label class="field"><span>Processes</span><input class="input" type="number" min="1" value=${jobs} placeholder="auto" onInput=${(e) => setJobs(e.target.value)} /></label>
          </div>
          ${specs && html`<${ParamsEditor} title="World parameters" specs=${specs.world} values=${extra} setValues=${setExtra} hide=${['n_steps', ...PLACED]}
            note=${'The same for every world of the experiment. What you leave alone follows the ' + (context ? 'situation chosen above' : `SCML ${year} rules`) + '.'} />`}
          <${LogLevelField} levels=${meta.log_levels} level=${level} setLevel=${setLevel} style=${meta.tracks.find((t) => t.track === world && t.year === year)?.style} steps=${steps} />
          <div style="padding:10px 12px;background:var(--ground);border-radius:8px;font-size:13px">${nCells} setting${nCells > 1 ? 's' : ''} × ${seeds} seeds × 2 (test and baseline) = <b>${nRuns} worlds</b>. Results are saved as each pair finishes, so you can stop and continue later.</div>
        </div>
      </section>
    </div>
  </form></main>`;
}

function Forest({ cells, label }) {
  const pts = cells.filter((c) => c.mean_diff !== null);
  if (!pts.length) return html`<div class="empty">Results appear as pairs finish.</div>`;
  const vals = pts.flatMap((c) => [c.ci_low ?? c.mean_diff, c.ci_high ?? c.mean_diff, 0]);
  const lo = Math.min(...vals), hi = Math.max(...vals), span = (hi - lo) || 1;
  const X = (v) => 170 + (v - lo) / span * 700;
  const H = 30 + cells.length * 40;
  return html`<svg viewBox="0 0 900 ${H + 24}" style="width:100%;height:auto" class="svg-text" role="img" aria-label="Score difference, test minus baseline, with 95% intervals">
    <line x1=${X(0)} x2=${X(0)} y1="6" y2=${H} stroke="#16181D" stroke-dasharray="3 3" />
    <text x=${X(0)} y=${H + 16} text-anchor="middle" font-size="11" fill="#5A5E68">0 = same as baseline</text>
    ${cells.map((c, i) => {
      const y = 26 + i * 40;
      return html`<text x="156" y=${y + 4} text-anchor="end" font-size="13" class="mono" fill="#16181D">${c.value === null ? label : String(c.value)}</text>
        <line x1="170" x2="870" y1=${y} y2=${y} stroke="#EEEDE7" />
        ${c.ci_low !== null && html`<line x1=${X(c.ci_low)} x2=${X(c.ci_high)} y1=${y} y2=${y} stroke="#1D4ED8" stroke-width="3" />`}
        ${c.mean_diff !== null && html`<circle cx=${X(c.mean_diff)} cy=${y} r="6" fill=${c.mean_diff >= 0 ? '#1D4ED8' : '#C2410C'} />`}`;
    })}
  </svg>`;
}

export function ExperimentView({ path }) {
  const [poll, setPoll] = useState(0);
  const [{ data, error }, refresh] = useApi(() => api('/api/experiment', { params: { path } }), [path], poll);
  const [busy, setBusy] = useState(false);
  const running = data?.run?.status === 'running';
  if (data && running !== (poll > 0)) setPoll(running ? 2000 : 0);
  if (error && !data) return html`<main class="page"><${ErrorBox} error=${error} /></main>`;
  if (!data) return html`<main class="page"><div class="empty">Reading experiment…</div></main>`;
  const s = data.spec;
  const control = async (a) => { setBusy(true); try { await api(`/api/experiment/${a}`, { method: 'POST', body: { path } }); refresh(); } finally { setBusy(false); } };
  const sweepName = s.sweep?.var;
  return html`<main class="page">
    <section style="display:flex;flex-wrap:wrap;gap:12px 20px;align-items:center">
      <div style="flex:1 1 520px"><h1 style="font-size:24px">${shortType(s.test)} vs ${shortType(s.baseline)}</h1>
        <p class="muted" style="margin:2px 0 0">${s.context || 'Custom placement'} · ${s.n_steps} steps · ${s.seeds} seeds${sweepName ? ` · sweep ${sweepName}` : ''}${s.profile && Object.keys(s.profile).length ? ' · profile ' + Object.entries(s.profile).map(([k, v]) => `${k} ×${v}`).join(', ') : ''}</p></div>
      <${StatusChip} status=${data.run.status} /><span class="mono muted" style="font-size:13px">${data.n_done} / ${data.n_jobs} pairs</span>
      ${data.run.status !== 'finished' && html`<button class=${'btn' + (running ? '' : ' primary')} disabled=${busy} onClick=${() => control(running ? 'stop' : 'start')}>${running ? 'Stop' : (data.n_done ? 'Continue' : 'Start')}</button>`}
      <a class="btn" style="text-decoration:none" href=${href('/new/experiment', { test: s.test, baseline: s.baseline, world: s.world, year: s.year ?? 2024 })}>New variant</a>
    </section>
    ${data.run.error && html`<div class="error">${data.run.error}</div>`}
    <div class="row">
      <section class="card grow"><h2>Does the tested agent do better than the baseline?</h2>
        <p class="sub">Test minus baseline score on identical worlds, with a 95% interval. Right of the dashed line means the tested agent did better.</p>
        <${Forest} cells=${data.cells} label="all worlds" /></section>
      <section class="card side"><h2>Mean scores</h2>
        <div class="tbl-wrap"><table class="t"><thead><tr><th scope="col" style="width:34%" title=${sweepName || ''}>${sweepName ? 'Value' : 'Setting'}</th><th scope="col" class="num" style="width:22%">Test</th><th scope="col" class="num" style="width:22%">Baseline</th><th scope="col" class="num" style="width:22%">n</th></tr></thead>
        <tbody>${data.cells.map((c) => html`<tr><th scope="row" class="mono" style="font-weight:400">${c.value === null ? 'all' : String(c.value)}</th><td class="num">${fmt(c.test, 3)}</td><td class="num">${fmt(c.baseline, 3)}</td><td class="num">${c.n}</td></tr>`)}</tbody></table></div>
      </section>
    </div>
    <section><h2 style="font-size:16px;margin-bottom:8px">Every pair</h2>
      <p class="muted" style="margin:0 0 8px;font-size:13px">Open either world to see where the two runs part ways.</p>
      <div class="tbl-wrap" style="max-height:440px;overflow:auto"><table class="t">
        <thead><tr><th scope="col" style="width:16%" title=${sweepName || ''}>${sweepName ? 'Value' : 'Setting'}</th><th scope="col" class="num" style="width:10%">Seed</th><th scope="col" style="width:16%">Tested slot</th><th scope="col" class="num" style="width:12%">Test</th><th scope="col" class="num" style="width:12%">Baseline</th><th scope="col" class="num" style="width:12%">Difference</th><th scope="col" style="width:22%">Open</th></tr></thead>
        <tbody>${data.cells.flatMap((c) => c.runs.map((r) => html`<tr>
          <th scope="row" class="mono" style="font-weight:400">${c.value === null ? 'all' : String(c.value)}</th><td class="num">${r.seed}</td><td class="mono" style="font-size:12px">${(r.test_agents || []).join(', ')}</td>
          <td class="num">${fmt(r.test_score, 3)}</td><td class="num">${fmt(r.baseline_score, 3)}</td><td class="num" style="color:${r.diff >= 0 ? '#1D4ED8' : '#C2410C'};font-weight:600">${r.diff >= 0 ? '+' : ''}${fmt(r.diff, 3)}</td>
          <td>${r.test_path && html`<a href=${href('/world', { path: r.test_path })}>test</a>`} · ${r.baseline_path && html`<a href=${href('/world', { path: r.baseline_path })}>baseline</a>`}</td></tr>`))}
        </tbody></table></div></section>
  </main>`;
}
