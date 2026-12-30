# Decided against

Every idea built or proposed and then dropped. Grep this page for the
constant, function or idea you are about to touch; don't read it whole.
**Each entry starts with the design file that records it and ends with the
section** (in italics), so a grep hit is enough to know where to read. "Null"
means indistinguishable from the baseline. Ideas measured but neither shipped
nor rejected are in [`open.md`](open.md); the file index is
[`README.md`](README.md).

## setup-families.md
- setup-families.md · Folding opponents into one setup, and a By ruleset view: the existing views stay as they are; opponents are a light edit in the family tree. *Decided against.*
- setup-families.md · A 2-D map of every setup (MDS, t-SNE), and clustering: points and membership move with every new config. A family id on `Settings`: moves every challenge key. Storing the exact median lane per game: a column, and blank until the job runs. *Decided against.*
- setup-families.md · Stamping the config a setup was opened from on the score (`scores.from_config`): the parent is already derived, and a stamp is one more legacy case to read. *Decided against.*

## knower.md
- knower.md · Pricing three-way pile-ups with the oracle (attack side, 2026-08-05, one-turn knower, the old pile-up rule where the garrison queued by size): a wash, possibly worse. Predates the garrison-fights-last rule (2026-09-10). Re-measured under it (2026-10-21, `tools/pileup_bench.py`, two posted 4- and 5-seat configs, rivals all exactly predicted or two by stand-ins): folding rival arrivals in defence and overpaying for a third seat's same-turn strike are both null at Predict (4,000 pairs), Search and Council (about 340 each). *Built, measured, removed*; *Pile-ups under the garrison-fights-last rule*.
- knower.md · Striking perishable (vacating) targets first: no change. *Built, measured, removed.*
- knower.md · Branching every ply of the search, cut per opening: replaced by root-only branching, which is even at a quarter of the cost. *The depth search.*
- knower.md · Rolling every line on until its fleets land: lost head-to-head. *The depth search.*
- knower.md · The all-in and push-for-depth postures inside the search width: stopped paying once real rushers were candidates. *Borrowed candidates.*
- knower.md · Any fixed search depth: replaced by longest lane + 5. Depth past 5 was noise. *How far to look.*
- knower.md · Borrowing evolved (or actuary) at Search as well as Council: a new development goes on the top stop only, unless it is an all-round fix. *evolved as a borrowed candidate (2026-10-19).*
- knower.md · Modelling a person with marshal or actuary (Planned) instead of `_blind`: worse forecasts (Brier +0.021, +0.025). Assuming a person holds (`GUESS_HUMAN`, built, removed): worse against bots flagged as people (z -3.33), a test that favours the guess. *Seats it cannot run.*

## council.md
- council.md · Synchronised strike openings: a gain that did not replicate on fresh seeds. Staggered strikes, decoys, double strikes: null or worse. *Built, measured, dropped.*
- council.md · Melee guard, denial weighting, relative melee scoring: null or worse in three-player games. *Built, measured, dropped.*
- council.md · Predicting a knower rival with its real Search: null at double the cost. More openings (all postures, Greedy actuary, a hold): null. *Built, measured, dropped.*
- council.md · Hybrids (−4.9 points) and dice shopping against the real keyed dice (−8.7). *Built, measured, dropped.*
- council.md · NTBEA tuning, root crossover, successive halving: null on confirmation. *Built, measured, dropped.*
- council.md · Retraining the judge on council's own games, search values, a deeper look-ahead or 13 more features: none picks better on the ranking test. *Built, measured, dropped.*
- council.md · A doomed garrison leaving whole (`_flee`) on Council: null against bots (50.8%, ships lost -0.39), 47.1% (z -1.2) on the posted maps. Shipped on Search only. *A doomed garrison leaves whole* (knower.md).
- council.md · Offering the picked opening again with the systems its rollout lost held (`_cover`): null against the weak bots, marshal, knower:2 (a z +1.7 lean that did not replicate) and the 153 posted maps. Ranking down lines that lose a system they stripped (`LOSS_PENALTY` 0.03, 0.10): halves the lost empties and loses to the old council 37.6% and 25.2% on the posted maps. Council foresees 48 of 54 such losses; they are trades. *Stripped frontiers are trades, not mistakes.*
- council.md · `FAST_CLOSE` gated on the judge alone (0.95), not a 3:1 income lead: 1.3 turns slower before 3:1 against the weak bots, 24 puzzles worse against 7. *Playing for the soonest win.*
- council.md · Baiting a frontier system a neighbour covers sooner than any rival reaches (emptied, a half or a third thinned, one or every one): never picked on the stored puzzles, 0-2% on symmetric core, wheel and hub; forced, 1.6-4.9 turns slower (z +2.4 to +3.7). *Baiting a covered frontier.*
- council.md · The bounce forced (every verified bait played, not left to the rollout): +1.29 turns (z +4.4) over 418 games. Its strict build (only the sent ships counted, the full round trip, fed systems skipped): right when played but in 27 of 800 games. *The bounce.*
- council.md · actuary at Hunt in Field's place, as the actuary Council borrows: +6.8 (z +3.86), but three to nine times a decide, far past the browser's search guard. Too slow. *actuary at Hunt in Field's place.*
- council.md · Hunt without its look-ahead in Field's place, as the actuary Council borrows: +2.6 (z +1.49), two cells negative, at no cost; a lean, not adopted (plain Hunt and Field are near-equal). *actuary at Hunt in Field's place.*
- council.md · heuristic at reserve 0 (floor and fraction 0) as a borrowed candidate: beside the stock heuristic, picked more than it (4-6.5% of contested decisions against 2-4%) and -3.2 turns (z -3.5) against marshal, under a turn against heuristic, rusherplus, thinker and evolved, wins level, at 4-15% more a decide; in its place, level and free (+1.2 turns, z +1.6, against evolved). Too dear beside, negligible instead. One seed block. *heuristic at reserve 0 as a borrowed candidate.*

