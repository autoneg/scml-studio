# Command line

| Command | What it does |
|---|---|
| `scml-studio` | Open the library |
| `scml-studio run` | Create a world and open it |
| `scml-studio open PATH` | Open a world, tournament or experiment folder |
| `scml-studio params` | List every parameter |

Add `--help` to any of them for its options.

```bash
scml-studio run                                    # SCML 2027 OneShot
scml-studio run --world std --year 2026 --agents GreedyStdAgent,RandomStdAgent --steps 50
scml-studio run --agents myagent.myagent.MyAgent   # your own agent
scml-studio --port 9000 --no-browser
```

## Naming agents

Use the name of a built-in agent (`GreedyOneShotAgent`) or an import path (`mypkg.agents.MyAgent`).
Import paths work for installed packages, for the folder you start scml-studio from, and for
agents you [added in the browser](custom-agents.md).
