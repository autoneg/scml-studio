// Forms to start a world or a tournament: SCML year + track, agents from scml and scml-agents, self-play.
import { useEffect, useState } from '../vendor/preact-htm.js';
import { html, api, useApi, go, shortType, ErrorBox } from '../lib.js';
import { AddAgentFromDisk } from './myagents.js';
import { ParamsEditor, changedParams, useParams, valueText } from './params.js';

const TRACK_NAMES = { oneshot: 'OneShot', std: 'Standard' };
const lastPart = (p) => (p || '').split('.').pop();

// The year of a new run unless another is chosen (2027; the server decides).
const defaultYear = (meta, track) => meta.new_year[track];

// The year's own value of a world parameter, to show in an empty field.
export const yearDefault = (specs, name) => { const p = (specs || []).find((x) => x.name === name); return p && p.default !== null ? valueText(p.default) : 'the year\'s rules'; };

// Track + year selects. Changing either keeps the chosen agents while the agent family stays the same.
function TrackYear({ meta, track, year, onChange }) {
  const ofTrack = meta.tracks.filter((t) => t.track === track).sort((a, b) => b.year - a.year);
  const tracks = [...new Set(meta.tracks.map((t) => t.track))];
  return html`<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px">
    <label class="field"><span>Track</span><select class="input" onChange=${(e) => { const t = e.target.value; const ys = meta.tracks.filter((x) => x.track === t).map((x) => x.year); onChange(t, ys.includes(year) ? year : defaultYear(meta, t)); }}>
      ${tracks.map((t) => html`<option value=${t} selected=${t === track}>${TRACK_NAMES[t] || t}</option>`)}</select></label>
    <label class="field"><span>SCML year (world rules and background agents)</span><select class="input" onChange=${(e) => onChange(track, +e.target.value)}>
      ${ofTrack.map((t) => html`<option value=${t.year} selected=${t.year === year}>${t.year}${t.style === 'scml2020' ? ' · SCML2020-style world' : ''}</option>`)}</select></label>
  </div>`;
}

// What each log level keeps (see loglevel.py), and rough disk use per world step, measured on
// 20-step worlds with the default factory counts (KB/step; SCML2020-style worlds have no ufuns).
const LEVEL_TEXT = {
  summary: 'Stats and contracts: the production graph, scores, prices and insights.',
  negotiations: 'Adds every negotiation with its offers: negotiation lists and offer traces.',
  full: 'Adds each factory\'s utility function per step: utility-space plots and offer utilities.',
};
const KB_PER_STEP = { oneshot: { summary: 8, negotiations: 17, full: 18 }, std: { summary: 9, negotiations: 44, full: 50 }, scml2020: { summary: 18, negotiations: 37, full: 37 } };
const size = (kb) => (kb >= 1024 ? `${(kb / 1024).toFixed(kb >= 10240 ? 0 : 1)} MB` : `${Math.round(kb)} KB`);

// The log level select, with what it keeps and roughly how much disk each world takes.
export function LogLevelField({ levels, level, setLevel, style, steps, note = '' }) {
  const kb = KB_PER_STEP[style]?.[level];
  return html`<div class="field"><span>Log level (what is saved for later viewing)</span>
    <div class="toggles" role="radiogroup">${levels.map((l) => html`<button type="button" role="radio" aria-checked=${l === level} class=${'toggle' + (l === level ? ' on' : '')} onClick=${() => setLevel(l)}>${l}</button>`)}</div>
    <span class="muted" style="font-size:12px">${LEVEL_TEXT[level]}${kb && +steps > 0 ? ` About ${size(kb * steps)} per world of ${steps} steps.` : kb ? ` About ${size(kb)} per step of each world.` : ''}${style === 'scml2020' && level === 'full' ? ' SCML2020-style worlds have no utility functions to record.' : ''}${note}</span>
  </div>`;
}

const styleOf = (meta, track, year) => meta.tracks.find((t) => t.track === track && t.year === year)?.style;
const defaultsOf = (meta, track, year) => meta.tracks.find((t) => t.track === track && t.year === year)?.defaults || [];

