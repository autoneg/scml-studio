# scml-studio

Watch, run and experiment with [SCML](https://github.com/yasserfarouk/scml) (Supply Chain Management League) worlds and tournaments in your browser: see who trades with whom, follow every negotiation offer by offer, and find out when and why your agent wins or loses. It runs on Windows, macOS and Linux.

![A world in scml-studio: the supply chain, what is happening, and one factory](https://raw.githubusercontent.com/autoneg/scml-studio/main/docs/assets/studio.png)

**[Documentation](https://autoneg.github.io/scml-studio/)** · [Use your own agent](https://autoneg.github.io/scml-studio/custom-agents/) · [All parameters](https://autoneg.github.io/scml-studio/parameters/) · [Command line](https://autoneg.github.io/scml-studio/command-line/)

## Install

```bash
pip install scml-studio
scml-studio                # opens the studio in your browser
```

Python 3.11 or later. If pip cannot find scml 0.10.0 (it may not be on PyPI yet), install scml from GitHub too:

```bash
pip install "scml @ git+https://github.com/yasserfarouk/scml.git" scml-studio
```

## Run a world

Choose OneShot or Standard, pick the agents, and press **Play**, or go one step at a time.

- Without changes you get the **SCML 2027** rules. Every parameter scml accepts can be changed in the form.
- All built-in agents are listed, next to your own.
- Pause, save a checkpoint, continue later, or fork a copy from any step and see how things could have gone.
- Give a factory another strategy in the middle of a run.

![Choosing agents and a parameter, then playing a world](https://raw.githubusercontent.com/autoneg/scml-studio/main/docs/assets/run.gif)

[More about running worlds](https://autoneg.github.io/scml-studio/running-worlds/)

## See what happened

- The **supply chain**: line width is the quantity traded, circle size is the score, and an orange ring marks a factory that could not deliver. You choose what colours, sizes and lines show.
- **One factory**: its score, balance, costs compared with its competitors, contracts and negotiations.
- **One negotiation**: every offer in order, and what it was worth to each side.

It also opens the logs of worlds and tournaments you ran with scml itself: `scml-studio open <folder>`.

![Stepping through a world and opening a negotiation](https://raw.githubusercontent.com/autoneg/scml-studio/main/docs/assets/world.gif)

[More about viewing worlds](https://autoneg.github.io/scml-studio/viewing-worlds/)

## Run tournaments

Choose the competitors and watch the leaderboard fill in. It says whether the gap between two agents is more than chance, and every world behind a score can be opened. Stop at any time and continue later.

![Starting a tournament and reading its leaderboard](https://raw.githubusercontent.com/autoneg/scml-studio/main/docs/assets/tournament.gif)

[More about tournaments](https://autoneg.github.io/scml-studio/tournaments/)

## Run experiments

Put your agent in a chosen place in the supply chain, vary one parameter, and compare it with a baseline agent on identical worlds. You see where it does better, where it does worse, and how sure that is.

![Sweeping a parameter and comparing an agent with a baseline](https://raw.githubusercontent.com/autoneg/scml-studio/main/docs/assets/experiment.gif)

[More about experiments](https://autoneg.github.io/scml-studio/experiments/)

## Use your own agent

Press **+ add from disk** on the World page and choose the folder of your agent, for example the official SCML template. It then appears in every list: run it alone in every factory, in a world with others, or as a competitor in a tournament. [The guide](https://autoneg.github.io/scml-studio/custom-agents/) goes from the empty template to a tournament.

## Without the browser

```bash
scml-studio run --agents mypkg.MyAgent,GreedyOneShotAgent   # run one world
scml-studio run --world std -p n_lines=5 --steps 30         # Standard track, other rules
scml-studio params --world std                              # every parameter and its values
```

From your own code, `watch` opens a page that follows a world while you step it:

```python
from scml_studio import watch

watch(world)
while world.step():
    ...
```

## License

GPL-2.0-or-later
