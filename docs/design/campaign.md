# The weekly campaign: crowns, embargoes, the grace period

The board's campaign meta-map and the records around it: crowns, embargoes
and the rules in full; and the grace period after a lost neighbour. Campaign fleets, decided
against, are in [`campaign-fleets.md`](campaign-fleets.md). Split out of
[`leaderboard.md`](leaderboard.md); the tables are in [`schema.md`](schema.md).

## Crowns, the weekly campaign and embargoes

- **Crowns reward stealing a record, not volume.** `crowns.html` ranks players
  by contested maps whose record they hold (`crown_holders`) and counts, per
  Monday-to-Monday UTC week, scores that strictly beat somebody else's record
  (`crown_steals`); a tie never steals, the earliest holder keeps it, as
  `game_summary` credits. Both read `counted_scores`, the one place the rule
  lives, and so does `game_summary`'s best (the card's record, "Bot leads",
  the average best turns) and the map page's "Play this map" target: a `verified` score counts, an unchecked or `missing` one that names a
  replay counts for its first 24 hours, one posted before 2026-10-15 counts
  unless it is a `mismatch` under current rules, and only the first post of a
  match counts, though the same game posted again under a fresh match counts
  again (reasons:
  [`schema.md`](schema.md), "counted_scores and the crowns").
  Nothing is stored, so moderation recomputes them for free.
  `js/crowns.mjs` only orders rows; `tests/test_crowns_sql.py` runs the SQL
  against a real Postgres when `SC_TEST_PG` is set.
- **The weekly campaign stores its map and derives its state.**
  `tools/campaign.py` (the hourly worker; it makes a week from the Sunday
  before, hidden from the public until its Monday, and is a no-op once the row
  exists) writes one `campaigns` row per Monday-to-Monday UTC week: field nodes laid
  out by `mapgen` with half again a game board's extra lanes
  (`FIELD_EXTRA_EDGE_FRACTION`), each an unplayed seed on an existing non-hand-drawn config
  of at most `config.STANDARD_MAX_NODES` systems (`FAMILY_MAX_NODES`: one
  120-system test game was enough to put big maps in a week, and a big map is
  a long sitting for one node) (sometimes its symmetric variant, plus one or two "?" nodes rolled with
  `settings.randomise_knobs` — the menu's dice, so never below a
  `settings.ROLL_FLOORS` entry (sight 0 is opt-in only), and a played config
  below one is never a node either; nor is a setup, rolled or played, that
  fails `starts_in_time` (see "A node you can start on"); every symmetric node
  rolls one of `mapgen.SYMMETRIC_LAYOUTS`, and a config's layouts are one family:
  "A config's layouts are one family"), and a ring of homes off the edge
  nodes `mapgen.peripheral_starts` picks, each with a second lane into the field
  from the week of 21 Dec (see "Two lanes off each home"). A *cut node* (`cut_nodes`: one whose
  loss splits the field, so a single par-tight score there walls off what lies
  behind it) gets one of the week's biggest maps and never a "?"; meshing the
  field until there were none (1.2) cleared them but turned a big week into a
  web, so the few left are made the hardest to lock down instead. The field is
  drawn within size bands (`SIZE_BANDS`; see "Field maps by size"), homes from
  the whole pool. Every node deals seat 1, the
  player's, the default bot (`_node_setup`): a "?" once dealt it `random` and a family
  copied a watched `knower`, and a game started on Autoplay and rewound to play
  by hand resets that seat (`app.forget_unplayed_bot`), so its win missed the node
  (Pei Xiu, 2026-11-16). A node's `settings` is stored in the
  pruned `token_dict` form `games.settings_json` holds, and `campaign_games`
  matches it to its game by seed plus jsonb *equality* — never
  `sc_config_key`, whose text digest tells Python's `0.0` from the `0` a
  browser posts, and so misses nearly every node. `campaign_scores` sits on
  that view, and so do the green campaign badge on a map's page and index row
  and the link back to `campaign.html?node=`. Who holds what is never stored: `js/campaign.mjs`'s `fold` replays the
  week's hand-played counted scores in posting order — a home goes to the
  first win from a player without one and can't be taken; a field node falls
  to a win posted while holding a neighbour (or within `GRACE_MS` of losing
  one, or the node itself), or to the player's one warp of the week, and a
  held one only to a strictly better score; see "The grace
  period" and "A weekly warp" in this file. An exact tie gives passage through the node instead
  (see "Passage: a tie lets you through"). A week can hold several campaigns on
  its one graph: `foldWeek` seats each home claim (a new campaign opens once
  every home in the newest is taken, one home per player per week) and folds
  each from its own players' scores (see "Parallel campaigns"). A bad week is remade by deleting its row
  (`tools/admin.py delete-campaign`, audited with the old graph) and letting
  the worker run again; scores already posted on its nodes stay on their maps
  but stop counting toward the week. The Advanced slider ranges live in `settings` (`ADV_*`) for
  this reason; `menu` aliases them.
