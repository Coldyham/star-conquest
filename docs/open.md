# Open work

Work proposed or measured but neither shipped nor rejected, and decisions left
to the author. Grep it like [`sections.md`](sections.md): each line starts with
the design file that holds the detail and ends with its section. When an item
ships or is dropped, delete its line here (and add it to
[`decided-against.md`](decided-against.md) if it lost).

## Decisions left to the author
- bot-api.md · Who builds a compiled bot, and whether any bot may be slow (the baseline roster is `ladder.md`'s). *Open questions.*
- campaign.md · Whether the week's symmetric share stays within the aim of 20% to 50% (47% expected after layouts became one family, at the top): recount a few weeks; if it passes half, lower `SYMMETRIC_CHANCE`, or stop counting the campaign's own deals toward a family's plays (42% measured). *A config's layouts are one family.*
- campaign-moves.md · The daily allowance's rate: 3 or 4 a day on a 12-node field (`FIELD_PER_MOVE`). The 7 and 14 Dec weeks were 4; 21 Dec is dealt at 3 to try both; pick after more playtesting, judged by how often players run out mid-week (5 is the step up). Also whether a home claim should start the bank, and whether a retake outside the grace should cost less. *A daily allowance of moves (built)*, "Left to decide".
- campaign-moves.md · Whether the warp is the way back it was meant to be: count warps used, by whom, and whether leaders spend theirs to snipe; if so, limit it to a player holding no field node, or to an empty node. *A weekly warp*, "Left to decide".
- campaign.md · Friends' campaigns (a stored group, the id on the home claim's score, one home per week across all campaigns): whether and when to build them; what the in-game status says about which campaign a player is in. *Parallel campaigns, friends' campaigns and the week's best.*

## Proposed, not built
- html-frontend.md · Startup on a real phone over a real network, which the spike and the cutover could not measure; retiring `tools/parity_next.py`/`parity_sheet.py` once the pygame baseline is no longer needed; aborting a long bot turn (terminate the worker, rebuild from the log); actuary's wall-clock look budget making its strength depend on the device. *The cutover (phase 8)*, *The Pyodide spike (phase 0)*.
- training.md · Drill stages and a tutorial stage each for rusherplus, evolved and knower; choosing the hint's advisor. *Proposed, not built.*
- gauntlet.md · Boons in a run, parked (`graphical-gauntlet-maker.md`); if lives prove enough they move to `decided-against.md`. The seeded run graph is built, as generated gauntlets with shapes (`gauntlet-gen.md`). *The gauntlet: proposed, not built.*
- gauntlet-gen.md · The generated-gauntlet web build is untimed on a phone, and a shaped (cross-stitch) link most of all: time one before relying on the form's Shape there. *In the game*, *Shapes*.
- bots.md · duelist (the simultaneous move as a matrix game), riposte (the counter-punch). *New bot families (proposed 2026-10-05).*
- leaderboard.md · A full board snapshot per turn: set aside, not ruled out. *Checked scores.*
- daily.md · Stars on a puzzle once its day ends: tiers from par frozen in `puzzle_stars`, the par public after the day, a star column on the past day's standings; what a day whose par rests on no finished pass is graded against; daily maps wait for the bot-tier check on daily maps alone. *Stars after the day.*
- daily.md · First tries: the game counts local attempts at a day's key and stamps the count on the score, and the board marks first-try wins. Also: offering `lane_turns` on the board's gauntlet form. *On the board*, *Ship speed follows the map*.
- other-games.md · Racing the record holder's ghost: their systems-held curve beside yours. *Racing the record holder's ghost.*
- other-games.md · Puzzles from real positions as hand-drawn maps; fleets in flight are not representable. *Puzzles from real positions.*
- other-games.md · Play-by-post chat, rematch, tournaments and groups. *Play-by-post: chat, rematch, tournaments, groups.*
- other-games.md · A map gallery of hand-drawn maps with plays, records and likes. *A map gallery.*
- other-games.md · Bonus regions (Risk continents), hand-drawn maps first. *Bonus regions.*
- other-games.md · Win conditions besides conquest: a turn limit with points, capitals, king of the hill. *Win conditions other than total conquest.*
- other-games.md · Terrain: fortress systems, nebula lanes, impassable fields, wormholes. *Terrain.*
- other-games.md · An invest order to speed a system's production (a new `Order` kind). *An invest order.*
- other-games.md · Teams and co-op against bots. *Teams and co-op.*
- other-games.md · Per-seat handicaps, never an `AiParams` field. *Per-seat handicaps.*
- other-games.md · Drafted starting positions. *Drafted starting positions.*

