# scml-studio

Watch, run and experiment with [SCML](https://github.com/yasserfarouk/scml) worlds and tournaments in your browser.

```bash
pip install scml-studio
scml-studio
```

That opens the library: your scml tournaments, saved worlds, and everything run in scml-studio, with nothing to compile first. A folder is read when you open it.

## What you can do

- **See what happens in a world.** A production graph shows who trades with whom at each step, with line widths for quantities, circle sizes for scores, rings for shortfalls, bars around the name (exogenous quantities under it and one profile factor above it by default). The *View…* button changes what each mark shows: circle colour (strategy, level or any measure), circle size, label, the bars above and under the label (exogenous quantities or any measure), rings, and what lines show (quantity, total price, unit price, contracts, negotiations or failed negotiations) with their width and colour. A view can be saved by name and brought back later (kept in `~/.scml-studio/view_presets.json`). Next to it, plain-language insights say who leads, who struggles and why, and how negotiations and prices move. Click a factory to see its profile (production cost, lines, shortfall penalty, disposal and storage costs, each placed against its competitors (the other factories at its level) and against the whole world), score, balance, contracts and every negotiation, with the full offer trace and, for worlds run in scml-studio, the utility of every offer to both partners (the sender's highlighted, against each one's no-deal value).
- **Run a world and control it.** Play, pause, step, change the speed, save checkpoints and fork a copy from any step. Checkpoints are saved at step 0, every 10 steps and whenever you pause, so you can stop the server and continue later. A resumed world reproduces an uninterrupted run exactly; this is tested for OneShot and Std worlds, with built-in agents, running one at a time. Worlds playing at the same moment share Python's random generator, so they do not reproduce exactly. A fork replays up to the step you chose, then draws new random numbers, so it takes its own path from there.
- **Run tournaments you can stop.** ANAC OneShot or Std tournaments of any year your scml supports run in the background with a live leaderboard. Stop them any time and resume where they stopped.
- **SCML 2027 rules unless you say otherwise.** A world, tournament or experiment you start without changing anything uses the SCML 2027 rules of its track, with the number of steps, levels and factories that scml draws for that year. A tournament starts with 3 configurations instead of the official 20, to be quick; raise it for a result you can rely on, and an experiment runs 50 steps.
- **Set any parameter scml has.** *World parameters* and *Tournament parameters* in the forms list everything scml accepts for the chosen year, read from the installed scml itself, with the year's default, scml's explanation, a search box, and a dropdown wherever the values are limited. Numbers take one value (`0.2`), a range scml draws from (`0.2..0.5`) or, where scml allows it, a list with one value per level or factory (`1, 2`). See [below](#parameters).
- **Pick the SCML year and track.** Worlds and tournaments can use every year and track the installed scml can run: OneShot from 2021, Std from 2020 (2020–2023 use the older SCML2020-style world). The forms list scml's own agents for that year plus every compatible strategy from [scml-agents](https://github.com/yasserfarouk/scml-agents), grouped by competition year, with winners and finalists marked and a search box. scml-agents 0.6.0 does not flag the 2026 winners, so scml-studio marks them from the [official SCML 2026 results](https://anac.cs.brown.edu/scml2026) until scml-agents does. The scml-agents list is built once in a separate process (about a minute the first time) and cached in `~/.scml-studio/cache`. Agents known not to run with the installed packages (scml-agents' own list, plus nine SCML2020-style Std agents that broke with newer negmas) carry a *known issue* badge and are listed last.
- **Experiments in any year** with a OneShot or 2024+ Std world. Two scml contexts (monopoly, fixed partner numbers) only build SCML 2024 worlds.
- **Self-play in one click.** A world or tournament where every factory runs the same agent: pick *Self-play* in either form, or press ⟳ next to any agent. A self-play tournament enters the agent twice and also uses it as the background agent, because negmas needs at least two competitors. Its score for a world is the mean profit of the two factories entered as competitors (the other factories run the same agent but are not scored), and each configuration runs twice (both orders of the two entries).
- **Use the agent you are working on.** On the Library page, *My agents → Add from disk* takes a `.py` file, a package folder or a folder of modules, lists the agent classes in it (looked at in a separate process, so a broken file only shows its error) and keeps the ones you tick in `~/.scml-studio/my_agents.json`. They appear as *My agents* in every agent list for the tracks they fit (a OneShotAgent or StdAgent plays OneShot and 2024+ Std; an SCML2020Agent plays 2020–2023 Std), in tournaments and experiments too; you can also add one straight from a picker. Each new world reads your files again, so it uses your latest edits; a running world keeps the version it started with, and so do its forks and the checkpoints it saves after you edit the file. A checkpoint saved before the edit names the class only, so resuming it loads your latest version. *Save a copy* stores a snapshot in `~/.scml-studio/agents/` under a name with a timestamp, so you can compare versions. A file whose module name is already importable elsewhere (say `enum.py`) is refused; in a folder of modules such files are skipped, as are `setup.py`, `conftest.py` and `test_*.py`. A copy is one file or package: if it imports sibling modules, those still come from the original folder.
- **Choose what is saved.** Worlds, tournaments and experiments take a log level: *summary* (stats and contracts: the graph, scores, prices, insights), *negotiations* (adds every negotiation with its offers) or *full* (adds every factory's utility function at every step, for utility plots). The default is *full*; the form shows roughly how much disk a world takes. Tournament worlds run at *full* get utility plots too. Views say what was not recorded at a world's level. SCML2020-style Std worlds (2020–2023) have no OneShot utility functions at any level.
- **Read tournament results.** Next to the mean score, the leaderboard says whether a gap is real: it runs a Welch t-test against the leader. It also breaks scores down by position in the chain and by world configuration, and links to every world.
- **Run controlled experiments.** Put an agent in a chosen situation, either through an scml context (strong supplier, weak consumer, monopoly…) or a placement you choose per level. Adjust its profile (exogenous quantity and price, penalties, costs), optionally sweep a world parameter, and compare it with a baseline. The baseline runs on identical worlds, so each difference is a paired measurement with a 95% interval. Every world behind every number can be opened.

## Use your own agent

[docs/custom-agents.md](https://github.com/autoneg/scml-studio/blob/main/docs/custom-agents.md) takes the official SCML template, fills it in, and runs the agent in every factory, in a normal world and as a competitor in a tournament.

## Parameters

The forms, the command line (`-p NAME=VALUE`) and the API (`extra` for world parameters, `tournament_params` for the tournament's own) take the same names as scml. `scml-studio params` lists them with their defaults and choices. Some have limits:

- A few are fixed by the year's rules whatever is passed (`perishable` in OneShot, for example). They are shown but cannot be changed.
- Four values that scml declares do not run in scml 0.10.0 itself, with or without scml-studio, and are marked *fails in scml*: `penalties_scale=unit`, `exogenous_dynamic=True`, `start_negotiations_immediately=True` and `save_signed_contracts=False`.
- Python objects cannot be typed in, so callbacks and scml context objects are left out (experiments offer the contexts by name). Folder and tournament names are managed by scml-studio.
- A tournament decides which agent goes where, so `agent_params`, `agent_processes` and `n_agents_per_process` are not world parameters there. Use `competitor_params`, `min_factories_per_level` and `max_factories_per_level`. An experiment decides them from the placement.
- A world you run yourself has no limit on real time unless you set `time_limit`: scml's 15 minutes would include the time it is paused.
- `round_robin=no` runs a knockout: matches of `n_competitors_per_world` agents, the best of each going on. Unlike in negmas, it can be stopped and continued, and the agents need not divide evenly into matches.

## Command line

```bash
scml-studio                     # the library
scml-studio open PATH           # a world, tournament or experiment folder
scml-studio run                 # an SCML 2027 OneShot world
scml-studio run --world std --year 2026 --agents GreedyStdAgent,RandomStdAgent --steps 50
scml-studio run -p n_lines=5 -p shortfall_penalty=0.2..0.5 -p publish_trading_prices=no
scml-studio params --world std  # every parameter (--tournament for a tournament's)
scml-studio --port 9000 --no-browser
```

Agents are given by built-in name (`GreedyOneShotAgent`) or by import path (`mypkg.agents.MyAgent`). The folder you start scml-studio from and the folders of your registered agents (*My agents*) are added to the import path, also for tournament and experiment workers. So `mymod.MyAgent` works when `mymod.py` is in that folder. Installed packages work from anywhere.

## From Python

```python
from scml_studio import watch, save_world

world = SCML2027OneShotWorld(**SCML2027OneShotWorld.generate(agent_types=[...], n_steps=50))
watch(world)          # opens the page; it follows along as you step
while world.step():
    ...
save_world(world, "my-run")   # then: scml-studio open my-run
```

scml writes full logs (stats, contracts, negotiations) only for worlds run inside a tournament. A world you run on your own shows up in scml-studio only if you `watch` it or save it with `save_world`.

## Where things are stored

Runs, tournaments and experiments started here live in `~/.scml-studio` (set `SCML_STUDIO_HOME` to move it). The library also lists `~/negmas/tournaments` and `~/negmas/logs`, plus any folder you open. Every world folder uses the same files scml tournaments write (`stats`, `contracts`, `negotiations` as Parquet, `info.json`), plus `studio.json` and `checkpoints/`, and `ufuns.json.gz` at the *full* log level.

The server listens on 127.0.0.1 only: it runs agent code and loads checkpoints, so do not expose it to a network.

## Development

```bash
uv sync
uv run pytest
uv run scml-studio --no-browser
```

`uv sync` takes scml from its GitHub master branch (see `pyproject.toml`). To release, set the version in `pyproject.toml`, then push a tag with the same version (`v0.1.0`): GitHub Actions tests it, builds it and publishes it to PyPI.

The frontend is plain ES modules with Preact and htm (vendored, about 13 KB) in `src/scml_studio/static`. There is no build step: edit and reload.

## Notes

- scml-studio needs scml 0.10.0 or later, which has the final SCML 2027 rules. While that is not on PyPI, install scml from GitHub with it: `pip install "scml @ git+https://github.com/yasserfarouk/scml.git" scml-studio`.
- Loading a checkpointed world needs a one-line fix to negmas' `Adapter.__getattr__`, which otherwise recurses while unpickling. scml-studio applies it at import time (`scml_studio/patches.py`) until it is fixed upstream.
- Experiments use the contexts in `scml.oneshot.context` and `scml.std.context`.
- scml's `Placeholder` and `StdPlaceholder` are the only built-in agents not offered: they stand for an agent to be replaced and raise an error when played.
- A saved world or tournament spec without a `year` means SCML 2024, so older runs, checkpoints and links keep working.
- `scml-agents` pulls in heavy dependencies (torch, tensorflow, …). The server imports an agent from it only when a world uses that agent.
