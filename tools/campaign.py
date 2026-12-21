#!/usr/bin/env python3
"""Generate this week's campaign meta-map and store it in ``public.campaigns``.

The campaign (``leaderboard/campaign.html``) is a weekly map of challenges. Every
node is an unplayed seed on a config people already play, so it is known to be
playable. A ring of *home* systems, two lanes each into the field, is how a
player gets on: win a home's challenge and it is yours for the week, never to be
stolen. From there you take a field node by winning it while holding a
neighbour, and someone else's node only by beating their score on it.

Only the week's *definition* is stored here, because only it cannot be derived:
which configs existed and which seeds were free are facts about the moment it
was made, the "?" nodes are random rolls, and the layout comes from the game's
own ``mapgen``. Who holds what is a replay of the week's posted scores, done by
the page (``leaderboard/js/campaign.mjs``) over the ``campaign_scores`` view.

Runs hourly on the same job as the bot column. It makes this week's if it is
missing and, from Sunday 00:00 UTC, next week's too, so a week is normally
stored a day before it starts (hidden from the public until then, as a daily
is) and a patchy hour or two can never leave Monday without one:

    export SUPABASE_URL=https://<project>.supabase.co
    export SUPABASE_SECRET_KEY=sb_secret_...
    uv run python tools/campaign.py              # this week's and, on Sunday, next week's
    uv run python tools/campaign.py --dry-run    # print it, store nothing
    uv run python tools/campaign.py --week 2026-10-05

Pure of pygame, like the rest of the worker.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import random
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from starconquest import ai, config, mapgen
from starconquest.geometry import point_segment_dist, segments_intersect
from starconquest.model import AiParams
from starconquest.settings import (
    ADV_ECON, ADV_FOG, ADV_MAP, ADV_TRAVEL, RANDOM_STRATEGY, Settings, apply_globals,
    ROLL_FLOORS, build_state, lane_lengths, lane_turns, randomise_knobs, roll_seed,
    setup_warnings,
)
from tools.bot_replay import MISSING_CREDENTIALS, ApiError, Supabase, credentials
from tools.craters import CRATERS

GRAPH_VERSION = 3              # 2: the week carries its allowance of moves; 3: homes have two lanes
HOMES_MIN, HOMES_MAX = 4, 12  # homes: last week's players + HOMES_SPARE, within these
HOMES_SPARE = 2
FIELD_PER_HOME = 3            # field nodes per home: 12 to 36
FIELD_PER_MOVE = 4            # a day adds a move per this many field nodes, rounded up
MYSTERY_MIN, MYSTERY_MAX = 1, 3
REDEAL_CHANCE = 1 / 3         # a "?" re-deals a rolled family (`rolled`) rather than rolling afresh
SYMMETRIC_SHARE = 0.2         # a config whose symmetric plays are under this share
SYMMETRIC_CHANCE = 0.25       # ...of its random ones may appear symmetric instead
HOME_ANGLES = range(45, 91, 5)  # degrees between a home's two lanes, which are equal in length
HOME_SPACE = 0.6              # a home keeps this many median field lanes from any node or home
HOME_OFFSET = 110.0           # world units a home with no room for two lanes sits outside its edge node
MYSTERY_MAX_NODES = config.STANDARD_MAX_NODES
FAMILY_MAX_NODES = config.STANDARD_MAX_NODES   # a config past this is never a node
SEED_TRIES = 50
MAKE_AHEAD = dt.timedelta(days=1)   # next week's map is made from Sunday 00:00 UTC
FIRST_MOVE_TURNS = 10         # a node's first capture, built up and flown down its shortest lane, lands by then
MAX_LANE_TURNS = 20           # and none of its lanes takes longer to fly
# Extra lanes past the MST, as a fraction of it: half again a game board's 0.4.
# At 0.4 a 12-node field averaged 4.5 cut nodes (a node every route through it
# must cross, so one par-tight score walls off what lies behind it) and a 36-node
# one 13.4; 0.6 takes that to 1.9 and 7.1. Pushing on to 1.2 clears them almost
# entirely but meshes a big week into a web, so the rest are made hard to lock
# down instead: a cut node gets one of the week's biggest maps, never a "?".
FIELD_EXTRA_EDGE_FRACTION = 0.6
# Field maps by size, per SIZE_BAND_PER field nodes: (top of the band, exclusive,
# None for no top; fewest; most). Scaled to the week's field, fewest rounded down
# and most up. Every daily adds a config to the pool, so a draw uniform over
# configs leaned ever more to the puzzle's small maps, and a week of them was a
# Monday rush; the bands keep each week's spread of sizes.
SIZE_BANDS = ((10, 2, 4), (20, 2, 6), (30, 2, 5), (None, 1, 4))
SIZE_BAND_PER = 12


def week_start(now: dt.datetime) -> dt.date:
    """The Monday (UTC) of the week ``now`` falls in."""
    day = now.astimezone(dt.UTC).date()
    return day - dt.timedelta(days=day.weekday())


def weeks_to_make(now: dt.datetime) -> list[dt.date]:
    """This week's Monday and, once ``now`` is within ``MAKE_AHEAD`` of the
    next, that one too."""
    this = week_start(now)
    following = this + dt.timedelta(days=7)
    ahead = dt.datetime.combine(following, dt.time(), dt.UTC) - now <= MAKE_AHEAD
    return [this, following] if ahead else [this]


def home_count(active: int) -> int:
    return max(HOMES_MIN, min(HOMES_MAX, active + HOMES_SPARE))


def field_count(active: int) -> int:
    return FIELD_PER_HOME * home_count(active)


def moves_per_day(n_field: int) -> int:
    """How many moves each day of the week adds to a player's allowance: the
    whole field is in reach by Thursday, the rest of the week left for
    retakes and defence."""
    return math.ceil(n_field / FIELD_PER_MOVE)


def band_of(systems: int) -> int:
    """Which of ``SIZE_BANDS`` a map of ``systems`` systems falls in."""
    return next(i for i, (top, _lo, _hi) in enumerate(SIZE_BANDS) if top is None or systems < top)


def band_limits(n_field: int) -> list[tuple[int, int]]:
    """(fewest, most) field maps per band on a field of ``n_field`` nodes."""
    return [(math.floor(lo * n_field / SIZE_BAND_PER), math.ceil(hi * n_field / SIZE_BAND_PER))
            for _top, lo, hi in SIZE_BANDS]


def _open_bands(counts: list[int], limits: list[tuple[int, int]], left: int,
                present: set[int]) -> set[int]:
    """The bands the next of ``left`` field draws may land in: only those still
    short of their fewest once what they owe takes every slot left, else any
    under its most. A band the pool has no config in owes nothing."""
    short = {b for b, (lo, _hi) in enumerate(limits) if b in present and counts[b] < lo}
    if short and sum(limits[b][0] - counts[b] for b in short) >= left:
        return short
    return {b for b, (_lo, hi) in enumerate(limits) if counts[b] < hi} or set(range(len(SIZE_BANDS)))


def family_key(setup: dict) -> str:
    """A config's identity for choosing nodes: the setup minus seed, autoplay,
    mode and layout, so a config's random and symmetric versions, whatever their
    layout, share one family and the symmetric plays the week deals count toward
    ``SYMMETRIC_SHARE``. Compared by value, after ``Settings.from_dict``, never
    as posted: the page writes ``1`` where Python writes ``1.0``, and an older
    token may carry keys a newer one prunes. Only used here, to pick; matching
    a node to its games is ``sc_config_key``'s job."""
    rest = {k: v for k, v in Settings.from_dict(dict(setup)).token_dict().items()
            if k not in ("seed", "autoplay", "mode", "challenge", "layout")}
    return json.dumps(rest, sort_keys=True, separators=(",", ":"))


