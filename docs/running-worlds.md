# Run a world

![Choosing agents and a parameter, then playing a world](assets/run.gif)

Open **World**.

1. **Track and year.** OneShot or Standard, 2027 unless you change it. Every year the installed
   scml can run is there: OneShot from 2021, Standard from 2020.
2. **Agents.** Factories get the agents you choose at random. You can pick:
    - your own agents ([how to add them](custom-agents.md));
    - all of scml's built-in agents for the track;
    - past competitors from [scml-agents](https://github.com/yasserfarouk/scml-agents), by year,
      with winners and finalists marked. The first time, this list takes about a minute.
3. **Steps, levels and seed.** Leave them empty to follow the year's rules. A seed gives the same
   world again.
4. **World parameters.** Anything else scml accepts. See [Parameters](parameters.md).
5. Press **Create world**. It opens paused at step 0.

## Self-play

Choose **Self-play** to put one agent in every factory, or press ⟳ next to any agent.

## Play, pause, go back

- **Play**, **Pause**, the arrow (one step) and **To end** drive the world.
- Drag the slider to look at an earlier step. The world itself does not go back.
- **Save checkpoint** keeps the state. This also happens every 10 steps and when you pause, so
  you can stop scml-studio and continue tomorrow.
- **Fork from here** starts a copy at the step you are looking at, and goes its own way from there.

A continued world gives exactly the result it would have given without the stop, as long as it
was the only world playing. Worlds that play at the same time share random numbers.

## Switch a strategy

In a paused world, click a factory and choose another agent for it. The new one takes over from
the next step, with the contracts the old one signed.

## How much is saved

| Log level | What you can see later |
|---|---|
| `summary` | The graph, scores, prices and insights |
| `negotiations` | Also every negotiation and its offers |
| `full` (default) | Also what each offer was worth to both sides |

The form shows about how much disk space a world takes.