- **A map can be registered with no score at all, and can carry a one-time
  reveal date over its board.** `js/submit.mjs`'s `ensureGame` accepts any
  Star Conquest link, not just a challenge one — `token-decode.mjs`'s
  `decodeToken` returns `challenge: null` for a plain settings-share link (or
  one carrying `Challenge`'s own `turns <= 0` sentinel) rather than rejecting
  it, and the site takes that as a setup to add rather than a score to post.
  That is what lets a setup be shared and played before anyone — its own
  author included — has a result on it to disclose. `games.embargo_until`
  rides along on that same insert, optionally, and only there: `games` is
  append-only like everything else on this board, so an embargo can only
  ever be decided the one moment a map's row does not yet exist, never
  retrofitted onto one already on the board.
  - **It gates the replay and the detail behind it, never the fact that a
    lead exists.** `public_replays` filters out a match whose map is still
    embargoed (except, through `sc_my_replay(s)`, to the signed-in player
    whose own replay it is; schema.md) — the DB-level half, real for every caller, not just the
    site's own UI — and `game.mjs`'s `renderEmbargoed` is the other half: it
    never requests the per-score list at all while a map is embargoed, only
    `game_summary`'s own aggregate (`best_turns`/`best_user_name`/
    `best_holders`/`score_count`), so there is nothing for the page or its
    network tab to hand out beyond who is ahead and by how many turns. Lost,
    hand and submission time stay off the map page, along with every
    other score — a stricter cut would leave nothing to chase, which
    defeats a deadline built to be raced against. `home.mjs`'s card makes
    the same cut on the list. The one exception is a signed-in owner's own
    scores, by their claimed name (`ownScores`, [`leaderboard.md`](leaderboard.md),
    "Claimed names"), still without placing or Watch.
  - **Only the replay cut is enforced by the database.** `scores` stays
    publicly readable, and the player page (`user.mjs`) lists a name's best
    on every map it has played, embargoed ones included, with lost, hand,
    tries and placing. So the score-list cut keeps the map page from
    broadcasting the field; it does not hide any of it from someone who goes
    looking. Scores and rankings post and rank normally throughout an
    embargo. Moving the cut into RLS on `scores` would blank `game_summary`'s
    leader line and the daily streaks, which read `scores` as the caller.
  - **No bot is replayed on an embargoed map** until the embargo lifts
    (`bot_replay.pending`), so the bot column has no Watch link to copy a
    line from either ([`leaderboard.md`](leaderboard.md), "The bot column:
    the rules in full").
  - **A campaign node is embargoed until its week ends, and that is derived,
    never stored.** `game_embargoes` (schema.sql) is the embargo in force:
    the latest of `games.embargo_until`, the end of any live campaign week
    the map is a node of (matched through `campaign_games`), and the end of a
    live day the map is the daily of (`daily_games`, [`daily.md`](daily.md),
    "The day's winner"). `public_replays`
    and `game_summary.embargo_until` both read it, so every page that honours
    an embargo honours this one with no JS of its own. It cannot be stamped on
    the row instead: a node's seed is fresh, so its `games` row is created
    mid-week by whoever posts first, and `games` is append-only after that.
  - **Once it lifts, the map page names who was ahead at that moment.**
    `game.mjs`'s `liftNote` and the row's *Led at reveal* mark: the best
    counted score posted by then (`standings.mjs`'s `leaderAt`), and who has
    beaten it since, if anyone. The moment is the later of the stored reveal
    and the end of the last campaign week the map was a node of
    (`embargoLiftedAt`), read off the `campaign_games` row the page already
    fetches rather than added to `game_embargoes`, which reads live weeks only
    so `game_summary` never scans every past campaign. Counted by today's
    verdicts, so a score whose replay later fails its check was never ahead.

## A node you can start on

A rolled economy can leave a node with nothing to do for most of a sitting.
The week of 2026-11-02 dealt a home making a ship every 7 turns from 5 ships
against neutrals of about 26: some 180 turns before a first capture. It was an
earlier week's "?", played and posted, so it had joined the pool like any
config. About 30% of "?" rolls fail the rule below.

**The rule: a home's starting ships plus `FIRST_MOVE_TURNS` (10) turns of its
production must match the average neutral garrison** (`campaign.starts_in_time`).
The average is the one `config.garrison_for` deals over
`config.PRODUCTION_WEIGHTS`, so the rule reads the setup alone and never
builds a map: like a `ROLL_FLOORS` entry, `families` leaves a failing config
out, and `_mystery` rolls its knobs again until they pass.

- *Measured on the week of 2026-11-02:* it drops 3 of the pool's 95 families
  and 3 of the week's 16 nodes (the slow one, a "?" with 11 ships at turn 10
  against neutrals of 12.7, and an earlier "?" with 21 against 23). Every
  daily to date passes. Fog sight 1 to 2 with 1-turn lanes, the week's
  liked maze, passes easily (30 ships against 16).
- *Decided against: a probe win within a turn cap*, the daily's check
  (`gauntletgen.play_one`). At 110 turns it rejected the slow node but also
  the maze and both other rolled nodes tried: no probe won any of them, yet
  a person can.
- *Decided against: the turns until a `combat.edge_attacking` capture of the
  home's cheapest neighbour*, measured on the built map. It agreed with this
  rule on 95% of "?" rolls, but it needs the map built, and one cheap
  neighbour passed a board walled off everywhere else.
- *Decided against: flagging a config first dealt as a "?"* so a later week
  shows it as one again. It labels the slow node but still deals it, and
  flags the playable rolled ones too.

**Nor may its bots warn that they will play slowly** (`campaign.plays_quickly`,
built 2026-12-09): no node deals a setup on which `settings.setup_warnings`,
the menu's "This setup may play slowly", has anything to say with the player
in seat 1. The week of 2026-12-07 dealt a "?" (`b622edd7eb7f8742`) whose
random seats drew Knower at Search beside Actuary on 19-turn lanes: ~12 s a
turn wanted against a 150 ms guard, so a one-turn look-ahead, and 135 turns to
win. The daily's dealer already refused such a deal (`dealer.deal`).

- A random seat's pick comes from the seed, so the check runs per seed:
  `_from_family` tries fresh seeds (`_quick_seed`) and, if none passes, another
  family is drawn (`_from_families`); `_mystery` rolls the whole "?" again,
  knobs, size and seed together. `families` drops a config only when the bots
  it chose by hand warn whatever the seed.
- *Measured on the pool of 2026-12-09* (211 families): it drops one family and
  redraws about one seed in ten; ten weeks build in 2 s.

## Field maps by size

**Built 2026-12-01.** The worker drew every node uniformly over config
*families*, however often each was played, and every daily, map and puzzle,
adds a family a day. By the week of 2026-11-30 the pool was 180 families, 57 of
them under 10 systems (34 daily puzzles), and since the puzzle began 7 to 9 of
each week's new families were that small, about 40%. That week dealt four field
nodes of 7 systems or fewer and was an easy Monday rush.

So the field is now drawn within bands of systems (`SIZE_BANDS`), per 12 field
nodes and scaled in proportion (fewest rounded down, most up; `band_limits`):

| Systems | Per 12 | Per 40 |
|---|---|---|
| under 10 | 2–4 | 6–14 |
| 10–19 | 2–6 | 6–20 |
| 20–29 | 2–5 | 6–17 |
| 30+ | 1–4 | 3–14 |

- **Random within the bands.** The "?" nodes are rolled first and count toward
  their band (they may overfill one, which is then full). Each other field node
  draws from the families whose own size is in a band still open
  (`_open_bands`), and is redrawn if the map as dealt (a symmetric deal grows
  one) lands outside them. Once the slots left are only enough for the bands
  still short of their fewest, only those are open.
- **A band the pool lacks owes nothing**, so a thin board still fills its week.
- **Homes are drawn from the whole pool**: a quick home is a quick way in.
- **Cut nodes still take the biggest field maps**, after the draw, as before.
- **Measured on the real pool** (50 weeks dealt for 2026-12-07 at 12 field
  nodes): the old draw put 37 of 50 weeks outside these limits and 12 had five
  or more maps under 10 systems; with the bands none is outside, averaging 3.2,
  4.7, 2.5 and 1.6 per band. Weeks already dealt are stored and never move.

## A config's layouts are one family

**Built 2026-12-09.** A family's mode is drawn by its plays, and a random
deal turns symmetric a quarter of the time (`SYMMETRIC_CHANCE`) while its
symmetric plays are under a fifth of its random ones (`SYMMETRIC_SHARE`), so
the week's symmetric share should settle. It never did: a turned node rolled
its layout, and `family_key` kept `layout`, which a setup carries unless it is
`hub`. Three turned nodes in four, once played, were a new family played only
symmetric, drawn as often as any other and always dealt symmetric, while the
family they came from never reached its share and kept turning.

On the public data for the week of 2026-12-07: of 202 families, 55 were
symmetric-only on `ring`, `wheel` or `core` and only 9 had plays in both modes;
a week's symmetric nodes went from 1 in 16 (2026-10-05) to 6 to 10 in 16 from
2026-10-19 on. The expected symmetric share of a draw was 52%, and would have
climbed toward about four in five as every random family grew its three
layouts.

So `layout` is left out of `family_key`, and every symmetric deal rolls one.
That folds the spin-offs back (expected share 47%), and it no longer climbs:
past the share, the week deals each mode in proportion to its plays. A layout
people chose is no longer kept on its node. What stays high is players' own
choice: about one family in five is played only symmetric. Not counting the
campaign's own deals toward a family's plays (its node seeds are in
`campaigns`) was measured at 42% and left out, as more machinery than the
difference warrants.

**The aim: 20% to 50% symmetric.** A week should have a few symmetric nodes
but fewer than half. 47% is inside it, at the top; whether it holds there is
open (`open.md`).

## Node names: lunar craters

A node is named after a crater on the Moon, the way a game's systems are named
after IAU-named stars, and its card on the campaign page has an info button
(as a system's star card has in the game) saying who the crater is named after.
Like a star's name, it is flavour: a node is keyed by its `id` everywhere, and
`campaign_games`, `fold` and `attemptStatus` never read the name.

- **The list** is the IAU Gazetteer of Planetary Nomenclature's lunar craters,
  exported as CSV to `tools/iau-lunar-craters.csv` and turned into
  `tools/craters.py` by `tools/gen_craternames.py` (regenerate, don't
  hand-edit). The site builds its CSV in the browser from the results table,
  so the export of 2026-11-15 was read from the results page's HTML: 1,666
  named craters, 1,615 approved, median 45 km across. Kept: approved,
  unlettered (never a satellite such as "Copernicus A"), at most `MAX_KM`
  (30 km) across, named after a person (the origin line gives life dates, so
  first-name craters such as "Ina" and landing-site names are out), short
  enough for a heading, not one of the game's star names, and not on the
  short `FAMOUS` list of household names small enough to pass the size cut
  (Kepler is 29.5 km in the Gazetteer; Galilaei, Euclides, Freud, Euler…).
  That leaves 389, against a week's 50 or so nodes. Only the worker reads
  `craters.py`; it is not in the game's zip. The author judged the mix of
  unfamiliar names right as it is (2026-12-15): `MAX_KM` and `FAMOUS` stay.
- **The origin line** is the Gazetteer's with the surname put back
  (`gen_craternames._origin`): "Johann Heinrich; German astronomer" reads
  "Johann Heinrich Mädler, German astronomer", and a Latinised name's
  "Hove, Martin van den" reads "Martin van den Hove (Hortensius)".
- **Stamped when the week is made, and stored** (`campaign.name_nodes`): each
  node gets `name` and `lore` (`origin`, `diameter_km`, `approved`) in the
  week's graph. The names are a roll of the week like its seeds, so they are
  the definition, not derived; the card travels with them so the page needs no
  crater table. They are drawn from the rng **last**, after every map is dealt,
  so naming never moves a map (`mapgen._name_systems` does the same for stars).
  With fewer names than nodes (no export generated yet) nothing is named.
- **Older weeks** have no names and keep "Home 3" / "Node 7": every reader goes
  through `campaign.mjs`'s `nodeTitle` / `nodeRef`, and the game's
  `campaign.Status.name`. `campaign_games` carries `node_name` for a map's
  campaign badge; `/api/campaign` adds `node.name` to its answer, and the game
  says "Campaign: Mädler" before Start and "Mädler: open" in the side panel.
- *Considered: galaxy names.* There is no official list (the IAU names no
  galaxies; the common names are about a hundred nicknames such as "Black Eye"
  and "Mice"), too few for a 40-node week and odd as places.

## The week's replay

The campaign page can play the week back. Under the map are a scrubber and
play/step buttons, and beside it is a stacked chart of field nodes held over
time. Both are worked out from the same `fold`, never stored:

- **One frame per move** (`campaign.weekHistory`): `fold`'s `onMove` hook
  snapshots `holders` after each move. `fold` replaces a holder's entry
  rather than editing it, so a shallow copy of the map is the whole snapshot.
  A holder bettering their own score is a move with a frame (`fortify`), since
  it spends one from the allowance, so the replay shows every move a player
  spent and what they have left is easy to count (2026-12-02). The last frame
  is the live map, so the replay can't disagree with it.
- **"Now" is the end of the scrubber, and only there is the page live**: the
  cyan "you can attempt" rings and the attempt note appear only at "now". A
  past frame shows who held what then and rings the node that move changed in
  gold. Every frame, "now" included, captions its move, so the caption under
  the map reads the same at every step.
- **The chart counts field nodes, not homes** (`campaign.fieldCounts`), as the
  standings do, since field nodes win the week. It is out of the whole field,
  so the empty space above the bands is what's still unclaimed. Bands follow
  the standings' order and each player's map colour (`playerHue`), and carry
  their names where they are tall enough. Hovering reads a moment; a click
  moves the scrubber there.
- **The chart's x-axis is switchable, Time or Moves**, remembered per viewer
  in `localStorage` (`campaign.chartAxis`; a convenience, so it falls back to
  Time). Time shows when the week moved: a quiet Tuesday is a long flat run,
  a busy evening a short staircase. Moves gives every move one even step, the
  same steps as the scrubber, so a flurry can be read move by move. The
  scrubber itself always steps by move.
- **The page's layout follows the width** (`style.css`, `.campaign-layout`).
  On a phone it is one column. From 56rem the chart heads a right-hand column
  with the moves under it, the two being one story. From 80rem the map is in
  the middle, with the node card and standings on its left. The week's arrows
  and the status line head the map's column, since what they say is about the
  map. In both wide layouts the moves column is only as tall as the rest, its
  list taken out of flow, until Show more.
- **The moves read at a glance**: an icon per kind of move (home, claim,
  take, match, fortify) in the mover's colour; every name in its colour (a
  lighter `playerHue`); a take or fortification's beaten score (`fold`'s
  `was`); every node name a link to `?node=` that selects it in place, and
  in the moves also takes the scrubber to that move.