def rolled(setup: dict) -> bool:
    """Whether a config was most likely a "?" first: every opponent is Random
    (seat 1, the player's, is dealt the default bot either way). Cajal
    (2026-12-21) was one, the 2026-12-07 "?" again. Such a config is re-dealt
    only as a "?" (`build_campaign`), never as a plain node or a home."""
    settings = Settings.from_dict(dict(setup))
    return all(settings.seat_strategy(seat) == RANDOM_STRATEGY
               for seat in range(2, settings.players + 1))


@dataclass
class Family:
    setup: dict                  # a representative settings_json
    plays: dict[str, int]        # games per mode


def families(games: list[dict], before: dt.date) -> list[Family]:
    """Every config family with a map registered before ``before``, hand-drawn
    maps excluded (their seed changes only the star names and the dice), and so
    is any config past ``FAMILY_MAX_NODES`` systems: a big map is a long sitting,
    and one played once as a test would otherwise turn up week after week. A
    config below a ``settings.ROLL_FLOORS`` entry is left out too: the dice never
    deal it, so neither does the week, and so is one that fails
    ``starts_in_time`` or ``lanes_fit`` on its sample boards, or whose chosen
    bots warn that they will play slowly (``plays_quickly``). A node checks its
    own board and seed again (``deals_well``)."""
    cutoff = dt.datetime.combine(before, dt.time(), dt.UTC)
    out: dict[str, Family] = {}
    for row in games:
        setup = row.get("settings_json") or {}
        if setup.get("custom_map"):
            continue
        if int(setup.get("nodes", config.DEFAULT_NODES)) > FAMILY_MAX_NODES:
            continue
        parsed = Settings.from_dict(dict(setup))
        if any(getattr(parsed, attr) < floor for attr, floor in ROLL_FLOORS.items()):
            continue
        sample = _as_node(parsed, None)
        if not (starts_in_time(sample) and lanes_fit(sample) and plays_quickly(sample)):
            continue
        seen = dt.datetime.fromisoformat(str(row["first_seen_at"]))
        if seen >= cutoff:
            continue
        key = family_key(setup)
        family = out.setdefault(key, Family(setup=setup, plays={}))
        mode = setup.get("mode", "random")
        family.plays[mode] = family.plays.get(mode, 0) + 1
    return sorted(out.values(), key=lambda f: family_key(f.setup))