// Everything a form needs to know about its track and year.
function useTrack(meta, preset) {
  const track0 = preset.world || 'oneshot';
  const year0 = preset.year ? +preset.year : meta ? defaultYear(meta, track0) : null;
  const [sel, setSel] = useState(null);
  const cur = sel || (meta ? { track: track0, year: year0 } : null);
  return [cur, (t, y, keep) => setSel({ track: t, year: y, keep })];
}

function Badge({ a }) {
  if (a.failing) return html`<span class="badge bad" title=${'Known not to run with the installed packages: ' + a.failing}>known issue</span>`;
  if (a.winner) return html`<span class="badge win" title=${`Winner of SCML ${a.year} (${a.track})${a.place ? ', place ' + a.place + ' (from the ANAC results page)' : ''}`}>winner</span>`;
  if (a.finalist) return html`<span class="badge fin" title="Finalist of SCML ${a.year} (${a.track})">finalist</span>`;
  return null;
}

function AgentChip({ a, label, on, toggle, onSelfPlay, selfPlayLabel, title }) {
  return html`<span class=${'pick' + (on ? ' on' : '')}>
    <button type="button" class="pick-main" aria-pressed=${on} title=${title} onClick=${toggle}>${label}${a && html` <${Badge} a=${a} />`}</button>
    ${onSelfPlay && html`<button type="button" class="pick-sp" title=${selfPlayLabel} aria-label=${selfPlayLabel} onClick=${onSelfPlay}>⟳</button>`}
  </span>`;
}