- **The replay bar is built once and then updated.** Rebuilding it on each
  step dropped a drag on the scrubber after one move (fixed 2026-12-10).
- *Not built:* a 3D map with height for score. Height on a projected map
  can't be read against a baseline, nodes hide one another, and the score that
  holds a node is already in its panel. Time is what the week was missing.
- *Known weakness, kept:* `playerHue` hashes a name to a hue, so two players
  can get nearly the same colour, on the map and the chart alike. The chart's
  names and the standings' swatches make up for it. **Kept (2026-12-15):** a
  hue hashed from the name means a player always has the same colour, week
  after week, which is worth more than keeping one week's players apart (and
  any change would recolour every past week).

## The grace period

One timer in `js/campaign.mjs`, derived like everything else in the
campaign: `fold` records when each player lost each node (`lostAt`), and
nothing about who holds what is stored. The principle: **a game started while
you had access to a node should count**, as long as you post it soon after
losing that access.

- **`GRACE_MS` (30 minutes).** A field win counts if the player held the
  node or a neighbour at any moment in the 30 minutes before posting it. It
  fixes the case that made the rule feel unfair: you start a node beside one
  you hold, somebody takes that neighbour mid-game, and your win counted for
  nothing. Thirty minutes is about one game. It only needs to cover the game
  in progress when the neighbour went, not a long campaign of play from
  memory.