def starts_in_time(settings: Settings) -> bool:
    """Whether a home's first capture can land within ``FIRST_MOVE_TURNS``
    turns: its starting ships plus its production until it launches match the
    average neutral garrison, with the shortest lane still to fly. The average
    is the one ``config.garrison_for`` deals over ``config.PRODUCTION_WEIGHTS``;
    the lanes are those of ``lane_spread``."""
    weights = config.PRODUCTION_WEIGHTS
    scaled = sum(w * round(settings.garrison_k / p) for p, w in weights.items()) / sum(weights.values())
    neutral = settings.garrison_base + scaled + settings.garrison_jitter / 2
    building = FIRST_MOVE_TURNS - lane_spread(settings)[0]
    return building >= 0 and settings.home_start_ships + building // settings.home_production >= neutral


def lanes_fit(settings: Settings) -> bool:
    """Whether no lane takes longer than ``MAX_LANE_TURNS`` to fly (``lane_spread``)."""
    return lane_spread(settings)[2] <= MAX_LANE_TURNS


def lane_spread(settings: Settings) -> tuple[int, int, int]:
    """(shortest, median, longest) lane in turns at the starting ship speed
    (`settings.lane_turns`): the board a seeded node deals, or the menu's survey
    over sample boards for a config whose seed is still to come
    (`settings.lane_lengths`). Ship-speed growth is left out: these are the
    lanes the first moves meet."""
    return lane_turns(lane_lengths(settings), settings.ship_ly_per_turn) or (1, 1, 1)


def deals_well(settings: Settings) -> bool:
    """Whether a node may deal ``settings`` on its seed: it ``starts_in_time``,
    its lanes fit (``lanes_fit``) and it ``plays_quickly``."""
    return starts_in_time(settings) and lanes_fit(settings) and plays_quickly(settings)


def plays_quickly(settings: Settings) -> bool:
    """Whether no bot on the node, the player in seat 1, warns before Start
    that it will play slowly or think short (``settings.setup_warnings``, the
    menu's "This setup may play slowly"): Knower searching past its budget on
    long lanes, Evolved's look-ahead on a big map. A random seat is judged only
    once the seed is fixed. The week of 2026-12-07 dealt a "?" with Knower at
    Search on 19-turn lanes, and it took 135 turns."""
    _load_models()
    return not setup_warnings(settings, {1})


_models_loaded = False


def _load_models() -> None:
    """Register ``models/`` once: the warning hooks live there."""
    global _models_loaded
    if not _models_loaded:
        ai.load_models()
        _models_loaded = True


