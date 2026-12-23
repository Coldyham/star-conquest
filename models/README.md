# Custom AIs

Drop a Python file in this folder and it becomes a selectable AI strategy, in
the **Strategy** dropdown on the menu's **AI** tab; the strategy's name is the
filename without `.py`. Every seat defaults to the built-in `heuristic`.

The game always runs in a browser page, even on your own machine:
`uv run python main.py` starts a local server and opens the page, and the game's
Python runs inside it (CPython compiled to WebAssembly, by Pyodide). That server
rebuilds the game whenever a file here changes, so a new or edited bot appears
when you reload the page.

**Don't want to write it yourself?** [`docs/bot-brief.md`](../docs/bot-brief.md)
is a page you paste into an AI assistant: it asks you how you want to play,
writes the bot, and `uv run python tools/check_bot.py <name>` tells you (and it)
what to fix. That is the shortest path from an idea to a bot that plays.

**Not a Python programmer?** A bot can instead be a *program* in any language,
reading a JSON board on stdin and writing JSON orders on stdout —
[`bots/README.md`](../bots/README.md) is that guide. Everything on this page
about the game itself (production, combat, pricing a fight, benchmarking) still
applies; only the plumbing differs. The trade-off: a Python bot is playable in
the game, while a program competes in the ladder only. The game runs in the
browser, locally or deployed, and a browser page cannot start a child process.

Files in this folder are **committed to the repo**: `tools/build_web.sh` bundles
them into the deployed site's build, so whatever's here is what's playable in
its Strategy dropdown. To add a bot there, commit it (or open a PR); a file
dropped in only locally plays only in your local game.

## The contract

A model file must define a top-level function:

```python
def decide(state, pid) -> list[Order]:
    ...
```