- **The node itself counts too.** Holding the node is access just as holding
  a neighbour is. So a holder replaying their own node to fortify it, who
  loses it mid-game and has no neighbour left, can still take it back inside
  the grace.
- **Only for a game started with access.** The grace runs from the loss, but
  a game *started* after the loss isn't the case it exists for, so it gets
  none. `fold` can't see when a game started, so the game says: at Start it
  stamps the answer `/api/campaign` gave (`campaign.stamp`,
  `Ui.campaign_start`), which rides on the score as `Challenge.campaign` and
  is stored in `scores.campaign_start`. `startedWithAccess` decides what a
  stamp means: `grace`, `late-start`, `not-adjacent` and `no-home` were no
  access; `adjacent` and `own` were access. Starting inside a grace is not
  access, or a restart five minutes after the loss would carry it.
- **A stamp is a claim, and safe as one.** The grace still runs from the loss,
  so a stamp can only narrow it: a forged one gets exactly the rule without
  stamps, never a later move. That is why it needs no signature, and why a
  blank or unknown stamp is taken on trust: every score from before the column,
  every desktop game (no lookup), a lookup that hadn't answered by Start, a
  resumed save, and a hand-written link. Trusting those also keeps past weeks
  folding the way they did.
- **Which game is asking.** `attemptStatus` takes the game's stamp
  (`start`), or `starting` for a game about to begin. Either one without access
  turns `grace` into `late-start`, not a move. The menu asks with
  `starting=1`; the game under way asks with its stamp; the page asks with
  neither, since it can't know about a game in progress, and its grace line
  says a game already started still counts and one started now won't.
