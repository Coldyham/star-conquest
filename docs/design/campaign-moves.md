# Campaign moves: how many a day, and where to

How many moves a player gets (a daily allowance), and where they can make
them (a weekly warp onto a node out of reach; two lanes off each home). The
rest of the campaign (crowns, embargoes, the grace period, passage, parallel
campaigns) is in [`campaign.md`](campaign.md).

## A daily allowance of moves (built)

**Proposed 2026-11-05, built 2026-12-01; on from the first week the worker
deals once it ships (weeks already stored have no rate).** A brake on the Monday
sweep that is a count, not a clock, and needs no notification: each UTC day of
the week adds moves to a player's allowance, unused moves carry forward within
the week, and a win posted with nothing left is not a move. Taking a node and
fortifying your own both spend one, so a player chooses between
expanding and defending. Like everything else in the
campaign it is derived in `fold`, never stored. The constraint it is built
around: **a player must always be able to take the whole board in a week**,
and **nobody should play a game that can't gain them anything without being
told first**.

### What the real weeks say

All ten weeks to date (2026-09-28 to the live week of 2026-11-30, counted
2026-12-01) were the minimum field, 12 field nodes (4 homes; 5 in the 9 Nov
week), with one or two names, replayed through `fold`:

| Week | Names | Field moves (steals) | Moves per active day |
|---|---|---|---|
| 28 Sep | 2 | 15 (3) | 7, 4, 1; the other name 3 |
| 5 Oct | 1 | 12 (0) | 5, 3, 4 |
| 12 Oct | 1 | 12 (0) | 2, 4, 6 |
| 19 Oct | 1 | 10 (0) | 1, 5, 1, 3 |
| 26 Oct | 2 | 12 (0) | 7, 5 |
| 2 Nov | 2 | 17 (6) | 6, 2, 3, 2; the other name 4 |
| 9 Nov | 2 | 13 (2) | 3, 4, 4; the other name 1, 1 |
| 16 Nov | 2 | 30 (18) | 3, 13, 3; the other name 1, 7, 3 |
| 23 Nov | 2 | 44 (32) | 4, 3, 5, 3, 3, 1, 1; the other name 3, 11, 1, 5, 2, 2 |
| 30 Nov (Mon–Tue) | 2 | 21 (9) | 14, 1; the other name 5, 1 |

The 2 Nov week was first counted on 2026-11-05, before its last two moves.

Until mid-November the board was cleared in bursts: two to four active days a
week at five to seven moves each, never a little every day. From 16 Nov the
weeks were contested: steals became most of the moves, and a single day ran to
11 to 14. Counting the real moves against a cap (first-order, ignoring
knock-on): a cap reset each midnight refuses 99 of 186 moves at 2 a day, 66 at
3, 45 at 4, and at 3 the 26 Oct week (7 then 5) ends on 6 nodes. **A per-day
cap that resets is the wrong shape**: any number low enough to brake a Monday
sweep stops a twice-a-week player clearing the board. A banked allowance at 3
a day refuses 43, every one on a Monday to Wednesday (the 30 Nov Monday alone
13 of them), and every week stays clearable by Sunday.

The first six weeks were essentially one player clearing alone; the last four
are two names trading nodes, still on the smallest field.

**Charging for defence.** The same weeks hold 26 times a holder bettered their
own score on a field node: 0 to 2 a week while one player cleared alone, then
2, 10 and 3 in the three contested weeks. Counted as spends, banked and
first-order as above:

| Rate (banked) | Defence | Spends | Refused |
|---|---|---|---|
| 3 a day | free | 186 | 43 |
| 4 a day | free | 186 | 24 |
| 4 a day | spends one | 212 | 38 |

So 4 a day with defence charged brakes about as hard as 3 a day with it free,
but the extra cost lands on contested weeks, where the choice between taking
and holding matters, and the whole board (12 of 28 a week) stays easily in
reach.

Recounted 2026-12-02 through today's `fold` (uncapped, field captures and
fortifications as spends, the 30 Nov week to the end of Tuesday), which counts a
few moves differently from the first count above: 184 spends with defence
free, 211 with it charged (27 fortifications). Refused, banked and first-order:

| Rate (banked) | Defence free | Defence spends one |
|---|---|---|
| 3 a day | 39 | 59 |
| 4 a day | 20 | 35 |
| 5 a day | 12 | 21 |
| 6 a day | 7 | 13 |

