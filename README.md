# scml-studio

Watch, run and experiment with [SCML](https://github.com/yasserfarouk/scml) worlds and tournaments in your browser. Runs on Windows, macOS and Linux.

```bash
pip install scml-studio
scml-studio
```

If pip cannot find scml 0.10.0 (it may not be on PyPI yet), install scml from GitHub too:

```bash
pip install "scml @ git+https://github.com/yasserfarouk/scml.git" scml-studio
```

**[Read the docs](https://autoneg.github.io/scml-studio/)** · [Use your own agent](https://autoneg.github.io/scml-studio/custom-agents/) · [All parameters](https://autoneg.github.io/scml-studio/parameters/)

## Run a world

Pick the agents, change any rule you like, and press Play. Without changes you get the SCML 2027 rules.

![Choosing agents and a parameter, then playing a world](https://autoneg.github.io/scml-studio/assets/run.gif)

## See what happened

Who trades with whom, who struggles and why, down to every offer of every negotiation.

![Stepping through a world and opening a negotiation](https://autoneg.github.io/scml-studio/assets/world.gif)

## Run tournaments

See who wins and whether the gap is real. Stop any time and continue later.

![Starting a tournament and reading its leaderboard](https://autoneg.github.io/scml-studio/assets/tournament.gif)

## Run experiments

Put your agent in a situation and compare it with a baseline on identical worlds.

![Sweeping a parameter and comparing an agent with a baseline](https://autoneg.github.io/scml-studio/assets/experiment.gif)

## From the command line

```bash
scml-studio run --agents mypkg.MyAgent,GreedyOneShotAgent
scml-studio run --world std -p n_lines=5
scml-studio params --world std
```

License: GPL-2.0-or-later