## marshal.md
- marshal.md · Baiting a rival into a relievable system, and the offensive half of "stand aside": needs a model of rivals, which is knower's territory. *What the measurements deleted.*
- marshal.md · Chokepoint value (betweenness): loses at every weight. Pocket-sealing: a constant offset. *What the measurements deleted.*
- marshal.md · `FRONTIER_GUARD = 0` (ablated alone): wrong, because of its interaction with Phase 3b. *What the measurements deleted.*
- marshal.md · Reinforceability-scaled guards: 46%. Splitting a breakthrough's surplus: null. Dropping the guard against a neighbour our fleets take this turn: 48.4-49.5%, since a capture is often retaken and the guard is what holds it. *More ideas measured and deleted.*
- marshal.md · A flat garrison floor (`RESERVE_FLOOR` 1 or 2): catastrophic. Opening the wedge gate at 3 players: a wash. Raising `RIVAL_WEDGE`: on its plateau. Propagating threat through neutral buffers: 26.7% in slow cells. *The 2026-09 tuning sweep.*
- marshal.md · `ENEMY_NEAR`/`ENEMY_FAR`/`NEAR_PAD` and the distance ramp: removed later (see *Garrisons run away*).
- marshal.md · In four- and five-seat free-for-alls (2026-10-21, `tools/mp_tactics.py`): a richness bonus on the leader's targets (pooled -0.1 / -0.3) or the weak rival's (-0.9 / -1.3, worse in every group); the guard scaled by each rival's standing (0.5-1.5: -2.1, z -2.3; weak rivals only: level); a blind bait, a wall between two rivals left half or wholly unguarded (-0.6 / -0.8). None leans better; the bonuses change under 2% of orders. *Multiplayer tactics: four quick checks*.

## marshal-pricing.md (marshal)
- marshal-pricing.md · Repricing a contested neutral against the rival's survivor: worse in duels, because the price is a gate. *Racing a third player.*
- marshal-pricing.md · Arriving after a rival breaks a neutral (the remnant tactic): null by game rate, and worse at high advantage. Re-scored seed by seed it is z +3.93 in duels against marshal and +1.72 against knower, but leans worse (z -1.94) in three-player games with knower, so it ships only while two players are alive. Distinguishing same-turn blocs, or dropping them: a wash. *Racing a third player.*
- marshal-pricing.md · Dropping the advantage half of the attack edge as well as the jitter half: 8.6% at advantage 1.5. *Garrisons run away.*
- marshal-pricing.md · A bonus for enemy-held targets, or rushing the enemy outright: null, and the strong form is worse. *Rushing the enemy.*
- marshal-pricing.md · Repricing 0-ship neutrals: null. *A 0-ship neutral.*
- marshal-pricing.md · Holding a doomed garrison to sacrifice and retake: null. *Holding a doomed system.*
- marshal-pricing.md · The four null tactics combined, or with `COMMIT_SURPLUS` off: still null; the masking theory is false. *Re-tuned for production-before-combat.*

## marshal-flow.md (marshal)
- marshal-flow.md · Gating Phase 3b re-flooding of rival targets at every lane length: regressed at high advantage. Kept for lanes of 5+ turns only. *Phase 3b re-flooding.*
- marshal-flow.md · Concentrating on one hammer stack (spearhead): 23-42%. `DEEP_RELIEF`: inert. *The empty interior is the retreat.*
- marshal-flow.md · `DENY_SWAP` on Phase 3's priced strike: a disaster. Shipped on the surplus only. *Denying the swap.*
- marshal-flow.md · Evacuating at the last moment (`EVAC_AT`): did not replicate. *When a doomed garrison leaves.*
- marshal-flow.md · A hold test on captures: worse the harder it bites. `FEED_LOCAL` and `FEED_MAX_TURNS = 3`, at `FEED` 1.0: deleted. Three turns pays at `FEED` 2-3 (see `marshal-joint.md`, *Screening against the roster*). *What the board's human wins say.*
- marshal-flow.md · A follow-up timed to hold a capture before the counter (`HOLD_FOLLOW`, kept off behind its flag): a faint lean seed by seed (z +1.36 on fresh seeds across marshal, knower and actuary) that no sample establishes. Freeing a guard when a stand-in on a no-slower lane backfills it (`BACKFILL`): null against marshal, worse against knower (z -2.37). *Holding a capture before the counter.*
- marshal-flow.md · `CORNERED_EDGE` (full attack edge on a garrison with nowhere to run): 49.2%, null. `REFILL_SOURCE` (top up a struck-from source from its neighbours): 45.3%, reproduced worse; from rear systems only, 49.2%, null. `TRICKLE_GATE` (the "no lone trickles" candidate: pour on a rival target only with a same-turn wave): 50.9%, then exactly 50.0% on 300 fresh seeds including 3 ly/turn. All deleted. *See `seat-play.md`, "What was built from these games".*