// Agents for a track and year, grouped: scml's built-ins, then scml-agents by competition year.
// `single` makes it pick one agent (self-play). `onSelfPlay(value, label)` adds a quick action to every agent.
export function AgentPicker({ track, year, chosen, setChosen, min = 1, single = false, onSelfPlay, selfPlayVerb = 'self-play' }) {
  const [custom, setCustom] = useState('');
  const [q, setQ] = useState('');
  const [top, setTop] = useState(false);
  const [opened, setOpened] = useState({});
  const [adding, setAdding] = useState(false);  // year -> open, once the user toggles a group
  const [poll, setPoll] = useState(0);
  const [{ data, error }, reload] = useApi(() => api('/api/agents', { params: { track, year } }), [track, year], poll);
  const loading = data?.scml_agents?.status === 'loading';
  useEffect(() => setPoll(loading ? 3000 : 0), [loading]);  // poll while scml-agents' list is being built
  if (error) return html`<${ErrorBox} error=${error} />`;
  if (!data) return html`<div class="muted">Loading agents…</div>`;
  const builtin = data.builtin;
  const sa = data.scml_agents;
  const mine = data.my_agents || [];
  const known = new Map([...builtin.map((a) => [a.name, { label: a.name }]), ...sa.agents.map((a) => [a.path, { label: a.name, a }]), ...mine.map((a) => [a.path, { label: a.name }])]);
  const labelOf = (v) => known.get(v)?.label || lastPart(v) || v;
  const pick = (v) => setChosen(single ? [v] : chosen.includes(v) ? chosen.filter((x) => x !== v) : [...chosen, v]);
  const needle = q.trim().toLowerCase();
  const match = (...xs) => !needle || xs.some((x) => String(x || '').toLowerCase().includes(needle));
  const bi = builtin.filter((a) => match(a.name, a.path));
  const my = mine.filter((a) => match(a.name, a.path, a.source, 'mine'));
  const sas = sa.agents.filter((a) => (!top || a.winner || a.finalist) && match(a.name, a.team, a.year, a.path, a.winner && 'winner', a.finalist && 'finalist'));
  const years = [...new Set(sas.map((a) => a.year))].sort((a, b) => (a === year ? -1 : b === year ? 1 : String(b).localeCompare(String(a))));
  const sp = (v) => onSelfPlay && (() => onSelfPlay(v, labelOf(v)));
  const spLabel = (v) => `${selfPlayVerb} with ${labelOf(v)} only`;
  return html`<div class="stack" style="gap:10px">
    <div class="picked">${chosen.length ? chosen.map((c) => html`<button type="button" class="toggle on" title=${'Remove ' + c} onClick=${() => setChosen(chosen.filter((x) => x !== c))}>${shortType(labelOf(c))} ×</button>`)
      : html`<span class="muted" style="font-size:13px">No agent chosen yet.</span>`}</div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
      <input class="input" style="flex:1 1 240px" type="search" value=${q} onInput=${(e) => setQ(e.target.value)} placeholder="Search agents, teams or years…" aria-label="Search agents" />
      <label style="font-size:13px;display:flex;gap:6px;align-items:center"><input type="checkbox" checked=${top} onChange=${(e) => setTop(e.target.checked)} /> winners & finalists only</label>
    </div>
    <div class="picker">
      ${!top && (my.length > 0 || adding || !needle) && html`<div class="pgroup"><div style="display:flex;gap:10px;align-items:baseline"><div class="label">My agents</div>
          ${!adding && html`<button type="button" class="linkish" style="font-size:12px" onClick=${() => setAdding(true)}>+ add from disk</button>`}</div>
        ${my.length > 0 && html`<div class="toggles" style="margin-top:8px">${my.map((a) => html`<${AgentChip} label=${a.name} title=${`${a.path}\nfrom ${a.source}${a.exists ? '' : ' (missing)'}`} on=${chosen.includes(a.path)} toggle=${() => pick(a.path)} onSelfPlay=${sp(a.path)} selfPlayLabel=${spLabel(a.path)} />`)}</div>`}
        ${!my.length && !adding && html`<div class="muted" style="font-size:12px;margin-top:4px">${mine.length ? 'None matches.' : 'Add an agent you are working on from a file or folder; new worlds always use your latest edits.'}</div>`}
        ${adding && html`<div style="margin-top:8px"><${AddAgentFromDisk} compact=${true} onCancel=${() => setAdding(false)} onAdded=${(e) => { setAdding(false); reload(); const fits = e.classes.filter((c) => (c.family === 'scml2020') === (data.style === 'scml2020')).map((c) => c.path); if (fits.length) setChosen(single ? fits.slice(0, 1) : [...chosen, ...fits.filter((x) => !chosen.includes(x))]); }} /></div>`}
      </div>`}
      ${bi.length > 0 && !top && html`<div class="pgroup"><div class="label">scml built-ins</div><div class="toggles">
        ${bi.map((a) => html`<${AgentChip} label=${shortType(a.name)} title=${a.path} on=${chosen.includes(a.name)} toggle=${() => pick(a.name)} onSelfPlay=${sp(a.name)} selfPlayLabel=${spLabel(a.name)} />`)}</div></div>`}
      ${sa.status === 'loading' && html`<div class="muted" style="font-size:13px;padding:6px 0">Loading the scml-agents strategies… The first time takes up to a minute; the list is cached afterwards.</div>`}
      ${sa.status === 'missing' && html`<div class="muted" style="font-size:13px">Install <span class="mono">scml-agents</span> to choose past ANAC strategies.</div>`}
      ${sa.status === 'error' && html`<div class="error">${sa.error} <button type="button" class="btn" onClick=${() => api('/api/agents', { params: { track, year, retry: true } }).then(reload)}>Retry</button></div>`}
      ${years.map((y) => {
        const as = sas.filter((a) => a.year === y).sort((a, b) => !!a.failing - !!b.failing);  // known issues last
        const open = !!needle || top || (opened[y] ?? (y === year || years.length <= 2));
        return html`<div class="pgroup">
          <button type="button" class="pgroup-head" aria-expanded=${open} disabled=${!!needle || top} onClick=${() => setOpened({ ...opened, [y]: !open })}>
            <span class="chev">${open ? '▾' : '▸'}</span><span class="label">scml-agents · ${y === 'contrib' ? 'contributed' : 'SCML ' + y}</span> <span class="muted" style="font-size:12px">${as.length} agent${as.length === 1 ? '' : 's'}</span></button>
          ${open && html`<div class="toggles" style="margin-top:8px">${as.map((a) => html`<${AgentChip} a=${a} label=${a.name} title=${`${a.path}\nteam ${a.team} · SCML ${a.year} ${a.track}`} on=${chosen.includes(a.path)} toggle=${() => pick(a.path)} onSelfPlay=${sp(a.path)} selfPlayLabel=${spLabel(a.path)} />`)}</div>`}
        </div>`;
      })}
      ${sa.status === 'ready' && !years.length && html`<div class="muted" style="font-size:13px">${needle || top ? 'No scml-agents strategy matches.' : 'scml-agents has no strategy for this track and world.'}</div>`}
    </div>
    <div style="display:flex;gap:8px"><label class="field" style="flex:1"><span>Your own agent (import path)</span>
      <input class="input mono" value=${custom} onInput=${(e) => setCustom(e.target.value)} placeholder="mypkg.agents.MyAgent" /></label>
      <button type="button" class="btn" style="align-self:flex-end" disabled=${!custom.trim()} onClick=${() => { pick(custom.trim()); setCustom(''); }}>Add</button></div>
    ${chosen.length < min && html`<div class="muted" style="font-size:12px">Choose at least ${min}.</div>`}
  </div>`;
}

