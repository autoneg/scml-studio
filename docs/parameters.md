# Parameters

Every parameter scml accepts can be set, for worlds and for tournaments. The list comes from the
scml you have installed, with the defaults of the year you choose.

## In the browser

Open **World parameters** or **Tournament parameters** in a form. Search by name or meaning. Where
only some values are possible, you choose from a list.

## What you can type

| You type | It means |
|---|---|
| `0.2` | This value |
| `0.2..0.5` | scml draws a value between these two |
| `1, 2` | One value per level or per factory, where scml allows it |
| `none` | No value |
| *(empty)* | The year's rule |

## On the command line

```bash
scml-studio params                  # list them, with defaults and choices
scml-studio params --world std --year 2026
scml-studio params --tournament
scml-studio run -p n_lines=5 -p shortfall_penalty=0.2..0.5 -p publish_trading_prices=no
```

## Limits

- **Fixed by the rules.** A few cannot be changed in some years, such as `perishable` in OneShot.
  The form shows them greyed out.
- **Broken in scml.** Four values fail in scml 0.10.0 itself and are marked *fails in scml*:
  `penalties_scale=unit`, `exogenous_dynamic=True`, `start_negotiations_immediately=True` and
  `save_signed_contracts=False`.
- **Python objects.** Callbacks and scml context objects cannot be typed in. Experiments offer the
  contexts by name.
- **Who goes where.** A tournament places the agents itself, so use `competitor_params`,
  `min_factories_per_level` and `max_factories_per_level` there instead of `agent_params`,
  `agent_processes` and `n_agents_per_process`. An experiment uses the placement.
- **Time limit.** A world you play yourself has none unless you set `time_limit`, because scml's
  15 minutes would also count the time it is paused.
