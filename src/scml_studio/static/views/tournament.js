// Tournament: who wins, by how much, is it real, and why.
import { useState } from '../vendor/preact-htm.js';
import { html, api, useApi, go, href, fmt, shortType, typeColors, StatusChip, ErrorBox } from '../lib.js';

function shade(v) {
  if (v === null || v === undefined) return ['transparent', '#16181D'];
  if (v >= 1) { const a = Math.min(1, (v - 1) / 0.3); return [`rgba(29,78,216,${(0.1 + 0.6 * a).toFixed(2)})`, a > 0.55 ? '#fff' : '#16181D']; }
  const a = Math.min(1, (1 - v) / 0.3); return [`rgba(194,65,12,${(0.1 + 0.6 * a).toFixed(2)})`, a > 0.55 ? '#fff' : '#16181D'];
}

function Heat({ rows, cols, get }) {
  return html`<div class="tbl-wrap"><table class="t">
    <thead><tr><th scope="col" style="width:30%">Type</th>${cols.map((c) => html`<th scope="col" class="num" style="text-align:center">${c}</th>`)}</tr></thead>
    <tbody>${rows.map((r) => html`<tr><th scope="row">${shortType(r)}</th>${cols.map((c) => { const v = get(r, c); const [bg, fg] = shade(v); return html`<td class="num" style="text-align:center;background:${bg};color:${fg}">${fmt(v)}</td>`; })}</tr>`)}</tbody>
  </table></div>`;
}

function Strip({ data, colors }) {
  const types = data.leaderboard.map((r) => r.type);
  const all = Object.values(data.points).flat();
  if (!all.length) return null;
  const lo = Math.min(...all), hi = Math.max(...all), span = (hi - lo) || 1;
  const X = (v) => 92 + (v - lo) / span * 255;
  const H = 30 + types.length * 40;
  const ticks = [...Array(5).keys()].map((i) => lo + span * i / 4);
  return html`<svg viewBox="0 0 360 ${H + 20}" style="width:100%;height:auto" class="svg-text" role="img" aria-label="Every score by agent type">
    ${ticks.map((v) => html`<line x1=${X(v)} x2=${X(v)} y1="8" y2=${H} stroke="#EEEDE7" /><text x=${X(v)} y=${H + 14} text-anchor="middle" font-size="10" fill="#5A5E68">${fmt(v)}</text>`)}
    ${types.map((t, r) => {
      const y = 28 + r * 40, pts = data.points[t] || [], m = data.leaderboard[r].mean;
      return html`<text x="84" y=${y + 4} text-anchor="end" font-size="11" fill="#16181D">${shortType(t)}</text>
        ${pts.map((v, j) => html`<circle cx=${X(v)} cy=${y + ((j % 5) - 2) * 3} r="3.5" fill=${colors[t]} fill-opacity=".75" />`)}
        <line x1=${X(m)} x2=${X(m)} y1=${y - 12} y2=${y + 12} stroke="#16181D" stroke-width="2" />`;
    })}
  </svg>`;
}