- **Rewinds keep the stamp; a new start takes a new one.** A mid-game rewind
  is the same match (`apply_rewind` keeps `campaign_start`). A Retry, or
  playing on from a finished game's history, is a match begun now and is
  stamped from the current lookup. A match forked out of a watched replay gets
  a blank, since nothing looked its setup up while it was watched.

### Decided against: an "able to capture" flag on its own

Before the grace, the idea was to bake "could capture this node" into the link
when the game was started, and let the board honour it. It was dropped because
a link can be kept: start a game while next to a node, keep the link, and post
a win days after losing the neighbour. On its own a flag is a standing permit.
Combined with the grace (above) it can only narrow a clock that is already
running, which is what made it safe to add.
- **The edge minute counts on both sides.** `fold` accepts a win posted
  exactly `GRACE_MS` after the loss, and `attemptStatus` says yes at that
  minute too, so the page never says no to a win that would count.
- **`attemptStatus`** is the one place that says what a player may do on a
  node at `now` (`why`, `graceUntil`, `beat`). The page and the game both read
  it, so they can't disagree about a timer.

### Decided against: a cooldown between moves

Built and then removed, the same week. Each move started an hour's wait
before that player's next one, and a win posted during the wait was queued
and played when the hour was up. The aim was to slow a player sweeping the map
from Monday 00:00 UTC, and the queue meant no game was wasted.

It went because two timers together read as nonsense. A player inside their
grace with their cooldown still running was told "post within 12 minutes" and
"it plays in 40". That was consistent, since the grace was judged at posting
and the queue was the rule's doing, but nobody would read it that way. A
player who can't claim for 40 minutes should not look like they can take
the node at all. The remedies were a second rule (judge the grace when the
queued win plays) or more wording, and both made the campaign harder to
explain than the sweep made it unfair.

What paces a sweep now is only how long a game takes, roughly two nodes an
hour per player. If that ever turns out to be a real problem, look for a brake
that is *one* clock, not a second one beside the grace.

### In the game

The game and the board are one site, so the game can ask before it plays.

- **The game never holds the rules.** `netlify/functions/campaign.mjs` takes
  the setup's settings token and the player's name, finds this week's node by
  value (`setupIdentity`, as `campaign_games` matches by jsonb equality), and
  returns `attemptStatus` and the holder. A Python port of
  `fold` would be a second copy to drift, with nothing like
  `test_leaderboard_sync` able to pin a rule set. The function reads the public
  rows with the publishable key, so it holds no secret.
- **Times are the server's, counted on ours.** The answer carries the server's
  `now`, and `campaign.Status.left_ms` counts down from when it landed with
  `time.monotonic`. A device with its clock set wrong still shows the right
  minutes.