At 5 a day with defence charged, every refusal falls in a contested week (1 on
2 Nov, 3 on 16 Nov, 8 on 23 Nov, 9 on 30 Nov's Monday and Tuesday); the
one-player weeks refuse nothing. It is the step to take if 4 feels too tight in
playtests, or if more players spend more of the week trading nodes back.

**The first capped week, 7 Dec** (counted 2026-12-14 through `fold`): 4 a
day on the 12-node field, 28 moves each, the same two names as the three
contested weeks before it, which were uncapped. A spend is a claim, a steal or a fortification; a
"first steal" is the first time a node's first claim was beaten, and its cut is
the share of the claim's turns it saved:

| Week | Rate | Spends (winner / other) | Steals | Fortifications | Field all taken | First claims stolen (within 6 h) | First steal's cut, median |
|---|---|---|---|---|---|---|---|
| 16 Nov | none | 21 / 11 | 18 (56%) | 2 | Wed | 8 of 12 (3) | 13% |
| 23 Nov | none | 22 / 32 | 32 (59%) | 10 | Tue | 11 of 12 (1) | 11% |
| 30 Nov | none | 26 / 9 | 16 (46%) | 7 | Wed | 7 of 12 (2) | 17% |
| 7 Dec | 4 a day | 22 / 13 | 20 (57%) | 3 | Thu | 8 of 12 (6) | 29% |

(On 23 Nov the other name made more spends but lost the week.)

- **The Monday sweep was braked.** The winner made 4 moves on Monday (2
  claims, 2 steals) and was out by 07:06, against 14 on 30 Nov's Monday; out
  again on Wednesday afternoon. The last neutral node went on Thursday morning,
  a day later than the contested weeks before.
- **Defence got dearer, as meant.** 3 fortifications against 7 to 10, all from
  moves to spare late in the week, two of them on a node never attacked.
- **Steals were no larger a share** of the moves.
- **First claims were rougher.** 6 of the 8 first steals came within 6 hours
  of the claim, 4 within the hour, and they cut twice as many turns as before.
  It fits the trade the allowance was meant to make (a quick first post is
  beatable, and a steal is one move for a swing of two), but the four within
  the hour were all on 5- to 7-system maps, where a retry takes minutes, so
  the maps account for part of it.
- **Two wins were refused, both the winner's, and both told first.** Out of
  moves, they played on to find a better line, posted it to keep its replay
  (a signed-in player can watch their own; downloading the log was the
  private way), and recreated it after midnight at the same score. The
  signposting was enough, and being out of moves became time to refine. A
  posted score is public, though, and in the week's best, so a saved line
  tells the holder a better one exists.
- **Moves left on Sunday measure idleness, not slack.** The other name ended
  with 15: their last post was Friday night, and Saturday and Sunday added 8.
  The winner ended with 6, Sunday's 4 and 2. A banked allowance grows by the
  rate every day nobody plays, so the pool at the end says who stopped, not
  whether the rate is loose. What tells is how often a player hits zero
  mid-week: the winner twice, the other name once (Monday), and none of their
  wins refused.
- **The map decided it more than the rate.** Every home had one lane. The
  other name's home was nearer five field nodes, four of 5 to 7 systems and
  one of 17 (41 systems); the winner's six came to 134. The small maps were
  quick for the winner to contest (two of them stolen within half an hour of
  the claims), while the other name never posted on four of the winner's long
  maps, which were the margin: 10 to 2, 6 to 2 on the eight contested nodes. A
  move costs one whatever the map's size, so a long map is defended by its
  length.
- **At 3 a day** (refolded, knock-on included) the winner would have made 18
  moves rather than 22 and the other name 12 rather than 13, with the same
  result, and only 9 of 12 field nodes would be in reach by Wednesday.

So 4 a day stayed for the 14 Dec week (dealt before this count): judge a
contested week by how often players run out mid-week, not by what is left on
Sunday. **The 21 Dec week is dealt at 3 a day** (`FIELD_PER_MOVE` 4, set
2026-12-15) so both rates have been played before one is picked; the author is
between 3 and 4 and wants more playtesting.

### The rule

- **The allowance is banked.** After day *d* of the week (Monday is day 1,
  UTC), a player has `rate × d` moves less those already made. A latecomer
  joining on Thursday has Monday's to Thursday's waiting.
- **The rate scales with the field**: `ceil(field / 4)` a day
  (`FIELD_PER_MOVE`), field nodes only, so 3 on a 12-node field and 9 on a
  36-node one. The whole board is in reach by Thursday, leaving the rest of the
  week for retakes and defence. It was `ceil(field / 3)` (4 on 12) for the
  weeks of 7 and 14 Dec; the week of 21 Dec is the first at 3, to try both.
- **Posting a better score on a field node spends one** (any win, on an empty
  one), whoever held it before. **Nothing else does**: not a home claim (it is how you join), a
  loss, a win that doesn't beat the best, or a tie.
- **A defence with nothing left is an ordinary score.** It stands on the
  leaderboard but doesn't fortify the node, exactly as a win posted with nothing
  left takes nothing.
- **A move that counts only through the grace spends nothing.** The grace
  exists for a game already under way when its access went. That game can't
  be warned at Start, so spending an allowance it may not have would bring
  back the wasted game the grace was built to stop.
- **Judged at posting, like access.** A stamp at Start that kept the
  allowance would be a standing permit, so it is never granted. Several games
  started on one remaining move can't all count. Only the first win posted
  spends it, and the game says so (below).
- **The rate is written into the week's graph** by `tools/campaign.py`
  (`allowance: {per_day}` beside `nodes`, `GRAPH_VERSION` 2,
  `moves_per_day`). A week without it folds uncapped (`perDay` null), so past
  weeks never change, and a change of rate never moves a week already dealt.
- **What counts as "only through the grace"** is decided in `fold` as the
  access check is: a win spends when the player holds the node's neighbour (or
  has passage through it or a neighbour) at posting; one that is a move only
  because of a node lost within `GRACE_MS` spends nothing.