export function TournamentView({ path }) {
  const [poll, setPoll] = useState(0);
  const [{ data, error }, refresh] = useApi(() => api('/api/tournament', { params: { path } }), [path], poll);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const running = data?.run?.status === 'running';
  if (data && running !== (poll > 0)) setPoll(running ? 2000 : 0);
  if (error && !data) return html`<main class="page"><${ErrorBox} error=${error} /></main>`;
  if (!data) return html`<main class="page"><div class="empty">Reading tournament…</div></main>`;

  const control = async (action) => {
    setBusy(true); setErr(null);
    try { await api(`/api/tournament/${action}`, { method: 'POST', body: { path } }); refresh(); } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const colors = typeColors(data.leaderboard.map((r) => r.type));
  const status = data.run ? data.run.status : (data.complete ? 'finished' : 'stopped');
  const types = data.leaderboard.map((r) => r.type);
  const levels = [...new Set(Object.values(data.by_level).flatMap((o) => Object.keys(o)))].sort();
  const leader = data.leaderboard[0], last = data.leaderboard[data.leaderboard.length - 1];
  // the level where the weakest type loses most against the leader
  let levelGap = null;
  if (leader && last && leader !== last && levels.length > 1) {
    levelGap = levels.map((l) => [l, (data.by_level[leader.type]?.[l] ?? 0) - (data.by_level[last.type]?.[l] ?? 0)]).sort((a, b) => b[1] - a[1])[0];
  }
  const worst = last ? data.worlds.filter((w) => w.path && w.scores[last.type] !== null && w.scores[last.type] !== undefined).sort((a, b) => a.scores[last.type] - b.scores[last.type])[0] : null;

  return html`<main class="page">
    <section style="display:flex;flex-wrap:wrap;gap:12px 20px;align-items:center">
      <h1 style="font-size:24px">Who wins, by how much, and is it real?</h1>
      <${StatusChip} status=${status} />
      <span class="mono muted" style="font-size:13px">${data.n_done} / ${data.n_expected ?? '?'} worlds</span>
      ${(data.year || data.run?.spec?.year) && html`<span class="chip idle">${data.world === 'std' ? 'Standard' : 'OneShot'} · SCML ${data.year || data.run.spec.year}</span>`}
      ${(data.self_play || data.run?.spec?.self_play) && html`<span class="chip run" title="Every factory runs the same agent">self-play</span>`}
      ${data.knockout && html`<span class="chip run" title="round_robin=False: the best agent of each match goes on to the next round">knockout</span>`}
      <div style="flex:1"></div>
      ${data.run && status !== 'finished' && html`<button class=${'btn' + (running ? '' : ' primary')} onClick=${() => control(running ? 'stop' : 'start')} disabled=${busy}>${running ? 'Stop' : 'Resume'}</button>`}
    </section>
    <${ErrorBox} error=${err} />
    ${!data.leaderboard.length && html`<div class="card empty">${running ? 'The first worlds are running. Scores appear here as each world finishes.' : 'No scores yet.'}</div>`}
    ${data.knockout && Object.keys(data.knockout.matches).length > 0 && html`<section class="card"><h2>Matches</h2>
      <p class="sub">The best mean score in each match goes on to the next round. Agents below are ranked by how many rounds they survived, then by mean score.</p>
      ${Object.entries(data.knockout.matches).map(([name, m]) => html`<div key=${name} style="font-size:13px;padding:4px 0"><span class="mono muted">Round ${+name.split('-')[1]}</span>${' '}
        ${m.agents.map((a, i) => html`${i ? ' vs ' : ''}<span style=${a === m.winner ? 'font-weight:600' : ''}>${shortType(a.split('.').pop())}${a === m.winner ? ' ✓' : ''}</span>`)}</div>`)}</section>`}
    ${data.leaderboard.length > 0 && html`
    <div class="row">
      <section class="grow stack">
        <div><h2 style="font-size:16px">Leaderboard${data.complete ? '' : ' so far'}</h2>
          <p class="muted" style="margin:2px 0 0;font-size:13px">Mean score per agent type. The last column runs a Welch t-test against the leader, so a small gap is not read as a win.</p></div>
        <div class="tbl-wrap"><table class="t" style="min-width:640px">
          <thead><tr><th scope="col" class="num" style="width:5%">#</th><th scope="col" style="width:22%">Type</th><th scope="col" class="num" style="width:9%">Mean</th><th scope="col" class="num" style="width:9%">Median</th><th scope="col" class="num" style="width:8%">Std</th><th scope="col" class="num" style="width:13%">Range</th><th scope="col" class="num" style="width:6%">n</th><th scope="col" style="width:28%">Versus leader</th></tr></thead>
          <tbody>${data.leaderboard.map((r, i) => html`<tr>
            <td class="num">${i + 1}</td>
            <th scope="row"><span style="display:flex;align-items:center;gap:8px"><span class="dot" style="background:${colors[r.type]}"></span>${shortType(r.type)}</span></th>
            <td class="num" style="font-weight:600">${fmt(r.mean, 3)}</td><td class="num">${fmt(r.median, 3)}</td><td class="num">${fmt(r.std, 3)}</td>
            <td class="num">${fmt(r.min)}–${fmt(r.max)}</td><td class="num">${r.n}</td>
            <td>${i === 0 ? html`<span class="muted">leader</span>` : r.p_vs_leader === null ? html`<span class="muted">too few worlds to tell</span>`
              : r.p_vs_leader > 0.05 ? html`<span class="muted">tied with #1 · p = ${fmt(r.p_vs_leader)}</span>` : html`<span style="color:#C2410C;font-weight:600">clearly behind · p ${r.p_vs_leader < 0.001 ? '< 0.001' : '= ' + fmt(r.p_vs_leader, 3)}</span>`}</td>
          </tr>`)}</tbody></table></div>
      </section>
      <section class="card side"><h2>Every score, not just the mean</h2><p class="sub">One dot per agent per world; black bar = mean.</p><${Strip} data=${data} colors=${colors} /></section>
    </div>
    <div class="row">
      ${levels.length > 0 && html`<section class="card" style="flex:1 1 380px"><h2>Why: score by position in the chain</h2>
        <p class="sub">${levelGap ? `${shortType(last.type)} loses most against ${shortType(leader.type)} at ${levelGap[0].toLowerCase()} (gap ${fmt(levelGap[1])}).` : 'Mean score per level.'}</p>
        <${Heat} rows=${types} cols=${levels} get=${(r, c) => data.by_level[r]?.[c]} /></section>`}
      ${data.configs.length > 0 && html`<section class="card" style="flex:1 1 520px"><h2>Why: score by world configuration</h2>
        <p class="sub">Blue is above 1, orange below. Each configuration is played by every type.</p>
        <${Heat} rows=${types} cols=${data.configs} get=${(r, c) => data.by_config[r]?.[c]} /></section>`}
      <section class="card" style="flex:1 1 300px"><h2>Next questions</h2><p class="sub">Each opens a ready-made view.</p>
        <div class="stack" style="gap:8px">
          ${last && leader && last !== leader && !data.self_play && !(data.world === 'std' && data.year && data.year < 2024) && html`<a class="card" style="padding:12px;text-decoration:none;color:inherit" href=${href('/new/experiment', { test: last.full_type || last.type, baseline: leader.full_type || leader.type, world: data.world || 'oneshot', year: data.year || 2024 })}>
            <b>${shortType(last.type)} against ${shortType(leader.type)}, controlled</b><br /><span class="muted" style="font-size:12px">Identical worlds with only that agent swapped</span></a>`}
          ${worst && html`<a class="card" style="padding:12px;text-decoration:none;color:inherit" href=${href('/world', { path: worst.path })}>
            <b>Replay ${shortType(last.type)}'s worst world</b><br /><span class="muted" style="font-size:12px">Score ${fmt(worst.scores[last.type])} · ${worst.config}</span></a>`}
        </div></section>
    </div>
    <section><h2 style="font-size:16px;margin-bottom:8px">Worlds</h2>
      <div class="tbl-wrap" style="max-height:420px;overflow:auto"><table class="t">
        <thead><tr><th scope="col" style="width:34%">World</th><th scope="col" style="width:12%">Config</th>${types.map((t) => html`<th scope="col" class="num">${shortType(t)}</th>`)}</tr></thead>
        <tbody>${data.worlds.map((w) => html`<tr class=${w.path ? 'click' : ''} onClick=${() => w.path && go('/world', { path: w.path })}>
          <th scope="row" class="mono" style="font-weight:400;font-size:12px">${w.path ? html`<a href=${href('/world', { path: w.path })}>${w.world}</a>` : w.world}</th><td>${w.config}</td>
          ${types.map((t) => html`<td class="num">${fmt(w.scores[t])}</td>`)}</tr>`)}</tbody>
      </table></div></section>`}
  </main>`;
}
