# Experiments

![Sweeping a parameter and comparing an agent with a baseline](assets/experiment.gif)

An experiment asks: *what does my agent do when…?* It runs each world twice. The second time,
the baseline takes your agent's place and all else stays the same, so the difference comes from
the agent.

Open **Experiments**.

1. **Agent under test**, and the baseline to compare it with.
2. **Situation.** A ready-made scml situation, such as a strong supplier or a weak consumer, or
   *Custom placement*. Two situations only exist for SCML 2024.
3. **Placement** (custom only). Click a slot to make it *test*, *baseline* or *random*.
4. **Profile.** Multiply your agent's costs, penalties or outside contracts.
5. **Sweep and repeat.** Try several values of one parameter, such as `shortfall_penalty` at
   `0.2, 0.6, 1.0`. More seeds give more certain answers.

## Read the result

Each line shows how much better (right) or worse (left) your agent did than the baseline, with a
95% interval. If the interval crosses the dashed line, the difference could be chance.

Under it, every pair of worlds can be opened to see where the two runs part ways.
