// Every parameter scml accepts for a world or a tournament, as a searchable list (see params.py).
// Only the parameters changed here are sent; the others keep the chosen year's defaults.
import { useEffect, useState } from '../vendor/preact-htm.js';
import { html, api, useApi, ErrorBox } from '../lib.js';

// A default (or saved) value as someone would type it.
export function valueText(v) {
  if (v === null || v === undefined) return 'none';
  if (v === true) return 'yes';
  if (v === false) return 'no';
  if (Array.isArray(v)) return v.map((x) => (typeof x === 'object' ? JSON.stringify(x) : String(x))).join(', ');
  if (typeof v === 'object') return v.range ? v.range.join('..') : JSON.stringify(v);
  return String(v);
}

const isSet = (v) => v !== undefined && !(v && typeof v === 'object' && v.text !== undefined && !v.text.trim());

// What to send: typed text goes as {text}, which the server reads the same way for every client.
export function changedParams(values, specs) {
  const known = new Set(specs.map((p) => p.name));
  return Object.fromEntries(Object.entries(values).filter(([k, v]) => known.has(k) && isSet(v)));
}

export function useParams(track, year) {
  return useApi(() => (track && year ? api('/api/params', { params: { track, year } }) : Promise.resolve(null)), [track, year]);
}

function hint(p) {
  if (p.kind === 'json') return 'JSON';
  if (p.kind === 'agents') return 'agent names or import paths, separated by commas';
  if (p.kind === 'text') return '';
  const forms = [];
  if (p.range) forms.push('a range like 1..3');
  if (p.list) forms.push('a list like 1, 2');
  return forms.length ? 'one value, ' + forms.join(' or ') : '';
}

const defaultText = (p) => (p.default === null ? 'scml decides' : valueText(p.default));

// One input. `value` is undefined (default), a chosen value, or {text} for typed ones.
export function ParamInput({ p, value, setValue, label, type = 'text' }) {
  const id = `param-${p.target}-${p.name}`;
  if (p.kind === 'choice') {
    const cur = value === undefined ? '' : JSON.stringify(value);
    const def = p.choices.find((c) => c.value === p.default);
    return html`<select id=${id} class="input" aria-label=${label || p.name} disabled=${p.fixed} onChange=${(e) => setValue(e.target.value === '' ? undefined : JSON.parse(e.target.value))}>
      <option value="" selected=${cur === ''}>${p.fixed ? '' : 'default: '}${def ? def.label : defaultText(p)}</option>
      ${!p.fixed && p.choices.map((c) => html`<option value=${JSON.stringify(c.value)} selected=${JSON.stringify(c.value) === cur}>${c.label}</option>`)}
    </select>`;
  }
  const text = value === undefined ? '' : value && value.text !== undefined ? value.text : valueText(value);
  const set = (e) => setValue(e.target.value === '' ? undefined : { text: e.target.value });
  if (p.kind === 'json') return html`<textarea id=${id} class="input mono" rows="2" aria-label=${label || p.name} placeholder=${'default: ' + defaultText(p)} value=${text} onInput=${set}></textarea>`;
  return html`<input id=${id} class="input" type=${type} aria-label=${label || p.name} disabled=${p.fixed} placeholder=${p.fixed ? defaultText(p) : 'default: ' + defaultText(p)} value=${text} onInput=${set} />`;
}

// The list. `hide` names parameters the form already shows elsewhere.
export function ParamsEditor({ title, note, specs, values, setValues, hide = [] }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const [onlyChanged, setOnlyChanged] = useState(false);
  const shown = specs.filter((p) => !hide.includes(p.name));
  const changed = shown.filter((p) => isSet(values[p.name]));
  useEffect(() => { if (!changed.length) setOnlyChanged(false); }, [changed.length]);
  const set = (name, v) => {
    const next = { ...values };
    if (v === undefined) delete next[name]; else next[name] = v;
    setValues(next);
  };
  const needle = q.trim().toLowerCase();
  const words = needle.split(/\s+/);
  const list = shown.filter((p) => (!onlyChanged || isSet(values[p.name])) && (!needle || words.every((w) => `${p.name.replace(/_/g, ' ')} ${p.name} ${p.help} ${p.group}`.toLowerCase().includes(w))));
  const groups = [...new Set(list.map((p) => p.group))];
  return html`<div class="params">
    <button type="button" class="pgroup-head" aria-expanded=${open} onClick=${() => setOpen(!open)}>
      <span class="chev">${open ? '▾' : '▸'}</span><span class="label">${title}</span>
      <span class="muted" style="font-size:12px">${changed.length ? `${changed.length} changed` : `${shown.length} available, all at their defaults`}</span></button>
    ${open && html`<div class="stack" style="gap:12px;margin-top:10px">
      ${note && html`<p class="muted" style="margin:0;font-size:13px">${note}</p>`}
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
        <input class="input" style="flex:1 1 240px" type="search" value=${q} onInput=${(e) => setQ(e.target.value)} placeholder="Search parameters…" aria-label=${'Search: ' + title} />
        <label style="font-size:13px;display:flex;gap:6px;align-items:center"><input type="checkbox" checked=${onlyChanged} disabled=${!changed.length} onChange=${(e) => setOnlyChanged(e.target.checked)} /> changed only</label>
        ${changed.length > 0 && html`<button type="button" class="btn" onClick=${() => setValues(Object.fromEntries(Object.entries(values).filter(([k]) => !changed.some((p) => p.name === k))))}>Reset all</button>`}
      </div>
      <div class="params-list">${groups.map((g) => html`<div key=${g}><div class="label" style="margin:10px 0 4px">${g}</div>
        ${list.filter((p) => p.group === g).map((p) => html`<div key=${p.name} class=${'param' + (isSet(values[p.name]) ? ' changed' : '')}>
          <div class="param-text"><label class="mono" for=${`param-${p.target}-${p.name}`}>${p.name}</label>
            <span class="muted">${p.fixed ? 'Set by this year\'s rules; scml ignores other values. ' : ''}${p.help}${hint(p) ? html` <em>(${hint(p)})</em>` : ''}</span></div>
          <div class="param-input"><${ParamInput} p=${p} value=${values[p.name]} setValue=${(v) => set(p.name, v)} />
            ${isSet(values[p.name]) && html`<button type="button" class="linkish" style="font-size:12px" aria-label=${'Reset ' + p.name} onClick=${() => set(p.name, undefined)}>reset</button>`}</div>
        </div>`)}</div>`)}
        ${!list.length && html`<div class="muted" style="font-size:13px">No parameter matches.</div>`}
      </div>
    </div>`}
  </div>`;
}

export function ParamsError({ error }) {
  return error ? html`<${ErrorBox} error=${error} />` : null;
}