## Bot research
- ladder.md · The slow cell (24 nodes, 3 ly/turn) predates actuary; `tests.sim` has no ship-speed flag to re-run it. *Re-running it.*
- council.md · The bounce: a bait lost when a later turn sends its cover elsewhere (10 of 114); checking the bite more than one turn ahead; a version for Search. *The bounce*, *What is left.*
- knower.md · Bait openings at Search (a wall between two rivals emptied): a lean on screening seeds; confirm on fresh seeds and read at Council. *Baiting in a free-for-all.*
- knower.md · Not built: the remnant strike, and a person's launch folded in as uncertain. *Pile-ups under the garrison-fights-last rule.*
- council.md · Closing the middle-game gap to people on the posted maps. *Against the posted maps and the people who posted them.*
- council.md · Whether Council's thinner strikes below 0.10 jitter, since the swing floor went, cost it against people: it now loses all six recorded traps (was four), while beating its floored self 56%. *Built, measured, dropped* (the traps); jitter-floor.md, *knower, two ways*.
- jitter-floor.md · Whether knower Search is worse without its swing floor at four seats, jitter 0: 45% against its floored self on 75 seeds (z -1.57), within chance of level. *Three and four seats*.
- hunter.md · Where Hunt does not win (knower at Search); why the field costs on slow boards with the look-ahead; hunter's knobs not re-swept on the field. *Open.*
- field.md · A capture's income discounted by the balance: level with the shipped field at 60 seeds. *Built, measured, dropped.*
- marshal-pricing.md · A higher `RELIEF_IN_FLIGHT` weight against people, and council/knower's `_blind` model of a person. *A fleet landing next door is relief too.*
- marshal-pricing.md · Porting `_evacuate`'s defensive fixes to thinker and knower (unmeasured). *Two doomed neighbours, and what a retreat is worth.*
- marshal-joint.md · The guard at 0.45 under the 0.85 pour floor; D at defender advantage 1.5 (its one losing cell); a pour floor shaped by lane length. *Screening against the roster.*
- marshal-cma.md · A second CMA run from what shipped (it had not converged; `DEFEND_PAD` below 0, `OVERWHELM` and both pads on their bounds); free-for-alls and defender-advantage cells in training. *What this says about tuning marshal.*
- win-turns.md · marshal: the land-grab relay, a counter-punch the turn after a garrison leaves, three-seat stalls; `FEED` 20 if the roster moves; the full ladder not re-run. *What is left*, *A second round, nothing shipped.*
- actuary.md · Variance-seeking while behind on both income and ships (unmeasured). *Behind on income, ahead on ships.*
- learner.md · Whether the failed gate is a power problem, and a strike curve that tells the bots apart. *The gate.*
- learning.md · Improving Learning's memory against people (it stays; dropping it is decided against). A win rate still waits on lost games (`game_logs`, *Share replays*); positions are measured by `tools/learning_humans.py`. *Memory off: the prior alone*, *The posted games against Learning.*
- learning.md · Three arms left from the posted games: the pressed row, the stake of a system actuary empties, and measuring against people's lost games (take-backs are now in the log, `"rewound"`). *What to try next.*
- learning.md · Whether to ship the pooled multiplier (`LEARN_POOLED`, built, off): level with stock Learning against the roster (leans better against Field and marshal, worse against knower Off, none past z 2), as good as the binned memory at predicting people and better early. The author's call. *Arms 1 and 2, built and measured.*
- learner.md · Whether the Playstyle panel should drop or mark turns played after a take-back (it reads them as chosen; they move it little). *Take-back turns, and a second player.*
- learning.md · The counter-strike's people-profile question: people sit far from the prior on emptying frontiers. *The counter-strike.*
- daily.md · `puzzle_par.py --refresh` still rewrites a par whose day has started; the author ruled (2026-12-04) that a stored par does not change once live, so it should refuse. *The puzzle's par*.
- par.md · `par_exhaustive --relays` (a forwarding rule as one launch): built, not settled; every pass past K = 3 outgrew even a 1M frontier before the launch bound, so whether it now reaches an exact K further is unmeasured. *Human lines*, *Faster passes*.
- par.md · A stronger bound (ships needed through neutrals), a bound for the full search (the launch bound needs a launch limit), successive halving for openings, node budgets instead of time, a time budget for knower rivals. *Next, if it goes further.*
