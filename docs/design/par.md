# Par search (`tools/par_search.py`)

This tool estimates the best score possible on one setup: it plays the human seat
as a person who rewinds freely and knows exactly what every bot will do. It is a
**local check**, run by hand to see how much room a score or a map has. Nothing
reads its output, and it will not go on the board (see "Not on the board").

## The question

Could a workflow find the true best score (turns to win, ties on fewest ships
lost) on a leaderboard map? Proving the optimum is out of reach except on tiny
maps: each owned system can send any count to any neighbour, so the number of
possible order sets per turn explodes by mid-game, and a 13-node game runs 30+
turns deep. A bounded search is cheap, though, and gives two numbers per map: a
**floor** nobody can beat and the **best line found**.

## Why it is less random than it looks

- **Knowing the bots' orders is free.** Turns resolve simultaneously, so a
  bot's turn-t orders depend only on the board at the start of turn t, not on
  the human's orders that turn. On a copy of the board, each rival's `decide`
  gives its orders exactly. knower relies on the same fact.
- **There are two sources of chance, and they no longer touch:**
  - **combat dice**: two `uniform(-j, j)` per pairwise fight
    (`combat.resolve_fight`), each fight rolled from a stream keyed by seed,
    dice salt, turn and place (`engine._Dice`), never from `state.rng`;
  - **bot tie-breaks**: heuristic (`ai._frontier_order`), thinker (target sort,
    `_evacuate`), claudebot (target sort) and rusherplus all draw. knower,
    marshal and actuary draw nothing. The flow-to-front helpers themselves are
    deterministic. Each turn's `state.rng` is derived from `(seed, turn)`
    (`replay.reseed`), and every bot seat decides from that same start
    (`engine.decide_seat`).

  So a rival's orders follow from the board alone, and a fight's dice depend
  only on which fight it is. An order changes only the fights it takes part in.
- **A rewind is not a re-roll.** A rewound turn ended with the same orders lands
  where the straight game did, so a rewinding player has nothing to fish with
  but the orders of the fight itself.

  **Until 2026-10-08 the game was looser.** Until 2026-10-07 a rewind left the
  rng where map generation left it (`reconstruct` deals recorded dice and draws
  nothing), so each turn offered two streams, "carry on" and "reset". Until
  2026-10-08 bots and combat drew in series from that one stream, so a throwaway
  fight elsewhere used up rolls, and fishing for a roll reshuffled what thinker
  or claudebot did. Reasons in `docs/design/core.md`, "Persistence, replay &
  history" and "Two streams". The exhaustive search below models the old rule
  on purpose. The readings are from 2026-10-14, under the new one.

## The floor

Win means every rival is gone, with no systems and no fleets (`engine._check_win`).
Neutrals don't count. So the win comes no sooner than the latest of:

- the shortest travel from the searcher's systems and fleets to each
  rival-held system;
- each rival fleet's arrival.

Lanes are timed at the horizon turn, so ship-speed growth can only make the real
trip longer. **It is admissible except in one case:** two rivals annihilating
each other at a system, which leaves it neutral without the searcher arriving.
`tests/test_par_search.py` checks the floor against real all-bot wins.

There is no ship-count bound. Under the square law a big enough stack loses
almost nothing (losses ≈ B²/2A), so "ships needed" barely prunes anything.

## Dice modes

- **`lucky`**: every fight the searcher is in resolves at its best roll (own
  side `+j`, other side `-j`). The draws carry no side information, so this wraps
  `combat.resolve_fight` inside the tool's own process. Every fight (arrivals,
  pile-up folds, lane clashes) calls it by name, so one wrapper covers them all.
  The rolls dealt are recorded, so the line replays through `reconstruct`.
  Under the derived rng no player can reach these rolls, since a rewind no
  longer re-rolls, so lucky is an optimist's yardstick rather than a model of
  any play. **It is still not a ceiling.** Fights between two rivals roll what
  they roll on honest dice, since each fight has its own stream. But the best
  roll in each fight is not always the best for the game: a different survivor
  count changes what every bot does next, and the beam then follows other
  lines. Measured, honest dice found a sooner win than lucky in 3 of 124 paired
  runs (see "Readings").
- **`honest`**: every simulated turn is seeded as the game seeds it
  (`replay.reseed` inside `par_search.step`), and every fight rolls its keyed
  dice inside `end_turn`, so the dice and tie-breaks are the ones a player would
  meet with the same orders. Rewinding offers nothing more, so this is the
  **achievable** number. A fight falls differently only when the orders in it
  change, and the search's candidates are its only fishing. Until
  2026-10-07 honest mode carried the rng and also tried each turn from the
  stream a rewind left (`--resets`, now removed), which modelled the old
  re-roll rule.

## The search

It is a beam search over turns:
- **Candidates for the human's orders**: each roster bot's orders for the
  seat, decided on a private copy with an rng of its own; the same orders sent
  all-in; holding; and the first bot's orders with one strike dropped.
- **Scoring**: each child is rolled out to the end once per `--policy` bot in
  the seat (marshal and actuary by default) and ranked by the best of them
  (`Search.score`). Before 2026-10-14 there was one rollout, with marshal.
- **Pruning and merging**: a child whose floor can't beat the best (turns,
  then lost) is pruned, and transpositions are merged on the board. That merge
  is exact, since each turn's rng follows from the turn.
- **Incumbents**: every winning rollout is a complete line and a new incumbent.
  The starting incumbent comes from each candidate bot playing the seat alone,
  under the same dice.

The best line is written as a `GameLog`, replayed through `reconstruct` and
checked before it is reported.

**Cost.** One step is a cheap copy plus an `end_turn`. On 8 nodes against
heuristic, a turn costs about 0.05 ms. Rival decide cost dominates as maps and
rosters grow. Rivals on knower Search take seconds per decide, so leave them out.

## Readings (2026-10-14)

Retaken under the derived rng and keyed dice. Two things moved since the first
readings on 2026-10-07, so neither change alone explains a shift: the rules,
since honest mode can no longer fish through a rewind, and the roster
(actuary's `SELF_RELIEF` and gated opening, marshal's `REMNANT`, both shipped
2026-10-12/13).

Every run used beam width 6 with a 1200 s budget, and all 248 best lines
replay through `reconstruct` to the turn and losses reported. The runs went 16
at a time on 24 cores, so wall times run longer than the serial ones of
2026-10-07, and the budget, which is wall clock, bites sooner. Cells are
turn/ships lost. "Bot alone" is the best single roster bot playing the seat
under the same dice, with the seat still flagged human, so it is not the
board's bot column. The scripts and every run's output are in the gitignored
`results/par-2026-10-14/`.

**Against recorded human wins** (local `games/`, `--log`). The last three were
played on keyed dice, the same dice the honest search meets:

| Systems, players, rivals | Floor | Human | Honest | Lucky | Time (honest) | 2026-10-07 honest, lucky |
| --- | --- | --- | --- | --- | --- | --- |
| 9, 2, heuristic | 6 | 32/28 | 14/8 | 11/1 | 1 s | 13/5, 11/2 |
| 9, 2, marshal | 6 | 24/11 | 18/6 | 11/3 | 2 s | 14/7, 16/2 |
| 11, 3, heuristic ×2 | 19 | 67/52 | 49/22 | 39/7 | 13 s | 42/26, 42/9 |
| 15, 4, marshal knower thinker | 12 | 68/45 | 42/27 | 38/10 | 1034 s | 47/44, 44/17 |
| 18, 3, heuristic ×2 | 21 | **42/20** | 46/33 | 42/10 | 13 s | 51/30, 40/5 |
| 25, 4, marshal knower thinker | 15 | 64/82 | 49/56 | 41/20 | 1208 s (budget) | 44/35, 37/12 |
| 21, 3, marshal actuary | 13 | 52/73 | 43/38 | 34/13 | 135 s | |
| 11, 2, learner | 11 | 50/21 | 29/14 | 16/3 | 3 s | |
| 18, 3, claudebot actuary | 26 | 87/97 | no win (73/50) | 68/20 | 712 s | |