def _as_node(settings: Settings, seed: int | None) -> Settings:
    """``settings`` as a node deals it: on ``seed``, played by hand from seat
    1 with the default bot there."""
    settings.seed, settings.autoplay, settings.challenge = seed, False, None
    settings.ai_strategy[0], settings.ai[0] = Settings().ai_strategy[0], AiParams()
    return settings


def _quick_seed(settings: Settings, rng: random.Random, taken: set[tuple[str, int]]) -> int | None:
    """A free seed on which ``settings`` ``deals_well`` (its lanes, and a
    random seat's pick, come from the seed), or None if ``SEED_TRIES`` find
    none."""
    for _ in range(SEED_TRIES):
        seed = _fresh_seed(rng, taken, settings.mode)
        if deals_well(_as_node(settings, seed)):
            return seed
    return None


def _fresh_seed(rng: random.Random, taken: set[tuple[str, int]], mode: str) -> int:
    for _ in range(SEED_TRIES):
        seed = roll_seed(rng)       # a new map, so the newest pool deals its random seats
        if (mode, seed) not in taken:
            taken.add((mode, seed))
            return seed
    raise RuntimeError("no free seed found")   # a million seeds: never in practice


def _node_setup(settings: Settings, seed: int) -> tuple[dict, int]:
    """The node's setup in the exact pruned form a posted link stores in
    ``games.settings_json``, and how many systems it really has (a symmetric map
    can round up). Building it also proves it plays.

    Seat 1, the player's, is always dealt the default bot: a family copies a
    posted setup that may carry a watched bot there, and a "?" node deals every
    seat random. The player's seat never decides a turn played by hand, and a
    non-default bot there is what a game started on Autoplay and rewound to
    play by hand cannot keep (``app.forget_unplayed_bot``), so the win would
    post to a different map. Each seat's random pick is derived from the seed
    and its own seat alone, so this moves no opponent."""
    _as_node(settings, seed)
    state = build_state(settings, seed)
    return settings.token_dict(), len(state.systems)


def _from_families(families: list[Family], rng: random.Random,
                   taken: set[tuple[str, int]]) -> tuple[dict, int]:
    """A node from one of ``families``, drawn again while the one drawn finds
    no seed that ``deals_well``; the defaults if none does."""
    for _ in range(SEED_TRIES):
        if not families:
            break
        node = _from_family(rng.choice(families), rng, taken)
        if node is not None:
            return node
    node = _from_family(Family(setup=Settings.defaults().token_dict(), plays={}), rng, taken)
    assert node is not None   # the defaults' bots never warn, and their lanes are short
    return node


def _from_family(family: Family, rng: random.Random,
                 taken: set[tuple[str, int]]) -> tuple[dict, int] | None:
    """A node on ``family``'s config, or None when no seed of ``SEED_TRIES``
    ``deals_well`` (a seat it chose may warn, or a lane grow too long, only once
    turned symmetric)."""
    settings = Settings.from_dict(dict(family.setup))
    if family.plays:   # the mode it is usually played in, not whichever row came first
        modes = sorted(family.plays)
        settings.mode = rng.choices(modes, weights=[family.plays[m] for m in modes])[0]
    random_plays = family.plays.get("random", 0)
    if (settings.mode == "random"
            and family.plays.get("symmetric", 0) < SYMMETRIC_SHARE * random_plays
            and rng.random() < SYMMETRIC_CHANCE):
        settings.mode = "symmetric"
    if settings.mode == "symmetric":
        settings.layout = _symmetric_layout(rng)
    seed = _quick_seed(settings, rng, taken)
    return None if seed is None else _node_setup(settings, seed)


def _symmetric_layout(rng: random.Random) -> str:
    """How a symmetric node's sectors meet, any of ``mapgen.SYMMETRIC_LAYOUTS``
    alike, so the week shows them all rather than only the default hub."""
    return rng.choice(mapgen.SYMMETRIC_LAYOUTS)


def _question(rerolled: list[Family], rng: random.Random,
              taken: set[tuple[str, int]]) -> tuple[dict, int]:
    """A "?" node: one of ``rerolled`` (`rolled` families) once in
    ``REDEAL_CHANCE``, re-dealt on a fresh seed, or else (and whenever none
    deals well) a fresh roll (`_mystery`)."""
    if rerolled and rng.random() < REDEAL_CHANCE:
        for _ in range(SEED_TRIES):
            node = _from_family(rng.choice(rerolled), rng, taken)
            if node is not None:
                return node
    return _mystery(rng, taken)


