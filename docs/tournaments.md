# Tournaments

![Starting a tournament and reading its leaderboard](assets/tournament.gif)

Open **Tournament**, choose at least two competitors, and press **Start tournament**. The year's
background agents fill the other factories.

| Field | Meaning |
|---|---|
| Configurations | How many different worlds are drawn. 3 is quick; the official tournament uses 20. |
| Runs per world | How often each is repeated |
| Steps | Empty means the year's rules |

**Tournament parameters** has everything else scml's tournament accepts, such as the background
agents. **World parameters** apply to every world in it. See [Parameters](parameters.md).

## Stop and continue

The tournament runs in the background. Press **Stop** whenever you like and **Resume** to go on:
finished worlds are kept.

## Read the result

- **Leaderboard.** The last column says whether an agent is clearly behind the leader or the gap
  could be chance (Welch's t-test). With few worlds, most gaps could be chance.
- **Why.** Scores by level and by configuration show where an agent loses.
- **Worlds.** Open any world to see [what happened](viewing-worlds.md).

## Self-play

**Self-play** enters one agent against itself. Its score in a world is the mean of the two
factories entered as competitors.

## Knockout

Set `round_robin` to *no* for a knockout: agents play in matches of `n_competitors_per_world`, and
the best of each match goes on to the next round.