- `state` is the current `GameState` (read-only — don't mutate it).
- `pid` is your player id (an `int`). Your home systems are the ones whose
  `owner_id == pid`.
- Return a list of `Order`s. Each order launches ships along one lane:
  `Order(owner_id, source_id, dest_id, ships)` — built **positionally**.
  Ships are deducted from the source at launch; you may issue at most the ships
  a system currently has.
- `owner_id` must be your `pid`. You command your own ships and nothing else — the
  engine discards any order you issue naming a different owner.

Turns resolve simultaneously, so you decide against the start-of-turn state and
launch order never matters. A file that fails to import or has no `decide` is
skipped (it just won't appear in the dropdown), and any strategy name that isn't
loaded falls back to `heuristic` — nothing crashes.

### Optional: a wall-clock guard

If your bot can take a long time on a hard position, you may want a deadline on
one `decide` — the game's Python runs on one thread in the browser, so a slow
turn stalls the game until it returns. `models/knower.py` has two. The catch is that tripping one makes your output
depend on how fast the machine is, and the leaderboard caches your results as if
they were reproducible (`tools/bot_replay.py`).

Declare a module-level `BUDGET_SCALE = 1.0` and multiply your budgets by it *at
call time*:

```python
BUDGET_SCALE = 1.0            # `ai.set_budget_scale` is the only writer
SEARCH_BUDGET_S = 0.150

deadline = time.perf_counter() + SEARCH_BUDGET_S * BUDGET_SCALE
```

An offline runner then raises it — nothing is waiting on a batch job, so the
guard can be lifted right out of the way and your search runs to its natural,
iteration-bounded end. It stays 1.0 in every real game, so declaring it changes
nothing about how your bot plays. Bots without it are simply left alone.

### Optional: warn about a setup before it starts

If some setups are more than your bot can play in the time it has (a huge map,
a deep search), say so before the match exists rather than stalling once it
does. Define:

```python
def setup_warning(settings, seats) -> list[str]:
    """Short lines for the menu's confirm, or [] when this setup is fine."""
```

`settings` is the menu's `Settings`; `seats` is every seat your bot will play,
so the lines can count the whole cost. When it returns anything, Start (and the
play-by-post confirm) shows a "This setup may play slowly" modal with those
lines and a *Play anyway* button. A hook that raises or returns junk is ignored.
`models/knower.py` is the worked example. Add a `people=()` parameter and you
are also told which seats a person holds; every other seat is a bot.

### Optional: say what a decide costs

If your bot takes milliseconds rather than microseconds, say so:

```python
def decide_ms(settings, seat) -> float:
    """Typical CPU ms of one decide on this setup (native Python)."""
```

An oracle that runs your `decide` while it thinks pays for it many times over:
knower on Search runs every rival bot on each turn of each line it looks ahead,
and its setup warning counts what you declare here (`ai.decide_ms`). Leave it
out if you answer in microseconds; a missing or broken hook counts as free.
`models/actuary.py` is the worked example.

## What you can read off `state`

Import what you need from `starconquest.model`:

```python
from starconquest.model import Order          # to build orders
```

Systems, players, and fleets:

| Access | Meaning |
| --- | --- |
| `state.systems` | `dict[int, System]` — every node, keyed by id |
| `state.systems_of(pid)` | `list[System]` you own |
| `state.players` | `dict[int, Player]` (player `0` is neutral) |
| `state.non_neutral_players()` | real players (you + rivals) |
| `state.fleets` | `list[Fleet]` currently in transit |
| `state.fleets_incoming(dest_id)` | fleets (yours and enemies') heading to a node |
| `state.are_adjacent(a, b)` | `bool` — is there a lane between two systems |
| `state.travel_turns(a, b)` | turns to cross that lane if launched now, or `None` if not adjacent |
| `state.adjacency` | `dict[int, dict[int, int]]` — `src -> {neighbour: turns}`, as baked at map generation |
| `state.rng` | the seeded RNG (use it for tie-breaks so games stay reproducible) |
| `state.turn`, `state.winner` | turn counter / winner id (or `None`) |

`System` fields: `id`, `pos`, `owner_id`, `ships`, `production` (turns per new
ship — lower is richer), `prod_progress`, `neighbors` (`list[int]` of adjacent
system ids).

`Player` fields: `id`, `name`, `is_human`, `is_neutral`, `alive`, `ships_lost`
(ships of theirs destroyed in combat so far, all match long), `ai_strategy`,
`ai_params`.

`ai_params` is a seat's tuning (`reserve_fraction`, `reserve_floor`,
`expand_margin`, `attack_margin`, `reinforce_margin`), set per seat on the **AI**
tab. Reading your own is optional — the built-in heuristic uses it, and yours may
too if you want the same knobs to steer your bot.

`ai_params.aux` is the exception: a **generic knob the core never interprets**,
free for each bot to define however it likes. It defaults to `1.0`, so treat 1.0 as
"untuned" and make that your normal behaviour — a seat that never touched the
slider must still play well. Being per-seat, it is also readable on *rivals*, so a
bot can tell a shallow opponent from a deep one.

Tell the AI tab what yours means and it gets a properly labelled slider whenever
your bot holds the seat — four optional module-level names, read by
`ai.aux_spec` and `ai.aux_names`:

```python
AUX_LABEL = "Search depth"   # required to show the slider at all
AUX_RANGE = (0, 8, 1)        # (lo, hi, step); defaults to (0.0, 8.0, 1.0)
AUX_INT = True               # show/store whole numbers (default: 2dp floats)
AUX_NAMES = ("Off", ...)     # one name per stop, shown instead of the number
```

`AUX_NAMES` applies only to a whole-number knob stepping by one, and only with
exactly one name per stop (`AUX_NAMES[i]` is `lo + i`); anything else is ignored
and the number shows. The leaderboard's bot column says a named stop in words too
("knower · oracle: search").

Declare no `AUX_LABEL` and the slider is simply hidden for your bot, which is the
right answer if you ignore `aux`. `models/knower.py` is the worked example: it
labels it *Oracle* with three named stops — Off (no prediction), Predict (predict
this turn), Search (predict, then play the board forward until every lane has
landed). It was a 0-12 depth once; knower clamps any stored value above 2 to
Search, which is how an old link keeps its meaning when a knob is narrowed.

`Fleet` fields: `owner_id`, `source_id`, `dest_id`, `ships`, `turns_remaining`.

## Pricing a fight

Combat swings each side by `config.COMBAT_JITTER` and multiplies whoever holds
the system by `config.DEFENDER_ADVANTAGE`. **Both are menu sliders**, so the
multiple you need to be *sure* of a fight is not a constant, and a bot that
hardcodes one plays a different game from the one the player set up. Ask instead:

```python
from starconquest import combat

combat.edge_attacking()   # x the garrison, to take a system in the worst roll
combat.edge_defending()   # x the incoming force, to hold one
```

Both read the live config, and they move in *opposite* directions: the advantage
belongs to whoever holds the system, so turning it up makes taking dearer and
holding cheaper. At the default 0.10 / 1.0 both are the familiar 1.222x.

Two things they do not promise. Ties break to the defender, so clear the multiple
*strictly*; and clearing it only means the defender loses, not that you win —
near-matched forces annihilate and the system goes neutral, which is why every
bot here also floors its ask at `target.ships + 1`.

If your margins were tuned at one jitter, pass that swing as `min_swing`
(`combat.edge_attacking(1.1 / 0.9)`) and a gentler setting can no longer thin
them below the figure you measured, while a wilder one still widens them. Every
bot in this folder that prices a fight does exactly that (see `TUNED_SWING` in
any of them) except `actuary.py` and
`knower.py`. It is the safe choice for margins fitted as fixed numbers; a bot
that works out its margins from the board may do better pricing the real jitter, as actuary does
(`docs/design/bots.md`, "The floor at low jitter, re-measured").

## Predicting the other seats

`state.players` is every seat, not just yours, and `ai_strategy` / `ai_params` /
`is_human` are readable on all of them. Since `ai.STRATEGIES` maps a strategy name
to the function that will decide that seat, you can *run your opponent's code* and
find out what they are about to do.

This works because turns resolve **simultaneously**: the engine hands every player
the same unmutated start-of-turn state and applies nothing until all of them have
decided, so an opponent's orders cannot depend on yours. There is no circularity to
untangle — one forward pass of their real code is the answer, and it comes with
their `ai_params` applied for free, because their own function reads them.

`models/knower.py` is the worked example. If you write another, four rules:

- **Clone the state first.** `decide` is contractually read-only, but you cannot
  assume a rival honours that, and you need your own `rng` anyway (below).
- **Draw nothing from `state.rng`.** Every seat decides from the same start of
  the turn's stream (`engine.decide_seat`), and that start is where the rng stands
  when you are asked, so a copy of it predicts any rival bit-for-bit. Draw from it
  and you move the start you are predicting from. Use a private `random.Random`
  seeded from `state.seed`/`state.turn` — never the clock, or a seed will stop
  reproducing its match. Combat dice never come from `state.rng`: `end_turn` on a
  copy of the board rolls the fights the real turn will roll.
- **Read `ai.STRATEGIES` lazily, inside `decide`.** Model files are imported in
  sorted filename order, so at *your* import time the registry is still incomplete.
- **Never call `ai.load_models()` from a model.** It imports every file in this
  folder with no re-entry guard — including yours, which would call it again.

Two things you cannot predict: a **human** seat (their orders come from the UI, not
from code — knower models them with a weaker copy of itself and only ever lets that
*raise* a threat estimate), and **another predicting bot**, which will recurse
unless you model it with something simpler.

To make that last one detectable, a predicting bot should advertise itself:

- **`IS_ORACLE = True`** — a module-level flag meaning "this file predicts other
  seats". Anyone seeing it on your module will proxy your seats with a simpler model
  instead of calling you, which is what stops two predictors recursing forever.
- **`is_oracle_seat(player) -> bool`** — optional, and preferred when present, since
  prediction may be a per-*seat* setting that one module-level flag cannot express.
  knower defines it as "depth ≥ 1", so its depth-0 seats correctly report `False`
  and get predicted for real rather than approximated. Keep the flag as well, for
  anything that only checks it.
- **`stand_in_params(player) -> AiParams`** — optional: the params of this seat's
  nearest version that *doesn't* predict (knower's is Oracle: Off, actuary's is
  Field for a Learning seat). An oracle then runs your `decide` at those params
  on its copy of the board, rather than guessing at you with a planner of its own.
  Return a copy, never the seat's own params. Params that still answer
  `is_oracle_seat` true, `None`, or a raise all mean "no stand-in".

Recursion is still your own responsibility: guard re-entry into your `decide` (a
module-level depth counter is enough in this single-threaded codebase) rather than
trusting every rival to check your flags.

## Example: copy this into `models/rusher.py`

```python
"""A simple aggressive AI: every system attacks the weakest thing next door."""

from starconquest.model import Order


def decide(state, pid):
    orders = []
    for sys in state.systems.values():
        if sys.owner_id != pid or sys.ships <= 1:
            continue
        # Adjacent systems we don't already own.
        targets = [state.systems[n] for n in sys.neighbors
                   if state.systems[n].owner_id != pid]
        if not targets:
            continue
        target = min(targets, key=lambda s: (s.ships, state.rng.random()))
        send = sys.ships - 1                 # leave one ship to hold the system
        if send > target.ships:              # only commit when we'd likely win
            orders.append(Order(pid, sys.id, target.id, send))
    return orders
```

Save that, open the game, go to the **AI** tab, and pick **rusher** for any seat.
For the full built-in strategy to study, see `starconquest/ai.py` (`compute_orders`).

## The roster

The bots already here, one per family, weakest to strongest; a variant of a
bot is a stop of its knob, not a file of its own: `rusherplus.py` (the above,
plus arrival arithmetic), `thinker.py` (scheduled defence and staggered
pincers; its *Style* knob's other stop, Claudebot, is the bot it was tuned
against: focus fire, one turn deep), `evolved.py` (no hand-written
tactics: a menu of priced moves, each naming its principle, scored by weights
evolved offline, plus a short look-ahead that plans for rivals holding and
vetoes what an all-out strike would punish; it beats thinker and loses to
marshal, and plays unlike any of the others), `marshal.py` (thinker's phases, but it
commits its surplus instead of parking it), `actuary.py` (no phases: it projects
every system's future, values the board in ships and greedily commits whichever
launch raises that value most; its *Style* knob picks the pull on its ships:
Greedy sends them to every front alike, Field, the default, to where the
balance of force is closest, Learning is Field reading each rival's habits
into its risk, and Hunt, its strongest, counts a threat only if a rival would
launch it: a system next door, or several landing on the same turn, that wins
the worst roll, with a short look-ahead over a few postures and every rival
modelled by Hunt's own plain plan), `knower.py` (the oracle — it runs every
rival's own `decide` before the engine asks for it; at *Oracle: Council*, its
strongest, its Search is judged by a small network fitted on roster self-play,
actuary and evolved join the openings it compares, and each borrowed opening is played
forward by the bot that proposed it). At *Learning* actuary also keeps a model
of each rival, read off the boards it has seen, and prices the threat next door
by how often that rival strikes a garrison as thin as ours will be: the one
seat here that remembers anything between turns, so knower models it rather
than running it (`is_oracle_seat`), as Field (`stand_in_params`).

A seat stored under a name since folded into a family (`council`, `claudebot`)
still plays, as that family at its stop (`ai.LEGACY`); don't name a file of
yours after one, or it will shadow the fold.

The dropdown carries one entry that is **not** a bot and cannot be one: `random`
leaves the seat's bot to the match seed, and `settings.build_state` resolves it to
one of the above before the game starts. It is deliberately not a model file that
forwards to another — a forwarding bot would have to answer `is_oracle_seat` for a
seat whose bot it does not yet know (see *Predicting the other seats*), and every
answer it could give is wrong for some pick. The pools are fixed lists
(`settings.RANDOM_POOLS`, append-only, the seed's era picking one), so every copy
of the game deals a seed the same bots; a drop-in of yours is never dealt. Don't
name one `random.py`.

`marshal.py` is worth reading for its docstring as much as its code: it records
three plausible ideas that were built, measured and then *deleted* for not beating
the configuration without them. That is the bar here — measure before you keep.

## Check it, then benchmark it

```sh
uv run python tools/check_bot.py mybot
```

Run this first, whoever or whatever wrote the bot. Three of the five mistakes it
looks for are invisible in play: an **illegal order is discarded without a word**
(so a bot can issue orders that never happen and merely look weak), **mutating
`state`** corrupts the match and its replay rather than failing, and drawing from
the `random` module instead of `state.rng` only shows up later as a score nobody
can reproduce. It prints a paste-ready block for each failure.

## Benchmark it before you submit

`tests/sim.py` runs games headlessly, so you can measure a bot properly instead of
eyeballing a couple of matches. Start by checking you beat the built-in:

```sh
uv run python -m tests.sim --ai rusherplus heuristic --swap --trials 100
```

`--swap` rotates the roster through every seat so start-position luck cancels out —
without it a result mostly tells you which corner of the map is stronger. Then rank
yourself against every bot in this folder. Both tournament flags default their
roster to all registered strategies, so neither needs `--ai`:

```sh
uv run python -m tests.sim --ladder --trials 50   # pairwise: every pair head-to-head
uv run python -m tests.sim --swap --trials 50     # free-for-all: everyone in one game
```

Add `--external` to either to include the any-language bots in
[`bots/`](../bots/README.md), which are otherwise left out entirely.

`--ladder` is the one to trust for "is my bot good": it plays each pair on its own,
both seatings, and prints a head-to-head grid, so a bot that ranks mid-table but
beats the leader is visible rather than averaged away. `--swap` answers the
different question of who survives a crowded map. Watch the **timeout** count in
either — a bot that stalls into 600-turn games is usually failing to commit, and
timeouts are excluded from the average length.

Useful extras: `--mode symmetric` (every seat starts from an identical sector, so
seat bias is exactly zero rather than merely balanced), `--nodes`/`--players` to
size the map, and `--seed 1 --verbose` to watch a single game turn by turn.
