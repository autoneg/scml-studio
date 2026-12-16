# Use your own agent

This takes the official SCML template, fills in the two methods that matter, and runs the
agent in three ways: alone in every factory, in a normal world with other agents, and as a
competitor in a tournament. The same steps work for any agent you write. The code below is
tested as it stands, in both tracks, by `tests/test_template.py`.

## 1. Get the template

Download and unzip the template of your track:

| Track | SCML 2027 | If that is not published yet |
|---|---|---|
| OneShot | [oneshot.zip (2027)](https://anac.cs.brown.edu/files/scml/y2027/oneshot.zip) | [oneshot.zip (2026)](https://anac.cs.brown.edu/files/scml/y2026/oneshot.zip) |
| Standard | [std.zip (2027)](https://anac.cs.brown.edu/files/scml/y2027/std.zip) | [std.zip (2026)](https://anac.cs.brown.edu/files/scml/y2026/std.zip) |

The 2026 templates work unchanged in SCML 2027 worlds. You get a folder like this:

```text
myagent/
  __init__.py
  myagent.py          <- your agent: class MyAgent
  helpers/runner.py
  report/
```

Give the folder and the class names of your own when you start for real. Two agents whose
folders are both called `myagent` cannot be used at the same time, because Python imports them
by that name.

## 2. Fill in the agent

`MyAgent` does nothing as it comes: `first_proposals` and `counter_all` return an empty
dictionary, which ends every negotiation. In `myagent/myagent.py`, replace those two methods
with the ones below. They ask each partner for an equal share of what the factory still needs,
at the best price, and accept offers that fit that need.

```python
    def _needs(self, partner):
        """What we still have to buy from (or sell to) partners like this one today."""
        if partner in self.awi.my_suppliers:
            return max(0, self.awi.needed_supplies)
        return max(0, self.awi.needed_sales)

    def _offer(self, partner, needed):
        """An equal share of what is needed, today, at the best price for us."""
        buying = partner in self.awi.my_suppliers
        n_partners = len(self.awi.my_suppliers if buying else self.awi.my_consumers)
        quantity, time, price = self.negotiators[partner][0].nmi.issues
        share = min(max(1, -(-needed // n_partners)), quantity.max_value)
        return (share, time.min_value, price.min_value if buying else price.max_value)

    def first_proposals(self):
        needs = {partner: self._needs(partner) for partner in self.negotiators}
        return {partner: self._offer(partner, n) for partner, n in needs.items() if n > 0}

    def counter_all(self, offers, states):
        from negmas import ResponseType

        responses = {}
        agreed = {True: 0, False: 0}  # quantity accepted now: from suppliers, to consumers
        for partner, offer in offers.items():
            buying = partner in self.awi.my_suppliers
            needed = self._needs(partner) - agreed[buying]
            if needed <= 0:
                responses[partner] = SAOResponse(ResponseType.END_NEGOTIATION, None)
            elif offer is not None and offer[0] <= needed:
                agreed[buying] += offer[0]
                responses[partner] = SAOResponse(ResponseType.ACCEPT_OFFER, offer)
            else:
                responses[partner] = SAOResponse(ResponseType.REJECT_OFFER, self._offer(partner, needed))
        return responses
```

## 3. Add it to scml-studio

Start the studio with `scml-studio`, open **World**, and press **+ add from disk** under
*My agents*. Choose the `myagent` folder. `MyAgent` appears in every list of agents, with the
import path `myagent.myagent.MyAgent`. You do it once: each new world uses the file as it is
at that moment, so you can keep editing.

## 4. Run it

**Alone in the whole world.** On the **World** page, choose **Self-play: one agent in every
factory**, then `MyAgent`. (Or press ⟳ next to it.)

**In a normal world.** On the same page, choose **Mixed agents**, then `MyAgent` and any others. Factories get
these types at random. Click a factory to see what your agent was offered, what it answered,
and what each step earned.

**In a tournament.** On the **Tournament** page, choose `MyAgent` and at least one competitor.
The leaderboard says who is ahead and whether the gap is more than chance; every world it ran
can be opened.

With nothing else changed, all three use the SCML 2027 rules of the chosen track. To change
them, open **World parameters** in the form: every parameter scml accepts is there.

## The same from the command line

`scml-studio run` imports agents like Python does, so run it from the folder that *contains*
`myagent/`, or add the agent in the browser first and use it from anywhere:

```bash
scml-studio run --agents myagent.myagent.MyAgent                           # the whole world
scml-studio run --agents myagent.myagent.MyAgent,GreedyOneShotAgent        # a mixed world
scml-studio run --agents myagent.myagent.MyAgent -p n_lines=5 --steps 30   # other rules
```

For the Standard track add `--world std`, with agents such as `GreedyStdAgent`.