function ModeSwitch({ selfPlay, setSelfPlay, what }) {
  return html`<div class="field"><span class="muted" style="font-size:12px">Mode</span><div class="toggles" role="radiogroup">
    <button type="button" role="radio" aria-checked=${!selfPlay} class=${'toggle' + (!selfPlay ? ' on' : '')} onClick=${() => setSelfPlay(false)}>${what === 'world' ? 'Mixed agents' : 'Competition'}</button>
    <button type="button" role="radio" aria-checked=${selfPlay} class=${'toggle' + (selfPlay ? ' on' : '')} onClick=${() => setSelfPlay(true)}>Self-play: one agent in every factory</button>
  </div></div>`;
}

// state shared by both forms: track/year, chosen agents (reset to the year's defaults when the agent family changes)
function useAgentsState(meta, preset) {
  const [ty, setTy] = useTrack(meta, preset);
  const [chosen, setChosen] = useState(null);
  const [selfPlay, setSelfPlay] = useState(preset.self_play === '1' || preset.self_play === 'true');
  const presetAgents = preset.agent ? [preset.agent] : null;
  const cur = chosen ?? (meta && ty ? (presetAgents || defaultsOf(meta, ty.track, ty.year)) : []);
  const change = (t, y) => {
    const same = styleOf(meta, t, y) === styleOf(meta, ty.track, ty.year) && t === ty.track;
    setTy(t, y);
    if (!same) setChosen(defaultsOf(meta, t, y));
  };
  const setMode = (sp) => { setSelfPlay(sp); if (sp && cur.length > 1) setChosen(cur.slice(0, 1)); };
  return { ty, change, chosen: cur, setChosen, selfPlay, setMode };
}

