import { render, useEffect, useState } from './vendor/preact-htm.js';
import { html, parseHash, Logo, baseName } from './lib.js';
import { Library } from './views/library.js';
import { WorldView } from './views/world.js';
import { TournamentView } from './views/tournament.js';
import { ExperimentBuilder, ExperimentView } from './views/experiment.js';
import { NewWorld, NewTournament } from './views/forms.js';

const TABS = [
  ['/', 'Library', ['/']],
  ['/new/world', 'World', ['/world', '/live', '/new/world']],
  ['/new/tournament', 'Tournament', ['/tournament', '/new/tournament']],
  ['/new/experiment', 'Experiments', ['/experiment', '/new/experiment']],
];

function Shell() {
  const [route, setRoute] = useState(parseHash());
  useEffect(() => {
    const on = () => { setRoute(parseHash()); window.scrollTo(0, 0); };
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  const { path, params } = route;
  const crumb = params.path ? baseName(params.path) : params.id || '';
  let view;
  if (path === '/world') view = html`<${WorldView} key=${params.path} path=${params.path} />`;
  else if (path === '/live') view = html`<${WorldView} key=${params.id} liveId=${params.id} />`;
  else if (path === '/tournament') view = html`<${TournamentView} key=${params.path} path=${params.path} />`;
  else if (path === '/experiment') view = html`<${ExperimentView} key=${params.path} path=${params.path} />`;
  else if (path === '/new/experiment') view = html`<${ExperimentBuilder} preset=${params} />`;
  else if (path === '/new/world') view = html`<${NewWorld} preset=${params} />`;
  else if (path === '/new/tournament') view = html`<${NewTournament} preset=${params} />`;
  else view = html`<${Library} />`;
  return html`
    <header class="top">
      <a class="brand" href="#/"><${Logo} />scml-studio</a>
      <nav class="nav" aria-label="Main">
        ${TABS.map(([to, name, owns]) => html`<a href=${'#' + to} class=${owns.includes(path) ? 'on' : ''} aria-current=${owns.includes(path) ? 'page' : null}>${name}</a>`)}
      </nav>
      <div class="crumb" title=${params.path || ''}>${crumb}</div>
    </header>
    ${view}`;
}

render(html`<${Shell} />`, document.getElementById('app'));