- **Web only, and never in the way.** The name is the board's own
  (`sc_pbp_name`, shared by origin), which a desktop build doesn't have. A
  lookup waits `SETTLE_S` after the last setup change, refreshes every
  `REFRESH_S` (so a neighbour lost mid-game starts its countdown), asks again
  at once when the game it asks for changes (`Watcher.pump`'s `start`), and a
  changed setup drops the old answer at once so Start never confirms from
  another map's answer. A Start pressed before the answer lands just starts,
  because a confirm is a courtesy, not a gate.
- **One modal, not two.** The confirm reuses the slow-setup modal
  (`menu._unless_slow`) with the node as its title, and puts the campaign's
  lines ahead of any bot warning. It asks only when a win wouldn't be a move
  (a node lost before Start now reads `late-start`), or would be one only
  inside the grace (`campaign.confirm`). An open node, your
  own node, or a player with no name yet starts straight away.
- **The side panel's reminder is text `main` writes** (`main.campaign_tick` into
  `Ui.campaign_label`). `campaign` imports `pbp`, which imports `engine`, and
  `render` must never pull that in, even indirectly.
- **The board says it before the game does.** game.html on a live node shows
  the campaign page's own lines above "Play this map" (`attemptLines`, shared
  with campaign.html's node panel), so a player arriving from the board already
  knows whether a win would be a move. It is a note, not a confirm: a modal on
  the board would ask a second time for one game, since the game confirms on
  Start, and the link has no way to say the player already answered.
  `weekQueries` is the one copy of the two reads a week is folded from, for the
  two pages and the endpoint.
