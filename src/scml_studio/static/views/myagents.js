// Your own agents on disk: add a file or folder, pick its agent classes, keep copies.
import { useState } from '../vendor/preact-htm.js';
import { html, api, useApi, ErrorBox } from '../lib.js';

const FIT = { oneshot: 'OneShot · Standard 2024+', scml2020: 'Standard 2020–2023' };

// Type a path, look inside, choose the classes, register. `onAdded(entry)` after registering.
export function AddAgentFromDisk({ onAdded, onCancel, compact = false }) {
  const [path, setPath] = useState('');
  const [found, setFound] = useState(null);
  const [pick, setPick] = useState([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const look = async (e) => {
    e?.preventDefault(); setBusy(true); setErr(null); setFound(null);
    try {
      const r = await api('/api/my-agents/scan', { method: 'POST', body: { path: path.trim() } });
      setFound(r); setPick(r.classes.map((c) => c.path));
    } catch (ex) { setErr(ex); }
    setBusy(false);
  };
  const add = async () => {
    setBusy(true); setErr(null);
    try {
      const r = await api('/api/my-agents', { method: 'POST', body: { path: found.path, classes: pick } });
      setFound(null); setPath(''); onAdded?.(r);
    } catch (ex) { setErr(ex); }
    setBusy(false);
  };
  return html`<div class="stack" style="gap:8px">
    <div style="display:flex;gap:8px;align-items:flex-end;flex-wrap:wrap">
      <label class="field" style="flex:1 1 280px"><span>${compact ? 'A .py file, a package or a folder of modules' : 'Path to a .py file, a package folder or a folder of modules'}</span>
        <input class="input mono" value=${path} onInput=${(e) => setPath(e.target.value)} onKeyDown=${(e) => { if (e.key === 'Enter') { e.preventDefault(); look(); } }} placeholder="~/agents/my_agent.py" /></label>
      <button type="button" class="btn" disabled=${busy || !path.trim()} onClick=${look}>${busy && !found ? 'Looking…' : 'Find agents'}</button>
      ${onCancel && html`<button type="button" class="btn" onClick=${onCancel}>Cancel</button>`}
    </div>
    <${ErrorBox} error=${err} />
    ${found && html`<div class="card" style="padding:10px 12px;background:#FCFCFA">
      ${found.clashes.length > 0 && html`<div class="error" style="margin-bottom:8px">The module name <b class="mono">${found.clashes[0].module}</b> is already importable from <span class="mono">${found.clashes[0].other}</span>. Rename the file before adding it.</div>`}
      ${found.errors.map((x) => html`<details class="error" style="margin-bottom:8px"><summary><span class="mono">${x.module}</span> could not be imported: ${x.error.trim().split('\n').pop()}</summary><pre class="mono" style="font-size:11px;white-space:pre-wrap;margin:6px 0 0">${x.error}</pre></details>`)}
      ${!found.classes.length && html`<div class="muted" style="font-size:13px">No class derived from an scml agent base class (OneShotAgent, StdAgent, SCML2020Agent) was found.</div>`}
      ${found.classes.length > 0 && html`<div class="label" style="margin-bottom:6px">Agents found in ${found.modules.join(', ')}</div>
        <div class="stack" style="gap:4px">${found.classes.map((c) => html`<label style="display:flex;gap:8px;align-items:baseline;font-size:13px">
          <input type="checkbox" checked=${pick.includes(c.path)} onChange=${(e) => setPick(e.target.checked ? [...pick, c.path] : pick.filter((x) => x !== c.path))} />
          <span><b>${c.name}</b> <span class="muted mono" style="font-size:11px">${c.path}</span><br /><span class="muted" style="font-size:12px">${c.std_agent ? 'StdAgent · ' : ''}plays in ${FIT[c.family]}${c.doc ? ' · ' + c.doc : ''}</span></span></label>`)}</div>
        <button type="button" class="btn primary" style="margin-top:8px" disabled=${busy || !pick.length || found.clashes.length > 0} onClick=${add}>Add ${pick.length} agent${pick.length === 1 ? '' : 's'}</button>`}
    </div>`}
  </div>`;
}

// The Library's list of your agents: where they live, re-read, copy, remove.
export function MyAgentsCard() {
  const [{ data, error }, reload] = useApi(() => api('/api/my-agents'), []);
  const [adding, setAdding] = useState(false);
  const [msg, setMsg] = useState(null);
  const [err, setErr] = useState(null);
  const act = async (id, action) => {
    setErr(null); setMsg(null);
    try {
      if (action === 'remove') await api(`/api/my-agents/${id}`, { method: 'DELETE' });
      else {
        const r = await api(`/api/my-agents/${id}/${action}`, { method: 'POST' });
        if (action === 'snapshot') setMsg(`Saved a copy as ${r.path}`);
        if (action === 'rescan') setMsg(`${r.label}: ${r.classes.length} agent(s)${r.missing?.length ? `, gone: ${r.missing.join(', ')}` : ''}${r.new?.length ? `, new in the file (not added): ${r.new.join(', ')}` : ''}`);
      }
      reload();
    } catch (ex) { setErr(ex); }
  };
  const entries = data?.agents || [];
  return html`<section class="card stack" style="gap:10px">
    <div style="display:flex;gap:12px;align-items:flex-end;flex-wrap:wrap">
      <div style="flex:1 1 300px"><h2>My agents</h2><p class="sub" style="margin:0">Agents you are working on, from files on disk. They appear in every agent list as “My agents”, and new worlds use your latest edits. “Save a copy” keeps a snapshot under a new name in the studio folder.</p></div>
      ${!adding && html`<button type="button" class="btn" onClick=${() => setAdding(true)}>Add from disk</button>`}
    </div>
    ${adding && html`<${AddAgentFromDisk} onAdded=${() => { setAdding(false); reload(); }} onCancel=${() => setAdding(false)} />`}
    <${ErrorBox} error=${error || err} />
    ${msg && html`<div class="muted mono" style="font-size:12px">${msg}</div>`}
    ${entries.length > 0 && html`<div class="tbl-wrap"><table class="t"><thead><tr><th scope="col" style="width:34%">Agents</th><th scope="col">From</th><th scope="col" style="width:240px"></th></tr></thead>
      <tbody>${entries.map((e) => html`<tr>
        <th scope="row">${e.classes.map((c) => html`<div>${c.name} <span class="muted" style="font-size:11px;font-weight:400">${FIT[c.family]}</span></div>`)}</th>
        <td class="mono" style="font-size:12px;word-break:break-all">${e.path}${!e.exists && html` <span class="badge bad">missing</span>`}${e.snapshot_of && html`<div class="muted" style="font-size:11px">copy of ${e.snapshot_of}</div>`}</td>
        <td><div style="display:flex;gap:6px;flex-wrap:wrap">
          <button type="button" class="btn small" onClick=${() => act(e.id, 'rescan')} title="Look at the file again">Re-read</button>
          <button type="button" class="btn small" onClick=${() => act(e.id, 'snapshot')} title="Keep a copy of the file as it is now">Save a copy</button>
          <button type="button" class="btn small" onClick=${() => act(e.id, 'remove')} title="Forget this agent (the file stays)">Remove</button></div></td>
      </tr>`)}</tbody></table></div>`}
    ${data && !entries.length && !adding && html`<div class="muted" style="font-size:13px">None yet.</div>`}
  </section>`;
}