- **A spent-out win is still recorded for passage.** It needed access, so if
  the holder later changes to a score it ties, it gives passage like any other
  tie, which is free.

### Signposting

The allowance is only fair if nobody finds out about it from a win that didn't
move. Every place that already says whether a win would be a move says this
too, through `attemptStatus` (`left` and `nextAt` on every answer for a named
player on a capped week; `why: "spent"` where a win would otherwise be a move;
`can: false` on a `passage` node with nothing left) and `attemptLines`, so the
page, the map page and the game word it once:

- **The campaign page header** (`allowanceText`), for a player with a name,
  viewing their own campaign: "2 moves left · +4 in 5 h 12." At 0, "No
  moves left · +4 in …". On Sunday, "1 move left, the last of the week." or
  "No moves left this week." Shown all week, not only near the limit. The
  header is one line (the count, "Dashed cyan rings are nodes you can
  attempt.", then the warp), with the week's time left beside "This week"
  above it ("This week · ends in 4d 10h"); only the intro explains. Its "A
  few moves a day" paragraph shows only on a week that has an allowance.
- **The node panel and game.html's note** (`attemptLines`): "You can make
  this move (2 moves left)." With none left: "You've used this week's moves
  so far, so a win here won't take it until 00:00 UTC (in 5 h 12 min)." A
  node you hold: "Yours. A better score here fortifies it, using one of
  your 2 moves left.", and with none left, that it won't until then. A
  home claim carries no count, since it spends nothing.
- **The game's Start confirm** (`campaign.confirm`) asks when a win would be a
  move but for the allowance (`campaign.broke`: `spent`, `own` or `passage`
  with `left` 0), and says when the next moves arrive. With one move left it
  doesn't ask.
- **The side panel reminder** (`campaign.label`) carries the count ("Node 3:
  open · 2 moves left"), or "Node 3: no moves left until 00:00 UTC"; the
  refresh every `REFRESH_S` catches a move spent elsewhere mid-game. The
  proposal's "Your last move was used on node 6" was not built: the answer
  doesn't say where the move went.
- **The win screen's map** says "no moves left for now" on a node that would
  otherwise be open (`_BLOCKED["spent"]`), and a passage node "beat it to take
  it once you have a move".
- **Never a countdown to the minute beside the grace's.** That was the
  cooldown's failure ("post within 12 min" next to "plays in 40"). The grace
  line stays the one timer, and the allowance always reads as a count with a
  time of day ("at 00:00 UTC"), not a second clock. A grace answer carries no
  `left`, since a grace move spends nothing.

### Left to decide

- **The rate: 3 or 4 a day on 12 nodes.** Two weeks at 4 (7 and 14 Dec),
  then 21 Dec at 3. Compare how often each player runs out mid-week, then set
  `FIELD_PER_MOVE` (4 for 3 a day, 3 for 4 a day); 5 a day is the step up if
  4 feels tight.
- **A solo player polishing their own times** burns moves for no strategic
  reason. Accepted as a choice they are told about at Start; revisit if it
  shows up as complaints.
- **Whether a home claim should start the bank.** As written, a latecomer has
  the whole week's allowance at once, so a Thursday joiner can sweep. The
  brake was aimed at the Monday sweep before anyone else had arrived, and a
  latecomer is playing against people who have had days, so this is probably
  fine.
- **Ping-pong.** A steal and its retake each spend one, so two players trading
  a node pay equally. Whether a retake of your own lost node (outside the
  grace) should be cheaper is open.

### Where it lives

`fold` (`spent`, `earned`, `perDay`), `allowance`, `attemptStatus`,
`attemptLines` and `allowanceText` in `leaderboard/js/campaign.mjs`; the page
header and intro (`campaign-page.mjs`, `campaign.html`);
`starconquest/campaign.py` (`Status.left`/`next_at`, `broke`, `confirm`,
`label`, `_says`); `tools/campaign.py` (`moves_per_day`, `GRAPH_VERSION` 2).
Tests: `leaderboard/tests/campaign.test.mjs` (a week without an allowance
folds uncapped), `campaign-function.test.mjs`, `tests/test_campaign.py`,
`tests/test_campaign_status.py`.

## A weekly warp (built 2026-12-16)

Once a week, a player with a home may make a move on a field node they can't
reach. It is the way back in for someone walled in, since passage is not
enough on its own.

### Why

Passage promises that no score can wall anybody in, because "matching it never
is [impossible], since the same orders replay to the same result". That holds
only for someone who has the orders. A node's replays are embargoed while its
week runs, so in practice a par-tight score on a home's one edge node is as
hard to match as to beat. The week of 14 Dec showed it. matkins claimed Ritter,
whose one lane leads to Wöhler, and took Wöhler at 174 turns. They also tied
Trouvelot for passage. On Tuesday morning Protokletos fortified Trouvelot,
which ended the passage, and took Wöhler at 37t / 20 lost. matkins was left
with 11 moves banked and no node they could use them on, while five field
nodes and two homes stood empty.

Three ways back were weighed (2026-12-16):

- **A weekly skip**, a free tie on a chosen node. Set aside: it is the only one
  that needs no win; the holder's next fortification ends a tie's passage, so
  the skip would either vanish to one move or need a passage of a new kind; and
  it would be a stored action rather than a score, which this campaign has never had.
- **A second home after Wednesday** while one is empty. Set aside: one home per
  player per week is what `seatings` opens parallel campaigns by, so a second
  home takes a newcomer's seat; a home can't be taken, so it is a foothold
  nobody can remove; it adds a clock; and it is only as open as the empty
  home's own edge node.
- **The warp**, taken: you still have to win, and beat the holder to take the
  node. Only the reach is waived, once.

Two lanes off each home (below, from the week of 21 Dec) went alongside it, so
one fortified node can't wall a newcomer in to begin with.

### The rule

- **Stamped at Start, judged at posting.** `attemptStatus` answers
  `why: "warp"` (`WARP`) on a field node out of reach for a player with a home
  and an unused warp. Asked for a game about to start, the menu's Start
  confirm says it would use the warp (`campaign.confirm`), and the game stamps
  "warp" as it stamps any answer (`campaign.stamp`). `fold` then counts a win
  stamped "warp", posted with no reach, as a move if it makes one. A warp is
  never a standing permit: however many games were stamped, one warp counts.
- **Only a move uses it.** The first stamped win that takes the node (beating
  its holder, or any win on an empty one) or ties the holder for passage uses
  the warp (`warps`, the move's `warp: true`). A stamped win that makes no move
  (short of the holder, or with no allowance left) uses nothing, and is left
  out of the bests a later passage reads, as if it had never been posted.
- **A take spends an allowance move**, as any take does; a warp tie spends
  none, as any tie. The warp waives reach, never the allowance.
- **Reach first.** A stamped win posted once the player can reach the node (a
  neighbour taken meanwhile) is an ordinary move, and the warp stays unused.
- **Left with only a home, a used warp comes back** (2026-12-16). When a take
  leaves a player with no field node and no passage, or a fortification or
  take ends the last passage of a player with no field node, their used warp
  is unused again (`warps` loses them; the move carries `warpBack`). The warp
  is for the walled in, and that player is walled in again however they got
  there, by losing what the warp won or what they held before it. Losing
  everything is the price, so nobody can bank a second warp; passage counts as
  a way out, since it is one, and a warp tie's passage ending gives the warp
  back too. It moves no stored week: nobody had used a warp when it was built,
  and all twelve weeks fold as before.
- **A home is never a warp target**, and a player with no home has no warp.
  Every player with a home gets one, the leader too: a leader already reaches
  most of the board, and one rule for all is simpler to explain.
- **Only a game stamped "warp" is told it is one.** A game under way with any
  other stamp is never answered "warp", since `fold` wouldn't count it. A
  fresh game (the menu's `starting`) is told "warp" ahead of "late-start",
  since the warp would count where the grace wouldn't. "warp" is in
  `NO_ACCESS_AT_START`: a warp game started without access gets no grace.
- **No version flag.** No score carried a "warp" stamp before 2026-12-16, so
  every stored week folds as it did (all twelve checked against the old
  `fold`), and the warp is live in the week of 14 Dec, the one that
  prompted it.

### Signposting

- **The page's header** ends with `warpText`: "Warp ready." or "Warp used on
  Fedorov." The intro's "One warp a week" paragraph says what it is and what
  uses it.
- **The node panel and game.html's note** (`attemptLines`) lead with "Out of
  your reach, but you can use your warp to take it.", then the usual move
  line with the count and the score to beat. With no move left it reads as
  "spent" does.
- **The map rings only what is in reach without a warp**, on the page
  (`reachable`) and on the game's win screen (`campaign.graph`). A warp could
  reach every node, so ringing them all would say nothing. A warp node on the
  win screen can still be picked and played ("a win takes it, using your
  warp").
- **The Start confirm** says the win would use the warp, the score to beat or
  match, and that a win doing neither leaves it unused; the side panel reads
  "Fedorov: open by warp · 3 moves left".
- **The moves feed** adds "by warp" to a take, claim or match it made, and
  "· warp back for matkins" to the take or fortification that gave one back.
  The intro's paragraph ends "Lose everything but your home and a used warp
  comes back."

### Where it lives

`fold` (`warps`, `WARP`), `attemptStatus`, `attemptLines`, `warpText` in
`leaderboard/js/campaign.mjs`; `reachable`, `drawStatus` and `moveParts` in
`campaign-page.mjs`; the intro in `campaign.html`; `starconquest/campaign.py`
(`WARP`, `confirm`, `label`, `_says`, `graph`). Tests:
`leaderboard/tests/campaign.test.mjs`, `campaign-function.test.mjs`,
`tests/test_campaign_status.py`.

### Left to decide

- Whether a week shows the warp doing its job: count warps used, by whom, and
  how often the leader uses theirs rather than someone walled in. If leaders
  use it to snipe, limit it to a player holding no field node, or to an empty
  node.

## Two lanes off each home (built 2026-12-16, from the week of 21 Dec)

Until the week of 21 Dec a home had one lane, to its edge node, so a single
par-tight score there walled a newcomer in for the week (matkins, 14 Dec:
Ritter's one lane led to Wöhler, held at 37t / 20 lost). Passage can't
undo that in practice, since the embargo hides the line to match. From the week
of 21 Dec each home has a second lane, so walling somebody in takes two hard
scores, on two nodes, which also have to be defended.

- **A home is placed on its two lanes, equal in length and 45 to 90 degrees
  apart** (`tools/campaign.py` `_place_homes`, `HOME_ANGLES`). It sits on the
  outer side of the line from its edge node (still `peripheral_starts`' pick, and
  its first lane) to a second field node, on the perpendicular through its
  middle. Its lanes cross none, pass `LANE_NODE_CLEARANCE_FRAC` clear of every
  other node and enclose none, and it keeps `HOME_SPACE` (0.6) median field lanes
  from every node and home. The best spot leads to a neighbour of the edge node,
  with lanes nearest the median field lane. The first try kept each home
  `HOME_OFFSET` out from its edge node and gave it a lane to the nearest node
  that crossed nothing; many of those lanes ran nearly parallel to the first,
  or twice its length.
- **The home with the fewest spots left is placed next, on its best spot that
  leaves every home still to come a spot.** Placing the most constrained home
  first without that check left 0.7% of homes no spot, nearly all taken by a
  neighbouring home; with it, 3 homes in 8,000 (1,000 laid-out weeks, 200 seeds
  at each of 4, 6, 8, 10 and 12 homes). Those sit `HOME_OFFSET` out with a
  second lane to the nearest node they cross nothing to. Over the rest, a lane
  is 0.79 to 1.05 median field lanes long (5th to 95th percentile, median 1.00),
  and the angle's median is 65 degrees. Lane length is only drawn: the campaign
  map has no travel time.
- **Nothing else in a week moves.** `_place_homes` draws nothing from the rng,
  so a seed deals the same field and maps it would have with one lane, homes
  moved (`test_a_home_sits_outside_its_edge_node_and_the_rest_of_the_week_is_unchanged`).
  Stored weeks keep their lanes: a week is made once and never rebuilt.
- **`GRAPH_VERSION` 3** marks a week dealt with two lanes a home. Nothing reads
  it: `fold` reads whatever lanes the graph has, so homes, access and the
  page's map need no change.
- **`cut_nodes` is unchanged**: it already left homes out, so a home's edge
  node never counted as a choke for splitting off its home.
