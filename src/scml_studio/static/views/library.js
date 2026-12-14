// Library: everything on this machine, plus the ways to start something new.
import { useState } from '../vendor/preact-htm.js';
import { html, api, useApi, go, href, StatusChip, ErrorBox } from '../lib.js';
import { MyAgentsCard } from './myagents.js';

const ROUTE = { world: '/world', tournament: '/tournament', experiment: '/experiment' };
const KIND = { world: 'World', tournament: 'Tournament', experiment: 'Experiment', live: 'Live world' };

function Card({ title, body, to, label, primary }) {
  return html`<div class="card" style="flex:1 1 240px;display:flex;flex-direction:column;gap:8px">
    <h2>${title}</h2><p class="muted" style="margin:0;font-size:13px;flex:1">${body}</p>
    <a class=${'btn' + (primary ? ' primary' : '')} style="align-self:flex-start;text-decoration:none" href=${to}>${label}</a>
  </div>`;
}

export function Library() {
  const [{ data, error }, refresh] = useApi(() => api('/api/library'), [], 5000);
  const [folder, setFolder] = useState('');
  const [openErr, setOpenErr] = useState(null);
  const [filter, setFilter] = useState('');
  const [kind, setKind] = useState('all');

  const open = async (e) => {
    e.preventDefault();
    setOpenErr(null);
    try {
      const r = await api('/api/classify', { params: { path: folder.trim() } });
      if (!r.kind) {
        await api('/api/library/roots', { method: 'POST', body: { path: r.path } });
        setOpenErr(new Error('That folder holds no world, tournament or experiment itself. It was added to the library, so anything inside it now shows below.'));
        refresh();
        return;
      }
      go(ROUTE[r.kind], { path: r.path });
    } catch (err) { setOpenErr(err); }
  };

  const items = (data?.items || []).filter((i) => (kind === 'all' || i.kind === kind) && (!filter || (i.name + ' ' + (i.detail || '')).toLowerCase().includes(filter.toLowerCase())));
  return html`<main class="page">
    <div><h1 style="font-size:26px;margin-bottom:4px">Open something, or start something</h1>
      <p class="muted" style="margin:0">Tournaments, saved worlds and everything run here show up below, with no compile step: a folder is read when you open it.</p></div>
    <div class="row" style="gap:16px">
      <${Card} title="Run a world" body="Pick agents and a world type. Step, pause, save checkpoints and fork from any step." to="#/new/world" label="New world" primary />
      <${Card} title="Run a tournament" body="ANAC-style OneShot or Std tournament. Stop it any time and resume later." to="#/new/tournament" label="New tournament" />
      <${Card} title="Design an experiment" body="Put an agent in a chosen situation and compare it with a baseline on identical worlds." to="#/new/experiment" label="New experiment" />
      <form class="card" style="flex:1 1 300px;display:flex;flex-direction:column;gap:8px" onSubmit=${open}>
        <h2>Open a folder</h2>
        <p class="muted" style="margin:0;font-size:13px">A world or tournament log folder written by scml, or a folder that contains them.</p>
        <label class="field"><span class="muted" style="font-size:12px">Folder path</span>
          <input class="input mono" value=${folder} onInput=${(e) => setFolder(e.target.value)} placeholder="~/negmas/tournaments/…" required /></label>
        <button class="btn" style="align-self:flex-start" type="submit">Open</button>
        <${ErrorBox} error=${openErr} />
      </form>
    </div>
    <${MyAgentsCard} />
    <${ErrorBox} error=${error} />
    ${data?.live?.length > 0 && html`<section class="card"><h2>Running in this session</h2>
      <div class="tbl-wrap"><table class="t" style="margin-top:8px"><thead><tr><th scope="col" style="width:40%">Name</th><th scope="col" style="width:30%">Progress</th><th scope="col" style="width:30%">Status</th></tr></thead>
      <tbody>${data.live.map((l) => html`<tr class="click" onClick=${() => go('/live', { id: l.id })}><th scope="row"><a href=${href('/live', { id: l.id })}>${l.name}</a></th><td class="mono">${l.current_step} / ${l.n_steps} steps</td><td><${StatusChip} status=${l.status} /></td></tr>`)}</tbody></table></div>
    </section>`}
    <section>
      <div style="display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;margin-bottom:10px">
        <div><h2 style="font-size:16px">Recent</h2><p class="muted" style="margin:0;font-size:13px">From ${data ? data.roots.length : '…'} folders. Newest first.</p></div>
        <div style="flex:1"></div>
        <label class="field" style="width:260px"><span class="muted" style="font-size:12px">Filter</span><input class="input" value=${filter} onInput=${(e) => setFilter(e.target.value)} placeholder="name or agent" /></label>
        <label class="field"><span class="muted" style="font-size:12px">Kind</span>
          <select class="input" style="width:auto" onChange=${(e) => setKind(e.target.value)}>${['all', 'world', 'tournament', 'experiment'].map((k) => html`<option value=${k} selected=${kind === k}>${k === 'all' ? 'Everything' : KIND[k] + 's'}</option>`)}</select></label>
      </div>
      ${!data && html`<div class="card empty">Looking for logs…</div>`}
      ${data && !items.length && html`<div class="card empty">Nothing here yet. Run a world, a tournament or an experiment, or open a folder.</div>`}
      ${items.length > 0 && html`<div class="tbl-wrap"><table class="t" style="min-width:760px">
        <thead><tr><th scope="col" style="width:30%">Name</th><th scope="col" style="width:11%">Kind</th><th scope="col" style="width:27%">Setup</th><th scope="col" style="width:14%">Progress</th><th scope="col" style="width:18%">Status</th></tr></thead>
        <tbody>${items.slice(0, 200).map((i) => html`<tr class="click" onClick=${() => go(ROUTE[i.kind], { path: i.path })} title=${i.path}>
          <th scope="row"><a href=${href(ROUTE[i.kind], { path: i.path })} onClick=${(e) => e.stopPropagation()}>${i.name}</a><div class="muted mono" style="font-size:11px;font-weight:400">${new Date(i.mtime * 1000).toLocaleString()}</div></th>
          <td>${KIND[i.kind]}</td><td class="mono" style="font-size:12px">${i.detail || ''}</td><td class="mono" style="font-size:12px">${i.progress || ''}</td><td><${StatusChip} status=${i.status} /></td></tr>`)}
        </tbody></table></div>`}
    </section>
    <section class="card"><h2>From Python or the terminal</h2>
      <pre class="mono" style="margin:8px 0 0;font-size:13px;line-height:1.6;white-space:pre-wrap">$ scml-studio                         # this page
$ scml-studio open PATH               # a world, tournament or experiment folder
$ scml-studio run --agents GreedyOneShotAgent,RandDistOneShotAgent --steps 50

>>> from scml_studio import watch
>>> watch(world)   # follow a world you step yourself, e.g. in a notebook</pre>
    </section>
  </main>`;
}
