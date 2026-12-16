# View a world

![Stepping through a world and opening a negotiation](assets/world.gif)

## The graph

Each circle is a factory. Raw material enters on the left and products leave on the right.

| You see | It means |
|---|---|
| Line width | Quantity signed |
| Circle colour | The agent |
| Circle size | Its score |
| Orange ring | It could not deliver all it promised at this step |
| Bar above the name | Shortfall penalty |
| Bar under the name | What it gets from, or owes to, the outside market |

**View…** changes what each of these shows, such as prices or failed negotiations as lines. Give a
view a name to use it again.

## What is happening

The panel on the right says in plain words who leads, who struggles and why, and how prices and
negotiations move.

## One factory

Click a circle to see:

- its score and balance over time;
- its costs and penalties, next to those of its competitors and of all factories;
- its contracts at this step;
- its negotiations at this step.

## One negotiation

Click a negotiation to see every offer in order. With the `full` log level, **Utility space** shows
what each offer was worth to both sides, compared with no deal.

## Worlds from your own code

scml writes full logs only for worlds in a tournament. To see one that you run yourself:

```python
from scml.oneshot import SCML2027OneShotWorld
from scml.oneshot.agents import GreedyOneShotAgent, RandDistOneShotAgent
from scml_studio import save_world, watch

world = SCML2027OneShotWorld(
    **SCML2027OneShotWorld.generate(agent_types=[GreedyOneShotAgent, RandDistOneShotAgent], n_steps=50)
)
watch(world)  # opens a page that follows along
while world.step():
    ...
save_world(world, "my-run")  # later: scml-studio open my-run
```
