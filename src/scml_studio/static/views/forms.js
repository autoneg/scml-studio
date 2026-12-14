// Forms to start a world or a tournament.
import { useState } from '../vendor/preact-htm.js';
import { html, api, useApi, go, shortType, ErrorBox } from '../lib.js';

function AgentPicker({ agents, chosen, setChosen, min = 1 }) {
  const [custom, setCustom] = useState('');
  const extra = chosen.filter((c) => !agents.some((a) => a.name === c));
  return html`<div class="stack" style="gap:8px">
    <div class="toggles">${agents.map((a) => html`<button type="button" class=${'toggle' + (chosen.includes(a.name) ? ' on' : '')} aria-pressed=${chosen.includes(a.name)} title=${a.path}
      onClick=${() => setChosen(chosen.includes(a.name) ? chosen.filter((x) => x !== a.name) : [...chosen, a.name])}>${shortType(a.name)}</button>`)}
      ${extra.map((c) => html`<button type="button" class="toggle on" aria-pressed="true" onClick=${() => setChosen(chosen.filter((x) => x !== c))} title="Remove">${c} ×</button>`)}
    </div>
    <div style="display:flex;gap:8px"><label class="field" style="flex:1"><span>Your own agent (import path)</span>
      <input class="input mono" value=${custom} onInput=${(e) => setCustom(e.target.value)} placeholder="mypkg.agents.MyAgent" /></label>
      <button type="button" class="btn" style="align-self:flex-end" disabled=${!custom.trim()} onClick=${() => { setChosen([...chosen, custom.trim()]); setCustom(''); }}>Add</button></div>
    ${chosen.length < min && html`<div class="muted" style="font-size:12px">Choose at least ${min}.</div>`}
  </div>`;
}

function WorldSelect({ world, setWorld, worlds }) {
  return html`<label class="field"><span>World</span><select class="input" onChange=${(e) => setWorld(e.target.value)}>
    ${worlds.map((w) => html`<option value=${w} selected=${w === world}>${w === 'oneshot' ? 'OneShot (SCML 2024)' : 'Standard (SCML 2024)'}</option>`)}</select></label>`;
}

const DEFAULTS = { oneshot: ['GreedyOneShotAgent', 'RandDistOneShotAgent', 'EqualDistOneShotAgent'], std: ['GreedyStdAgent', 'RandomStdAgent', 'SyncRandomStdAgent'] };

export function NewWorld({ preset }) {
  const [{ data: meta, error }] = useApi(() => api('/api/meta'), []);
  const [world, setWorld] = useState(preset.world || 'oneshot');
  const [chosen, setChosen] = useState(DEFAULTS[preset.world || 'oneshot']);
  const [steps, setSteps] = useState(50);
  const [levels, setLevels] = useState(2);
  const [seed, setSeed] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  if (error) return html`<main class="page"><${ErrorBox} error=${error} /></main>`;
  if (!meta) return html`<main class="page"><div class="empty">Loading…</div></main>`;
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      const r = await api('/api/live', { method: 'POST', body: { world, agents: chosen, n_steps: +steps, n_processes: +levels, seed: seed === '' ? null : +seed } });
      go('/live', { id: r.id });
    } catch (ex) { setErr(ex); setBusy(false); }
  };
  return html`<main class="page" style="max-width:900px">
    <div><h1 style="font-size:24px;margin-bottom:4px">Run a world</h1><p class="muted" style="margin:0">It opens paused at step 0. Checkpoints are saved every 10 steps and whenever you pause, so you can close the browser or stop the server and continue later.</p></div>
    <form class="card stack" onSubmit=${submit}>
      <${WorldSelect} world=${world} setWorld=${(w) => { setWorld(w); setChosen(DEFAULTS[w]); }} worlds=${meta.worlds} />
      <div class="field"><span class="muted" style="font-size:12px">Agents (factories are assigned these types at random)</span>
        <${AgentPicker} agents=${meta.agents[world]} chosen=${chosen} setChosen=${setChosen} /></div>
      <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px">
        <label class="field"><span>Steps</span><input class="input" type="number" min="2" value=${steps} onInput=${(e) => setSteps(e.target.value)} /></label>
        <label class="field"><span>Production levels</span><input class="input" type="number" min="2" max="6" value=${levels} onInput=${(e) => setLevels(e.target.value)} /></label>
        <label class="field"><span>Seed (optional)</span><input class="input" type="number" value=${seed} onInput=${(e) => setSeed(e.target.value)} placeholder="random" /></label>
      </div>
      <${ErrorBox} error=${err} />
      <button class="btn primary" style="align-self:flex-start" type="submit" disabled=${busy || !chosen.length}>${busy ? 'Creating…' : 'Create world'}</button>
    </form>
  </main>`;
}

export function NewTournament({ preset }) {
  const [{ data: meta, error }] = useApi(() => api('/api/meta'), []);
  const [world, setWorld] = useState(preset.world || 'oneshot');
  const [chosen, setChosen] = useState(DEFAULTS[preset.world || 'oneshot']);
  const [configs, setConfigs] = useState(3);
  const [runs, setRuns] = useState(1);
  const [steps, setSteps] = useState(30);
  const [parallel, setParallel] = useState('parallel');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  if (error) return html`<main class="page"><${ErrorBox} error=${error} /></main>`;
  if (!meta) return html`<main class="page"><div class="empty">Loading…</div></main>`;
  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr(null);
    try {
      const r = await api('/api/tournaments', { method: 'POST', body: { world, competitors: chosen, n_configs: +configs, n_runs_per_world: +runs, n_steps: +steps, parallelism: parallel } });
      go('/tournament', { path: r.path });
    } catch (ex) { setErr(ex); setBusy(false); }
  };
  return html`<main class="page" style="max-width:900px">
    <div><h1 style="font-size:24px;margin-bottom:4px">Run a tournament</h1><p class="muted" style="margin:0">The ANAC 2024 setup from scml. It runs in the background; stop it any time and resume where it stopped.</p></div>
    <form class="card stack" onSubmit=${submit}>
      <${WorldSelect} world=${world} setWorld=${(w) => { setWorld(w); setChosen(DEFAULTS[w]); }} worlds=${meta.worlds} />
      <div class="field"><span class="muted" style="font-size:12px">Competitors</span><${AgentPicker} agents=${meta.agents[world]} chosen=${chosen} setChosen=${setChosen} min=${2} /></div>
      <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px">
        <label class="field"><span>Configurations</span><input class="input" type="number" min="1" value=${configs} onInput=${(e) => setConfigs(e.target.value)} /></label>
        <label class="field"><span>Runs per world</span><input class="input" type="number" min="1" value=${runs} onInput=${(e) => setRuns(e.target.value)} /></label>
        <label class="field"><span>Steps</span><input class="input" type="number" min="5" value=${steps} onInput=${(e) => setSteps(e.target.value)} /></label>
        <label class="field"><span>Run worlds</span><select class="input" onChange=${(e) => setParallel(e.target.value)}>
          <option value="parallel" selected=${parallel === 'parallel'}>in parallel</option><option value="serial" selected=${parallel === 'serial'}>one at a time</option></select></label>
      </div>
      <${ErrorBox} error=${err} />
      <button class="btn primary" style="align-self:flex-start" type="submit" disabled=${busy || chosen.length < 2}>${busy ? 'Starting…' : 'Start tournament'}</button>
    </form>
  </main>`;
}