- **The win screen shows the node and its neighbours once it is yours**,
  drawn exactly as campaign.html draws the week's map: one drawer and one
  stylesheet, `webapp/js/campaignmap.mjs` and `webapp/css/campaignmap.css`,
  which the board loads from `/play/` as it does `stagegraph.mjs` (campaign.html
  sets the base template's `styles`). The endpoint's answer carries `around`:
  the node first, then each neighbour at its map position, with its radius
  (`nodeRadius`), its text (systems or "?"), its holder and their colour
  (`playerHue`), `attemptStatus` for a game started there now, and its stored
  setup; and the lanes among them. The board computes the radius and colour,
  so the game mirrors neither. `campaign.graph` marks the node just taken with
  the replay's gold ring (`moved`), a neighbour a win on would be a move as
  `open` and the pick as `selected`, and writes a caption under it. It is
  drawn only while the answer says the node is yours (`own`, `own-home`), so a
  win shows it once posted: a quick post that lands asks again at once
  (`Watcher.ask_again`) rather than at the next refresh. Showing it on an
  unposted win would mean predicting the capture, which is the board's rule to
  state. A press picks any node drawn (`campaign.pickable`, `play.over_node`)
  and the caption says where it stands for you, in short `attemptLines` words
  (`campaign._says`): an unclaimed home you can't take otherwise looked
  inert, with no way to see why. A second press plays its setup
  (`Session._play_node`) when it is `campaign.playable`: a move, or your own
  field node, whose score a win betters. It is stamped with that node's answer
  since the watcher has not looked it up yet. The board button, once posted,
  opens campaign.html on the node (`?node=`) while the answer's `week_start`
  week still runs (UTC), since the node's map page is embargoed until then;
  after it, the map page, like any other map's (`app.board_page`). A daily
  does the same with its day: daily.html or puzzle.html on the day itself.
  A gauntlet stage whose setup is a node keeps its own graph at a fork, and
  the node becomes a line of the result (`campaign.label`): two
  maps stacked read as two choices of where to go next.
- **A stage graph was tried first and dropped**: the run's `stagegraph.mjs`
  boxes in a grid read as a different thing from the board's map; a node should
  look the same wherever it is shown.

## Passage: a tie lets you through

**Built 2026-12-01.** A win that exactly matches a field node's holder, the
same turns *and* the same lost, posted with access, leaves the node theirs but
gives the matcher *passage*: they may move on from it as if they held it.

### Why

The campaign could be dominated two ways: by speed (a Monday sweep before
anyone else arrives, which "A daily allowance of moves" is aimed at) and by
lockout. Lockout is the worse one. A home had one lane (until "Two lanes off each home"), so a par-tight score on
its edge node walls a newcomer in for the week, and a cut node does the same to
whatever lies behind it. Beating a score can be impossible when the holder
found the best line; matching it never is, since the same orders replay to the
same result. So a tie guarantees no score can shut anybody out, while taking
the node still needs a better one. The holder's answer is to play better, not
to have posted first.

### The rule

- **Derived in `fold`, like everything else.** `fold` keeps each player's best
  win posted with access per node, and `passage` (`Map<nodeId, Map<key, {key,
  name, since}>>`) is everyone whose best equals the holder's by
  `compareScores` exactly. `heldSince` counts passage as holding, so access,
  the grace and `attemptStatus` all read it without a rule of their own.
- **A full match, not turns alone.** Turns alone was measured too (below) and
  is easier, but the lost count is part of the score everywhere else; a tie is
  what `compareScores` calls a tie.
- **The tie needs access**, as a move does: a player with no way to the node
  gets nothing from matching it.
- **Fortifying ends it.** When the holder betters their score, or someone
  takes the node with a better one, every passage that no longer ties goes,
  stamped in `lostAt` at that moment, so the grace covers a game already under
  way through it exactly as it covers a lost neighbour. Match the new bar to
  get it back.
- **A tie takes nothing.** It changes no holder, makes no capture, and spends
  nothing from the allowance. It is still a move in the week's history
  (2026-12-02): a tie that gives passage the matcher didn't have is in
  `fold`'s `moves` (`tie: true`, `from` the holder) and makes a replay frame
  and a feed line ("matched … on …"), since a dot that appears with no move to
  explain it reads as a bug. Posting the same tie again is no second move.
- **`attemptStatus` says `passage`** on the tied node itself (`can`, since a
  better score still takes it), and `adjacent` on its neighbours.

### No past week moves

All ten weeks to date (2026-09-28 to 2026-11-30) fold identically under the new
rule: same captures, holders and standings. Ties happened only from
2026-11-16 (14 exact, 26 on turns alone, between the two names playing then),
and every one was on a node whose neighbours the matcher could already reach.
So there is no version flag in the week's graph: the rule is simply on for
every week. The live week at the change gained passage (a dot) but no move.

### On the map

- **A dot per player with passage**, in their colour (`playerHue`), in an arc
  centred over the node (`campaignmap.dotSpots`, `node.dots`). Any number fits:
  the arc widens. `PAD` grew from 40 to 48 so the biggest node's dots stay in
  the frame.
- **On the replay too.** Each frame carries `passage` as it stood after
  that move (`weekHistory`; `fold` replaces the map rather than editing it), so
  a scrubbed map draws the dots of its moment. Before 2026-12-02 frames were
  captures only and the scrubbed map drew no dots.
- **The node panel** names the matchers, and `attemptLines` tells a matcher
  they can move on from it but it stays the holder's.
- **The game's win screen** draws the neighbourhood after a tie too
  (`campaign.graph` takes `passage` as it takes `own`), with the dots
  (`/api/campaign`'s `around` sends `passage` per node; `Near.dots`), so a
  tie never reads as a wasted win.
- Two near-identical hues are still possible (`playerHue`, kept: "The
  week's replay"), as they are for holders.

### What stays as it was

Big maps on cut nodes (`cut_nodes`) are kept: a tie on one is still a hard
game, and changing the generator would move every week dealt from now.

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
  viewing their own campaign: "2 moves left · +4 at 00:00 UTC (in 5 h 12
  min)." At 0, "No moves left; 4 more at 00:00 UTC (in …)". On Sunday, "1
  move left, the last of the week." or "No moves left this week." Shown all
  week, not only near the limit. The intro's "A few moves a day" paragraph
  shows only on a week that has an allowance.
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

- **The page's header** adds `warpText`: "Warp ready: once this week, a win on
  a node you can't reach still counts." or "Warp used on Fedorov."
- **The node panel and game.html's note** (`attemptLines`) lead with what a
  warp is and what uses it, then the usual move line with the count and the
  score to beat. With no move left it reads as "spent" does.
- **The map rings only what is in reach without a warp**, on the page
  (`reachable`) and on the game's win screen (`campaign.graph`). A warp could
  reach every node, so ringing them all would say nothing. A warp node on the
  win screen can still be picked and played ("a win takes it, using your
  warp").
- **The Start confirm** says the win would use the warp, the score to beat or
  match, and that a win doing neither leaves it unused; the side panel reads
  "Fedorov: open by warp · 3 moves left".
- **The moves feed** adds "by warp" to a take, claim or match it made.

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

## Parallel campaigns, friends' campaigns and the week's best

**Parallel campaigns and the week's best built 2026-12-01; friends' campaigns
proposed.** When more players turn up than one week's graph can hold, a full
campaign opens a parallel one on the same graph with its own winner, and a
derived table names who had the best score on the most of the week's maps,
whatever campaign they played in. Both are derived in `foldWeek` from posted
scores. A group of friends having a campaign of their own is the one part that
would store anything: that it exists, and who joined it.

The player's word is *campaign*: "Campaign 1", "Campaign 2". The docs once said
*graph* for one; the graph is the stored map, shared by every campaign that week.

### A week's size: at most 12 homes, 3 field nodes each (built 2026-12-01)

The worker sizes a week from last week's players: `home_count` is players +
`HOMES_SPARE` (2) within `HOMES_MIN` to `HOMES_MAX` (4 to 12), and `field_count`
is `FIELD_PER_HOME` (3) per home, so 12 to 36 field nodes. Weeks already stored
keep their graphs.

Before, the field was 4 per player within 12 to 40 nodes and homes had no
ceiling of their own. Past about 10 players the field stopped and homes kept
growing, and `_layout` hands `peripheral_starts` at most one home per field
node (`min(n_homes, n_field)`), a silent cap of 40. Once homes outnumber the
rim, the "edge" nodes it picks are inside the field, and a home pushed
`HOME_OFFSET` out from an inside node lands among the field. Measured over 20
seeds per row with `_layout`:

| active last week | field | homes asked | built | home lanes crossing a field lane | homes within 60 units of another node |
|---|---|---|---|---|---|
| 10 (old sizing) | 40 | 12 | 12 | 0.1 | 0.5 |
| 20 (old sizing) | 40 | 22 | 22 | 0.8 | 2.9 |
| 30 (old sizing) | 40 | 32 | 32 | 3.5 | 7.5 |
| 40 or more (old sizing) | 40 | 42 or more | 40 | 5.6 | 11.6 |
| 10 or more (now) | 36 | 12 | 12 | 0.05 | 0.65 |

The meshing (`FIELD_EXTRA_EDGE_FRACTION` 0.6) still leaves fewer cut nodes than
a game board's 0.4 at every size: over 200 layouts, 4.6 against 7.9 at 21 field
nodes.

**What the cap leaves open is a full week.** With 12 homes, a 13th player would
be turned away, as would a third new player in any week below the cap.
Parallel campaigns answer it.

### Parallel campaigns (built 2026-12-01)

- **Every campaign is the same stored week.** The same field and home maps, the
  same seeds, so one `campaigns` row, one embargo and one `campaign_games` match
  per map. Nothing in the worker or the schema changed.
- **`seatings` gives each home claim a campaign.** A win on a home taken in
  campaign 1 is still refused (`home-taken`) while any home in campaign 1 is
  free. Once every home in the newest campaign is taken, the next home win
  opens another. Posting order decides it, as everything in `fold` does.
- **One home per player per week.** A player seated anywhere gets no second
  home (`has-home`), so a second home win never opens or joins a later
  campaign. Without this, a player could open a campaign of their own just to
  sweep an empty field. It also keeps "would this be a move?" one question
  against one campaign (`stateFor`).
- **Each campaign folds only its players' scores** (`foldWeek`): their field
  scores and each player's one home claim, so a home win refused earlier never
  counts later. A record set in campaign 2 never takes a node from its holder
  in campaign 1. Captures, grace, passage and the allowance work per
  campaign unchanged, and a week with one campaign folds exactly as `fold` did,
  so no past week moves.
- **Someone with no home is asked about the campaign a home win would seat them
  in** (`foldWeek`'s `open`): the newest, or a new empty one once that is full.
  `/api/campaign` answers in the asker's campaign and says which (`campaign`,
  `campaigns`); the map page's note and the badges read it the same way. A week
  is won by topping your own campaign's standings.
- **The page shows one campaign at a time**, the viewer's own (or the one they
  would join) by default, with a picker giving each campaign's players and
  marking yours (`?campaign=`, 1-based). Above the picker is the week's best;
  below it, that campaign's map, replay, standings, territory and moves. Viewing
  someone else's campaign, the node card says which one your moves count in,
  and no node is ringed. With one campaign the picker and the week's best are
  hidden and the page is as it was.
- **A full week still opens on the full campaign**, for a viewer with no home
  (or no remembered name): an empty map shows nothing happening. The picker then
  also lists the next campaign as "Campaign N · new" (`offersNew`), the status
  line says every home is taken and a home win starts it, and picking it shows
  the empty map with every home ringed. Only a live week offers one.

**The catch is a lonely campaign.** The first player to spill over is alone in
campaign 2 and takes nodes unopposed until someone else joins. A campaign that
opens on Thursday is the latecomer's problem one campaign already has. The
week's best is the counterweight: winning campaign 2 alone does not make you the
week's best player.

### Friends' campaigns (proposed)

A group of friends who want to play only each other get a campaign of their own,
on the same week's maps. It cannot be truly private: their scores are posted
like any other, count on each map's records and in the week's best, and their
replays lift with the embargo.

Membership cannot be derived: nothing in a public score says its poster meant
to join a group. The smallest stored version:

- **A group row**: week, an id, a display name, made through an endpoint. The
  link to it carries the id. Anyone with the link can join, which is the point
  among friends; claimed names stop anyone posting under a member's name.
- **Only the home claim carries the id.** It travels as per-score metadata, the
  way `Challenge.campaign` reaches `scores.campaign_start`: a new `Challenge`
  field and a `scores` column on the column grant (`test_schema_grants`).
  Never a `Settings` field, which would break `campaign_games`' jsonb match and
  the node would never see the score. A member's later field scores follow the
  membership `fold` derives from the claim.
- **A group's campaign is folded like any parallel one**, from its members'
  scores only. It needs no overflow; a group that outgrows its homes turns the
  next friend away.
- **One home per player per week still holds** (decided 2026-12-01): a player
  is in a friends' campaign or a public one, never both, so `stateFor` still
  has one answer. A home claim carrying a group id seats its poster in that
  group and is never a public claim; an untagged one never joins a group.

### The week's best (built 2026-12-01)

`weekBest`: for each of the week's nodes (field and homes), the best score
posted on its map, a tie going to the earlier post as `crown_holders` credits
it; then nodes per player, ranked by count and then by who reached it first.
Anyone counts, seated or not (decided 2026-12-01): it is almost always someone
who was playing anyway, and if not, that is worth knowing. It reads the same
rows as the campaign (`campaign_scores`: counted, hand-played), so it needs no
query of its own. The page shows it above the picker once a week has two
campaigns, folded shut with the leader in its heading ("so far" while the week
is live); opened, the top five.

It is a different contest from the campaign. It ignores reach, so it rewards
playing every node's map well rather than holding ground, as crowns do. That is
what makes it the counterweight to a lonely campaign, and what compares a
friends' campaign with the public ones.

### Left to decide

- **What the in-game status says** about which campaign a player is in. The
  game reads `/api/campaign`'s answer in the player's own campaign already, but
  never names it.

### What friends' campaigns would touch

Friends' campaigns: the group table, its RLS and grants, an endpoint,
`seatings` (a tagged claim seats its poster in the group), the `Challenge`
field and `scores` column, `campaign_scores` passing the column through, the
link and the page's join flow, and the group in the picker. Tests in
`leaderboard/tests/campaign.test.mjs` and `tests/test_campaign.py`.