export function NewWorld({ preset }) {
  const [{ data: meta, error }] = useApi(() => api('/api/meta'), []);
  const s = useAgentsState(meta, preset);
  const [steps, setSteps] = useState('');
  const [levels, setLevels] = useState('');
  const [extra, setExtra] = useState({});
  const [{ data: specs, error: specsErr }] = useParams(s.ty?.track, s.ty?.year);
  const [seed, setSeed] = useState('');
  const [level, setLevel] = useState('full');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  if (error) return html`<main class="page"><${ErrorBox} error=${error} /></main>`;
  if (!meta || !s.ty) return html`<main class="page"><div class="empty">Loading…</div></main>`;
  const create = async (agents) => {
    setBusy(true); setErr(null);
    try {
      const r = await api('/api/live', { method: 'POST', body: { world: s.ty.track, year: s.ty.year, log_level: level, agents, n_steps: steps === '' ? null : +steps, n_processes: levels === '' ? null : +levels, extra: changedParams(extra, specs?.world || []), seed: seed === '' ? null : +seed } });
      go('/live', { id: r.id });
    } catch (ex) { setErr(ex); setBusy(false); }
  };
  const submit = (e) => { e.preventDefault(); create(s.selfPlay ? s.chosen.slice(0, 1) : s.chosen); };
  return html`<main class="page" style="max-width:960px">
    <div><h1 style="font-size:24px;margin-bottom:4px">Run a world</h1><p class="muted" style="margin:0">It opens paused at step 0. Checkpoints are saved every 10 steps and whenever you pause, so you can close the browser or stop the server and continue later.</p></div>
    <form class="card stack" onSubmit=${submit}>
      <${TrackYear} meta=${meta} track=${s.ty.track} year=${s.ty.year} onChange=${s.change} />
      <${ModeSwitch} selfPlay=${s.selfPlay} setSelfPlay=${s.setMode} what="world" />
      <div class="field"><span class="muted" style="font-size:12px">${s.selfPlay ? 'The agent every factory runs (pick one, or press ⟳ on any agent to start right away)' : 'Agents (factories are assigned these types at random). ⟳ starts a self-play world with that agent alone.'}</span>
        <${AgentPicker} track=${s.ty.track} year=${s.ty.year} chosen=${s.chosen} setChosen=${s.setChosen} single=${s.selfPlay} onSelfPlay=${busy ? null : (v) => create([v])} selfPlayVerb="Run a self-play world" /></div>
      <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px">
        <label class="field"><span>Steps</span><input class="input" type="number" min="2" value=${steps} placeholder=${yearDefault(specs?.world, 'n_steps')} onInput=${(e) => setSteps(e.target.value)} /></label>
        <label class="field"><span>Production levels</span><input class="input" type="number" min="2" max="6" value=${levels} placeholder=${yearDefault(specs?.world, 'n_processes')} onInput=${(e) => setLevels(e.target.value)} /></label>
        <label class="field"><span>Seed (optional)</span><input class="input" type="number" value=${seed} onInput=${(e) => setSeed(e.target.value)} placeholder="random" /></label>
      </div>
      <${ErrorBox} error=${specsErr} />
      ${specs && html`<${ParamsEditor} title="World parameters" specs=${specs.world} values=${extra} setValues=${setExtra} hide=${['n_steps', 'n_processes']}
        note=${`Everything scml accepts for an SCML ${s.ty.year} world. What you leave alone follows that year's rules.`} />`}
      <${LogLevelField} levels=${meta.log_levels} level=${level} setLevel=${setLevel} style=${styleOf(meta, s.ty.track, s.ty.year)} steps=${steps} />
      <${ErrorBox} error=${err} />
      <button class="btn primary" style="align-self:flex-start" type="submit" disabled=${busy || !s.chosen.length}>${busy ? 'Creating…' : s.selfPlay ? 'Create self-play world' : 'Create world'}</button>
    </form>
  </main>`;
}