The bracketed 73/50 is the same search with actuary rollouts (see "The rollout
bot" below).

**Grid** (random, 3 players, seeds 1 and 2; honest | lucky, best bot alone in brackets):

| Nodes | vs marshal + actuary | vs thinker + heuristic |
| --- | --- | --- |
| 8 | 44 (75), 51 (94) \| 43 (52), 44 (54) | 61 (173), 55 (80) \| 65 (141), 35 (48) |
| 13 | 68 (93), 87 (none) \| 47 (59), 73 (86) | 59 (121), 70 (75) \| 48 (56), 56 (74) |
| 18 | 87 (none), 71 (none) \| 55 (none), 64 (81) | 50 (65), 73 (86) \| 43 (45), 51 (52) |

What they say:

- **The search still beats the recorded human win on honest dice in 7 of 9
  games**, and in 8 of 9 with actuary rollouts. On the three games played on
  keyed dice it wins 9, 21 and 14 turns sooner, on the very dice the person
  met. The exception is still the 18-system game against two heuristics (42
  against 46). Lucky reaches 42 there and loses half the ships.
- **Honest moved later, by a median 5 turns on the grid** (8 of 12 cells
  later, 3 sooner, 1 the same), which is what losing rewind re-rolls should
  cost. Lucky moved a median 2.5 turns later too, so part of that is the roster
  and the rivals' new tie-break streams, not the rewinds.
- **It beats the best bot alone in every grid run.** On 2026-10-07 it tied
  once.
- **Lucky beat honest in 20 of 21 pairs** (15 of 18 on 2026-10-07). Honest
  won sooner once, on the 8-node grid against thinker and heuristic, seed 1 (61
  against 65). Across all 124 pairs, board included, honest was sooner 3 times.
- **Cost is fine for everything but knower.** Grid runs took 6-243 s. The one
  budget hit among the recorded games has knower as a rival.

## The live board (2026-10-14)

Every board map with fewer than 20 systems was searched: 103 of the 140 maps,
counting systems by building each map. 93 have a win in the bot column, 84 a
counted human score, and 7 a human win played wholly on keyed dice (every turn
`keyed`, read from `public_replays`).

| Against | Lucky | Honest |
| --- | --- | --- |
| Best human score (84 maps) | beats 77, worse 7; median 10.5 turns sooner | beats 47, ties 1, worse 33, no win 3; median 1 turn sooner |
| Human wins on keyed dice (7 maps) | beats 7; median 25 turns sooner | beats 6, worse 1; median 18 turns sooner |
| Bot column's best win (93 maps) | beats 93 | beats 82, ties 1, worse 9, no win 1 |

On 2026-10-07 the human rows read 76 of 84 (lucky) and 47 of 84 with a median
of 1 turn (honest), and the bot column 80 of 80 and 75 of 80.

- **Against the board's bests, honest play is where it was: about as good as
  the board's best player.** Most of those bests were set when a rewind
  re-rolled, so they had fishing that the honest search never had.
- **Against people on the same dice, the search is well ahead.** On the 7
  keyed-dice wins it is a median 18 turns sooner on honest dice. The one
  person ahead of it, on `7a81e11e6a977b74` (7 systems against marshal, 14/8
  against 16/9), falls to actuary rollouts, which find 13/8. All 7 were
  played since 2026-10-08, so they are a small sample of fresh scores, not the
  board's best play.
- **Seven maps have a line on the floor**, as on 2026-10-07: `06a74fc834bdf656`
  (lucky 16/4), `23c791a5c2780eef`, `71f7fab85ca23341`, `732decc8f9619f60`,
  `c3c0f862c6f497f7`, `e33cf0993ff6b95c` (lucky 15/2; the board's 15/9 is on
  the floor too) and `b9119a724511200d`, the only one where honest dice reach
  the floor (10/9; the board's best is 11/2).
- **People still beat the lucky search on 7 maps** (8 on 2026-10-07). Four have
  knower as a rival, and two of those hit the budget:

  | Map | Systems, rivals | Floor | Board best | Lucky | Honest |
  | --- | --- | --- | --- | --- | --- |
  | `83653810811196b0` | 5, heuristic | 12 | 18/7 | 21/3 | 30/13 |
  | `50f1e509421c1cd3` | 13, marshal knower | 14 | 27/11 | 29/3 | 39/21 |
  | `7f7fabfca0969ba4` | 13, marshal knower | 18 | 38/25 | 42/10 | 50/26 |
  | `a0e7c9f268079977` | 14, marshal knower thinker | 19 | 64/37 | 76/17 (budget) | no win |
  | `e11525f88c9f825d` | 14, marshal knower thinker | 19 | 34/15 | 41/10 | 41/23 |
  | `e8fb9306833d62be` | 14, marshal knower thinker | 15 | 85/100 | 128/64 (budget) | no win |
  | `665714b9291851c6` | 18, thinker ×2 | 20 | 51/33 | 61/7 | 126/112 |

- **Knower is the cost.** Maps without knower took at most 234 s a mode. All 18
  budget hits have knower as a rival (9 on 2026-10-07, run serially).
- **The floor stays loose:** best found is a median 2.1x the floor on lucky dice
  and 2.75x on honest, as before.
- **The old stalemate map is easy now.** On `4222d9e81bd86a17` (5 systems, every
  lane one turn) the default marshal rollouts found no win on 2026-10-07; they
  now find 13/11 on honest dice (lucky 13/5, floor 7). The board's best is
  22/23.
- **`06a74fc834bdf656` settles at 17.** Honest dice find 17/6, as the
  exhaustive search predicted, and the board's best is 17/4.

## The rollout bot

The honest search's worst readings are rollout failures, not beam failures.
Rerun with other rollout bots (`--policy`, honest dice, width 6), on the
maps where the default marshal rollouts did worst:

| Map or game | Systems, rivals | marshal | actuary | rusherplus | Human |
| --- | --- | --- | --- | --- | --- |
| game of 2026-10-09 | 18, claudebot actuary | no win | **73/50** | no win | 87/97 |
| `71f7fab85ca23341` | 7, marshal | no win | **19/3** | no win | 13/7 |
| `7a81e11e6a977b74` | 7, marshal | 16/9 | **13/8** | 44/20 | 14/8 |
| `665714b9291851c6` | 18, thinker ×2 | 126/112 | **60/34** | 133/118 | 51/33 |
| `979382e8f69c0f0d` | 9, claudebot | 112/67 | 103/43 | **87/49** | 91/60 |
| `f0eec8559752bb90` | 18, marshal actuary | 222/223 | **47/34** | 222/223 | 82/83 |

Actuary is the best rollout bot on 5 of 6 and rusherplus on the other. On
`f0eec8559752bb90` the marshal search found nothing better than a bot playing
alone, and actuary rollouts cut that from 222 to 47 turns. These maps were
picked because marshal did badly on them, so this does not show actuary is the
better default everywhere. It does show that rolling out with more than one bot
and keeping the best would fix the worst readings.

**So the default is now both** (`ROLLOUT_POLICIES`, marshal and actuary). Each
child is rolled out with each and ranked by the best. Rerun on honest dice
against the marshal-only results above (the 12 grid setups, the 9 recorded
games, the 5 non-knower maps in the table, and 10 other non-knower board maps
drawn at random), it was better on 28 of 36, the same on 1 and worse on 7. The
median was 6.5 turns sooner, and it took a median 2.4x the time. All 7 losses
were small (1-9 turns, or the same turn with more ships lost), from the beam
following other children. The search now beats 8 of the 9 recorded human wins
on honest dice, all but the 18-system game against two heuristics (48/29
against 42/20), and `7a81e11e6a977b74` falls to 12/7. In 10 of the 28 gains the
winning line came from a marshal rollout: actuary's ranking had steered the beam
somewhere better.

## Exhaustive on a tiny map (`06a74fc834bdf656`, 2026-10-07)

> The first half of this section models the old rewind rule on purpose. The
> last paragraph is the same search under `replay.reseed`.

The map has 5 systems and 2 players against heuristic. We hold 3, the rival
holds 2, and 2's only lane leads to 1, so the fastest route is 3 → 1 → 2, 8
turns each. That is the floor of 16. With two players no rival can annihilate
another, so the floor is a strict bound here. The board's best was 17/4, made
by waiting one turn before attacking. The beam found 16/4 on lucky dice and
17/4 on honest.

**What makes it exhaustible.** Every roll the game deals there is one call to
`random()` (heuristic's tie-break `uniform` and combat's), and a rewind leaves
the rng at R0, where map generation left it. So the rng at the start of any
turn is R0 plus some count of draws. The search ran over (board, draw count)
for turns 0-15. At every turn it tried "carry on" and "rewind here", crossed
with the human's orders:
- every turn-0 send from 3 to 1 of 9-12 ships;
- relaunching all, or all but one, from 1 to 2;
- fishing sends from 3: one ship or every ship to the neutral at 4, or one ship
  to 1.

It pruned on the floor and kept the fewest losses per (board, draw count). It
took 2 minutes and expanded about 2 million turns. It checked that no other rng
method was ever called.

**Result: 16 is reachable on real dice, and 16/10 is the best.**
- 10,464 lines win on turn 16. Their losses are 10 (7,900 lines), 11 (1,888),
  12 (564) and 13 (112).
- **None of them win without a rewind.** 10,012 need one rewind, and 452 need two.
  The simplest: send all 12 on turn 0, rewind to turn 7 so the fights at 1 roll
  from R0, then relaunch the survivors at 2. It replays through `reconstruct`
  to 16/10.
- The same evening a person posted 16/10 on the board, matching the search
  exactly.

So the lucky beam's 16/4 rested on rolls no rewind reaches, and the honest
beam's 17 was a real limit of play without fishing. **The order set is a
model, not every legal order.** It covers every send that can still win by 16
and the obvious fishing sends, not every split of every garrison. The script was
a one-off and is not committed. It would generalise to any map small enough
that floor-pruning leaves a few thousand states a turn.

**Under the derived rng, 16 is gone.** The same search with each turn seeded as
`replay.reseed` seeds it (no carry or rewind modes, since they now coincide)
finds no line that wins on turn 16; every one has passed the floor by turn 10.
Sending 12 on turn 0 now captures 1 with 5 left, where the carried stream
gave 6. The best left is probably 17, as the board's 17/4 scores have it. The
16/10 was set under the old re-roll rule. That run predates keyed dice
(2026-10-08) and has not been repeated by exhaustion. Under keyed dice the
beam finds 17/6 on honest dice and 16/4 on lucky (2026-10-14).

## Not on the board (decided 2026-10-07)

Publishing a par or a floor per map was considered and decided against. The
tool stays as something to run locally against a map or a score
(`--game-key`, `--log`). The bot column remains the only computed number the
board shows.

Reopened on 2026-10-28 as a frozen star target and set aside again ([`other-games.md`](other-games.md), "Star tiers on every map").

**The daily puzzle has a par now (the author, 2026-11-05)**, and it is still not on the
board. `tools/puzzle_par.py` runs `par_best` on each stored puzzle and saves the result,
proved or likely, to `puzzle_pars`. The game tells only a player whose result matches or
beats it ([`daily.md`](daily.md), "The puzzle's par"). Every other map stays as decided
here.

Stars on the puzzle (proposed 2026-11-06, [`daily.md`](daily.md), "Stars after the day")
would make a day's par public once the day has ended: its turns, ships lost and status,
never its line.

## evolved as a candidate (2026-11-02)

**What prompted it.** On the puzzle daily of 2026-11-01 (`e60a6d946d4a010b`: 6
systems against actuary, floor 6) the default search found 15/10 on honest
dice, while a person had posted 11/10. Adding evolved to the candidates found
11/9 in 12 s, and nothing lower at width 256 with four rollout bots (lucky dice
reach 10/3). Knower as a candidate did nothing (16/10), and neither did wider
beams (15/10 at widths 6 and 64). The one candidate that helped was evolved,
whose orders no other candidate bot was offering on that map.

**The rerun.** Every map named on this page and the 12-cell grid, on honest
dice at width 6 with a 1200 s budget, with and without evolved, both under the
roster of 2026-11-02 so only the candidate list differs. The recorded games
(`games/`) were not on hand. All 60 best lines replay. Four runs at a time on 4
cores, so the knower maps hit the wall-clock budget sooner than in 2026-10-14's
runs. Output in the gitignored `results/par-2026-11-02/runs.jsonl`.

| Map | Systems, rivals | Floor | Board best | Without | With evolved |
| --- | --- | --- | --- | --- | --- |
| `06a74fc834bdf656` | 5, heuristic | 16 | 17/4 | 17/6 | 17/6 |
| `23c791a5c2780eef` | 5, marshal | 8 | 16/11 | 13/4 | 13/4 |
| `4222d9e81bd86a17` | 5, marshal | 7 | 22/23 | 29/21 | 29/21 |
| `732decc8f9619f60` | 5, marshal | 4 | 11/4 | 10/6 | 10/6 |
| `83653810811196b0` | 5, heuristic | 12 | 18/7 | 26/16 | 26/16 |
| `71f7fab85ca23341` | 7, marshal | 6 | 13/7 | 10/5 | 10/5 |
| `7a81e11e6a977b74` | 7, marshal | 5 | 14/8 | 10/2 | 10/2 |
| `b9119a724511200d` | 7, heuristic | 10 | 11/2 | 10/9 | 10/9 |
| `c3c0f862c6f497f7` | 7, marshal | 4 | 10/8 | 15/5 | 15/5 |
| `e33cf0993ff6b95c` | 7, heuristic | 15 | 15/9 | 17/9 | 17/9 |
| `979382e8f69c0f0d` | 9, claudebot | 10 | 91/60 | 79/40 | **81/35** |
| `50f1e509421c1cd3` | 13, marshal knower | 14 | 34/12 | 33/9 | **31/17** |
| `7f7fabfca0969ba4` | 13, marshal knower | 18 | 38/25 | 28/11 | **27/12** |
| `a0e7c9f268079977` | 14, marshal knower thinker | 19 | 64/37 | 70/39 (budget) | **76/50** (budget) |
| `e11525f88c9f825d` | 14, marshal knower thinker | 19 | 34/15 | 45/20 (budget) | **45/22** (budget) |
| `e8fb9306833d62be` | 14, marshal knower thinker | 15 | 85/100 | 92/60 (budget) | **118/113** (budget) |
| `665714b9291851c6` | 18, thinker ×2 | 20 | 51/33 | 44/13 | 44/13 |
| `f0eec8559752bb90` | 18, marshal actuary | 14 | 45/32 | 43/14 | **46/24** |

Grid (random, 3 players; without → with evolved):

| Nodes | vs marshal + actuary, seeds 1, 2 | vs thinker + heuristic, seeds 1, 2 |
| --- | --- | --- |
| 8 | 65/18 → 63/16, 73/19 → 73/16 | 75/40 → 75/40, 39/19 → 40/18 |
| 13 | 50/14 → 59/30, 65/29 → 65/29 | 48/24 → 51/23, 55/23 → 55/23 |
| 18 | 52/23 → 57/35, 60/24 → 57/25 | 45/28 → 45/28, 67/36 → 64/44 |

What it says:

- **It is a wash: better on 6 of 30, worse on 9, the same on 15**, median 0
  turns. Every one of the ten maps of 7 systems or fewer is unchanged, including
  the four where the board still beats the search (`4222d9e81bd86a17`,
  `83653810811196b0`, `c3c0f862c6f497f7`, `e33cf0993ff6b95c`). The daily's gain
  is real but rare.
- **The losses are the beam being crowded, not evolved's orders being bad.**
  A width-6 beam keeps the best six children; evolved's children score well
  early in a rollout and push out the ones that led to the old line. The worst
  losses are the three budget-bound knower maps, where an extra candidate also
  means fewer turns searched within the budget (e8fb9306833d62be: 92 → 118).
- **Against the board's bests** (18 maps) the search beats 10 without evolved
  and 9 with it.

So evolved is a useful candidate to try by hand (`--candidates ... evolved`)
when a person beats the search on a small map, not a default.

## Exhaustive search (`tools/par_exhaustive.py`, 2026-11-04)

The beam samples a few orders a turn. `par_exhaustive.py` walks **every** order
set of a stated model, a turn at a time on the real keyed dice, merging equal
boards and dropping any whose floor cannot beat the incumbent. A finished run is
optimal *within that model* and says so; a layer wider than `--max-frontier`, a
fallback past `--max-branch` or `--ratio` clears `exact`.

**The puzzle `2026-11-04_puzzle` (5 systems, rusherplus).** The floor is 7, the
beam found 11/3, and a person found 10 turns. Within the model that is a win on
10 with 3 ships lost, from three launches: 6 of 10 ships from home to Dust-Ball
on turn 2, the last 5 on turn 6, and Dust-Ball's 3 survivors on to Asterope the
same turn. It works by waiting: rusherplus sends 9 ships at turn 0, which empties
Asterope.

**Why the first runs missed it.** The cap kept boards by (floor, losses), which
prefers boards that have not fought. This line takes its 3 losses at turn 6 and
ranked #426,307 of 536,731 in layer 6, under a cap of 200,000. Ranked by
potential over the strongest rival's (`--rank ratio`, now the default) it is #1
there, and #4,048 and #54,452 in layers 4 and 5, so a cap under about 55,000
would still lose it. One line on one map tuned that key; it is not shown to
generalise. Launch sizes matter too: `quarters` offers 10, 9, 7, 5 and 2 of ten
ships, never 6.

**What did not help.** The rival decides once per board (`_shared_decide`), the
floor is a table, boards share their lane tables and layers expand in parallel
(`--workers`). Layer counts match the plain version exactly, and the first three
save about a third of the time. Four workers were *slower* on every map tried,
since nearly every child survives and the boards cost more to send than to make. On the passes
for plans of at most K launches, which keep only 10 to 25 percent of their children, eight workers
on a laptop (11-01, K = 6) expanded about 34,000 order sets a second against about 31,000 for
one worker on K = 5 there: a few percent, not a speed-up, so `par_best` stays single-process.
The floor stays weak (7 against a true 10), so a turn-9 bound prunes no more
than a turn-10 one: both expand the same 8.2M order sets in layer 7.

**Plans of up to K launches (`--max-launches K`).** Waiting is free, so a line
with few launches is found by counting launches, not turns. Position includes
the launches spent; K = 1, 2, 3, ... run in turn, each exact. On the puzzle K = 3
reaches 10/3 in 22 s (against 52 minutes for the capped search), and K = 4 (163 s)
finds nothing sooner or with fewer lost: **no plan of up to 4 launch orders beats
10 turns, 3 lost.** K = 5 (722 s; the widest layer 2.9M order sets expanded, 545k boards
kept, under the cap) finds nothing either: the same holds for plans of up to 5. Each launch
added has cost about 5 to 6 times as much (20 s, 130 s, 722 s for K up to 3, 4 and 5). It
is not a general speedup: spent launches multiply the
states, and on a 3-system map the plain search (20 s) beat K = 4 (over 80 s).
`--splits` adds sends down two lanes at once; it was not needed here.

**Yesterday's puzzle (`2026-11-03`, 6 systems, heuristic).** The beam says 12 turns,
7 lost (also at width 1500). Plans of up to 4 launch orders win on turn 10 with 10
lost (K up to 3 took 33 s and found nothing; K = 4 found it): faster, for more ships.
Nothing with 3 or fewer launches beats 12/7. **K = 5 (577 s, 2.1M order sets in its widest
layer, 440k boards kept, no cap reached) finds nothing better than 10/10: no plan of up to
5 launch orders wins sooner, or on turn 10 with fewer lost.** That is exact for those plans
and says nothing about plans with six or more.

**Strike candidates (`par_search.strike_sends`, on by default; `--no-strikes`).**
The beam's candidates are bots' orders, all-in sends, holding and one-order
variants, so a send sized to a target (6 of 10 ships) never appears. The new
candidates step the board forward holding, with the rivals deciding for real, read
what each target will hold when a fleet launched now lands, and offer sends in a
band of `STRIKE_BAND` = 2 ships around it, plus pairs of sends from different
systems (`PAIR_CAP`). The band is needed: a send changes what a rival does
(rusherplus goes for the weakest neighbour), so the projection is a few ships off,
and the first version, without it, offered 7 and 8 and never 6. On 2026-11-04's
puzzle the beam alone stays at 11/3 up to width 1500; with the candidates it finds
11/2 at widths 50 and 300 and 10/3 at 1500 (114 s). The ranking is the limit: a
child is scored by how marshal or actuary would finish from it, and the 10-turn
line scores badly until the turn-6 fight.

**The blend (`tools/par_best.py`).** The three tools do different jobs, so it runs them in
order and records how far to trust the answer. A beam (strike candidates on) gives a
starting bound and is never what the answer rests on. Then launch-limited passes,
K = 1..3 together and K by K after, each starting from the best bound so far, so each
looks only for something strictly better and each finished pass is exact for its family.
It stops when two passes in a row improve nothing, at `--max-k`, or when a pass ends
unfinished (a time budget or the frontier cap). The report says `exact up to K`: no plan of
at most K launch orders is better, which says nothing about plans with more. On the
2026-11-04 puzzle: beam 11/2, K = 3 gives 10/3 (20 s), K = 4 confirms it (130 s). Each
stage is appended to `results/par/best/<name>.jsonl` and a rerun repeats nothing; it takes
`--daily FILE`, or deals days itself (`--days`, `--last N`) with the worker's `daily.make`,
which is not guaranteed to be the posted map. Launch sizes default to every count
(`--levels all`); on a 3-system map that was over 60 s a pass where `coarse` took 5.

**Proving it (`par_best`'s proof stage, and 2026-11-02).** Once the first passes have set a
tight bound, `par_best` tries the plain search over every order set (no launch limit),
then again with two-lane sends, each under `--proof-budget` (a pass stops inside a layer
when its time is spent, so it cannot overrun by a layer). If one finishes, the answer is
optimal *within that model* and the K passes stop. 2026-11-02's puzzle (8 systems, heuristic,
floor 6): the beam's 6/7 sits on the floor, so every later search only has to look for a turn-6
win with fewer than 7 lost. The plain search finishes in 6.5 s and the two-lane one in 102 s,
no cap reached: **6 turns, 7 lost is optimal** for one or two launches per system per turn.
Not covered: three or more lanes from one system in a turn. On the 11-04 puzzle, where the
beam is 4 turns over the floor, the same attempt does not finish (it ran out of its budget
and the passes carried on).

**Playing a line (`tools/par_show.py`).** `par_show.py results/par/best/<name>.best.json` replays a
saved line through `replay.reconstruct` and prints the map, your orders by system name with the
exact counts (and the turns to press End Turn with nothing sent), the rivals' orders in that line,
and the board at the start of every turn, so the first turn a real game departs from the line is
visible. A line only works while the rivals play the same; 2026-11-01's was played on the real
map and they did (see the table below).

**What `par_best` prints (2026-11-05).** After its table it gives each setup a verdict: whether
the result is exact, the model it is exact in (the setup file as dealt, every launch size,
one lane per system per turn, plans of at most K launch orders or every order set, no
cap trimmed), what that leaves out, and the commands to run next to be surer, each with an
estimate of its cost taken from the passes already run (the ratio between the last two, at
least 2). The commands keep `--results-dir`, so a rerun resumes. It never says
"optimal" on a pass that did not finish.

**The puzzles so far** (all dealt locally, none compared with the posted map):

| Day | Systems | Beam | Best | Rests on |
| --- | --- | --- | --- | --- |
| 11-01 | 6 | 12/9 (sandbox), 10/9 (laptop) | **10/9** | exact for plans of at most 6 launch orders. Laptop: K = 3 12 s, K = 4 70 s, K = 5 237 s, K = 6 241 s (8 workers); nothing beat 10/9. Sandbox, from the beam's 12/9: K = 3 95 s (nothing), K = 4 699 s (11/11), K = 5 1765 s (10/10); the full search did not finish in 300 s |
| 11-02 | 8 | 6/7 | **6/7** | proved, with two-lane sends (6.5 s, 102 s) |
| 11-03 | 6 | 12/7 | **10/10** | exact for plans of at most 5 launch orders (K = 4 found it) |
| 11-04 | 5 | 11/3 | **10/3** | exact for plans of at most 5 launch orders (K = 3 found it) |
| 11-05 | 6 | 5/3 | **5/3** | proved, with two-lane sends (1 s, 19 s) |

What separates a board that proves from one that does not is the gap between the floor and
the beam's line: on 11-02 and 11-05 the beam already sits on (or one turn off) the floor, so
the search only looks for a win that is no later with fewer lost, and it finishes in seconds.
The boards with a gap of four turns or more do not finish in any budget tried. The cost of
one more launch order was 7 times (K = 3 to 4) and 2.5 times (K = 4 to 5) on 11-01, and 6 and
5.5 times on 11-04, so the estimate in the verdict is rough.

On 11-01 the answer depended on the machine: the beam is time-limited (90 s), so the sandbox's
slower clock left it at 12/9 and the passes then climbed (K = 3 found nothing, K = 4 found 11/11,
K = 5 found 10/10: a line that needs five launches, which a beam does not propose and a pass over
fewer cannot reach), while a laptop about seven times faster had the beam land on 10/9 itself, and
passes up to K = 6 then found nothing better. 10/9 is the best known and is exact only for plans of
at most six launch orders. The line a person posted for that day (11/9) was a turn slower. **The 10/10 line was then played
on the real map and reproduced it** (2026-11-05, by the author): five launches (11 ships
Antinous to Zhang on turn 2, 3 more on turn 4, 11 on to Bajamar Star on turn 6, 5 on to Peacock on
turn 7, 3 more on turn 8), against actuary, which sent 13 ships from Peacock on turn 3 and 3 more
on turn 6 exactly as the search had it. So for that day the map dealt locally was the posted map,
and a live actuary, which is time-budgeted, played as the search's unlimited-budget one did on
the moves that mattered. It is one board; the other days' maps have not been checked. (The 10/9 line has not been played.)

Still open: a bound that counts the ships a fight needs (the floor counts only
travel).

## Beyond K launches: openings and local search (2026-11-05)

**The goal is fewest turns; ships lost only break a tie** (the author's ruling). Every
verdict below is read that way.

**Every human-played puzzle.** The live board's `daily_games` view lists nine puzzle days
with human scores (2026-10-28 to 11-05). Each day's stored settings were read from
`dailies` with the publishable key, and for 11-01 to 11-05 they equal the files in
`tools/par_inputs/`. The best human replays came from `public_replays` (none was public for
11-05; its 5/3 is the board's score).

**What a winning human line looks like.** On 10-30 the best human line (10/9) has 12 launches
and the passes had stopped at 11/7. Replayed against the live rivals with each launch dropped
in turn, 7 launches are needed, 3 can go with no change, and 2 only cost a ship: 9 launches at
least, more than any pass covers. Of its launches only 3 send part of a garrison; 8 of its 9
relays send a whole one. Across 24 lines (the human bests and the search's own) 46 of 88
attacks send a whole garrison, and the sized ones sit just above what the target holds.
Two prunes that look safe are not: 16 of 42 sized sends do *not* beat the target's garrison
at launch (a softening strike, then the capture: 4 vs 7 then 8 vs 6 on 11-03), and 29 of 88
relays move *away* from the nearest rival system.

**What did not work.**
- *A launch budget that counts only partial sends* (whole-garrison sends free): it reaches the
  human line's family, but each layer grows about 8 times and it did not reach turn 10.
- *A tail search* (fix the first P turns of a good line, search the rest with every order
  set): even from the human's own turn-6 board it ran out of time in layer 3, because every
  send size from every system is millions of order sets a layer.
- *An exhaustive search over a smaller move model* (the `strike` level: hold, whole garrison,
  all but one or two, and sizes within 3 of the projected landing garrison, which covers 154 of
  the 176 orders in those lines): it still grows about 20 times a layer and the floor, 4 turns
  under the best line, prunes almost nothing. A capped frontier dropped the right boards.
- *Local search over whole plans from nothing or from the beam's line* (`par_local`): about
  1,200 plans a second, and it trims a line (14 launches to 8, 11/7 to 11/6), but it never
  crossed from the beam's opening to the human's.

**What did: search the openings (`tools/par_open.py`).** With the human's first three turns
fixed, a beam (width 100, 40 s) finishes 10/10, and with five 10/9; with only turn 0 fixed it
stays at 11/7. So the beam finishes well and the opening is what it misses: its ranking reads
a board by how a bot would finish, which undervalues a sized strike on turn 2 whose payoff
comes later. `par_open` enumerates every opening of `--depth` turns in the `strike` model
(2,296 distinct boards at depth 3 on 10-30, the human's among them), finishes each with a cheap
beam (width 30, 2 s), then redoes the best 100 with a wide one (width 100, 40 s). The cheap
pass alone stays at 11/7 (the human's opening finishes 11/9 there); the refine found **10/8**
in about six minutes on six cores, and `par_local` then trimmed it to **10/7** (5 launches).
Both stages are in `par_best` now, after the first passes and the proof attempt, so a board
that proves never pays for them, and the K passes after them start from the better bound.

**Turn-first (`par_exhaustive --turn-only`, the default in `par_best`).** A pass looks only for
a win on an earlier turn than the best so far, so every board that could at best tie the turn
is dropped. It is exact for the turn and says nothing about ships lost at that turn
(`par_best --tiebreak` runs one more pass for that). Side by side on 11-03, K = 4: 179 s for the
full pass, 125 s turn-only; K = 5 251 s against 468 s. From the opening search's bounds 10-31
went K = 3, 4, 5 in 28, 157 and 588 s (the full passes from the old bound took 73, 466 and
1,484 s) and 10-30's K = 4 took 210 s against 888 s. From a loose bound it saves little, which
is why the passes now run after the opening search.

**Proofs only where they can finish (`--proof-gap`, default 2).** The full search proved the
three days whose best line sat within a turn of the floor and spent its whole budget on the
other six, so it is now tried only when the best line is at most two turns over the floor, and
tried again if the opening or local search tightens the bound.

**Checkpoints.** `par_exhaustive` saves its frontier after a layer once `--checkpoint-secs`
(120 s) have passed, and a rerun resumes from it if the search's settings match; `par_best`
keeps a cut-off pass's folder. A checkpoint from before an option was removed still loads while
that option was at its default.

**Every human-played puzzle, against the best human** (dealt locally; turns, then ships lost):

| Day | Search | Best human | Rests on |
| --- | --- | --- | --- |
| 10-28 | **7/9** | 8/7 | sooner; exact up to K = 4 |
| 10-29 | **6/7** | 7/6 | sooner; proved, with two-lane sends |
| 10-30 | **10/7** | 10/9 | fewer lost; opening search + local search; no win before turn 10 up to K = 4 |
| 10-31 | **11/5** | 17/5 | sooner; opening search + local search; no win before turn 11 up to K = 5 |
| 11-01 | 10/9 | 10/9 | equal; exact up to K = 4 |
| 11-02 | 6/7 | 6/7 | equal; proved, with two-lane sends |
| 11-03 | 10/10 | 10/10 | equal; exact up to K = 5 |
| 11-04 | 10/3 | 10/3 | equal; exact up to K = 5 |
| 11-05 | 5/3 | 5/3 | equal; proved, with two-lane sends |

The search matches or beats the best human on all nine. The opening and local stages found
nothing on 10-28, 11-01 or 11-04. None of the new lines has been played on the real game.

## Human lines (2026-12-04)

**Where people beat par.** Of 38 puzzles (10-28 to 12-04), the best posted score beat the
stored par on 8. Read from `puzzle_pars`, `scores` and
`game_logs` with the secret key:

| Day | Rival | Stored par (rests on) | Best human | `par_local` from both humans' lines | Launches |
| --- | --- | --- | --- | --- | --- |
| 11-08 | actuary | 14/16 (no pass finished) | 10/11 | 10/11 | 6 |
| 11-17 | heuristic | 11/6 (exact up to K = 3) | 9/12 | 9/12 | 6 (the person's: 10) |
| 11-21 | marshal | 28/19 (no pass finished) | 21/13 | 21/13 | 6 (18) |
| 11-22 | actuary | 11/7 (K = 4) | 11/6 | **11/4** | 6 |
| 11-24 | heuristic | 15/14 (K = 4) | 14/12 | 14/12 | 13 |
| 11-29 | actuary | 21/15 (no pass finished) | 16/11 | **16/8** | 9 |
| 11-30 | heuristic | 15/8 (K = 4) | 15/7 | 15/7 | 8 |
| 12-04 | thinker | 12/9 (K = 3) | 12/6 | **11/7** | 6 |

Five were beaten on turns, three on ships lost alone. The widest gaps (4, 7 and 5 turns) are
the three pars that rest on no finished pass at all.

**Every human line is a par line.** Each day's best line from both players (17 lines) plays out
turn for turn with the rival deciding afresh at an unlimited budget (`par_search.step`), so
every one lies in the search's own model; none relied on a live bot's time budget.

**What the lines are made of.** Of 225 launches, 80 are attacks (on a rival or a neutral) and
137 send a whole garrison between the player's own systems; 135 send one or two ships, mostly
new production passed forward. Only 6 fall outside the `strike` model (5 of them partial sends
between the player's own systems), and **every attack is a size the search already offers.**
The tricks are there: a send that makes the rival empty its system on the next turn
(thinker on 12-04, 7 ships at a 6-ship system; marshal on 11-21; actuary on 11-22 and 11-29;
heuristic on 11-30), but always through a send the search tries. What it misses is a line
long enough to use them.

**Seeding local search with them.** `par_local --seed-line` with both players' lines (600 s,
`--horizon 40`) trimmed every line and beat the people on three days (bold above); each found
line again plays out against the rival deciding afresh. Five of the eight need exactly six
launches, one more than any pass the worker finished on those days. From the beam's line local
search never crossed to a line like these (2026-11-05); from a person's it does. The person
supplies the shape, the search tidies it.

**12-04's turn, by holding back.** The found 11/7 line and both people's 12/6 lines take
Niandao the same way (7 ships at a 6-7 garrison on turn 3, and thinker empties it on turn 4),
and send to Libertas and Solitaire together on turn 7. They part on turn 9. The people passed
Tiansi's production to Magur a ship at a time, so on turn 8 Tiansi had 1 to send; the found
line let it build and sent 3 at once. With 3 ships on their way to Magur, thinker's 5 at
Libertas fall back to Solitaire (2 turns) and die landing there on turn 11; with 2 or fewer
they strike Magur (3 turns), and a game is not won while a rival fleet flies, so it ends on
turn 12. A reply bought by a whole-garrison send the search already makes; the search could
not plan the hold-back from nothing, but found it while trimming the people's line.

**A relay as one launch (`par_exhaustive --relays`).** A system may set a forwarding rule to a
neighbour it owns: its whole garrison goes there now and every turn after, while both ends stay
the searcher's, and it makes no other move. Setting it costs one launch; its later sends cost
nothing; rules are never lifted. The orders a rule fires are written into the line, so it
replays as any line does. On 12-04 it turns a 6-launch 11/7 line into 5 decisions (a Tiansi to
Magur rule from turn 3 passing on each new ship).

Measured on the six days with a known sooner win (turn-first from the stored par, every launch
size, one process, an hour each, K up to 6): where a pass finished under the cap (K = 3 on
11-17, 11-24 and 12-04) rules widen a layer by about a tenth (105k to 116k boards on 11-17, 104k
to 113k on 12-04) and cost 10 to 15% more time. Past that **every pass in both modes outgrew
the frontier cap** (200k, `par_exhaustive`'s default; `par_best` uses 1M), so nothing from K = 4
on is exact, and what each found there is the cap's luck: rules found 12-04's 11/7 at K = 5 and
plain passes did not; plain found a 9/16 on 11-17 at K = 5 and rules did not. Rerun on 12-04
at a 1M cap, both modes passed the cap inside K = 4 (turn 6: 2.7M order sets expanded, over a
million boards kept) before the run was lost. **Not settled:** a rule does shorten lines, but
on these maps a layer outgrows a million boards by K = 4 with or without them, so the limit is
boards per layer, which rules widen slightly. It stays an option, off by default, and not in
`par_best`.

**Stored pars do not change once their day is live** (the author, 2026-12-04). A par is stored
a day ahead, before anyone plays, and a better line found later from people's games stays a
reading here; it is never stored over the day's par, so a player's *Par!* or gold calendar day
is never taken back.

## When the first pass does not finish (2026-12-14)

**Four stored pars were the beam alone.** On 11-08, 11-21, 11-29 and 12-06 the first pass
(K = 1..3, turn-first) used up its budget, and `par_best` stopped there. The opening search and
local search sat after that stop, so they ran only on days the first pass finished, and never on
the days that needed them most. Each of the four stored the 90-second beam (`exact_up_to` 0), and
people beat three of them by 4 to 7 turns (11-21: par 28/19, best person 21/13). Each such day
cost the worker about half an hour: the beam, then the pass's 1,800 s. The job's 300-minute
timeout has room for more, since its longest run was about three hours.

**Local search could not have reached 11-21 anyway.** Its horizon was `min(best + 3, 20)` turns,
so no line of 21 turns or more could be found.

**Both fixed.** `par_best` now runs the opening search and then local search when the first pass
does not finish. The answer then rests on them alone, still `exact_up_to` 0. The local horizon
is `best + 3`, up to `--max-turns`. On 11-21, local search from the beam's line (28/18) with a
31-turn horizon found **24/10** in 150 s. That is still 3 turns short of the people, whose own
lines trim to 21/13 ("Human lines"). Stored pars stay as they are (a live day's par never
changes), so this helps days from now on. The whole of `par_best` on 11-21 with the worker's
settings, before the next section's changes (one machine of four cores, as the runner): the beam
31/24 in 91 s, the first pass cut off at 1,804 s, the opening search **28/18** in 1,636 s, local
search **24/10** in 60 s; about an hour, and still `exact_up_to` 0.

## Faster passes: packed boards and a launch bound (2026-12-14)

All read on the 48 stored puzzles (10-28 to 12-14), fetched with the board's publishable key, and
their pars read through `sc_puzzle_par` with a claimed 1-turn result: 11 proved (all turns only,
each within 2 turns of the floor), 37 the best line found; people beat 12 of them.

**A launch bound.** A launch-limited pass (`--max-launches K`) knew only the floor, so a board that
had spent its launches stayed in the frontier until its turn ran out. But with one rival, a rival
system falls to nothing but a fleet of the searcher's landing on it, and each launch lands one
fleet one lane on. So a board needs at least one launch for each rival system no fleet of its own
is flying to, and at least the lane hops to the farthest one (`launches_needed`); with fewer left
it is dropped. The same reasoning bounds an order set before it is stepped (`cannot_reach`): only
the orders that fly to an uncovered rival system lower the first count, and the turn lowers the
hops by at most one, so a set that leaves too few launches is never played. A forwarding rule
changes none of it, since a rule fires only between two systems the searcher holds. A floor over
paths of at most the launches left pruned not one more board (11-17 K = 4, 11-21 K = 4, layer for
layer) and was taken out.

**Packed boards.** A `GameState` cost about 160 µs to pickle and unpickle (5 KB, its rng's state
among it); a tuple of what changes during a game (`pack`, `unpack`) costs about 3 µs. The frontier
holds packed boards and the workers are sent and send back nothing else, so `--workers` pays at
last ("What did not help" above had four workers slower than one): 11-17's K = 4 pass took 47 s
on three workers against 146 s on one. `par_best` now runs its passes and proofs on `--workers`.
Each board's rivals decide once and are handed to every child as `seat_orders`, and the turn's
stream is reseeded once a board, not once a child.

**Measured.**
- *Nothing found changes.* Every puzzle at K ≤ 2, old code against new from the same bound (all
  launch sizes, ships lost counted, 240 s each): the same answer on all 48. On 32 both finished;
  on the other 16 the old code ran out of time, the new one finished in at most 12 s, and the
  old one's best was the new one's exact answer.
- *11-17, K ≤ 3 from 11/6, turn-first:* 183 s to 14 s on one process; the widest layer 105,907
  boards to 1,591. The bound is nearly all of it; dropping a board the same board with no more
  launches spent and no more lost already makes redundant (`drop_dominated`) takes off about 3%.
- *11-17, K = 4:* finished in 146 s (one process); it had never finished. Bounding the order sets
  before stepping them cut its depth 6 from 634,313 steps to 70,730, the boards kept unchanged.
  K = 5 still outgrows 200,000 boards by depth 6.
- *11-21, from the opening search's 24-turn bound:* no plan of 3 launches can reach marshal (the
  root is dropped at once); K = 4 exact in 24 s, K = 5 exact in about 350 s on three workers.
  K = 6 from 25 (four workers) did not finish: by depth 14 it had hit the million-board cap,
  at the 1,800 s budget. The people's 21/13 trims to 6 launches, so K = 6 is where it sits.
- *A full search over every order set* gains nothing from the bound, which needs a launch limit:
  11-10's proof (floor 8, par 9) reached the same depth 5 in 300 s, about 15% faster on one
  process. Proofs still finish only near the floor; four workers make each about three times as
  long a search.

**Local search twice as fast.** `par_local` kept no boards, so every trial played its plan from
turn 0. A trial now plays on from the board of the first turn it changes, kept from the plan it was
made from (`par_local.Trace`): the same trials in the same order (the ledgers match), 224 trials a
second against 116 on 11-21. With 300 s instead of 60 from the opening search's 28/18 it found
**23/10** on 11-21. From the beam's 31/24 it stalls: 600 s reached 29/6. Comparing plans by what
the rival still holds one turn before the best (to give a plan credit for getting closer) did
worse, 31/5, and was dropped.

**The worker now** runs the passes, proofs and openings on the runner's four cores, goes on K by
K up to 8 (`--patience 9`, so a pass that finds nothing does not stop it) until a pass does not
finish, gives local search 300 s, and stops starting passes after `--deadline 7200` (`par_best`,
counted per day; a rerun resumes), so that two days still fit the job's 300 minutes.
The whole of `par_best` on 11-21 with these settings (one machine of four cores): the beam 31/24
in 90 s, K ≤ 3 exact in 2 s, the opening search **27/17** in 1,613 s, local search **26/14** in
300 s, K = 4 exact in 7 s, K = 5 **25/12**, exact, in 365 s, then K = 6 cut off at 1,805 s: par
**25/12, `exact_up_to` 5**, in about 72 minutes. The old code's run ended at 24/10 with
`exact_up_to` 0: its local search had started from a different opening (28/18) and found a
better line, which no pass up to 5 launches can reach. Local search is the stage that varies;
300 s more of it from the final 25/12 (153,528 trials) found nothing, so a second local search at
the end was not added. What is now known: no line of at most 5 launches wins before turn 25.

**Checked against the stored pars.** On every one of the 48 puzzles, a pass of at most 5 launches
looking only for a win sooner than the stored par (one process, 300 s each, a million-board cap).
29 finished all of K ≤ 5; 16 finished K = 4 and ran out of time in K = 5, 2 ran out in K = 4
(11-08, 12-06) and one in K = 3 (11-29). No proved par was beaten. One likely par was: **12-01, stored
11/10, has a win at 9/9** (5 launches, found in 55 s, and it replays through `reconstruct`); the
best person had 13/7. It is a reading only, since a live day's par never changes. On the days
people beat the par (11-08, 11-17, 11-21, 11-29, 12-04, 12-11 and others), no plan of the launches
the pass finished reaches their line, so their lines need more launches than that.

## Next, if it goes further

- **A stronger bound.** Neutral systems never move and their garrisons only grow, so reaching a
  rival through neutrals means beating each garrison on the way; counting the ships that needs
  against the ships you can have by turn T would close part of the 4-turn gap between the floor
  and the best line. It must use the best-case combat ratio to stay sound.
- **A relay as one decision.** Built (`--relays`, "Human lines"); it shortens lines but widens
  layers, and on the puzzles measured a layer passed a million boards by K = 4 either way. The
  launch bound and packed boards ("Faster passes") were measured without it; rerun the relay
  measurement with them.
- **A bound for the full search.** The launch bound needs a launch limit, so a proof still prunes
  by the floor alone and finishes only within about two turns of it.
- **Cheaper openings.** Successive halving (0.5 s each, then 2 s for the best third, then the
  wide beam for the best 100): on 10-30, 852 of 2,296 openings never won at all.
- **Deterministic budgets.** The beam and the opening finishes are limited by time, so a slower
  machine gets a different answer (11-01); a node budget would not.
- **Cost.** Anything with knower as a rival wants its own time budget.

## A gap this exposes in `verify_scores`

`tools/verify_scores.py` checks that a log replays consistently. It does not
check that the dice came from the seed, or that the bots' orders are what those
bots would play. Rechecked on 2026-10-07, after `replay.reseed`, on a 12-node
3-player map against heuristics: **both halves are still open.** The dice half
was closed on 2026-10-08 for keyed turns (the last paragraph of this section).

- **Dice.** A lucky line, which carries hand-picked rolls in 19 of its 20
  fighting turns, verifies.
- **Bot orders.** An honest line with 2 rival orders deleted from its last 10
  turns still wins on the same turn (36 lost instead of 34) and verifies.

**What `replay.reseed` makes possible, and what it doesn't.** Every live turn
now starts from `Random(f"{seed}:turn:{turn}")`. The bots draw first, then
combat draws its dice back to back. So a genuine turn's dice are an unbroken
run of `random()` values from that stream, starting after however many 32-bit
words the bots used. A prototype that scans the first 4096 words for that run
found it on 27 of 27 fighting turns of an honest line, 1 of 20 of the lucky
line, and 0 of 6 of a board log from before the change. It has three limits:

- **Where the run starts isn't known.** The bots' draws come first, and the
  verifier would have to re-run the bots to count them, which the board rules
  out ("bots are free to move"). Accepting any start leaves a cheater a few
  thousand starting points to fish among per turn.
- **It says nothing about bot orders.** The doctored line above passes it,
  27 of 27, because its recorded dice are unchanged.
- **It only applies to games played after `replay.reseed`.** A log does not
  say which rule it was played under, so the verifier would need a marker.

Rolling combat from a stream of its own removes the first limit, and was built
on 2026-10-08 (`docs/design/core.md`, "Two streams"). Each fight's dice are
derived inside `end_turn` from the board alone, and every turn since carries a
`keyed` marker, so a keyed turn's dice can be rolled again from its recorded
orders and compared, with nothing to fish among. `pbp.verify_turn` does this for
a shared match's live turn, and `tools/verify_scores.py` does it for every keyed
turn behind a posted score (`_DiceAudit`, a `mismatch` on the first that
differs). On a 12-node 3-player map, seed 5, a lucky line (20 fighting turns)
was caught at turn 7, and an honest line passed all 87 of its turns. The second
limit held for a log with every `keyed` marker stripped, which reads as one
from before the change, until a cutover on when it was posted closed it
(2026-12-15: posted from 2026-11-01 on, an unkeyed fighting turn is a
`mismatch`). The bot-orders half stays open by design. Also recorded
in `docs/design/leaderboard.md`, "Checked scores".