def _mystery(rng: random.Random, taken: set[tuple[str, int]]) -> tuple[dict, int]:
    """A "?" node: default settings with every Advanced knob rolled, and random
    players, systems, map type and opponents. The whole roll, seed and the
    opponents it deals included, is made again until it ``deals_well``."""
    for _ in range(SEED_TRIES):
        settings = Settings.defaults()
        randomise_knobs(settings, ADV_MAP + ADV_TRAVEL + ADV_ECON + ADV_FOG, rng)
        settings.players = rng.randint(config.MIN_PLAYERS, config.MAX_PLAYERS)
        settings.nodes = rng.randint(settings.min_nodes(), MYSTERY_MAX_NODES)
        settings.mode = rng.choice(("random", "symmetric"))
        if settings.mode == "symmetric":
            settings.layout = _symmetric_layout(rng)
        settings.ai_strategy = [RANDOM_STRATEGY] * config.MAX_PLAYERS
        seed = _fresh_seed(rng, taken, settings.mode)
        if deals_well(_as_node(settings, seed)):
            return _node_setup(settings, seed)
    raise RuntimeError('no "?" roll dealt well')


def _layout(n_field: int, n_homes: int, rng: random.Random):
    """Field positions and lanes from the game's own planar mapgen, plus a ring of
    homes, one by each edge node ``peripheral_starts`` picks, each placed outside
    the field with two lanes into it (``_place_homes``). The field is meshed more
    densely than a game board (``FIELD_EXTRA_EDGE_FRACTION``) so fewer nodes are
    choke points that one well-defended score walls off.

    ``homes`` is ``[(entries, position)]``, ``entries`` the field nodes a home's
    lanes lead to, its edge node first."""
    knobs = Settings.defaults()
    knobs.extra_edge_fraction = FIELD_EXTRA_EDGE_FRACTION
    apply_globals(knobs)   # mapgen reads the knobs live off config
    board = mapgen.generate(rng.randrange(config.SEED_MAX), "random", n_field, 2)
    pos = {sid: s.pos for sid, s in board.systems.items()}
    lanes = sorted(tuple(sorted((lane.a, lane.b))) for lane in board.lanes.values())
    edges = mapgen.peripheral_starts(pos, min(n_homes, n_field), rng)
    return pos, lanes, _place_homes(pos, lanes, edges)


Point = tuple[float, float]


class _Spot(NamedTuple):
    """One place a home could go: lanes to ``edge`` and ``second``, equal in
    length and ``angle`` degrees apart, from ``where``."""
    cost: tuple
    edge: int
    second: int
    where: Point
    angle: int

    def lanes(self, pos: dict) -> list[tuple[Point, Point]]:
        return [(self.where, pos[self.edge]), (self.where, pos[self.second])]