export function NewTournament({ preset }) {
  const [{ data: meta, error }] = useApi(() => api('/api/meta'), []);
  const s = useAgentsState(meta, preset);
  const [configs, setConfigs] = useState(3);
  const [runs, setRuns] = useState(1);
  const [steps, setSteps] = useState('');
  const [extra, setExtra] = useState({});
  const [tparams, setTparams] = useState({});
  const [{ data: specs, error: specsErr }] = useParams(s.ty?.track, s.ty?.year);
  const [parallel, setParallel] = useState('parallel');
  const [level, setLevel] = useState('full');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  if (error) return html`<main class="page"><${ErrorBox} error=${error} /></main>`;
  if (!meta || !s.ty) return html`<main class="page"><div class="empty">Loading…</div></main>`;
  const start = async (competitors, selfPlay) => {
    setBusy(true); setErr(null);
    try {
      const r = await api('/api/tournaments', { method: 'POST', body: { world: s.ty.track, year: s.ty.year, log_level: level, competitors, self_play: selfPlay, n_configs: +configs, n_runs_per_world: +runs, n_steps: steps === '' ? null : +steps, extra: changedParams(extra, specs?.tournament_world || []), tournament_params: changedParams(tparams, specs?.tournament || []), parallelism: parallel } });
      go('/tournament', { path: r.path });
    } catch (ex) { setErr(ex); setBusy(false); }
  };
  const submit = (e) => { e.preventDefault(); start(s.selfPlay ? s.chosen.slice(0, 1) : s.chosen, s.selfPlay); };
  const ok = s.selfPlay ? s.chosen.length >= 1 : s.chosen.length >= 2;
  return html`<main class="page" style="max-width:960px">
    <div><h1 style="font-size:24px;margin-bottom:4px">Run a tournament</h1><p class="muted" style="margin:0">The ANAC setup of the chosen year from scml. It runs in the background; stop it any time and resume where it stopped.</p></div>
    <form class="card stack" onSubmit=${submit}>
      <${TrackYear} meta=${meta} track=${s.ty.track} year=${s.ty.year} onChange=${s.change} />
      <${ModeSwitch} selfPlay=${s.selfPlay} setSelfPlay=${s.setMode} what="tournament" />
      <div class="field"><span class="muted" style="font-size:12px">${s.selfPlay ? 'The agent that plays against copies of itself (every factory runs it)' : 'Competitors (the year\'s background agents fill the other factories). ⟳ starts a self-play tournament with that agent alone.'}</span>
        <${AgentPicker} track=${s.ty.track} year=${s.ty.year} chosen=${s.chosen} setChosen=${s.setChosen} min=${s.selfPlay ? 1 : 2} single=${s.selfPlay} onSelfPlay=${busy ? null : (v) => start([v], true)} selfPlayVerb="Start a self-play tournament" /></div>
      <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px">
        <label class="field"><span>Configurations</span><input class="input" type="number" min="1" value=${configs} onInput=${(e) => setConfigs(e.target.value)} /></label>
        <label class="field"><span>Runs per world</span><input class="input" type="number" min="1" value=${runs} onInput=${(e) => setRuns(e.target.value)} /></label>
        <label class="field"><span>Steps</span><input class="input" type="number" min="5" value=${steps} placeholder=${yearDefault(specs?.tournament_world, 'n_steps')} onInput=${(e) => setSteps(e.target.value)} /></label>
        <label class="field"><span>Run worlds</span><select class="input" onChange=${(e) => setParallel(e.target.value)}>
          <option value="parallel" selected=${parallel === 'parallel'}>in parallel</option><option value="serial" selected=${parallel === 'serial'}>one at a time</option></select></label>
      </div>
      <${ErrorBox} error=${specsErr} />
      ${specs && html`<${ParamsEditor} title="Tournament parameters" specs=${specs.tournament} values=${tparams} setValues=${setTparams} hide=${['n_configs', 'n_runs_per_world', 'parallelism']}
        note="Everything scml's tournament accepts: background agents, competitors per world, time limits…" />
        <${ParamsEditor} title="World parameters" specs=${specs.tournament_world} values=${extra} setValues=${setExtra} hide=${['n_steps']}
        note=${`Applied to every world of the tournament. What you leave alone follows the SCML ${s.ty.year} rules.`} />`}
      <${LogLevelField} levels=${meta.log_levels} level=${level} setLevel=${setLevel} style=${styleOf(meta, s.ty.track, s.ty.year)} steps=${steps} note=" A tournament runs many worlds (configurations × assignments × runs)." />
      <${ErrorBox} error=${err} />
      <button class="btn primary" style="align-self:flex-start" type="submit" disabled=${busy || !ok}>${busy ? 'Starting…' : s.selfPlay ? 'Start self-play tournament' : 'Start tournament'}</button>
    </form>
  </main>`;
}