## marshal-joint.md (marshal)
- marshal-joint.md · The guard split into a strike floor of 0 and a pour floor of 0.55: +6.0 against stock marshal on fresh seeds, level against knower, -6.2 (z -8.5) against actuary. A best response to stock marshal's stalemates, not a better bot. Not shipped. *Against the roster, the optimum moves*.
- marshal-joint.md · Feeding before the pour (Phase 3b stops at `FEED`'s own level, read raw, on boards `FEED` runs on): -1.4 points (z -4.7) against marshal, up to -5 on short lanes. The shipped order, pour then feed, stays. *One guard, two floors*.
- marshal-joint.md · A higher pour floor on its own (0.75, 1.0) at the shipped guard against marshal: null to worse. A lower floor for relief alone: null; for the front top-ups alone: +0.7. *Screening against the roster*. Against the roster 0.85 adds: +1.65 weighted in the factorial, +0.85 at D. *Screening against the roster*.
- marshal-joint.md · The guard moved as one number, up or down (0.40-1.0, every floor): it trades actuary against marshal and knower (1.0: +4.3 against actuary, -8.1 against marshal, -5.8 against knower), so no level survives the weighted screen. A strike floor above the pour (0.85 / 0.55): -7.6 against marshal. A long-lane guard weight (0.5, 1.5): worse. `RELIEF_AWARE` 0.35 (-3.0 against actuary) or 1.0 (-3.2 against marshal). `FEED_FRONT` off at `FEED` 3: -3.4. *Screening against the roster*.

## marshal-cma.md (marshal)
- marshal-cma.md · The first CMA candidate whole (run m1's mean, twelve constants): +4.7 weighted (z +10.7) but level against knower (+0.6), its two halves of the seeds +2.5 / -1.4, so it failed the pre-registered rule. *The first candidate fails on knower*.
- marshal-cma.md · From that candidate: `NEUTRAL_PAD` 0 (-0.53, z -2.0), `POUR_GUARD` 1.16 (+1.7 against actuary, -1.15 against knower), and `DENY_SWAP` 0.83 (inert: 6,952 of 7,200 games unchanged). Put back to stock in what shipped. *The ablation*.

## win-turns.md (marshal)
- win-turns.md · The guard at 0 (ends the most stalemates against weak bots, -8.2 against actuary). A guard scaled down by a lead in ships (`LEAD_GUARD`): worse against knower and actuary. No guard past 75% or 90% of the income: slightly slower. Half or three quarters of the target's guard released: worse but against actuary. The pour floor sparing the target too: no gain. *What else was tried*.
- win-turns.md · Relief from a rival system bordering one of ours at least its size, discounted: -5.1 against actuary at 0. A neutral-only front feeding a short rival front: fewer wins, -2.6 against marshal. No neutral targets past a lead: a ships-lost tie-break only, and can strand the last strike. *What else was tried.*
- win-turns.md · On top of `SPARE_TARGET`: the neutral price at the worst-roll edge, `RELIEF_AWARE` 0.35, `RELIEF_IN_FLIGHT` 0.25, `FRONTIER_GUARD` 0.45, `POUR_GUARD` 0.55, `FEED` off, `HOLD_FOLLOW` 0.5: null or worse. *What else was tried.*
- win-turns.md · A relay from a neutral-only front to a neighbour's unstruck capture (four forms): up to 52.7% on the screen, 50.5% on fresh seeds. *A second round, nothing shipped*.
- win-turns.md · A rival attack margin above the advantage alone (x1.1, x1.2): gains against heuristic, which stands, and loses against thinker, which flees. On 1-turn strikes only, or on a garrison with nowhere to flee: null. *A second round, nothing shipped.*
- win-turns.md · `FEED` below 3 (39.8% at 1). `FEED` 20: 55.0% on fresh seeds but -1.1 / +1.0 / -1.5 against marshal, knower and actuary, for 1.5% of turns. Phase 4 by travel turns, relief pricing dropped on empty targets, a neutral priced through a rival landing with us, targets by richness per ship, and twelve constants: null or worse. *A second round, nothing shipped.*

## actuary.md
- actuary.md · Pricing a fight's survivors at the worst roll as well as its verdict: refused every capture at jitter 0.3 (0 of 40 against marshal). *What the measurements changed.*
- actuary.md · Pricing threats at the worst roll: hoarded garrisons; worse in both cells measured. *What the measurements changed.*
- actuary.md · Shipping it as a knower `EXTERNAL_CANDIDATES` entry: not done (cost on every Search root), not rejected; its effect, measured since, is +13.4 points head to head at Search. *As one of knower's borrowed candidates*; [`design/knower.md`](design/knower.md), *evolved as a borrowed candidate (2026-10-19)*.
- actuary.md · Rules about contested neutrals (land after a rival racing for one, veto an unholdable capture and guard beside it, veto a capture that does not repay before the earliest possible arrival): worse than Greedy in every cell. *The first attempt.*
- actuary.md · A planned opening reaching 2 turns past the halfway line: worse at every size. *The clock is about twice the earliest strike.*
- actuary.md · The planned opening in front of marshal: worse in every cell. *In front of marshal it costs.*
- actuary.md · Handing the opening over 2 or 3 lanes from a rival: fixes small maps, gives back the 40-80 node gain. A side floor of 9-16: costs a little at 24-80 nodes. *A side too small to plan.*
- actuary.md · Trying several `aux` values per map in the bot column and keeping the best: mostly picks the luckier dice (one board ranges 13-165 turns on dice alone); fix the bot instead. *A side too small to plan.*
- actuary.md · `RISK_WEIGHT` 0.3 / 1.0, `MIN_GAIN` 0.5, `FRONT_DECAY` 0.25, `TAIL_TURNS` 14, `REINFORCE_WEIGHT` 0: all worse pooled against marshal. *The 2026-10 sweep.*
- actuary.md · `SELF_RELIEF` 1.0 (all our neighbouring garrisons counted as relief in the risk term): 44.6%, reproduced worse, and again on fresh seeds. Shipped instead as the lane-aware `SELF_RELIEF_REACTS` at 0.8 (2026-10-13). *A front stack pins the whole side.*
- actuary.md · `SELF_RELIEF_SHARED` (a neighbour that only the threatening stacks can pin counted at 1.0, the rest at 0.8, 0.5 or 0; also neighbours on the front only): null to worse against actuary and marshal (best +0.4 points, z +1.13; worst -2.6, z -5.15). *Relief only the same stack can pin.*
- actuary.md · Netting same-turn crossing transfers between our own systems (`NET_CROSSINGS`): 48.7%, seed pairs z -1.64. Deleted. *Crossing transfers.*
- actuary.md · Pricing a neutral capture below the worst roll (`NEUTRAL_SWING` 1.10 / 1.15): reproduced worse at 1.10 (seed pairs z -2.10), null at 1.15. Deleted. *Neutrals at less than the worst roll.*
- actuary.md · Pricing strikes at the nominal roll and dropping the risk weight while behind on income but ahead on ships: not built, since a real lead on a short clock arises 4 times in 84 games (2 across the posted human games) and a real lead is already converted 87% of the time. Variance-seeking while behind on both: unmeasured. *Behind on income, ahead on ships.*
- actuary.md · `MIN_GAIN` 0 with `FRONT_DECAY` 0.75 or 0.85: no better than `MIN_GAIN` 0 alone. `HORIZON_MAX` 8: inert outside the slow cell, null in it. *The 2026-10 sweep.*

## hunter.md
- hunter.md · A counter-punch on systems actuary is about to empty: predicted at precision 0.32, recall 0.28. Not built. *Built, measured, removed.*
- hunter.md · Learning each rival's strike threshold (`EDGE_SWING` 1.0 / 1.1): within noise against four bots. *Built, measured, removed.*
- hunter.md · A strike this turn decided on our start-of-turn garrisons: null to -2.8 against three bots. Deleted. *Built, measured, removed.*
- hunter.md · A stalemate breaker (nominal-roll strikes once the board banks enough income) and an endgame closer: deadlocks became chases; -0.2 to +0.5. Deleted. *Built, measured, removed.*
- hunter.md · Gathering on every board: -3.2 pooled; shipped on median lanes of 2 or less. *Gathering on fast boards.*
- hunter.md · The nominal-roll strike on every board: 7:6 -7 to -13; shipped on median lanes of 6 or more. *Softer strikes on slow boards.*
- hunter.md · A one-turn look for edge risk: 39.6%. *Edge risk.*
- hunter.md · actuary's pull as it is (half field, half front on 5-turn lanes and up): null pooled, 7:6 -7.0 and 24:3 -8.5 with the look-ahead on; the field everywhere -1.9, 24:3 -17.0. Shipped with the front alone on slow boards. *The field, by lane length.*
- hunter.md · The field's slow-board line at 4-turn lanes: -1.0 against 5 (18:6 -4.5). *The field, by lane length.*
- hunter.md · The planned opening, kept beside the field: -3.8 on 24:12 and 40:6 (z -1.13); retired as in actuary. *The field, by lane length.*
- hunter.md · Three-ply rollouts (half the work, so the look-ahead reaches 80-system boards): null at 40:6, every seed unchanged at 80:6 for about 7x the time. *Look-ahead.*
- hunter.md · Small sends (1, or 1-3 ships) as more candidate amounts, for a later pass to top a lane up: -0.4 and -0.2 pooled (z -0.29 / -0.16), 23% and 49% slower. Deleted. *Built, measured, removed.*
- hunter.md · A look-ahead stopped by the wall clock: up to 0.99 s a decide with the guard live, and play that depends on the machine; bounded by work instead. *Look-ahead.*

## learner.md
- learner.md · Thinning a rival's source by its expected launch (Trust): 44% against actuary, worse than Raise; a source sends nearly all or nothing, so an expected value is the wrong thing to deduct. *Trusting a prediction.*
- learner.md · Trusting confident calls (p 0.5+) against a rival once 70% have come true (Sure): indistinguishable from Raise; the gate stays shut against actuary and opening it against marshal buys nothing. *Trusting a prediction.*
- learner.md · Splitting a strike into "does this source strike at all" and "which target": behind the per-target curve on strike chance in all 8 cell-runs, its prior too; did not separate the bots. Deleted. *Sizing a strike to its target, and splitting the strike from the target.*
- learner.md · A fixed people prior (the roster prior times the person's median multiplier, 1.25), or the pooled multiplier started there: worse than the prior for both players, and no better than starting at 1. *Again, on 989 games and two players.*

## learning.md
- learning.md · Raise (each predicted strike added as a fleet), with or without keeping only the strikes we could not answer after seeing them: level with actuary; a prediction that can only add threat only adds caution. Its file was deleted when the model joined actuary. *What was measured, and what failed first.*
- learning.md · Scaling actuary's risk by `predict`'s call at today's garrison (flat K, 1-64): better against marshal, worse against knower Off and actuary; relaxing thins the garrison the call was made at. A per-rival calibration correction points the wrong way (knower's low calls strike less than predicted). *What was measured, and what failed first.*
- learning.md · A rival garrison next door counted at its chance-weighted share (n x min(1, `LEARN_REACH` x p)), Learning as first built: replaced by pricing a whole strike at its chance, better against marshal (z +2.26). *Strike and no-strike priced apart.*
- learning.md · Evacuation in the price of a capture (a doomed rival garrison leaves at its learned rate, so the strike kills fewer and the evacuees threaten the capture): worse than Learning against marshal (z -4.2), knower Off (z -2.3) and Planned (z -3.0). Conditioned on a doomed garrison, it can only make strikes worth less, never cheaper. *Evacuation in the price of a capture.*
- learning.md · Learning's memory of each rival, as against the prior curve alone: never better (9,600 paired games), worse against Planned (z -2.29). The flag is removed and the memory still ships. Dropping it (and with it the oracle claim): decided against; the memory is to be improved against people instead. *Memory off: the prior alone.*
- learning.md · In Learning's risk: a rival garrison's learned guard kept home (z -2.08 against marshal), a strike all-in or sized at the prior's split (-2.20, and -2.96 against Planned), a rival's garrisons next door striking together (-2.50), `PRIOR_WEIGHT` 1 (null), and pressed with guard, with guard and size, and with guard and joint (all worse). The pressed row alone leans better, but not significantly. *Five more arms, and three combinations.*
- learning.md · The counter-strike: a reserve next to a rival valued by that rival's learned empty rate. It failed confirmation on fresh seeds and did no better than the prior rate against the roster. Against people it is untested. *The counter-strike.*
- learning.md · A source's chance compounded over its exposure, 1 - prod(1 - curve), in place of the `LEARN_REACH` clip (arm 1, 2026-12-14): worse against marshal (z -2.55, with pooled -2.69); a near source reads as a small chance, so Learning thins where the counter-punch lands. *Arms 1 and 2, built and measured.*
- learning.md · Income made convex in a system's richness (`RICH_EXP` 0.5 / 1 / 2, income scaled by (income / board mean) to that power): worse than stock Learning against marshal at every exponent (-3.0 / -3.3 / -10.9 points), in the rich-home cells too. *Arm 4, built and measured.*

## convoy.md
- convoy.md · Keeping the guard against the struck neighbour unless the lane is one turn: 23-37% against waiving it, more timeouts. *What the measurements changed.*
- convoy.md · `STRIKE_PAD` 1.5 and 2.0: worse, 2.0 catastrophic. A doomed garrison staying to fight: 38%. *What the measurements changed.*
- convoy.md · Filling short frontier guards from the interior, staging ships at the last system before the target, spending existing ships before future hulls: all null, deleted. *What the measurements changed.*
- convoy.md · Defence at the nominal roll: a lean (54.8%, z ~1.5), not adopted; worth re-running. *What the measurements changed.*
- convoy.md · Shipping convoy as a roster bot: between thinker and marshal, distinct only in the opening. Removed from `models/`; the code is at commit `7153065`. *Built, measured, not shipped* (the file's opening paragraph).
- convoy.md · Borrowing convoy's opening for another bot, as surveyor's was for actuary: 32-45% in front of marshal, 47% pooled against actuary's Planned opening. *Its opening in front of another bot.*

## evolved.md
- evolved.md · The first look-ahead, rivals modelled by evolved's own policy (7 arms), and a learned value: null; the self-model imagined 2-4x the attacks real rivals make. *Decided against.*
- evolved.md · Full-genome retrains, the head trained longer (-2.15), more expansion, relief retuned: level or worse; the linear policy is at its ceiling for its inputs. *Decided against.*
- evolved.md · Two-turn moves (`stage`, `converge`), defeat in detail / cutting / culmination / miai (-2.07), beyond defeat and honte (never confirmed), the opening as its own game (-1.28): removed. *Decided against.*
- evolved.md · Opponent learning from the board: no blind model predicts roster launches better than "the rival holds". *Decided against.*
- evolved.md · A deeper, wider look-ahead with no guard: -0.5 against actuary; dice averaged per plan: below expected dice. *Decided against.*
- evolved.md · Fewer own-to-own moves (-1.2 to -3.1) and pricing a third seat's fleet into the ask (-0.18), the two remedies the multi-seat diagnoses named. *Why multi-seat is short.*
- evolved.md · Retraining the move-kind biases with the look-ahead on (-0.92), and a separate multi-seat weight set (+0.67, null). *Decided against.*

## field.md (Field, once fulcrum)
- field.md · A refill of our source the turn after a dooming strike, bolted onto actuary: 45.5% against actuary. The same priced inside the ledger (a doomed rival garrison assumed to flee into our nearest source, weight 0.5): 46.8%. Full relief of any system a visible fleet would take, bolted onto marshal or actuary: null (51.3%, 51.0% against themselves). *Where a ledger's moves come from.*
- field.md · Two phase bots built round traps, full relief and worst-case floors: 3.6-21.1% against actuary and marshal. *Where a ledger's moves come from.*
- field.md · On actuary's ledger: the defence priced against the rival's whole reach (48.5-49.6%), a held system worth 10 or 40 turns of income, a rival's ships counted 1.5x, stacks valued as ships^1.1, `FRONT_BONUS` 1.0, `FRONT_DECAY` 0.9: null or worse. *Where a ledger's moves come from.*
- field.md · A pull scaled by the rival ships next door: +2.3 points paired on fresh seeds (z +1.44) and 0.08 from actuary in play, a re-tune rather than a new bot. A front's ships worth the bonus only up to 0.8 of the stack facing it (pinning): 39.6% against actuary. *Where a ledger's moves come from.*
- field.md · In the field: decay per turn rather than per median lane (8.4% against actuary at 3 ly/turn), a leave-one-out balance (-10.1 points), a transit cost on moves between our own systems (-31 and -46), `FRONT_BONUS` 0.75 (-1.4), a contest width of 0.35 (+2.2 against +5.6 at the same decay and reach) or 0.8 (-3.1 against -0.4). *The field, How it was tuned.*
- field.md · A field that weighs only the strongest rival at each system rather than every rival summed (identical in a duel): +1.3 points in a three-seat free-for-all (z +0.85). *Where Field stands.*
- field.md · The backyard floor (a system next to a neutral only we border pulls as a front) from the first turn: 43.7% against actuary, z -5.13. From contact: 48.5% against actuary and -2.9 against marshal (z -2.58), worst on the large and fast cells. From contact at half strength: 46.8%. Only while no system of ours carries risk: 49.4% and +1.4, nearly inert. Shipped instead once the front has settled (`BACKYARD_MATURE`). *Backyard neutrals.*
- field.md · Greedy's front instead of the field on slow lanes (median lane 5+ turns), or everywhere: -2.0 / +2.5 and -0.5 / +0.4 against marshal at stops 1 / 2, swinging by map. Half field, half front on every board: -9 at 24 nodes and 12 ly/turn. Shipped instead: half and half on slow lanes only. *Slow lanes: half the front.*

## bots.md (The roster)
- bots.md · Raw-count attack margins: the AI stops expanding. A defender-advantage ceiling of 2.0: hard stalemates. *Defender advantage and the AI.*
- bots.md · Capping the break-even edge to win back high-jitter results: that would reintroduce the bug. *Break-even margins.*
- bots.md · A shallower search for the offline bot column instead of a bigger budget: not reproducible. *Replaying a bot for the leaderboard.*
- bots.md · apprentice, an evaluator learned from data: evolved (CMA-ES-trained weights over priced moves) and Council's learned judge already cover it. *New bot families (proposed 2026-10-05).*
- bots.md · Leaving the replayed seat flagged human to match the Watch link: a handicap. Superseded by stored replays. *Replaying a bot for the leaderboard.*

## external-bots.md (the bot maker, non-Python bots)
- external-bots.md · A visual rule-based bot maker in the app: works, but tops out below thinker and serves almost nobody. Decided against for good; the branch need not be kept. *The in-app bot maker.*
- external-bots.md · A `simulate` callback or oracle parity for external bots: ruled out, and rival strategy names are masked. *Bots that aren't Python.*

## bot-families.md
- bot-families.md · Rewriting a stored `council` or `claudebot` seat to its family: moves every link's `challenge_key()`. Legacy names (`ai.LEGACY`) instead. *Decided against.*
- bot-families.md · hunter's own Greedy stop: nothing stored named it; Greedy is actuary's. marshal as a stop of thinker or knower: its code is its own. *Decided against.*
- bot-families.md · A bot-column row for every stop: one row per family at its top stop. Clamping a stored aux past the old top into the new top stop: 63 stored seats at 12 would have changed bot (`AUX_OVER`). *Decided against.*

## core.md
- core.md · A `models/` dispatcher bot for the random seat: breaks the oracle contract. Drawing the pick from `state.rng`: would shift the dice. *A seat left to the seed.*
- core.md · Dealing random seats from the loaded roster: re-deals every random map whenever a bot is added, and differs between builds. A roster fingerprint in the challenge key: splits the board on every new bot. *A seat left to the seed.*
- core.md · Changing what a random seat deals by: editing the one shipped pool (re-deals every random map); a stable-hash pick over a growing pool (re-deals a share); a pool-version field on `Settings` (moves every challenge key; a hand-typed seed deals from the menu's version); a versioned `random:2` name (leaks into the board's chips and `sc_bots`); the dealt names in the setup (every random map its own config). Superseded by append-only pools named by the seed's era. *A seat left to the seed.*
- core.md · Hashing only non-default fields for the challenge key: aliases old keys onto a different balance. Enumerating int/float `aux` subsets: unbounded. *Keys outlive the schema.*
- core.md · Challenge links in the address bar or `localStorage`: no. Locking a challenge's widgets: no. *Challenge links.*
- core.md · Re-timing fleets in flight under growth, linear growth, rescaling the baked `travel_turns`: all rejected. *Ship-speed growth.*
- core.md · Pooled lane battles and merging the survivors: produced wrong results and visible teleports. *In-lane battles.*
- core.md · Replaying by re-running the AI (format v1), re-running `decide` just to advance the rng, and snapshotting the Mersenne Twister state per turn: all rejected. Deriving the dice from `(seed, turn)` was rejected too, then built per fight on 2026-10-08 (the dice are still recorded). *Persistence, replay & history.*
- core.md · Reading star names from a data file at runtime: no, they are generated. *Star names.*

## shell.md
- shell.md · Shipping `.pyc` in the web archive (pygbag's packer drops them); importing modules lazily to start sooner (about 0.2 s natively, small beside the runtime). *The web build's download.*
- shell.md · Printing the "subtract the fleets" answer for contrast; the survivor curve (replaced by the jitter matrix); five swings per axis; runtime prose wrap on the menu: all rejected (a phone's scrolling panel does reflow it, since its height is free there). *Combat rules page.*
- shell.md · On phones: a "rotate your phone" prompt instead of a portrait layout; shrinking the desktop layout's fonts to fit; the setup menu drawn at device resolution (sharp, but ~25 ms a frame from measuring the scrolling panel; backed out); one whole CSS pixel per baseline pixel on every touch browser (a phone under its address bar got 320 units of height, and the menu panel narrower than the desktop's). *Phones: the compact layout.*
- shell.md · A "keep N / send N%" switch on each forwarding rule: "keep N" means "send the rest", so only one lane per system could use it; replaced by a hold per system and a share per lane. Showing the hold on each lane's label: crowded a split's source. Disabling + once the shares reach 100%: dead in the default state. *Forwarding rules.*
- shell.md · Rally tie-break by ships/turn toward the rally point drawing less: built, then replaced by an even split once rules could split. *Route mode.*
- shell.md · A side-panel list of every queued order and rule (capped, scrolled, a × per row): built and removed once the popup opened on edit too. *Send popup and spectating.*
- shell.md · Unrestricted (enemy-crossing) routes: unrepresentable. Two-stage pick-then-aim; "tap a pick to remove, anything else to aim"; a Chain/Rally button pair; rally claiming only systems nearer than a front; weighting the AI's flow by turns: all rejected. *Route mode.*
- shell.md · An upright phone folding Autoplay and Play behind "more" from the start (`hud.phone_folds`), beside the exits: removed 2026-11-20; only the exits fold up front, the rest by rank when out of room. *Phones: the compact layout.*
- shell.md · History's graphs open by default on a finished game: built, then closed by default (2026-11-20), as playtesting found them closed straight away nearly every time. *End-of-game graphs.*
- shell.md · Undo (U) on the win overlay, forking the decided game a turn back: built and dropped the same day (2026-11-20), as History opening with its graphs closed made History, back a turn and rewind short enough. *Ironman and the ships-lost readout.*
- settings / menu · "Pass 3" of the setup menu: exposing the fragile config (the production-weights dict, world-size ratios) and cosmetics. Decided against (2026-12-15): not worth it at this point; the Basic, Advanced and AI tabs cover what a player tunes. *(no design section; the menu is `setupmenu`, html-frontend.md, "The setup menu (phase 2)")*

## turnfilm.md (Turn playback)
- turnfilm.md · Pausing the engine between phases; an applier that re-derives outcomes; widening the crossing sort tuple (it would move stored replays); per-beat dwells summed into the film; `FILM_LAUNCH_MS` 220; flat-expiry marks, then marks fading over the film's length; an in-game animation toggle; a loss label summing both sides (a per-side pair, first rejected, now stacks one row per side); lane tracks ranked by position or derived from launch turn; camera moves toward the action; a burst on every arrival: all rejected.

## hand-maps.md (Hand-drawn maps)
- hand-maps.md · A map file referenced by name; a live `GameState` as the editor's model; clamping a drag to the nearest legal point; Auto-lanes merging into hand-drawn lanes; a crossing as a blocker; silent seat compaction; a palette press that only selects; relaning on every drag frame; widening `WORLD_SIZE`; scaling an adopted map to fill the box; opening on a generated board; a deselect gesture in Systems: all rejected.

## leaderboard.md
- leaderboard.md · An always-on service for the bot column; honouring slot 0's `AiParams`; ranking losses by turns; a Watch link that re-decides the match live; a git SHA as `engine_rev`: all rejected. *Bot replays.*
- leaderboard.md · A JS replay viewer; a durable client id; a durable IP-based rate limit; a per-model replay floor; sealing forks of a watched replay: all rejected. A full board snapshot per turn: **set aside for now, not ruled out.** *Checked scores.*
- leaderboard.md · Warming actuary's learner (Style: Learning) from a stored per-player profile: dropped unbuilt. The strike curve it plays from reads the same for every bot and the person, and `decide` would come to depend on more than the board. The profile became the player page's Playstyle panel instead. *Playstyle readings.*
- leaderboard.md · An `/api/score` function for quick post (desktop too, but score writes leave the public insert path and need a function deploy); the game's own copy of the posting code. Quick post runs the board's `post.mjs` in the page instead. *Quick post.*
- leaderboard.md · `outdated` as a fifth verdict: split into a column, since a score can be verified and outdated at once. `schema.md`, *score_checks*.
- leaderboard.md · Hiding bot replays on an embargoed map in the board (an embargo filter on `public_watchable_replays`, no public read of `bot_scores.log`, no bot names on the page): dropped unbuilt for not replaying the map until the embargo lifts, which needs no schema or page change. *The bot column: the rules in full.*
- leaderboard.md · Keeping the functions on the old board site behind a `/api/` proxy (the merge brief's option B): rejected for one site with the functions on it, the secret guarded by "Require approval". *The game and the board are one site.*
- leaderboard.md · A per-week campaign token for launches: superseded by claimed names (opt-in, one name per account, owner uuid never public, which is why it is not the rejected durable client id). Claiming a used name on first sign-in; a pending email for `assign-name`; a JWT check inside `pbp.mjs`: all rejected. Google sign-in (built, replaced by a login and password 2026-11-05); email one-time codes, passkeys, Cloudflare Access and hosted sign-in boxes (compared, not taken). *Claimed names.*
- leaderboard.md · A JS include for the board's shared header (menu missing without the script, markup in JS strings); keeping a copy per page pinned by a test: both rejected for Jinja2 at build time. *The pages are templates.*

## campaign.md and campaign-moves.md (the weekly campaign)
- campaign.md · A 3D campaign map, height for the score holding a node: not built, since projected height reads against no baseline and nodes hide one another; the replay scrubber and territory chart show the week's ebb and flow instead. *The week's replay.*
- campaign.md · Swapping `playerHue`'s hashed hues for colours that keep one week's players apart: kept as is (2026-12-15), since a hue hashed from the name gives a player the same colour every week, and a change would recolour every past week. *The week's replay.*
- campaign.md · A one-hour cooldown between campaign moves, with wins posted during it queued: built and removed, since two clocks side by side ("post within 12 min", "plays in 40") read as nonsense. *The grace period*.
- campaign.md · An "able to capture" flag in a campaign game's link, honoured on its own: rejected, since a kept link is a standing permit. Built instead as a stamp that only narrows the grace. *The grace period*.
- campaign.md · Counting every score but a `mismatch` toward crowns and the campaign: replaced from 2026-10-15 by verified only, with 24 hours' grace, since anyone can insert a score; older scores keep the old rule. `schema.md`, *counted_scores and the crowns*.
- schema.md · Counting a game once by `score_checks.game_digest`, so the same game posted again under a fresh `match_id` didn't count: dropped 2026-12-09, since a copy only ties and a tie takes nothing from whoever posted first, while it voided a player's own re-post (a win kept while out of campaign moves) and two players' independently found line (no passage for the second); a node's replays are embargoed while its week runs. *counted_scores and the crowns*.
- campaign-fleets.md · A play-by-post duel to settle two campaign fleets meeting at one node: set aside for the best-score rule, since the duel is a different game on a different map and needs both players to turn up. *The proposal and its verdict.*
- campaign-fleets.md · Campaign fleets: real-time lanes on the meta-map, a launch as a stored claim. The grace period answers the stolen neighbour, and fleets' remaining case (the Monday sweep, a warning) does not justify a stored table and a per-person credential. Not revisited (2026-12-15): the daily allowance brakes the sweep without wait timers or notifications. *The proposal and its verdict*, *Revisit if claimed names take hold.*
- campaign-moves.md · A one-press "Use a move" on the campaign page for a win already posted (kept while out of moves, or before the node was in reach): built two ways and dropped unmerged (2026-12-25). Posting the score again under its own `match_id` still shows it twice; a stored use (a `campaign_uses` table) means a move with no score behind it, so the week is no longer just its scores replayed in order, and a table to look after. Replaying the last turn and posting again works. *A daily allowance of moves*.
- campaign-moves.md · A weekly skip (a free tie on a chosen node) and a second home after Wednesday, as ways back in for a walled-in player: set aside for the warp (2026-12-16), since the skip needs no win, dies to one fortification and would be a stored action; a second home takes a newcomer's seat and can't be taken. *A weekly warp.*
- campaign.md · Passage on a tie of turns alone (any lost): set aside for an exact match, since lost is part of the score everywhere else; it would have changed no past week either. *Passage: a tie lets you through.*
- campaign.md · Keeping daily-puzzle configs out of the field, or a flat minimum size for field maps: set aside for size bands, which keep small maps in every week but cap them, whatever the dailies add. *Field maps by size.*
- campaign.md · A probe win within a turn cap (the daily's check) as the test of a playable node: rejected, since no probe won the liked fog-and-1-turn-lanes maze or two other rolled nodes in 110 turns. *A node you can start on.*
- campaign.md · Turns until a sure `edge_attacking` capture of the home's cheapest neighbour, on the built map: set aside for the settings-only average-garrison rule, which needs no map and isn't passed by one cheap neighbour. *A node you can start on.*
- campaign.md · Flagging a config first dealt as a "?" so later weeks show it as one: rejected, since it still deals the slow ones and flags the playable ones. Answered 2026-12-21 without a flag: a config whose every opponent is Random is dealt only as a "?" (*A "?" dealt again*). *A node you can start on.*
- campaign.md · The median lane, rather than the shortest, in the first-capture budget: built and dropped (2026-12-21), since it rejected 4% of "?" rolls and both Cajal and the 2026-12-07 node (median 14 turns), which are playable. *A node you can start on.*
- campaign.md · The run's stage graph (`stagegraph.mjs`) for a held node and its neighbours on the win screen: built and replaced the same day by the board's own map drawer (`campaignmap.mjs`), since a node should look the same wherever it is shown. *In the game*.
- campaign.md · Not counting the campaign's own deals toward a family's plays, so a family's mode mix is players' alone: measured at a 42% expected symmetric share against 47% for folding layouts alone, and left out as more machinery (reading every week's node seeds) than the difference warrants. *A config's layouts are one family.*

## gauntlet.md (Gauntlets)
- gauntlet.md · An in-game gauntlet maker built on the map maker: it would lend placing, dragging, pan and zoom, which a gauntlet's lanes don't use, while the board page already edits everything else a stage needs. *Lanes on the board.*
- gauntlet.md · Stages placed freely by dragging, as the map maker places systems: positions are a column and row per stage (`at`), moved by arrows, with the computed layout one press away. *Lanes on the board.*
- gauntlet.md · Offering a run only for a stage target or a fork (`run.forks`, built 2026-11-04, dropped 2026-11-24): a run can be lost where the stage list can't, so a single path with no target is a run too. *Runs*, *Every gauntlet runs, on the player's terms.*
- gauntlet.md · Boons carried between a run's stages (a hand-map edit of the stage): a boon-modified stage scores as a different setup, and the bookkeeping is complicated. Stage targets give a run its pressure instead. *Carry-over.*

## par.md (Par search)
- par.md · Storing a better par found after its day started (for instance by seeding the search with people's lines): decided against by the author (2026-12-04); it would take back a *Par!* or gold calendar day already earned. Kept as readings. *Human lines*.
- par.md · Candidates that probe each rival's reaction thresholds (the sizes at which rusherplus holds or thinker empties a system): every attack in the 17 best human lines on the beaten puzzles is already a size the search offers, rival-emptying sends included. *Human lines*.
- par.md · A par or floor per map on the board: decided against; the tool stays local. The daily puzzle's par is the one exception (2026-11-05): stored, and told only to a player who matches it (daily.md, *The puzzle's par*). *Not on the board.*
- other-games.md · Stars on every map (win / every bot / honest par, frozen targets): set aside 2026-10-28. Par times out on knower maps; with bot-only tiers 66% of posted bests already beat every bot (59% on keyed dice), from one main player. Repeat the check when the board has more players. *Set aside: the board's scores.*
- other-games.md · A rating from pairwise bests on shared maps, bots included (Bradley-Terry): set aside 2026-10-28; only 12 of 190 maps have two people. *A rating against the bot ladder.*
- daily.md · Fixed turn bands for puzzle stars (★★★ at 10 turns or fewer, ★★ at 11-20): the first nine pars ran 5-11 (stored pars now 5-28), so it gives three stars for double par on a par-5 day and none at all on a par-11 day; tiers from par instead. *Stars after the day.*
- par.md · A hidden bonus star for beating lucky par: a second par run per map, nearly unreachable on keyed dice, and where met it marks a short search. Hidden targets go to gauntlet lanes. *Star tiers on every map* (`other-games.md`).
- par.md · A launch budget that counts only partial sends (`par_exhaustive --sized`): layers grew about 8 times each and never reached the human line's turn; removed. *Beyond K launches.*
- par.md · A tail search (`--prefix-line`: fix a good line's first turns, search the rest with every order set): out of time in layer 3 even from the human's own turn-6 board; removed. *Beyond K launches.*
- par.md · Pruning to forward-only relays or to sized sends that capture: 29 of 88 relays in winning lines move away from the nearest rival, and 16 of 42 sized sends are softening strikes. *Beyond K launches.*
- par.md · Local search that compares plans by what the rival still holds one turn before the best win (credit for getting closer): on 11-21 from the beam's 31/24 it found 31/5 in 600 s, against 29/6 for plain local search; built and removed. *Faster passes.*
- par.md · Lucky dice as a ceiling: withdrawn, since rival fights still roll and honest dice beat lucky in 2 of 18 pairs. *Dice modes.*

## pbp.md (Play-by-post)
- pbp.md · Every client re-running every bot from the stored orders: forked matches. Replaced by "the stored log is the record". Enforced fog: not attempted; fog is convenience. Resolving a turn on a clock: never. *The one idea everything follows from*, *Traps*.
- pbp.md · Spectating a fogged match: not offered. Showing the whole board on a room's screen gives every player's position away. A spectator who sees only what every seat sees, or a view delayed by a turn: set aside as more than the room-TV use needs. A per-match spectator setting (none / by link / listed in the lobby, stored on `pbp_matches`): built and dropped before merge, since with fog off a spectator sees nothing a seat doesn't. Listing matches in the lobby for strangers to watch: set aside until there is a use for it. *Spectators.*