def _place_homes(pos: dict, lanes: list[tuple[int, int]], edges: list[int]):
    """Place a home by each edge node, with lanes to it and to one more field
    node, so one score on the edge node can't wall a home in. The two lanes are
    equal in length and ``HOME_ANGLES`` apart: the home sits on the outer side of
    the line between its two entries, on the perpendicular through its middle.
    A home's lanes cross no lane, pass ``LANE_NODE_CLEARANCE_FRAC`` clear of
    every other node, and enclose none; a home keeps ``HOME_SPACE`` field lanes
    from every node and every other home.

    Of a home's spots, the best leads to a neighbour of its edge node with lanes
    nearest the field's median lane in length. The home with the fewest spots
    left is placed next, on its best spot that leaves every home still to be
    placed a spot of its own. A home with none (3 in 8,000) sits ``HOME_OFFSET``
    straight out from its edge node, its second lane to the nearest field node
    it crosses no lane to. Draws nothing from the rng, so the rest of a week is
    what it would have been."""
    clear = config.LANE_NODE_CLEARANCE_FRAC * config.WORLD_SIZE
    typical = statistics.median(math.dist(pos[a], pos[b]) for a, b in lanes)
    space = HOME_SPACE * typical
    links: dict[int, set[int]] = {sid: set() for sid in pos}
    for a, b in lanes:
        links[a].add(b)
        links[b].add(a)
    centre = (sum(p[0] for p in pos.values()) / len(pos),
              sum(p[1] for p in pos.values()) / len(pos))
    field_lanes = [(pos[a], pos[b]) for a, b in lanes]

    def fits(where: Point, mine: list[tuple[Point, Point]], ends: set,
             points, others: list[tuple[Point, Point]]) -> bool:
        """Is a home at ``where``, with lanes ``mine`` to ``ends``, clear of
        ``points`` (nodes or homes) and of the lanes ``others``?"""
        a, b = mine[0][1], mine[1][1]
        for p in points:
            if math.dist(where, p) < space:
                return False
            if p not in ends and (any(point_segment_dist(p, *lane) < clear for lane in mine)
                                  or _inside(p, where, a, b)):
                return False
        return not any(_cross(lane, other) for lane in mine for other in others)

    def spots(edge: int) -> list[_Spot]:
        """Every spot for ``edge``'s home that the field leaves, best first."""
        found = []
        e = pos[edge]
        for second in sorted(pos):
            if second == edge:
                continue
            s = pos[second]
            gap = math.dist(e, s)
            mid = ((e[0] + s[0]) / 2, (e[1] + s[1]) / 2)
            out = (-(s[1] - e[1]) / gap, (s[0] - e[0]) / gap)
            if out[0] * (mid[0] - centre[0]) + out[1] * (mid[1] - centre[1]) < 0:
                out = (-out[0], -out[1])
            for angle in HOME_ANGLES:
                half = math.radians(angle) / 2
                rise = gap / 2 / math.tan(half)
                where = (mid[0] + out[0] * rise, mid[1] + out[1] * rise)
                spot = _Spot((second not in links[edge], abs(gap / 2 / math.sin(half) - typical),
                              second, angle), edge, second, where, angle)
                if fits(where, spot.lanes(pos), {e, s}, pos.values(), field_lanes):
                    found.append(spot)
        return sorted(found)

    def beside(spot: _Spot, placed: list[_Spot]) -> bool:
        """Can ``spot`` take a home beside the homes ``placed``?"""
        ends = {pos[spot.edge], pos[spot.second]}
        return fits(spot.where, spot.lanes(pos), ends, [p.where for p in placed],
                    [lane for p in placed for lane in p.lanes(pos)]) and all(
            fits(p.where, p.lanes(pos), {pos[p.edge], pos[p.second]}, [spot.where], spot.lanes(pos))
            for p in placed)

    every = {i: spots(edge) for i, edge in enumerate(edges)}
    placed: dict[int, _Spot] = {}
    while len(placed) < len(edges):
        left = {i: [s for s in every[i] if beside(s, list(placed.values()))]
                for i in range(len(edges)) if i not in placed and every[i] is not None}
        if not left:
            break
        i = min(left, key=lambda i: (len(left[i]), i))
        if not left[i]:
            every[i] = None
            continue
        rest = [j for j in left if j != i and left[j]]
        placed[i] = next((s for s in left[i]
                          if all(any(beside(t, [s]) for t in left[j]) for j in rest)), left[i][0])
    drawn = field_lanes + [lane for spot in placed.values() for lane in spot.lanes(pos)]
    homes = []
    for i, edge in enumerate(edges):
        if i in placed:
            homes.append(((edge, placed[i].second), placed[i].where))
            continue
        e = pos[edge]
        length = math.dist(e, centre) or 1.0
        where = (e[0] + (e[0] - centre[0]) / length * HOME_OFFSET,
                 e[1] + (e[1] - centre[1]) / length * HOME_OFFSET)
        entries = [edge]
        drawn.append((where, e))
        second = next((sid for sid in sorted(pos, key=lambda sid: (math.dist(where, pos[sid]), sid))
                       if sid != edge and not any(_cross((where, pos[sid]), lane) for lane in drawn)),
                      None)
        if second is not None:
            entries.append(second)
            drawn.append((where, pos[second]))
        homes.append((tuple(entries), where))
    return homes


