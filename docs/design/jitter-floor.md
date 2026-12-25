# The swing floor at low jitter, re-measured (2026-12-21)

The September claudebot reading (`bots.md`, "Break-even margins and the roster
back-port") was taken as a law for the roster. Re-measured
on today's bots, it holds for some and not others. Each bot played itself with
the floor removed (`combat.edge_*` called at `min_swing=1.0` for that seat's
`decide` only, so it prices the real jitter), at `COMBAT_JITTER = 0`, 24 nodes,
two seats, both seatings. Win rate is the unfloored copy's, of finished games:

    bot        seeds     unfloored wins     z      timeouts
    marshal    1-50      50/100   50%     +0.00       0
    thinker    1-50      48/86    56%     +1.08      14
    evolved    1-50      32/100   32%     -3.60       0
    actuary    1-50      58/92    63%     +2.50       8
    actuary    51-150   108/186   58%     +2.20      14     fresh seeds
    actuary    1-150    166/278   60%     +3.24      22     pooled
    actuary    51-150 at jitter 0.05:  109/191  57%  +1.95   9

- **evolved needs the floor.** Its weights were trained at 0.10, so a thinner
  edge moves its features off the distribution it learned on: the claudebot
  mechanism, in a trained bot.
- **actuary is better without it.** Its margins are not absolutes padded to
  cover production and reinforcements; its ledger projects those itself, so
  pricing the real jitter is simply more accurate. Above 0.10 the floor never
  binds, so removing it changes nothing at the default or wilder settings.
- **marshal and thinker** do not move measurably.

## Against the roster (2026-12-22): actuary shipped without the floor

Each
copy played the same rival on the same seeds and seatings, 24 nodes, two seats,
wall-clock guards lifted 100x. `+/-` counts the games only the unfloored copy
won against those only the floored one won; an undecided game is a loss.

    actuary        rival           jitter  pairs  floor  none     +/-       z
    Field          marshal          0        600    65%   76%   118/52   +5.06
    Field          marshal          0.05     600    64%   70%    86/44   +3.68
    Field          knower Search    0        294    40%   52%    58/24   +3.75
    Field          knower Predict   0        600    87%   89%    47/35   +1.33
    Field          knower Predict   0.05     600    88%   89%    45/38   +0.77
    Field          evolved          0       1200    87%   84%    85/117  -2.25
    Field          evolved          0.05     600    86%   87%    51/45   +0.61
    Greedy         marshal          0        200    49%   68%    49/10   +5.08
    Greedy         knower Predict   0        200    75%   84%    32/13   +2.83
    Greedy         evolved          0        200    76%   78%    22/18   +0.63
    Learning       marshal          0        200    74%   82%    32/15   +2.48
    Learning       knower Predict   0        200    89%   89%    12/12   +0.00
    Learning       evolved          0        200    90%   86%    12/19   -1.26
    Hunt           marshal          0        100    73%   86%    17/4    +2.84

The one cost is about 3 points against evolved at jitter 0, where actuary still
wins 84%; it is gone by 0.05. Self-play repeated at 60% and 58%.

## The other bots, against the unfloored actuary and each other

At jitter 0 (100 seeds a cell unless given):

- **knower is level or better, and shipped without it** (2026-12-23): the table
  below.
- **evolved keeps it:** 36% of its self-play (z -3.82), and behind against all
  four rivals, none of them past z 2.
- **Claudebot keeps it:** 11 of 87 finished games against itself (z -6.97), the
  September reading again.
- **marshal and thinker keep it:** nothing past z 2 either way (marshal leans
  worse against knower, z -1.88).

## knower, two ways

Against rivals, paired as above (jitter 0 on seeds fresh
after a first screen of 100, or 25 at Search):

    knower     rival      jitter  pairs  floor  none    +/-      z
    Predict    marshal    0        400    21%   29%    53/20   +3.86
    Predict    actuary    0        400     6%    9%    22/12   +1.71
    Predict    marshal    0.05     400    24%   24%    22/24   -0.29
    Predict    actuary    0.05     400    10%    9%    17/19   -0.33
    Predict    evolved    0.05     200    42%   42%    15/15   +0.00
    Predict    thinker    0.05     200    81%   82%    12/10   +0.43
    Search     marshal    0        150    81%   85%    14/8    +1.28
    Search     actuary    0        150    47%   57%    27/11   +2.60
    Search     marshal    0.05     150    81%   83%    11/8    +0.69
    Search     actuary    0.05     150    51%   53%    15/12   +0.58
    Council    actuary    0.05      50    98%  100%     1/0    +1.00

And against its own floored self, loaded as two separate modules so each copy
predicts the other with the other's real margins (share of finished games):

    Predict    0      141/263  54%  +1.17        Council    0      110/200  55%  +1.41
    Predict    0.05   152/281  54%  +1.37        Council    0.05   113/200  57%  +1.84
    Search     0       79/150  53%  +0.65        Council    both   223/400  56%  +2.30

So the gain is clear at jitter 0 and small at 0.05, where Predict and Search are
level against rivals. `tools/jitter_floor.py`'s own self-play had read Predict at
45%: there both copies share one module, so each mispredicts the other. Read an
oracle's self-play from two modules, not from the tool.

**Council borrows actuary's plans**, so its play below 0.10 moves too: borrowing
the floored or the unfloored actuary, it won 149 and 150 of 150 against marshal,
and 97% both ways against actuary, at jitter 0. That is close to a ceiling, so it
rules out harm more than it shows a gain. One of the recorded traps (jitter 0.06)
went from taken to lost (`council.md`).

## Three and four seats (2026-12-25)

Everything above has two seats. Again 24 nodes, wall-clock guards lifted 100x, and
each game capped at 600 turns; z is clustered by seed, since the seatings of one
seed share a map.

**Among fixed rivals.** One copy plays among other bots, in every seat in turn,
once floored and once not. An undecided game is a loss. The rivals: for actuary,
marshal and knower Predict, plus evolved at four seats; for knower, marshal and
actuary, plus thinker at four.

    bot        seats  jitter  pairs  floor  none     +/-      z
    actuary      3    0        600    46%   46%    66/70   -0.33
    actuary      3    0.05     600    45%   49%    83/57   +2.35
    actuary      4    0        300    45%   42%    35/43   -1.00
    actuary      4    0.05     200    45%   47%    25/21   +0.69
    Predict      3    0        600    16%   17%    30/23   +1.00
    Predict      3    0.05     600    17%   17%    20/20   +0.00
    Predict      4    0        600    14%   14%    27/30   -0.41
    Predict      4    0.05     600    13%   14%    27/24   +0.45
    Search       3    0        120    52%   53%     7/6    +0.38
    Search       4    0        100    51%   61%    13/3    +2.50
    Council      3    0        150    55%   59%    40/34   +0.70
    Council      4    0        120    52%   57%    32/26   +0.77

**Against its own floored self.** Four seats, two copies without the floor and two
with it, in two seatings; the share of decided games won by an unfloored copy:

    actuary   0       212/388  55%  +2.05        Predict   0       205/374  55%  +2.60
    actuary   0.05    225/393  57%  +3.32        Predict   0.05    215/382  56%  +3.25
    Search    0       193/397  49%  -0.67        Council   0        82/146  56%  +1.92
    Search    0.05     75/150  50%  +0.00        Council   0.05     49/98   50%  +0.00

- **Removing the floor does no measurable harm to either bot at any stop tried**
  with more seats: nothing is past z 2 on the losing side. actuary and Predict beat
  their floored selves as they do with two; Search and Council are level.
- **The two-seat gain against rivals mostly does not carry over.** At jitter 0
  actuary gained 11 points against marshal alone and nothing here. The two cells
  past z 2 (actuary at three seats and 0.05, Search at four and 0) are two of
  twelve, and Search's rests on 100 pairs.
- **Search first read 45%** against its floored self (75 seeds, z -1.57); 125 fresh
  seeds read 126/247, 51%. The row above pools them.
- Not run: actuary's Greedy, Learning and Hunt with more than two seats, and
  Search and Council among rivals at 0.05.

## Reproducing it

The games are recorded under `results/jitter-floor/` (local). The first,
self-play table came from a prototype with the guards live; the tool replays 18
of its games identically at `--budget-scale 1`. actuary and knower have no
floor left to remove: reproduce their rows from a checkout of 410ed76 and 65edf2d. For the others:

    uv run python tools/jitter_floor.py --bot marshal --vs actuary --jitter 0
    uv run python tools/jitter_floor.py --bot thinker --aux 0 --jitter 0