def _inside(p: Point, a: Point, b: Point, c: Point) -> bool:
    """Is ``p`` within the triangle ``a b c``, edges included?"""
    def side(u: Point, v: Point) -> float:
        return (v[0] - u[0]) * (p[1] - u[1]) - (v[1] - u[1]) * (p[0] - u[0])
    turns = (side(a, b), side(b, c), side(c, a))
    return min(turns) >= 0 or max(turns) <= 0


def _cross(one, other) -> bool:
    """Do two lanes cross? Lanes meeting at a shared end don't."""
    if set(one) & set(other):
        return False
    return segments_intersect(*one, *other)


def cut_nodes(n_field: int, lanes) -> set[int]:
    """Field nodes whose loss would split the field (articulation points of the
    field-only graph). Homes are left out: this is about chokes inside the
    field, and a home's own lanes are its business (``_place_homes``)."""
    links: dict[int, set[int]] = {i: set() for i in range(n_field)}
    for a, b in lanes:
        if a < n_field and b < n_field:
            links[a].add(b)
            links[b].add(a)
    disc: dict[int, int] = {}
    low: dict[int, int] = {}
    cuts: set[int] = set()

    def visit(node: int, parent: int | None) -> None:
        disc[node] = low[node] = len(disc)
        children = 0
        for nxt in sorted(links[node]):
            if nxt not in disc:
                children += 1
                visit(nxt, node)
                low[node] = min(low[node], low[nxt])
                if parent is not None and low[nxt] >= disc[node]:
                    cuts.add(node)
            elif nxt != parent:
                low[node] = min(low[node], disc[nxt])
        if parent is None and children > 1:
            cuts.add(node)

    if n_field:
        visit(0, None)
    return cuts


def build_campaign(start: dt.date, games: list[dict], active: int,
                   rng: random.Random) -> dict:
    """The week's graph, as stored in ``campaigns.graph``. Pure given its inputs.
    Field maps are drawn within ``SIZE_BANDS``; homes from the whole pool,
    but for the configs a "?" re-deals (`rolled`)."""
    n_field, n_homes = field_count(active), home_count(active)
    pos, lanes, homes = _layout(n_field, n_homes, rng)   # before any build_state tunes config

    everything = families(games, start)
    rerolled = [family for family in everything if rolled(family.setup)]
    pool = [family for family in everything if not rolled(family.setup)]
    # Every (mode, seed) on the board, whatever its config: stricter than per
    # config, and a million seeds make the difference moot.
    taken = {(str(row.get("settings_json", {}).get("mode", "random")), int(row["seed"]))
             for row in games}
    total = n_field + len(homes)
    cuts = cut_nodes(n_field, lanes)
    open_field = [i for i in range(n_field) if i not in cuts] or list(range(n_field))
    count = min(rng.randint(MYSTERY_MIN, MYSTERY_MAX), len(open_field))
    mystery = set(rng.sample(open_field, count))

    # "?" nodes first, then the rest of the field within its size bands (the
    # "?" ones count toward them), then the homes from the whole pool but the
    # rolled families, which only a "?" deals.
    built: dict[int, tuple[dict, int]] = {index: _question(rerolled, rng, taken)
                                         for index in sorted(mystery)}
    limits = band_limits(n_field)
    counts = [0] * len(SIZE_BANDS)
    for index in mystery:
        counts[band_of(built[index][1])] += 1
    sized = [(family, band_of(Settings.from_dict(dict(family.setup)).system_count())) for family in pool]
    present = {band for _family, band in sized}
    plain_field = [i for i in range(n_field) if i not in mystery]
    for left, index in zip(range(len(plain_field), 0, -1), plain_field):
        allowed = _open_bands(counts, limits, left, present)
        candidates = [family for family, band in sized if band in allowed] or pool
        for _ in range(SEED_TRIES):
            built[index] = _from_families(candidates, rng, taken)
            if band_of(built[index][1]) in allowed:
                break
        counts[band_of(built[index][1])] += 1
    for index in range(n_field, total):
        built[index] = _from_families(pool, rng, taken)
    # The biggest field maps move onto the cut nodes, biggest first in id order;
    # the rest keep the order they were drawn in.
    plain = [i for i in range(n_field) if i not in mystery]
    plain_cuts = [i for i in sorted(cuts) if i not in mystery]
    by_size = sorted(plain, key=lambda i: -built[i][1])   # stable: ties keep draw order
    biggest = by_size[:len(plain_cuts)]
    setups = [built[i] for i in biggest] + [built[i] for i in plain if i not in biggest]
    for index, setup in zip(plain_cuts + [i for i in plain if i not in cuts], setups):
        built[index] = setup

    nodes = []
    for index in range(total):
        is_home = index >= n_field
        setup, systems = built[index]
        x, y = homes[index - n_field][1] if is_home else pos[index]
        nodes.append({
            "id": index,
            "kind": "home" if is_home else "field",
            "x": round(x), "y": round(y),
            "systems": systems,
            "mystery": index in mystery,
            "settings": setup,
        })
    lanes = [list(pair) for pair in lanes]
    lanes += [[entry, n_field + i] for i, (entries, _p) in enumerate(homes) for entry in entries]
    name_nodes(nodes, rng)
    return {"version": GRAPH_VERSION, "week_start": start.isoformat(), "nodes": nodes,
            "lanes": lanes, "allowance": {"per_day": moves_per_day(n_field)}}


def name_nodes(nodes: list[dict], rng: random.Random, craters=None) -> None:
    """Stamp a lunar crater's name and card on each node (``tools/craters.py``),
    drawn last so a name never moves a map, as ``mapgen._name_systems`` does for
    stars. Flavour only: a node stays keyed by its ``id``. With too few names
    (no Gazetteer export generated yet) every node goes unnamed, and the board
    calls it "Node 3" as before."""
    craters = CRATERS if craters is None else craters
    if len(craters) < len(nodes):
        return
    for node, name in zip(nodes, rng.sample(sorted(craters), len(nodes))):
        crater = craters[name]
        node["name"] = name
        node["lore"] = {"origin": crater.origin, "diameter_km": crater.diameter_km,
                        "approved": crater.approved}


def active_players(api: Supabase, start: dt.date, today: dt.date) -> int:
    """Distinct players with a counted score in the seven days before ``start``,
    or before ``today`` for a week made ahead, while the week before it still
    has a day to run."""
    end = min(start, today)
    lo, hi = (end - dt.timedelta(days=7)).isoformat(), end.isoformat()
    rows = api.select("counted_scores",   # dates: a '+00:00' offset would need escaping
                      f"select=user_id&submitted_at=gte.{lo}&submitted_at=lt.{hi}&order=id.asc")
    return len({row["user_id"] for row in rows})


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--week", help="make only this week (its Monday, YYYY-MM-DD); "
                        "default this week's and, from Sunday, next week's")
    parser.add_argument("--dry-run", action="store_true", help="print the graph, store nothing")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    url, key = credentials()
    if not url or not key:
        print(MISSING_CREDENTIALS, file=sys.stderr)
        return 2
    now = dt.datetime.now(dt.UTC)
    weeks = ([week_start(dt.datetime.fromisoformat(args.week).replace(tzinfo=dt.UTC))]
             if args.week else weeks_to_make(now))
    api = Supabase(url, key)
    games = None
    for start in weeks:
        if api.select("campaigns", f"select=week_start&week_start=eq.{start.isoformat()}"):
            print(f"campaign for {start} already exists — nothing to do")
            continue
        if games is None:
            games = api.select("games", "select=game_key,settings_json,seed,first_seen_at&order=game_key.asc")
        make_week(api, start, games, active_players(api, start, now.date()), args.dry_run)
    return 0


def make_week(api: Supabase, start: dt.date, games: list[dict], active: int, dry_run: bool) -> None:
    graph = build_campaign(start, games, active, random.Random())
    fields = sum(1 for n in graph["nodes"] if n["kind"] == "field")
    print(f"campaign {start}: {active} active last week -> {fields} field nodes, "
          f"{len(graph['nodes']) - fields} homes, {len(graph['lanes'])} lanes, "
          f"{graph['allowance']['per_day']} moves a day")
    if dry_run:
        print(json.dumps(graph, indent=1)[:4000])
        print("dry run — nothing written")
        return
    try:
        api.insert("campaigns", [{"week_start": start.isoformat(), "graph": graph}])
    except ApiError as err:
        if "409" in str(err) or "23505" in str(err):   # another run beat us to it
            print(f"campaign for {start} was written by another run")
            return
        raise
    print("stored")


if __name__ == "__main__":
    sys.exit(main())
