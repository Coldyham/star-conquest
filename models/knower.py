"""knower — thinker, but it reads its opponents' orders before they issue them.

Every seat's strategy is public: ``Player.ai_strategy`` names a function in
``ai.STRATEGIES`` and ``Player.ai_params`` holds that seat's tuning. Turns also
resolve *simultaneously* — ``engine._collect_orders`` hands every player the same
unmutated start-of-turn state and applies nothing until all of them have decided
— so an opponent's orders **cannot** depend on ours. Those two facts together mean
a bot can clone the board, call each rival's own ``decide``, and read off exactly
what they are about to do. There is no game-theoretic fixed point to solve: one
forward pass of their real code *is* the answer.

Everything is then expressed through a single object, the **post-launch board**:
a clone of the start-of-turn state with every predicted enemy order applied (via
``engine.apply_order``, so the sequential ship-deduction clamp is the engine's own)
but *not* advanced. On that board ``systems[x].ships`` is the garrison a rival will
be left holding and ``fleets`` includes the launches nobody has seen yet, on the
same ``turns_remaining`` clock thinker's helpers already use. So the planner below
is thinker's, reading ``post`` where thinker read ``state``. That buys:

  * **A turn of warning.** thinker only sees fleets already on a lane, so a strike
    lands with a turn less to answer it than knower gets, and a 1-turn strike is
    invisible to thinker until it has landed. The faster the ship-speed slider,
    the more of the game that is.
  * **A guard only where it is needed.** knower knows which systems are really
    being attacked and how hard, so it guards those and sends the rest forward.
  * **Snipes.** ``apply_order`` deducts at launch, so a system that sent its army
    somewhere is genuinely empty *this turn*. ``_required`` prices a target off
    ``_garrison`` — what will actually be left defending it.

Against a **human** seat none of this holds — their orders come from the shell, not
from code. knower models them as another of itself one level shallower (a blind
``_plan``, i.e. thinker-strength self-play) and by default lets that model only
ever *raise* a threat: it never relaxes a guard, never believes a human vacated a
system, and never plans around a human fleet spending itself. See ``TRUST_HUMAN``.

Contract: ``decide(state, pid) -> list[Order]``. Reads state, never mutates it, and
draws **nothing** from ``state.rng`` — every tie-break here is deterministic. Every
seat decides from the same start of the turn's rng (``engine.decide_seat``), so
predicting a rival from a copy of it is bit-exact, whichever side of us it sits.

--- Oracle: Off, Predict, Search, Council ----------------------------------- #

The seat's generic ``ai_params.aux`` knob (``AUX_LABEL``: *Oracle*) has four stops,
named in the menu by ``AUX_NAMES``:

    0   Off      no oracle at all — the blind ``_plan``, thinker-strength (not thinker)
    1   Predict  the one-turn oracle described above (the default, `config.AI_AUX`)
    2   Search   the oracle, then the board *played out* and scored, far enough
                 for every lane to land: the longest lane in current travel turns
                 plus ``LANE_CUSHION`` (`_horizon`)
    3   Council  Search with a learned judge and two more borrowed candidates
                 (actuary, evolved), each borrowed opening played on by the bot
                 that proposed it (`_council`; docs/design/council.md)

It used to be a depth slider, 0-12. Measured, a depth only paid once the horizon
covered the lanes and a fixed one was wrong somewhere — 12 was too long on 1-turn
lanes and too short on 26-turn ones — so the horizon is read off the map instead,
every decide (lanes shorten with `SHIP_SPEED_GROWTH_PCT`). Any stored value above 3
reads as Search (``AUX_OVER``), so an old setup or link keeps its meaning and its
digest: Council is reached only by its own value. A seat stored as ``council``
plays here (`ai.LEGACY`).

Search is a **search over openings**. ``engine.end_turn`` is drivable on a clone, so
``_rollout`` steps one ply of one line: every candidate opening is played on the
root board, each line is then played on by the blind default plan (``_advance``) to
the horizon, and ``_evaluate`` scores where each one ends up. The branching is at
the root only, and four things keep that sound:

  * **The root is the only ply worth branching.** Below it the one-ply score that
    would pick a continuation cannot see a launch land (ships in transit count at
    full value), so the default won 97-100% of deeper nodes and branching them
    changed no root pick at 1 ly/turn. Spending that work on more *openings*
    instead is what measured stronger — see docs/design/knower.md.
  * **Candidates come from a threaded ``Posture``, not patched globals.** Patching
    would be process-wide and corrupt the ``_blind`` self-model and every other
    knower seat in the game.
  * **Common random numbers.** Every line on a ply gets the same state-derived
    rng, so a score gap reflects the plan rather than the dice, and the real stream
    is left untouched.
  * **Rolled turns play every oracle seat by its stand-in**, ours included
    (``_rollout_decide``): its module's ``stand_in_params``, else the blind
    planner, rather than a full prediction sweep per rolled turn. Our own future
    play is understated, but identically for every candidate.

``EXTERNAL_CANDIDATES`` names bots whose ``decide`` is run *for our own seat* and
offered as an opening (`_external_plan`), so the search compares moves knower's
own four phases cannot express.

Work is *iteration*-bounded, so the same board plans the same way:

    rollouts per ply = candidates

linear in the horizon and **linear in the candidate count**. ``SEARCH_BUDGET_S`` and
``ORACLE_BUDGET_S`` are catastrophe guards on top of that bound; tripping one makes
the plan depend on the wall clock. What the search costs on a given setup, and
where the guard trips, is ``estimated_decide_ms`` and ``setup_warning`` below.

Measurements behind every choice here — what the oracle wins, the depth curve, the
borrowed candidates, what was built and removed, the cost tables — are in
docs/design/knower.md.
"""

from __future__ import annotations

import copy
import heapq
import math
import random
import sys
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field, replace

from starconquest import ai, combat, config, engine
from starconquest.model import Order

# Lets a sibling oracle bot recognise us (and us it) so two of them proxy each
# other with a stand-in instead of recursing. See `_surrogate`.
IS_ORACLE = True

# --- tunables vendored from thinker ----------------------------------------- #
# Identical to thinker's but for `RESERVE_FLOOR` (thinker keeps 1), so a
# knower-vs-thinker result mostly measures the oracle, not a re-tune. See
# thinker.py for how these were fitted. The pads sit
# over `combat`'s live break-even edge and the absolutes floor it, so a fight is
# priced against the jitter and defender-advantage actually in force — at their
# defaults the tuned figures win and every number here is what it always was.
# Unlike thinker there is no swing floor: below 0.10 jitter knower measured level or
# better at every stop pricing the real one (docs/design/bots.md, "The floor at low
# jitter, re-measured").
DEFEND_PAD = 0.05
NEUTRAL_PAD = 0.05
NEAR_PAD = 0.02
NEUTRAL_MARGIN = 1.3
ENEMY_NEAR = 1.3
ENEMY_FAR = 1.9
OVERWHELM = 2.0
RESERVE_FLOOR = 0
FRONTIER_GUARD = 0.3            # now applied only against seats we *can't* predict

# --- knower's own ----------------------------------------------------------- #
# thinker pads its margins because it cannot see this turn's launches. Inside the
# known horizon the oracle already has every fleet that can arrive, so the only
# thing left to cover is the combat jitter itself.
KNOWN_MARGINS = True            # False reverts to thinker's padded margins
KNOWN_ATTACK_PAD = 0.02
KNOWN_DEFEND_PAD = 0.02

# `_richness` also peeks one hop past the system it is pricing, at this weight, so a
# poor system guarding a rich one is valued as the gateway it is. Not an oracle
# change — thinker would benefit too — just not ported back without its own
# measurement.
BEYOND_DECAY = 0.35

TRUST_HUMAN = False             # True lets a human-seat prediction relax guards and
                                # justify snipes, as if they were a bot. Off by
                                # default: a real human is not obliged to comply.
TRUST_STAND_INS = True          # Believe an oracle seat's `stand_in_params` as if
                                # it were the seat itself. Off: it may only raise a
                                # threat, as for a person.

# --- search ----------------------------------------------------------------- #
# The mode comes from the seat's generic `ai_params.aux` knob (config.AI_AUX, whose
# 1.0 default is what keeps an untuned seat on the plain one-turn oracle).
SEARCH_DEPTH_DEFAULT = 1        # what a malformed or absent `aux` falls back to
SEARCH_DEPTH_MAX = 2            # Off, Predict, Search: the depths a stop plays at
COUNCIL = 3                     # the stop past Search, which searches as Search does
LANE_CUSHION = 5                # plies searched past the longest lane (`_horizon`)
HORIZON_MAX = 60                # an iteration bound for a pathological hand map;
                                # `SEARCH_BUDGET_S` stops a real one long before
SEARCH_WIDTH = 2                # candidate postures offered as openings

# Candidate plans borrowed whole from *other* registered bots and rolled out beside
# our own postures. `POSTURE_VARIANTS` can only ever say "knower, more or less
# aggressive"; a rival's `decide` can propose a move the four phases below
# structurally cannot express — rusherplus throws every garrison at its weakest
# neighbour at once, the heuristic hoards where knower would spend, marshal and
# thinker at Claudebot price fights their own way. None is usually the pick, and
# none has to be: the search only takes one that *outscores* the default. (name,
# aux) pairs, not functions, and resolved lazily in `_external_plan` — models/
# files import in sorted filename order, so `marshal` and `rusherplus` are not in
# `ai.STRATEGIES` yet when this line runs. An aux of None is `config.AI_AUX`, the
# documented "untuned".
EXTERNAL_CANDIDATES = (("rusherplus", None), ("heuristic", None), ("marshal", None),
                       ("thinker", 0.0))

# What the AI tab's generic aux slider is called when this bot holds the seat, the
# range/step it offers and what each stop is called (`ai.aux_spec`/`ai.aux_names`
# read these; see models/README.md). ``AUX_OVER`` is the stop a stored value past
# the top reads as (`ai.aux_over`): Search, as it did before Council was added.
AUX_LABEL = "Oracle"
AUX_RANGE = (0, COUNCIL, 1)
AUX_INT = True
AUX_NAMES = ("Off", "Predict", "Search", "Council")
AUX_OVER = SEARCH_DEPTH_MAX

# A second budget, kept separate from ORACLE_BUDGET_S so depth 1 stays byte-exact.
# Checked *between plies*, so every line is the same depth whenever it fires and the
# comparison stays fair; there is always a whole plan to return. 150 ms is about as
# long as a turn may stall in a human game. Tripping it makes the plan depend on the
# wall clock, and large maps at high depth trip it on every decide — see
# `estimated_decide_ms`, and `setup_warning`, which tells the menu so.
SEARCH_BUDGET_S = 0.150

# Multiplier applied to *both* wall-clock guards at call time, for a caller with
# no one waiting on it. Both budgets above are sized for the WASM build, where the
# alternative to stopping is freezing the browser tab — a constraint an offline
# batch run simply does not have. Raising it there is not a loosening: these guards
# are the only thing in this bot that is not iteration-bounded, so a run that never
# trips them is *more* reproducible than one that might, which is what the
# leaderboard's cached results need (`tools/bot_replay.py`).
#
# Left at 1.0 for every ordinary caller, so a game — in a browser, on a desktop, in
# the test suite — behaves exactly as it always has. `ai.set_budget_scale` is the
# one writer; see models/README.md.
BUDGET_SCALE = 1.0

# Terminal position value. Production dominates: it is the only term that compounds.
EVAL_PRODUCTION = 10.0
EVAL_SYSTEMS = 1.0
EVAL_SHIPS = 0.15
EVAL_DECIDED = 1000.0           # winning/losing outranks any amount of material

_SALT_ROLLOUT = 7               # keeps rollout rngs clear of `_priv`'s other users
_SALT_EXTERNAL = 11             # ...and one per `EXTERNAL_CANDIDATES` entry, from here

# --- setup cost (`ply_ms`, `setup_warning`) --------------------------------- #
COST_REF_NODES = 40
COST_PLY_MS = 7.2               # 75th-percentile ply at 40 nodes, 2 seats, 6 ly/turn
COST_NODES_EXP = 1.0
COST_SEATS_EXP = 0.28
COST_SPEED_EXP = -0.41          # slow ships keep more fleets in flight to simulate
COST_ROOT_PLIES = 1.1           # the root also builds every candidate's plan
WARN_TURN_MS = 1000.0           # knower thinking per turn, summed over its seats


@dataclass(frozen=True)
class Posture:
    """The planner's tunables, bundled so a search can vary them per candidate.

    Patching the module globals instead would be process-wide: it would corrupt the
    `_blind` self-model used to predict rivals, and every other knower seat in the
    game. Threading a value keeps a candidate plan's aggression local to that
    candidate. Built by `_posture` from the globals *at call time*, so the globals
    above stay the real tunables and nothing is frozen at import.
    """

    reserve_floor: int
    frontier_guard: float
    defend_margin: float
    neutral_margin: float
    enemy_near: float
    enemy_far: float
    overwhelm: float
    beyond_decay: float
    known_margins: bool
    known_attack: float
    known_defend: float


def _posture() -> Posture:
    """The default posture, read live from the module globals — and, for the four
    margins, from the two combat knobs, which are menu sliders a match may be
    played on any setting of. Every margin here is floored at the break-even
    multiple for its side of the fight, so a `POSTURE_VARIANTS` override is the
    only way to end up below it, and that at least is deliberate."""
    attack, defend = combat.edge_attacking(), combat.edge_defending()
    return Posture(
        reserve_floor=RESERVE_FLOOR,
        frontier_guard=FRONTIER_GUARD,
        defend_margin=defend + DEFEND_PAD,
        neutral_margin=max(NEUTRAL_MARGIN, attack + NEUTRAL_PAD),
        enemy_near=max(ENEMY_NEAR, attack + NEAR_PAD),
        enemy_far=max(ENEMY_FAR, attack + NEAR_PAD),
        overwhelm=OVERWHELM,
        beyond_decay=BEYOND_DECAY,
        known_margins=KNOWN_MARGINS,
        known_attack=attack + KNOWN_ATTACK_PAD,
        known_defend=defend + KNOWN_DEFEND_PAD,
    )


# Candidate stances, as overrides on the default. Index 0 must stay `{}` — it is the
# tuned default, and the search only prefers another candidate that outscores it.
POSTURE_VARIANTS = (
    {},
    {"frontier_guard": 0.6, "reserve_floor": 2},                    # timid
    # --- below here is outside `SEARCH_WIDTH` and not currently searched --------- #
    # Every ply costs one rollout per candidate, so a candidate has to earn its slot
    # in picks; see docs/design/knower.md, "Borrowed candidates".
    {"frontier_guard": 0.0, "enemy_near": 1.15, "enemy_far": 1.5},  # all-in
    {"beyond_decay": 0.8},                                          # push for depth
    {"enemy_near": 1.6, "enemy_far": 2.2},                          # only sure strikes
)

# A pathological opponent cannot be *interrupted* in pure Python (no threads, no
# signals on WASM), so the only defence is to stop asking the rest of them once the
# turn has already cost too much. Whatever we then failed to predict simply stays
# untrusted, and `_pessimistic_owners` hedges against it the way thinker would.
# Deliberately ~100x the measured cost of a real turn (knower 0.49 ms on a 24-node
# board; every other bot in the roster decides in 6-21 us), so this is dead code
# against any sane opponent. Tripping it does make this turn's plan depend on the
# wall clock, which beats freezing the browser tab. Scaled by `BUDGET_SCALE` at
# call time, so an offline runner can lift it out of the way entirely.
ORACLE_BUDGET_S = 0.050

_TRUSTED, _UNTRUSTED = True, False

# Re-entrancy depth. Single-threaded codebase, so a module global is sound. This
# is the backstop that makes recursion impossible even between two *different*
# oracle modules, which `_surrogate`'s identity check cannot see.
_DEPTH = 0

# Last oracle built and last exception swallowed, for tests and debugging. Pure
# records — the planner reads neither. `LAST_ERROR` exists because `decide` has to
# catch everything (nothing upstream does), and a bug that silently downgrades
# knower to blind play would otherwise look exactly like a bot that is merely weak.
LAST_ORACLE = None
LAST_ERROR = None


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
@dataclass
class Oracle:
    """What the rest of this turn looks like, as far as it can be known."""

    post: object                      # start-of-turn board + every predicted launch
    trusted: set[int]                 # owners whose post-launch garrisons we believe
    launched: dict[int, int]          # system id -> ships it sends away this turn
    # Pure records, for tests and debugging — the planner reads neither.
    seats: dict[int, str] = field(default_factory=dict)      # pid -> how it was predicted
    orders: dict[int, list] = field(default_factory=dict)    # pid -> predicted orders


def decide(state, pid):
    """Plan against a forecast of every other seat. Never raises.

    The stop comes from the seat's own `ai_params.aux`: 0 is the blind planner, 1
    the plain one-turn oracle, 2 the oracle plus a search over openings, and 3
    that search with a learned judge and more borrowed candidates (`_council`).
    """
    if _DEPTH:
        # Someone is predicting *us*. Answer as the blind planner: it terminates,
        # and it is the same self-model we use for seats we cannot read.
        return _plan(state, pid, None)

    stop = _seat_stop(state.players[pid]) if pid in state.players else SEARCH_DEPTH_DEFAULT
    if stop == COUNCIL:
        return _council(state, pid)
    return _decide(state, pid, stop)


def _decide(state, pid, depth):
    """`decide` at ``depth`` (0 Off, 1 Predict, 2 Search), once nobody is
    predicting us."""
    global _DEPTH, LAST_ERROR

    if depth <= 0:
        # No oracle at all. Kept ahead of `_build_oracle` so depth 0 costs nothing.
        return _plan(state, pid, None)

    _DEPTH += 1
    try:
        orc = _build_oracle(state, pid)
    except Exception as exc:              # noqa: BLE001 — an oracle is only a luxury
        orc, LAST_ERROR = None, exc
    finally:
        _DEPTH -= 1

    try:
        if depth > 1:
            # `_rollout_decide` resolves each seat itself and routes oracles to
            # `_blind`, so nothing here re-enters us today. The guard stays up across
            # the search anyway: it is the backstop for a rolled seat that calls back
            # into `decide`, which `_surrogate`'s identity check cannot see.
            _DEPTH += 1
            try:
                root = _search(state, pid, orc, _horizon(state),
                               time.perf_counter() + SEARCH_BUDGET_S * BUDGET_SCALE)
                return root if _COUNCIL else _flee(state, orc, pid, root)
            finally:
                _DEPTH -= 1
        return _plan(state, pid, orc)
    except Exception as exc:              # noqa: BLE001
        # Nothing upstream catches a bot (engine.py:101, starconquest/main.py:300 both call it
        # bare), so a crash here would take the whole game down.
        LAST_ERROR = exc
        try:
            return _plan(state, pid, orc)
        except Exception as exc2:         # noqa: BLE001
            LAST_ERROR = exc2
            try:
                return _plan(state, pid, None)
            except Exception as exc3:     # noqa: BLE001
                LAST_ERROR = exc3
                return []


# --------------------------------------------------------------------------- #
# The oracle
# --------------------------------------------------------------------------- #
def _build_oracle(state, me):
    """Run every other seat's decision function and fold the result into a board.

    Every seat decides from the same start of ``state.rng``
    (``engine.decide_seat``), and that start is where the rng stands as we are
    asked, so each bot seat is predicted from its own copy of it and its orders
    come out bit-exact, before us in seat order or after. A person's seat is
    modelled from a private rng, since what it plays never came from one.
    """
    global LAST_ORACLE

    deadline = time.perf_counter() + ORACLE_BUDGET_S * BUDGET_SCALE
    post = _clone(state, _priv(state, me, 1))
    orc = Oracle(post=post, trusted={0}, launched=defaultdict(int))  # neutrals never launch

    start = state.rng.getstate()
    for q in sorted(state.players):
        player = state.players[q]
        if q == me or player.is_neutral or not player.alive:
            continue
        if time.perf_counter() > deadline:
            break                     # out of budget: the rest stay untrusted
        if player.is_human:
            _predict_seat(state, orc, me, q, _priv(state, q, 4), "modelled")
            continue
        rng = random.Random()
        rng.setstate(start)
        _predict_seat(state, orc, me, q, rng, "exact")

    LAST_ORACLE = orc
    return orc


def _predict_seat(state, orc, me, q, rng, label):
    """Predict seat ``q`` and fold its launches into ``orc``. True if faithful."""
    player = state.players[q]
    if player.is_neutral or not player.alive:
        return True                       # the engine skips it too — no draws, no orders

    fn, params, trustworthy = _surrogate(player)
    probe = _clone(state, rng)
    fingerprint = _fingerprint(probe)

    try:
        orders = _run(fn, params, probe, q) or []
    except Exception:                     # noqa: BLE001 — a broken rival is their problem
        orc.seats[q] = "raised"
        return False

    # Out of contract (models/README.md:22). Its orders may still be sane, but it
    # has proved it can corrupt a board, so believe nothing it implies.
    mutated = _fingerprint(probe) != fingerprint
    if mutated:
        trustworthy = _UNTRUSTED

    if trustworthy:
        orc.trusted.add(q)
        orc.seats[q] = "stand-in" if params is not None else label
    else:
        orc.seats[q] = "mutated" if mutated else "modelled"
    orc.orders[q] = list(orders)

    _apply_predicted(orc, me, q, orders)
    return bool(trustworthy)


def _surrogate(player, human=None):
    """(fn, params, trustworthy) — what will really decide this seat, the params to
    run it at (None: the seat's own), and can we believe it.

    A human seat is decided by a person, not by code, so it is modelled as another
    knower one level shallower and trusted only under `TRUST_HUMAN`. ``human``
    overrides ``player.is_human``, which a rollout board has cleared.

    A seat that predicts is played by its nearest version that doesn't
    (`_stand_in`), trusted under `TRUST_STAND_INS` when its module named one, and
    never when it falls back to `_blind`. Our own strategy is played by `_blind` —
    under whatever filename it was registered as — which is what keeps two knower
    seats from recursing.

    The one case where the model is *exact* is a **depth-0** seat of our own module:
    its whole algorithm is `_plan(state, pid, None)`, which is precisely what
    `_blind` computes. So that seat is predicted the same way but believed, which
    frees the guard `_pessimistic_owners` would otherwise pin against it and lets
    `_garrison` price its vacated systems honestly. A depth-0 seat of a *different*
    oracle module cannot get that, because its blind planner is not ours.
    """
    if player.is_human if human is None else human:
        return _blind, None, (_TRUSTED if TRUST_HUMAN else _UNTRUSTED)
    # Resolve exactly as ai.decide does, so even a stale strategy name is predicted
    # correctly: the engine will fall back to the heuristic too. A legacy name is
    # its family at its stop (`ai.canonical`), and is run at that stop.
    name, aux = ai.canonical(player.ai_strategy, player.ai_params.aux)
    params = None
    if name != player.ai_strategy:
        player = copy.copy(player)
        player.ai_strategy, player.ai_params = name, replace(player.ai_params, aux=aux)
        params = player.ai_params
    fn = ai.STRATEGIES.get(name, ai.compute_orders)
    if fn is decide:
        # A Council seat also believes a knower seat below Council
        # (docs/design/bot-families.md).
        believed = _seat_depth(player) == 0 or (_COUNCIL and _seat_stop(player) < COUNCIL)
        return _blind, None, (_TRUSTED if believed else _UNTRUSTED)
    if _is_oracle(fn, player):
        fn, params = _stand_in(fn, player)
        return fn, params, (TRUST_STAND_INS and fn is not _blind)
    return fn, params, _TRUSTED


def _stand_in(fn, player):
    """(fn, params) to play a seat that predicts: its own module at the params its
    ``stand_in_params(player)`` names, or `_blind` when it names none, names
    params that still predict (which would recurse), or raises."""
    if fn is decide:
        return _blind, None
    if not _has_stand_in(fn):
        return _blind, None
    try:
        params = sys.modules[fn.__module__].stand_in_params(player)
        if params is None:
            return _blind, None
        proxy = copy.copy(player)
        proxy.ai_params = copy.copy(params)
        if _is_oracle(fn, proxy):
            return _blind, None
    except Exception:                     # noqa: BLE001 — a broken hook is their bug
        return _blind, None
    return fn, proxy.ai_params


def _has_stand_in(fn) -> bool:
    module = sys.modules.get(getattr(fn, "__module__", "") or "")
    return callable(getattr(module, "stand_in_params", None))


def _run(fn, params, state, q):
    """``fn`` deciding seat ``q`` of ``state``, a board of ours, as if the seat held
    ``params`` (None: as it is)."""
    if params is None:
        return fn(state, q)
    seat = state.players[q]
    held, seat.ai_params = seat.ai_params, copy.copy(params)
    try:
        return fn(state, q)
    finally:
        seat.ai_params = held


def _is_oracle(fn, player=None):
    """Is ``fn`` an oracle that must be proxied rather than called?

    Depth is per *seat*, not per module, so a module-level ``IS_ORACLE`` cannot
    describe a game holding both a depth-0 and a depth-3 seat of the same bot. A
    module may therefore also export ``is_oracle_seat(player) -> bool``, which is
    preferred when present; the flag is the fallback for anything that doesn't.
    """
    module = sys.modules.get(getattr(fn, "__module__", "") or "")
    per_seat = getattr(module, "is_oracle_seat", None)
    if player is not None and callable(per_seat):
        try:
            return bool(per_seat(player))
        except Exception:                 # noqa: BLE001 — a broken probe is their bug
            pass
    return bool(getattr(module, "IS_ORACLE", False))


def _seat_depth(player) -> int:
    """This seat's oracle depth, from its generic ``ai_params.aux`` knob.

    0 = Off (the blind planner), 1 = Predict (the plain one-turn oracle), 2 = Search
    (the oracle plus a `_horizon` of rollout), which Council searches at too.
    """
    return _depth_of(getattr(player, "ai_params", None))


def _depth_of(params) -> int:
    return min(SEARCH_DEPTH_MAX, _stop_of(params))


def _stop_of(params) -> int:
    """The stop ``params.aux`` reads as: its whole part, clamped below at Off; a
    value past Council is ``AUX_OVER`` (Search), which is what every depth past 1
    meant when this was a depth slider, so Council is reached only by its own
    value. Tolerant by design: a hand-edited token or a seat with no params at
    all must never take a bot down, so anything unreadable is
    ``SEARCH_DEPTH_DEFAULT``."""
    try:
        stop = int(params.aux)
        if params.aux > COUNCIL:
            return AUX_OVER
        return max(0, stop)
    except Exception:                     # noqa: BLE001
        return SEARCH_DEPTH_DEFAULT


def _horizon(state) -> int:
    """Plies a Search seat plays out: the longest lane on the board, in *current*
    travel turns, plus ``LANE_CUSHION``.

    A launch is only priced once it lands — `_material` counts ships in transit at
    full value — so a horizon shorter than the lanes cannot tell a good opening from
    a bad one, and one far longer mostly compounds the blind rollout's model of our
    own later play. Read per decide rather than once, because
    `SHIP_SPEED_GROWTH_PCT` shortens every lane as the game goes on.
    """
    longest = max((state.travel_turns(a, b) for a, nbrs in state.adjacency.items()
                   for b in nbrs), default=1)
    return max(1, min(HORIZON_MAX, longest + LANE_CUSHION))


# --------------------------------------------------------------------------- #
# What a setup costs, for the menu's warning
# --------------------------------------------------------------------------- #
def ply_ms(nodes: int, seats: int, ship_ly: float) -> float:
    """CPU ms one search ply (every opening's line played on by one turn)
    typically costs — a bad-but-ordinary turn, the 75th percentile over a game —
    on native CPython. Fitted to the grid in docs/design/knower.md, "Cost per
    decide"; the browser build is slower."""
    return (COST_PLY_MS
            * (max(1, nodes) / COST_REF_NODES) ** COST_NODES_EXP
            * (max(2, seats) / 2) ** COST_SEATS_EXP
            * (max(1.0, ship_ly) / 6) ** COST_SPEED_EXP)


def _search_run(ply: float, plies: int, root_extra: float = 0.0) -> tuple[int, float]:
    """(plies reached, ms spent) by a ``plies``-deep search whose ply costs ``ply``,
    mirroring `_search`: the root rolls each candidate out once and builds its
    plan, `COST_ROOT_PLIES` of a ply plus ``root_extra`` (the forecast's calls
    to rival bots), and ``SEARCH_BUDGET_S`` is checked before each ply after
    it, so the ply that crosses the budget still runs."""
    if plies <= 0:
        return 0, 0.0
    spent, reached = ply * COST_ROOT_PLIES + root_extra, 1
    while reached < plies and spent <= SEARCH_BUDGET_S * 1000:
        spent += ply
        reached += 1
    return reached, spent


def estimated_decide_ms(nodes: int, seats: int, ship_ly: float, plies: int,
                        rival_ms: float = 0.0) -> float:
    """Typical CPU ms of one Search decide ``plies`` deep with no guard to stop it.
    Off and Predict run no search, and cost a few ms at any size the menu allows.
    ``rival_ms`` is one call to every rival bot that declares a cost (`_rivals`)."""
    if plies <= 0:
        return 0.0
    ply = ply_ms(nodes, seats, ship_ly) + _lines() * rival_ms
    return ply * (plies - 1 + COST_ROOT_PLIES) + rival_ms


def _lines() -> int:
    """Lines a Search rolls out: one per candidate opening (`_candidates`)."""
    return SEARCH_WIDTH + len(EXTERNAL_CANDIDATES)


def _rivals(settings, seats, people) -> dict[str, tuple[int, float]]:
    """The rival bots a Search seat on this setup will run, and what they cost:
    ``{name: (seats, ms of one call summed over them)}``, from `ai.decide_ms`.

    `ply_ms` was fitted against bots that answer in microseconds, so it holds
    nothing for a rival that thinks. Every rolled turn of every line runs each
    rival bot's `decide` (`_rollout_decide`), and the forecast runs it once more,
    so a slow rival is paid for `_lines()` times a ply. An oracle seat is run at its
    `_stand_in` params, so it is counted at what its bot declares. Not counted: a
    person (modelled with `_blind`), another knower seat or an oracle with no
    ``stand_in_params`` (proxied with `_blind` too, which `ply_ms` already holds), a
    bot that declares no cost, and a ``random`` seat whose seed is not fixed yet,
    since nobody knows its bot.
    """
    from starconquest.settings import RANDOM_STRATEGY, resolve_strategy   # core; import on use
    out: dict[str, tuple[int, float]] = {}
    for seat in range(1, settings.players + 1):
        if seat in seats or seat in people:
            continue
        name = settings.seat_strategy(seat)
        if name == RANDOM_STRATEGY:
            if settings.seed is None:
                continue
            name = resolve_strategy(name, settings.seed, seat)
        fn = ai.STRATEGIES.get(ai.family(name))
        if fn is None or fn is decide or (_is_oracle(fn) and not _has_stand_in(fn)):
            continue
        ms = ai.decide_ms(name, settings, seat)
        if ms > 0:
            count, total = out.get(name, (0, 0.0))
            out[name] = (count + 1, total + ms)
    return out


def _longest_lane(settings) -> int:
    """The longest lane this setup generates, in turns at its starting ship speed —
    what `_horizon` will read on turn one. Off the same survey the menu's Advanced
    tab reports (`settings.lane_lengths`), so a random seed is priced on a sample
    of maps rather than on one of them."""
    from starconquest.settings import lane_lengths, lane_turns   # core; import on use
    spread = lane_turns(lane_lengths(settings), settings.ship_ly_per_turn)
    return spread[2] if spread else 1


def _sees_lanes_from(settings, nodes: int, rival_ms: float = 0.0) -> int | None:
    """With ship-speed growth on, the first turn a Search seat's guarded search
    reaches past the setup's longest lane, or None if it never does before speed
    tops out. The turn-one figures above are the slowest the game gets; this is
    how long that lasts. Mirrors `config.ship_speed` off the *setup's* knobs,
    since `config` still holds the previous game's until `build_state` applies
    them."""
    from starconquest import config
    from starconquest.settings import lane_lengths   # core; import on use
    lengths = lane_lengths(settings)
    base, rate = settings.ship_ly_per_turn, 1.0 + settings.ship_speed_growth_pct / 100.0
    if not lengths or rate <= 1.0 or base >= config.SHIP_SPEED_MAX:
        return None
    longest_ly = max(lengths)
    full = math.ceil(math.log(config.SHIP_SPEED_MAX / base, rate))
    for turn in range(full + 1):
        speed = min(config.SHIP_SPEED_MAX, base * rate ** turn)
        longest = max(1, math.ceil(longest_ly / speed))
        plies = max(1, min(HORIZON_MAX, longest + LANE_CUSHION))
        ply = ply_ms(nodes, settings.players, speed) + _lines() * rival_ms
        if _search_run(ply, plies, rival_ms)[0] >= longest:
            return turn
    return None


def setup_warning(settings, seats, people=()) -> list[str]:
    """The menu's warning (`ai.setup_warning`) for every searching seat in
    ``seats``: Search's (`_search_warning`) and Council's (`_council_warning`)."""
    council = [seat for seat in seats if _stop_of(settings.seat_params(seat)) == COUNCIL]
    return (_search_warning(settings, seats, people)
            + (_council_warning(settings, council, seats, people) if council else []))


def _search_warning(settings, seats, people=()) -> list[str]:
    """The menu's warning (`ai.setup_warning`): lines when a Search seat on this
    setup would be cut off before its own launches land, or would stall a turn
    too long. ``people`` are the seats a person holds; every other seat is a bot
    whose own thinking a Search seat pays for (`_rivals`).

    Clipping alone is not worth a warning. Past the lanes, extra horizon is the
    cushion, and losing some of it costs little; short of the longest lane the
    search cannot price a launch it makes, which is the whole of what it is for.
    """
    searchers = [seat for seat in seats if _stop_of(settings.seat_params(seat)) == SEARCH_DEPTH_MAX]
    if not searchers:
        return []
    drawn = settings.custom_map is not None
    nodes = len(settings.custom_map.nodes) if drawn else settings.nodes
    longest = _longest_lane(settings)
    plies = max(1, min(HORIZON_MAX, longest + LANE_CUSHION))
    rivals = _rivals(settings, set(seats), set(people))
    rival_ms = sum(ms for _, ms in rivals.values())
    ply = ply_ms(nodes, settings.players, settings.ship_ly_per_turn) + _lines() * rival_ms
    reach, one = _search_run(ply, plies, rival_ms)
    turn_ms = one * len(searchers)
    clipped = reach < longest
    if not clipped and turn_ms < WARN_TURN_MS:
        return []
    need = _secs(estimated_decide_ms(nodes, settings.players, settings.ship_ly_per_turn, plies,
                                     rival_ms))
    lines = [f"Knower searching {plies} turns ahead on {nodes} systems would need ~{need} a turn"]
    if rivals:
        who = ", ".join(name.capitalize() if count == 1 else f"{count} {name.capitalize()} seats"
                        for name, (count, _) in sorted(rivals.items()))
        lines.append(f"It replays {who} on every turn it looks ahead, "
                     f"adding ~{_secs(_lines() * rival_ms)} to each")
    if clipped:
        lines.append(f"It stops thinking at {_secs(SEARCH_BUDGET_S * 1000)}, so it will "
                     f"look about {reach} turn{'' if reach == 1 else 's'} ahead, "
                     f"short of its {longest}-turn lanes")
        if settings.ship_speed_growth_pct > 0:
            # Every figure above is turn one's, the slowest the game gets.
            clear = _sees_lanes_from(settings, nodes, rival_ms)
            lines.append("That is at the start: ships speed up, and from about turn "
                         f"{clear} it looks past its lanes" if clear is not None else
                         "Ships speed up, but not enough for it to see past its lanes")
    if turn_ms >= WARN_TURN_MS or len(searchers) > 1:
        who = "1 Knower seat" if len(searchers) == 1 else f"{len(searchers)} Knower seats"
        lines.append(f"{who} on Search: about {_secs(turn_ms)} per turn to resolve, "
                     "longer in a browser")
    smaller = "use a smaller map" if drawn else "reduce System count"
    lines.append(f'Set Knower\'s Oracle to "Predict", {smaller} or increase ship speed '
                 "to avoid this")
    if rivals and _search_run(ply - _lines() * rival_ms, plies)[0] > reach:
        names = " or ".join(name.capitalize() for name in sorted(rivals))
        lines.append(f"A faster bot in place of {names} (AI tab) also helps")
    return lines


def _secs(ms: float) -> str:
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


def is_oracle_seat(player) -> bool:
    """Public: does this seat actually run an oracle? False at depth 0.

    Read by sibling oracle bots (and by our own `_is_oracle`) in preference to the
    module-level ``IS_ORACLE`` flag. Part of the drop-in contract — see
    models/README.md.
    """
    return _seat_depth(player) >= 1


def stand_in_params(player):
    """Public: the params of this seat's nearest version that doesn't predict, which
    is Oracle: Off. A sibling oracle runs us at these rather than at our own. Part
    of the drop-in contract — see models/README.md.

    None for a Council seat, which a sibling oracle models with its own blind
    planner."""
    if _seat_stop(player) == COUNCIL:
        return None
    return replace(player.ai_params, aux=0.0)


def _seat_stop(player) -> int:
    return _stop_of(getattr(player, "ai_params", None))


def _blind(state, pid):
    """The self-model: knower with the oracle removed, i.e. thinker-strength."""
    return _plan(state, pid, None)


def _apply_predicted(orc, me, seat, orders):
    """Fold one seat's predicted orders into the post-launch board.

    Uses ``engine.apply_order`` rather than reimplementing it, so the validation and
    the running per-source clamp (engine.py:40-50) are the engine's own — a bot that
    over-commits one garrison is clamped here exactly as it will be for real.

    Orders naming anyone but ``seat`` as owner are dropped, mirroring the engine's
    ``_own_orders``: a seat commands its own ships and nothing else, so honouring
    them here would predict a fleet the engine is about to refuse. The redundant
    "never a system we own" check is deliberate belt-and-braces — the cost is nil and
    silently losing our own garrison off the planning board would be a bad failure.
    """
    for order in orders:
        try:
            if order.owner_id != seat or order.owner_id == me:
                continue
            src = orc.post.systems.get(order.source_id)
            if src is None or src.owner_id == me:
                continue
            before = src.ships
            if engine.apply_order(orc.post, order) is not None:
                orc.launched[src.id] += before - src.ships
        except Exception:                 # noqa: BLE001 — malformed order object
            continue


def _clone(state, rng):
    """A private copy of the board, cheap enough to make one per prediction.

    Per-object ``copy.copy`` rather than ``copy.deepcopy`` — measured 0.10 ms
    against 1.34 ms at 24 nodes, ~14x, which matters on the WASM build — with every
    mutable container rebuilt so a rival cannot reach the real state through one.
    ``lanes`` is shared by reference: it is immutable in practice, and nothing reads
    it but ``rebuild_topology``.
    """
    clone = copy.copy(state)
    clone.systems = {sid: copy.copy(s) for sid, s in state.systems.items()}
    for s in clone.systems.values():
        s.neighbors = list(s.neighbors)
    clone.fleets = [copy.copy(f) for f in state.fleets]
    clone.players = {pid: copy.copy(p) for pid, p in state.players.items()}
    for p in clone.players.values():
        p.ai_params = copy.copy(p.ai_params)
    clone.adjacency = {sid: dict(nbrs) for sid, nbrs in state.adjacency.items()}
    clone.rng = rng
    return clone


def _fingerprint(state):
    """Everything a prediction is allowed to leave untouched."""
    return (
        tuple((s.id, s.owner_id, s.ships, s.prod_progress) for s in state.systems.values()),
        tuple((f.owner_id, f.source_id, f.dest_id, f.ships, f.turns_remaining)
              for f in state.fleets),
    )


def _priv(state, pid, salt):
    """A private rng derived from the state alone.

    Never the clock, never ``id()``, never ``hash()`` of a string — all three
    would have the same board plan differently from one run to the next, so a
    measurement (and a rival's prediction of us) would stop meaning anything.
    """
    return random.Random((state.seed * 1000003 + state.turn * 9176 + pid * 31 + salt) & 0x7FFFFFFF)


# --------------------------------------------------------------------------- #
# The search — roll candidate plans forward and keep the best
# --------------------------------------------------------------------------- #
def _material(state, pid) -> tuple[int, int, float]:
    """``(systems, ships incl. in-transit, production in ships/turn)`` for ``pid``.

    Deliberately a local helper rather than `fog.player_totals`, which computes the
    same thing: `fog` is presentation-only and the AI is documented never to consult
    it (CLAUDE.md). Cheap enough that duplicating eight lines beats crossing that
    boundary.
    """
    systems = ships = 0
    prod = 0.0
    for s in state.systems.values():
        if s.owner_id == pid:
            systems += 1
            ships += s.ships
            if s.production > 0:
                prod += 1.0 / s.production
    ships += sum(f.ships for f in state.fleets if f.owner_id == pid)
    return systems, ships, prod


def _evaluate(state, pid) -> float:
    """How good this position is for ``pid``, against the strongest rival.

    A differential rather than an absolute, so it still means something in a
    free-for-all: being twice the size of a two-player board is not the same as being
    twice the size of the best of four. Production carries the most weight because it
    is the only term that compounds.
    """
    if state.winner is not None:
        return EVAL_DECIDED if state.winner == pid else -EVAL_DECIDED

    def score(q):
        systems, ships, prod = _material(state, q)
        return EVAL_PRODUCTION * prod + EVAL_SYSTEMS * systems + EVAL_SHIPS * ships

    mine = score(pid)
    rivals = [score(p.id) for p in state.players.values()
              if not p.is_neutral and p.id != pid and p.alive]
    return mine - (max(rivals) if rivals else 0.0)


def _rollout_decide(state, q, humans=frozenset()):
    """The `decide` a rollout runs its seats with.

    Each seat is played by what the oracle predicts it with (`_surrogate`), so an
    oracle seat — ours included — is played by its nearest version that doesn't
    predict. Letting them build real oracles would mean a full prediction sweep on
    *every* rolled turn, which is where the cost would run away. Understating our own
    future play is fine: it is understated identically for every candidate, and a
    search only needs the comparison to be fair.

    ``humans`` are the seats a person really holds, whose flag the rollout board has
    cleared; they are modelled as the oracle models them.
    """
    fn, params, _ = _surrogate(state.players[q], human=q in humans)
    return _run(fn, params, state, q)


def _rollout(state, pid, plan, humans, rng):
    """Play ``plan`` for our seat on a clone of ``state``; return the stepped board.

    One ply, not a whole line — each line is stepped a ply at a time so the search
    can stop between plies. ``rng`` is the *ply's* stream, handed identically to
    every line on that ply (common random numbers), so every rival tie-breaks the
    same way on all of them. The combat jitter needs no such care: the dice are
    keyed per fight from the board (``engine._Dice``), so every line meets the
    real ones, and a score gap between lines reflects the plan rather than the
    dice. Being the clone's own stream, it also leaves ``state.rng`` untouched,
    which is what every seat is predicted from.

    Note the board is *advanced* here, unlike the oracle's static post-launch board —
    so `state.travel_turns` re-times lanes as `state.turn` climbs under
    `SHIP_SPEED_GROWTH_PCT`. That is correct, not a bug.
    """
    board = _clone(state, rng)

    # A rollout is headless, so every seat has to be driven through `decide`.
    # `_collect_orders` skips a human seat entirely (engine.py:101), which would drop
    # our *own* plan on the floor whenever knower is the autoplayed human — leaving
    # every candidate scoring the same do-nothing board. Clear the flag on the clone
    # and model the seats a person really holds with `_blind` instead. Idempotent, so
    # a board cloned from an already-cleared parent simply rewrites False over False.
    if humans:
        for p in board.players.values():
            p.is_human = False

    def stepped(s, q):
        return plan if q == pid else _rollout_decide(s, q, humans)

    engine.end_turn(board, decide=stepped)
    return board


@dataclass
class _Line:
    """One opening under consideration, as far as the search has played it on.

    ``root`` is the only part that ever reaches the engine — the orders we would
    actually issue *this* turn. Everything past it exists to price that opening.
    """

    root: list                  # the plan at ply 0, i.e. what winning this search means
    board: object               # the position the line has reached
    score: float | _Lazy        # `_score` of that position


def _search(state, pid, orc, turns: int, deadline):
    """Roll every candidate opening ``turns`` plies forward; play the best one's opening.

    The branching is at the root only: each opening is played on the root board, then
    carried forward by the blind default plan (`_advance`), and the lines are compared
    where they end. The root is where the information is best — the oracle's forecast
    of this turn's launches — and it is the only choice the search hands back.

    Branching every ply was measured and removed. Its in-tree cut ranked children on a
    one-ply `_evaluate`, which cannot see a launch land (ships in transit count at full
    value), so the default continuation won 97-100% of deeper nodes; replacing every
    deeper branch with the default changed 0% of root picks at 1 ly/turn and 8-12% at
    6, while that branching was ~75% of the search's cost. The same work spent on more
    openings (`EXTERNAL_CANDIDATES`) is what measured stronger. See docs/design/knower.md,
    "The depth search".

    Candidate 0 is the tuned default and lines stay in candidate order, so ties are
    broken toward it; a search that finds nothing better is exactly depth-1 knower.
    """
    base = _plan(state, pid, orc)
    if turns <= 0:
        return base

    # Read once, from the real board: `_rollout` clears the flag on every clone.
    humans = frozenset(q for q, p in state.players.items() if p.is_human)

    lines = []
    for plan in _candidates(state, pid, orc, base):
        board = _rollout(state, pid, plan, humans, _priv(state, pid, _SALT_ROLLOUT))
        lines.append(_Line(plan, board, _score(board, pid)))

    for _ in range(1, turns):
        if time.perf_counter() > deadline:
            break            # every line is the same depth, so stopping here is fair
        if all(line.board.winner is not None for line in lines):
            break            # nothing left to learn; the verdicts are already in
        lines = (_policy_advance if _COUNCIL else _advance)(lines, pid, humans)

    if _COUNCIL and FAST_CLOSE:
        closing = _closing(state, pid)
        lines = _close_deeper(lines, pid, humans, turns, deadline, closing)
        return _fast_pick(lines, pid, closing).root
    best = lines[0]          # the default, so an exact tie keeps it
    for line in lines[1:]:
        if line.score > best.score:
            best = line
    return best.root


def _advance(lines, pid, humans):
    """One ply: play every live line on by one turn of the blind default plan.

    A line that has already reached a decided board is carried through untouched —
    its verdict is the score, and stepping a finished game would only churn. The
    ply's rng is derived from each line's own board, whose seed, turn and pid every
    line on the ply shares, so all of them meet identical dice.
    """
    out = []
    for line in lines:
        if line.board.winner is not None:
            out.append(line)
            continue
        # No oracle past ply 0: building one per line would mean a full prediction
        # sweep on every rolled turn, which is exactly where the cost would run away.
        plan = _plan(line.board, pid, None)
        board = _rollout(line.board, pid, plan, humans,
                         _priv(line.board, pid, _SALT_ROLLOUT))
        out.append(_Line(line.root, board, _evaluate(board, pid)))
    return out


def _candidates(state, pid, orc, base):
    """Every opening the search compares, best-understood first.

    A generator, and deliberately so: the external candidates are the expensive half
    — each runs a whole rival planner — so a caller that stops early must not have
    paid to build what it never scored.
    """
    default = _posture()
    yield base
    for overrides in POSTURE_VARIANTS[1:SEARCH_WIDTH]:
        yield _plan(state, pid, orc, replace(default, **overrides))
    for i, borrowed in enumerate(_externals()):
        plan = _external_plan(state, pid, borrowed, _SALT_EXTERNAL + i)
        if plan is not None:
            if _COUNCIL:
                _SOURCE[id(plan)] = borrowed
            yield plan
    if _COUNCIL and FAST_CLOSE and _evaluate(state, pid) > 0 and _closing(state, pid):
        plan = _closer_plan(state, pid)
        if plan is not None:
            _SOURCE[id(plan)] = CLOSER
            yield plan
    if _COUNCIL and BOUNCE:
        humans = frozenset(q for q, p in state.players.items() if p.is_human)
        plan = _bounce_plan(state, pid, orc, base, humans)
        if plan is not None:
            _SOURCE[id(plan)] = BOUNCE_TAG
            yield plan


def _externals():
    """The bots whose openings this search borrows: `EXTERNAL_CANDIDATES`, and
    `COUNCIL_CANDIDATES` after them at Council."""
    return EXTERNAL_CANDIDATES + (COUNCIL_CANDIDATES if _COUNCIL else ())


def _external_plan(state, pid, borrowed, salt):
    """Another registered bot's orders *for our own seat*, or None if unusable.
    ``borrowed`` is a ``(name, aux)`` pair from `EXTERNAL_CANDIDATES`.

    The oracle runs rival code to learn what they will do; this runs it to borrow
    what it would do in our chair. Same three precautions as `_predict_seat`, for the
    same reasons: a private clone (a rival is not obliged to honour the read-only
    contract), a state-derived rng (both of the bots named above tie-break through
    ``state.rng``, and advancing the real one would move the start every rival
    is predicted from), and everything caught (a broken candidate may cost
    itself its slot in the search and nothing more).

    ``ai.STRATEGIES`` is read *here* rather than at import: models/ files load in
    sorted filename order, so anything after `knower` is missing from the registry
    until well after this module's top level has run.

    The probe's seat carries *our* ``ai_params``, and ``aux`` is the one field each
    strategy reads its own way: left alone, a candidate with a knob of its own would
    read our Oracle stop (2 under Search) as its setting. So it is reset to
    ``config.AI_AUX``, the documented "untuned", and the candidate plays as it does
    by default, unless the pair names the stop to borrow.
    """
    name, aux = borrowed
    fn = ai.STRATEGIES.get(name)
    if fn is None or fn is decide or _is_oracle(fn):
        return None            # unregistered, or ourselves — nothing new to propose
    probe = _clone(state, _priv(state, pid, salt))
    # `_clone` copied the params
    probe.players[pid].ai_params.aux = config.AI_AUX if aux is None else aux
    try:
        orders = fn(probe, pid) or []
        # Mirrors `engine._own_orders`: a seat commands its own ships and nothing
        # else, so an order naming anyone else would be dropped by the engine anyway.
        return [o for o in orders if getattr(o, "owner_id", None) == pid]
    except Exception:                     # noqa: BLE001 — a broken bot is their bug
        return None


# --------------------------------------------------------------------------- #
# Oracle: Council — Search judged by a learned evaluator, each borrowed line
# played on by its author
# --------------------------------------------------------------------------- #
# Council changes three things in Search (docs/design/council.md):
#
#   * **A learned judge.** A rolled-out board is scored by `_council_eval.value`,
#     a small network fitted offline on roster self-play that estimates the
#     seat's chance of winning, in place of `_evaluate`'s hand-weighted material
#     difference (which counts a fleet in transit at full value).
#   * **actuary and evolved as more borrowed candidates** (`COUNCIL_CANDIDATES`),
#     their moves for our seat offered as openings beside the bots Search
#     already borrows.
#   * **Each borrowed candidate plays its own line.** A borrowed opening is
#     played on by the bot that proposed it (`_policy_advance`), not by the
#     blind planner, so the search compares whole strategies rather than first
#     moves.
#
# The `_COUNCIL` branches are on for the length of one Council decide.
# After `EXTERNAL_CANDIDATES`, as (name, aux).
COUNCIL_CANDIDATES = (("actuary", None), ("evolved", 0.0))
_SALT_POLICY = 51               # a borrowed line i plays on from salt _SALT_POLICY + i
# A Council ply against a Search ply on the same setup, from the top of the
# measured range, until a cost model is fitted to Council's own lines.
COST_VS_KNOWER = 2.5
COST_COUNCIL_LINES = 7          # ...measured over this many Council lines (`_council_lines`)

_COUNCIL = False                # a Council seat is deciding (single-threaded, as `_DEPTH`)

# Council plays for the soonest win once it is safely ahead: a line that wins
# sooner outranks one that wins later, and once we hold `CLOSE_SHARE` of the
# players' income, a line the judge rates at least `CLOSE_AT` is ranked by what
# the rivals have left, not by our own ships.
FAST_CLOSE = True
CLOSE_AT = 0.95
CLOSE_SHARE = 0.75               # a 3:1 income lead
CLOSE_DEEPER = 3.0               # how far past the horizon, as a multiple of it


def _rival_material(state, pid) -> float:
    """What every rival still holds, weighed as `_evaluate` weighs material."""
    total = 0.0
    for p in state.players.values():
        if p.is_neutral or p.id == pid:
            continue
        systems, ships, prod = _material(state, p.id)
        total += EVAL_PRODUCTION * prod + EVAL_SYSTEMS * systems + EVAL_SHIPS * ships
    return total


def _closing(state, pid) -> bool:
    """We hold `CLOSE_SHARE` of the players' income."""
    income: dict[int, float] = defaultdict(float)
    for s in state.systems.values():
        if s.owner_id != 0 and s.production > 0:
            income[s.owner_id] += 1.0 / s.production
    total = sum(income.values())
    return total > 0 and income[pid] / total >= CLOSE_SHARE


def _close_rank(line, pid, closing) -> tuple:
    """A line's rank under `FAST_CLOSE`: a win by its turn, then, while
    ``closing``, a line past `CLOSE_AT` by the rivals' material, then the
    judge's value."""
    board = line.board
    if board.winner is not None:
        return (3, -board.turn) if board.winner == pid else (0, 0.0)
    value = line.score.get() if isinstance(line.score, _Lazy) else float(line.score)
    if closing and value >= CLOSE_AT:
        return (2, -_rival_material(board, pid))
    return (1, value)


def _close_deeper(lines, pid, humans, turns, deadline, closing):
    """Once a line is past `CLOSE_AT` and none has won, roll every line on, a
    ply at a time, until one wins or `CLOSE_DEEPER` times the horizon is
    spent, so a finish just past the horizon is seen."""
    def judged(line):
        return line.score.get() if isinstance(line.score, _Lazy) else float(line.score)

    if not closing or any(line.board.winner is not None for line in lines):
        return lines
    if max(judged(line) for line in lines) < CLOSE_AT:
        return lines
    for _ in range(int(turns * (CLOSE_DEEPER - 1))):
        if time.perf_counter() > deadline:
            break
        lines = _policy_advance(lines, pid, humans)
        if any(line.board.winner == pid for line in lines):
            break
    return lines


def _fast_pick(lines, pid, closing):
    """The line `FAST_CLOSE` plays; an exact tie keeps the earlier candidate."""
    best, best_rank = lines[0], _close_rank(lines[0], pid, closing)
    for line in lines[1:]:
        rank = _close_rank(line, pid, closing)
        if rank > best_rank:
            best, best_rank = line, rank
    return best


# The closer: a Council candidate, offered while we are ahead on material, that
# pools whole garrisons through our own systems into one strike on the rival
# system it can take soonest on every roll. It plays its own line on in the
# rollouts, so it is picked only where finishing that way scores best.
CLOSER = ("closer", None)        # its `_SOURCE` tag, never a registered bot
CLOSER_REACH = 30                # the latest strike, in turns, it will plan


def _paths_in(state, pid, target):
    """``{own system: (turns to target, next hop)}``, going through our own
    systems only, so nothing is fought on the way in."""
    best = {target: (0, target)}
    heap = [(0, target)]
    while heap:
        d, sid = heapq.heappop(heap)
        if d > best[sid][0]:
            continue
        for nbr in state.systems[sid].neighbors:
            if state.systems[nbr].owner_id != pid:
                continue
            lane = state.travel_turns(nbr, sid)
            if lane is None:
                continue
            nd = d + lane
            if nbr not in best or nd < best[nbr][0]:
                best[nbr] = (nd, sid)
                heapq.heappush(heap, (nd, nbr))
    del best[target]
    return best


def _closer_plan(state, pid):
    """The closer's orders this turn, or None when no strike within
    `CLOSER_REACH` takes a rival system on every roll."""
    jitter, advantage = float(config.COMBAT_JITTER), float(config.DEFENDER_ADVANTAGE)
    pick = None
    for target in state.systems.values():
        if target.owner_id in (0, pid):
            continue
        paths = _paths_in(state, pid, target.id)
        flying = {}
        for f in state.fleets:
            if f.owner_id == pid and f.dest_id == target.id:
                flying[f.turns_remaining] = flying.get(f.turns_remaining, 0) + f.ships
        for h in sorted({d for d, _ in paths.values()} | set(flying)):
            if h > CLOSER_REACH or (pick is not None and h > pick[0]):
                break
            landing = flying.get(h, 0) + sum(
                combat.garrison_after(state, sid, h - d) for sid, (d, _) in paths.items() if d <= h)
            garrison = combat.forecast_landing(state, pid, target.id, h, landing).garrison
            need = max(garrison + 1, combat.sure_count(garrison, jitter, advantage))
            if landing >= need:
                if pick is None or (h, need) < pick[:2]:
                    pick = (h, need, paths)
                break
    if pick is None:
        return None
    h, _, paths = pick
    return [Order(pid, sid, hop, state.systems[sid].ships)
            for sid, (d, hop) in sorted(paths.items())
            if d == h and state.systems[sid].ships > 0]


# The bounce: a Council candidate that sends part of a frontier garrison one hop
# back to a cover, having checked with the rival's own `decide` that the thinned
# system draws a strike, and that our ships in reach hold it when it lands. Its
# line sends them in.
BOUNCE = True
BOUNCE_TAG = ("bounce", None)    # its `_SOURCE` tag, never a registered bot
BOUNCE_SHARES = (1.0, 2 / 3, 0.5, 1 / 3)   # of the spare garrison, each tried
BOUNCE_MIN = 3                   # the smallest strike worth drawing
BOUNCE_PAIRS = 3                 # baits checked a decide, most tempting first
BOUNCE_PAD = 1.5                 # the garrison its line gathers, over the count that holds
_BOUNCES: dict[int, tuple] = {}  # id(opening) -> (bait, strike drawn, turn it lands)


def _strikes_on(board, pid, humans):
    """``{system: (ships, soonest flight)}``: what every rival launches at our
    systems from ``board``, asked of each rival's own `decide`."""
    out: dict[int, tuple[int, int]] = {}
    for q in sorted(board.players):
        player = board.players[q]
        if q == pid or player.is_neutral or not player.alive:
            continue
        try:
            orders = _rollout_decide(board, q, humans) or []
        except Exception:                 # noqa: BLE001 — a broken rival is their problem
            continue
        for o in orders:
            if getattr(o, "owner_id", None) != q or o.dest_id not in board.systems:
                continue
            if board.systems[o.dest_id].owner_id != pid:
                continue
            flight = board.travel_turns(o.source_id, o.dest_id)
            if flight is None:
                continue
            ships, soonest = out.get(o.dest_id, (0, flight))
            out[o.dest_id] = (ships + min(o.ships, board.systems[o.source_id].ships), min(soonest, flight))
    return out


def _bounce_pairs(state, pid, orc):
    """``[(bait, cover, lane)]``, most tempting first: a system of ours next to a
    rival, with no hostile fleet inbound or predicted, and the nearest system of
    ours to send its ships to."""
    struck = {f.dest_id for f in state.fleets if f.owner_id not in (0, pid)}
    if orc is not None:
        struck |= {f.dest_id for f in orc.post.fleets if f.owner_id not in (0, pid)}
    pairs = []
    for s in state.systems.values():
        if s.owner_id != pid or s.id in struck:
            continue
        rivals = [n for n in s.neighbors if state.systems[n].owner_id not in (0, pid)]
        covers = [(state.travel_turns(s.id, n) or 99, -state.systems[n].ships, n)
                  for n in s.neighbors if state.systems[n].owner_id == pid]
        if rivals and covers:
            lane, _, cover = min(covers)
            pairs.append((-sum(state.systems[n].ships for n in rivals), s.id, cover, lane))
    return [(a, b, lane) for _, a, b, lane in sorted(pairs)]


def _own_landing(board, pid, sid, within) -> int:
    """Our ships already flying to ``sid`` that land within ``within`` turns."""
    return sum(f.ships for f in board.fleets
               if f.owner_id == pid and f.dest_id == sid and f.turns_remaining <= within)


def _bounce_plan(state, pid, orc, base, humans):
    """The default plan with the bounce that draws the largest strike we hold, or
    None. Whatever the default plan sends the bait stays home instead. A strike
    the rival launches anyway, with the default plan played, is not one the bait
    drew. The strike is held if the garrison, our fleets landing on it and every
    ship of ours that can still reach it once the strike is launched make the
    count that holds on every roll (`combat.hold_count`)."""
    pairs = _bounce_pairs(state, pid, orc)[:BOUNCE_PAIRS]
    if not pairs:
        return None
    jitter, advantage = float(config.COMBAT_JITTER), float(config.DEFENDER_ADVANTAGE)
    anyway = _strikes_on(_rollout(state, pid, base, humans, _priv(state, pid, _SALT_ROLLOUT)),
                         pid, humans)
    best = None
    for a, b, lane in pairs:
        if a in anyway:
            continue
        kept = [o for o in base if o.dest_id != a]
        spare = state.systems[a].ships - sum(o.ships for o in kept if o.source_id == a)
        for sent in sorted({int(spare * share) for share in BOUNCE_SHARES}, reverse=True):
            if sent < 1:
                continue
            plan = [*kept, Order(pid, a, b, sent)]
            board = _rollout(state, pid, plan, humans, _priv(state, pid, _SALT_ROLLOUT))
            if board.systems[a].owner_id != pid:
                continue
            ships, flight = _strikes_on(board, pid, humans).get(a, (0, 0))
            if ships < BOUNCE_MIN:
                continue
            reach = sum(board.systems[n].ships for n in board.systems[a].neighbors
                        if board.systems[n].owner_id == pid
                        and (board.travel_turns(n, a) or 99) <= flight)
            if lane >= 2 and 2 * lane - 1 <= flight:
                reach += sent             # still flying to the cover, and back in time
            home = combat.garrison_after(board, a, flight) + _own_landing(board, pid, a, flight)
            if home + reach < combat.hold_count(ships, jitter, advantage):
                continue
            if best is None or ships > best[0]:
                best = (ships, plan, (a, ships, state.turn + flight))
    if best is None:
        return None
    _BOUNCES[id(best[1])] = best[2]
    return best[1]


def _bounce_on(board, pid, bounce):
    """A bounce line's next turn: the default plan, with the bait holding and,
    until the strike lands, our systems in reach sending it what holds the strike
    with `BOUNCE_PAD` to spare, the farthest first."""
    a, ships, lands = bounce
    plan = _plan(board, pid, None)
    if board.turn > lands or board.systems[a].owner_id != pid:
        return plan
    within = lands - board.turn + 1       # a lane this long still lands in time
    jitter, advantage = float(config.COMBAT_JITTER), float(config.DEFENDER_ADVANTAGE)
    need = (math.ceil(combat.hold_count(ships, jitter, advantage) * BOUNCE_PAD)
            - combat.garrison_after(board, a, within) - _own_landing(board, pid, a, within))
    near = sorted(((board.travel_turns(n, a) or 99, n) for n in board.systems[a].neighbors
                   if board.systems[n].owner_id == pid), reverse=True)
    help_, held = [], {a}
    for lane, n in near:
        if need <= 0:
            break
        held.add(n)                       # in reach or not yet, it keeps its ships for this
        if lane <= within and board.systems[n].ships > 0:
            send = min(board.systems[n].ships, need)
            help_.append(Order(pid, n, a, send))
            need -= send
    return [o for o in plan if o.source_id not in held] + help_


_SOURCE: dict[int, tuple] = {}  # id(opening) -> the (name, aux) that proposed it
_EVAL = None                    # `_council_eval`, loaded on a Council seat's first decide


def _council(state, pid):
    """`decide` for a Council seat: Search, with the `_COUNCIL` branches on."""
    global _COUNCIL
    _COUNCIL = True
    _SOURCE.clear()
    _BOUNCES.clear()
    try:
        return _decide(state, pid, SEARCH_DEPTH_MAX)
    finally:
        _COUNCIL = False
        _SOURCE.clear()
        _BOUNCES.clear()


def _council_eval():
    """The judge's module, loaded by path: models/ files are not a package, and
    `ai.load_models` skips it for its leading underscore."""
    global _EVAL
    if _EVAL is None:
        import importlib.util
        from pathlib import Path
        name = "sc_council_eval"
        _EVAL = sys.modules.get(name)
        if _EVAL is None:
            spec = importlib.util.spec_from_file_location(
                name, Path(__file__).resolve().parent / "_council_eval.py")
            assert spec is not None and spec.loader is not None
            _EVAL = importlib.util.module_from_spec(spec)
            sys.modules[name] = _EVAL
            spec.loader.exec_module(_EVAL)
    return _EVAL


class _Lazy:
    """A learned score computed only when compared.

    The search scores every line after every ply but only ever compares the
    scores the lines end on, so evaluating eagerly would spend the network on
    boards whose score is thrown away. The board is a rollout's own clone and is
    never stepped again, so holding it is safe.
    """

    __slots__ = ("board", "pid", "_v")

    def __init__(self, board, pid) -> None:
        self.board, self.pid, self._v = board, pid, None

    def get(self) -> float:
        if self._v is None:
            self._v = _council_eval().value(self.board, self.pid)
        return self._v

    def __gt__(self, other) -> bool:
        return self.get() > (other.get() if isinstance(other, _Lazy) else other)

    def __lt__(self, other) -> bool:
        return self.get() < (other.get() if isinstance(other, _Lazy) else other)


def _score(state, pid):
    """A rolled-out board's score: the learned judge under Council, else
    `_evaluate`."""
    if not _COUNCIL:
        return _evaluate(state, pid)
    if state.winner is not None:
        return 1.0 if state.winner == pid else 0.0
    return _Lazy(state, pid)


def _policy_advance(lines, pid, humans):
    """`_advance`, except a borrowed opening is played on by the bot that
    proposed it."""
    out = []
    for i, line in enumerate(lines):
        if line.board.winner is not None:
            out.append(line)
            continue
        plan = None
        src = _SOURCE.get(id(line.root))
        if src == CLOSER:
            plan = _closer_plan(line.board, pid)
        elif src == BOUNCE_TAG:
            plan = _bounce_on(line.board, pid, _BOUNCES[id(line.root)])
        elif src is not None:
            plan = _external_plan(line.board, pid, src, _SALT_POLICY + i)
        if plan is None:
            plan = _plan(line.board, pid, None)
        board = _rollout(line.board, pid, plan, humans,
                         _priv(line.board, pid, _SALT_ROLLOUT))
        out.append(_Line(line.root, board, _score(board, pid)))
    return out


def _council_lines() -> int:
    """Lines a Council decide rolls out: Search's, `COUNCIL_CANDIDATES` and the
    closer."""
    return _lines() + len(COUNCIL_CANDIDATES) + (1 if FAST_CLOSE else 0) + (1 if BOUNCE else 0)


def _council_warning(settings, council, seats, people=()) -> list[str]:
    """The warning for the Council seats ``council`` (all of ours ``seats``):
    Search's, priced at ``COST_VS_KNOWER`` times a Search ply, per Council line."""
    drawn = settings.custom_map is not None
    nodes = len(settings.custom_map.nodes) if drawn else settings.nodes
    longest = _longest_lane(settings)
    plies = max(1, min(HORIZON_MAX, longest + LANE_CUSHION))
    rival_ms = sum(ms for _, ms in _rivals(settings, set(seats), set(people)).values())
    ply = ((ply_ms(nodes, settings.players, settings.ship_ly_per_turn) + _lines() * rival_ms)
           * COST_VS_KNOWER * _council_lines() / COST_COUNCIL_LINES)
    reach, one = _search_run(ply, plies, rival_ms)
    turn_ms = one * len(council)
    clipped = reach < longest
    if not clipped and turn_ms < WARN_TURN_MS:
        return []
    need = ply * (plies - 1 + COST_ROOT_PLIES) + rival_ms
    out = [f"Knower at Council searching {plies} turns ahead on {nodes} systems would "
           f"need ~{_secs(need)} a turn"]
    if clipped:
        out.append(f"It stops thinking at {_secs(SEARCH_BUDGET_S * 1000)}, so it "
                   f"will look about {reach} turn{'' if reach == 1 else 's'} ahead, "
                   f"short of its {longest}-turn lanes")
    if turn_ms >= WARN_TURN_MS or len(council) > 1:
        who = "1 Knower seat" if len(council) == 1 else f"{len(council)} Knower seats"
        out.append(f"{who} on Council: about {_secs(turn_ms)} per turn to resolve, "
                   "longer in a browser")
    smaller = "use a smaller map" if drawn else "reduce System count"
    out.append(f'Set Knower\'s Oracle to "Predict", {smaller} or increase ship speed '
               "to avoid this")
    return out


# --------------------------------------------------------------------------- #
# A doomed garrison leaves whole
# --------------------------------------------------------------------------- #
# Search plays whichever opening wins its rollouts, and a borrowed one keeps its
# author's habits: heuristic keeps a reserve home whatever is coming, so a
# system about to be overrun can hold back a few ships of an evacuation that
# was otherwise right. Under the square law a garrison far smaller than the
# wave kills next to nothing (3 against 20 leaves round(sqrt(391)) = 20), so
# those ships are thrown away. `_flee` runs on the opening Search chose,
# whatever it is: a garrison the oracle sees overrun this turn whatever the
# dice, killing fewer than `FLEE_BELOW` of its own number at the nominal roll,
# leaves. Not on Council, where it measured null against bots and leaned worse
# on the posted maps. docs/design/knower.md, "A doomed garrison leaves whole".
FLEE_BELOW = 0.5                # 0 turns it off


def _flee(state, orc, pid, orders):
    """``orders`` with every garrison that would die for next to nothing sent away.

    The ships left behind join the biggest fleet the opening already sends from
    that system, or, where it sends none, go where `_evacuate` would take a
    doomed garrison (a capture in reach, else the friend next door with the
    biggest garrison; a cornered one stays). Our own launches that would land there this turn, into
    the same lost fight, stay home.

    Only what is certain counts as landing: fleets already flying, and the
    launches of seats the oracle reads exactly. A person's predicted strike is a
    guess, and a guess may raise a threat (`_garrison`) but never empty a
    system.
    """
    if orc is None or FLEE_BELOW <= 0:
        return orders
    post = orc.post
    # `post` is the board's fleets, in order, then each predicted launch as
    # `engine.apply_order` clamped it.
    flying = len(state.fleets)
    landing: dict[int, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    for k, f in enumerate(post.fleets):
        if f.turns_remaining <= 1 and (k < flying or f.owner_id in orc.trusted):
            landing[f.dest_id][f.owner_id] += f.ships
    sent: dict[int, int] = defaultdict(int)
    for o in orders:
        sent[o.source_id] += o.ships
        if (state.travel_turns(o.source_id, o.dest_id) or 1) <= 1:
            landing[o.dest_id][pid] += o.ships

    out = list(orders)
    max_prod = None
    for sid in sorted(landing):
        s = state.systems[sid]
        left = s.ships - sent[sid]
        hostile = sorted((n for q, n in landing[sid].items() if q != pid and n > 0),
                         reverse=True)
        if s.owner_id != pid or left <= 0 or not hostile:
            continue
        held = left + _production_by(s, 1) + landing[sid][pid]
        wave = _fold(hostile)
        fight = combat.preview_fight(wave, held, config.COMBAT_JITTER,
                                     config.DEFENDER_ADVANTAGE)
        if fight.worst.winner != combat.ATTACKER:
            continue                     # it could hold, or take them all with it
        if wave - fight.nominal.survivors >= FLEE_BELOW * held:
            continue                     # it sells itself dearly enough to stay
        out = [o for o in out if not (o.dest_id == sid and
                                      (state.travel_turns(o.source_id, sid) or 1) <= 1)]
        mine = [k for k, o in enumerate(out) if o.source_id == sid]
        if mine:
            k = max(mine, key=lambda k: out[k].ships)
            out[k] = replace(out[k], ships=out[k].ships + left)
            continue
        if max_prod is None:
            max_prod = max(x.production for x in post.systems.values())
        order = _evacuate(post, orc, pid, post.systems[sid], max_prod, _posture())
        if order is not None:
            out.append(replace(order, ships=left))
    return out


def _fold(sides: list[int]) -> int:
    """The force left standing when attacking sides, strongest first, fight each
    other before the garrison (`combat.resolve_arrival`'s pile-up), at the
    nominal roll."""
    cur = sides[0]
    for ships in sides[1:]:
        roll = combat.preview_fight(cur, ships, 0.0, 1.0).nominal
        cur = roll.survivors
    return cur


# --------------------------------------------------------------------------- #
# The planner — thinker's four phases, reading the post-launch board
# --------------------------------------------------------------------------- #
def _plan(state, pid, orc, pos: Posture | None = None):
    """thinker's plan. With ``orc`` it reads the future; with ``None`` it is thinker.

    ``pos`` is the stance to plan at; ``None`` means the tuned default. A search
    passes a variant here rather than patching the globals, which would leak into
    every other seat and into the `_blind` self-model.
    """
    if pos is None:
        pos = _posture()
    post = orc.post if orc is not None else state
    sysmap = post.systems
    owned = [sid for sid, s in sysmap.items() if s.owner_id == pid]
    if not owned:
        return []

    max_prod = max(s.production for s in sysmap.values())
    frontier = {sid for sid in owned
                if any(sysmap[n].owner_id != pid for n in sysmap[sid].neighbors)}
    guarded_against = _pessimistic_owners(post, orc, pid)

    orders: list[Order] = []

    # --- Phase 0: base budgets — spendable ships after each system's guard --- #
    # The blind hedge now only covers seats we could not read. With every rival
    # predicted that set is empty, and the standing guard — measured at 17.6% of
    # thinker's army, nearly all of it never contested — is freed for Phase 3.
    budget: dict[int, int] = {}
    for sid in owned:
        s = sysmap[sid]
        if sid in frontier:
            guard = math.ceil(
                pos.frontier_guard * _max_adjacent_enemy(post, orc, s, guarded_against))
            budget[sid] = max(0, s.ships - max(pos.reserve_floor, guard))
        else:
            budget[sid] = max(0, s.ships - pos.reserve_floor)

    # --- Phase 1: arrival-aware defence -------------------------------------- #
    # A system hit along a long lane can amass defence over several turns, so we
    # schedule reinforcements by *when* the blow lands rather than only pulling
    # one-hop help. Threatened systems that even that can't save are marked doomed.
    #
    # This is where the oracle pays for itself. Blind, a 2-turn strike is detected
    # with one turn to go and no lane is short enough to answer it; here the strike
    # is already in `post.fleets` at t=2, so `helpers` can actually reach it.
    threatened = [sid for sid in owned if _incoming(post, sid, pid, hostile=True) > 0]
    threatened_set = set(threatened)
    threatened.sort(key=lambda sid: (_first_strike(post, pid, sid),
                                     -_incoming(post, sid, pid, hostile=True)))
    doomed: list[int] = []
    for sid in threatened:
        s = sysmap[sid]
        known = _known_horizon(post, orc, sid)
        # The garrison we must have present, and the turn that demand binds.
        worst, t_bind = 0, 1
        for t, ecum in _enemy_arrivals(post, pid, sid):
            margin = (pos.known_defend if (pos.known_margins and t <= known)
                      else pos.defend_margin)
            deficit = (math.ceil(ecum * margin)
                       - _production_by(s, t) - _inbound(post, sid, pid, t))
            if deficit > worst:
                worst, t_bind = deficit, t

        if worst <= 0:
            continue  # production + ships already inbound cover it — keep base guard
        if worst <= s.ships:
            budget[sid] = min(budget.get(sid, 0), max(0, s.ships - worst))
            continue

        # Need outside help that can *arrive by* the binding strike. Pull from
        # neighbours within that range, never from a neighbour also under threat.
        need = worst - s.ships
        helpers = sorted(
            (n for n in s.neighbors
             if sysmap[n].owner_id == pid and n not in threatened_set
             and budget.get(n, 0) > 0 and (post.travel_turns(sid, n) or 99) <= t_bind),
            key=lambda n: (-budget[n], n),
        )
        if sum(budget[n] for n in helpers) < need:
            doomed.append(sid)        # can't be saved in time — abandon it below
            continue
        budget[sid] = 0               # hold the whole garrison and pull the rest
        for h in helpers:
            if need <= 0:
                break
            send = min(budget[h], need)
            orders.append(Order(pid, h, sid, send))
            budget[h] -= send
            need -= send

    # --- Phase 2: abandon the doomed ----------------------------------------- #
    # On the post-launch board this quietly gains its best move: the attacker's own
    # home is now visibly empty, so a system about to be overrun steps *into* it.
    for sid in doomed:
        order = _evacuate(post, orc, pid, sysmap[sid], max_prod, pos)
        if order is not None:
            orders.append(order)
        budget[sid] = 0  # whether it retreated or holds to inflict casualties, don't drain it

    # --- Phase 3: focus fire with staggered pincers -------------------------- #
    targets = [sysmap[n] for n in
               {n for sid in frontier for n in sysmap[sid].neighbors
                if sysmap[n].owner_id != pid}]
    targets.sort(key=lambda t: (-_richness(post, pid, t, max_prod, pos), t.ships, t.id))

    for target in targets:
        # Our budgeted systems adjacent to the target, and how far off each is.
        nbrs = [(post.travel_turns(sid, target.id), sid) for sid in owned
                if target.id in sysmap[sid].neighbors and budget.get(sid, 0) > 0]
        if not nbrs:
            continue

        # Soonest arrival horizon H at which committed force (plus fleets already
        # inbound by then) overwhelms the target. Nearer distances are tried
        # first, so we strike as early as we can and only stagger when massing
        # demands the farther systems too.
        chosen_h, shortfall = None, 0
        for h in sorted({d for d, _ in nbrs}):
            req = _required(post, orc, pid, target, h, pos)
            inbound = _inbound(post, target.id, pid, h)
            committable = sum(budget[sid] for d, sid in nbrs if d <= h)
            if inbound + committable < req:
                continue
            chosen_h, shortfall = h, req - inbound
            break
        if chosen_h is None:
            continue  # can't crack it even at full stretch — leave the ships to mass

        # Launch only the far wave (dist == H) now, covering the part the nearer
        # waves won't; those nearer waves launch on later turns and converge,
        # because next turn this fleet shows up in the target's inbound tally.
        nearer = sum(budget[sid] for d, sid in nbrs if d < chosen_h)
        need = max(0, shortfall - nearer)
        for sid in sorted((sid for d, sid in nbrs if d == chosen_h),
                          key=lambda s: (-budget[s], s)):
            if need <= 0:
                break
            send = min(budget[sid], need)
            orders.append(Order(pid, sid, target.id, send))
            budget[sid] -= send
            need -= send

    # --- Phase 4: leapfrog / flow to the richest front ----------------------- #
    parent = _flow_to_front(post, set(owned), frontier, pid, max_prod, pos)
    for sid in sorted(owned):
        if sid in frontier:
            continue  # the front's leftover stays home as the standing reserve
        b = budget.get(sid, 0)
        if b > 0 and sid in parent:
            orders.append(Order(pid, sid, parent[sid], b))
            budget[sid] = 0

    return orders


# --------------------------------------------------------------------------- #
# Oracle-aware helpers
# --------------------------------------------------------------------------- #
def _pessimistic_owners(post, orc, pid):
    """Rivals whose intentions we do *not* know, and must therefore hedge against.

    Blind, that is everyone — which is exactly thinker's standing guard. With a
    full oracle it is empty. In between sit human seats and anything that raised,
    mutated its board or had to be modelled, and those keep the blind hedge.
    """
    rivals = {p.id for p in post.players.values() if not p.is_neutral and p.id != pid}
    if orc is None:
        return rivals
    return rivals - orc.trusted


def _trust(orc, owner):
    """Do we believe what the post-launch board says about ``owner``'s systems?"""
    return orc is not None and owner in orc.trusted


def _garrison(orc, target):
    """Defenders to expect at ``target`` — post-launch only where that is trusted.

    This is the whole of the "a prediction may only raise a threat" rule on the
    offensive side. For a human seat (or anything that raised, mutated its board or
    had to be modelled) the launches we predicted are added *back*, so knower prices
    the target as if it never moved. A human who does something we didn't foresee
    therefore cannot be punished for it, and a bot that we read exactly is.
    """
    if _trust(orc, target.owner_id):
        return target.ships
    return target.ships + (orc.launched.get(target.id, 0) if orc is not None else 0)


def _known_horizon(post, orc, sid):
    """Last arrival turn at ``sid`` whose fleets the oracle already holds in full.

    Everything launched this turn is in ``post.fleets``. A fleet launched *next*
    turn must still cross a whole lane from a direct neighbour, so it cannot land
    before ``1 + shortest lane into sid``. Every horizon up to that shortest lane
    is therefore complete, and needs no padding for surprises — only for jitter.
    """
    if orc is None:
        return 0
    lanes = [post.travel_turns(n, sid) or 99 for n in post.systems[sid].neighbors]
    return min(lanes) if lanes else 0


# --------------------------------------------------------------------------- #
# Helpers vendored from thinker — identical but for the oracle hooks, the threaded
# `Posture`, and `_richness`'s one-hop lookahead (see ``BEYOND_DECAY``).
# --------------------------------------------------------------------------- #
def _richness(post, pid, system, max_prod: int, pos: Posture) -> float:
    """Value of a system: its own output, plus a discounted peek at the richest
    non-owned neighbour past it. A poor system that opens onto a rich one is
    worth more than its own production alone says — pricing it that way is what
    pushes knower *through* a weak front instead of stalling on it.
    """
    base = max_prod - system.production + 1
    beyond = max((max_prod - post.systems[n].production + 1
                  for n in system.neighbors if post.systems[n].owner_id != pid),
                 default=0)
    return base + pos.beyond_decay * beyond


def _incoming(post, sid, pid, hostile: bool) -> int:
    """Ships inbound to ``sid``: hostile (owner != pid) or friendly (owner == pid)."""
    return sum(f.ships for f in post.fleets
               if f.dest_id == sid and (f.owner_id != pid) == hostile)


def _first_strike(post, pid, sid) -> int:
    """Turns until the first enemy fleet reaches ``sid`` (large if none is coming)."""
    return min((f.turns_remaining for f in post.fleets
                if f.dest_id == sid and f.owner_id != pid), default=99)


def _enemy_arrivals(post, pid, sid) -> list[tuple[int, int]]:
    """Enemy ships reaching ``sid`` by each strike turn, as (turn, cumulative)."""
    by_turn: dict[int, int] = defaultdict(int)
    for f in post.fleets:
        if f.dest_id == sid and f.owner_id != pid:
            by_turn[max(1, f.turns_remaining)] += f.ships
    cum, out = 0, []
    for t in sorted(by_turn):
        cum += by_turn[t]
        out.append((t, cum))
    return out


def _inbound(post, dest, owner, within) -> int:
    """Ships owned by ``owner`` reaching ``dest`` within ``within`` turns."""
    return sum(f.ships for f in post.fleets
               if f.dest_id == dest and f.owner_id == owner and f.turns_remaining <= within)


def _production_by(s, turns: int) -> int:
    """Ships ``s`` will build over ``turns`` turns at its current progress."""
    if s.production <= 0 or turns <= 0:
        return 0
    return (s.prod_progress + turns) // s.production


def _max_adjacent_enemy(post, orc, sysobj, owners) -> int:
    """Largest garrison next door belonging to a seat in ``owners``.

    thinker hedges against every non-neutral neighbour; ``owners`` narrows that to
    the seats whose orders we could not read. Neutrals never attack, and they are
    never in ``owners``. The garrison is the *pre*-launch one — for an unreadable
    seat we don't get to assume the army we're hedging against has gone somewhere.
    """
    best = 0
    for n in sysobj.neighbors:
        o = post.systems[n]
        if o.owner_id in owners:
            best = max(best, _garrison(orc, o))
    return best


def _required(post, orc, pid, target, dist: int, pos: Posture) -> int:
    """Ships needed to be *sure* of taking ``target`` when arriving in ``dist`` turns.

    ``target.ships`` is read off the post-launch board, so a system that has just
    sent its army away is priced at what it will actually be defending with. Inside
    the known horizon the margin drops to the bare jitter edge: thinker's ramp
    exists to cover reinforcements it cannot see, and here there are none left to
    see.
    """
    known = _known_horizon(post, orc, target.id)
    ships = _garrison(orc, target)
    if target.owner_id == 0:  # static neutral garrison — no production, no reinforcement
        return max(ships + 1, math.ceil(ships * pos.neutral_margin))
    # Enemy: fold in the reinforcements and production that land before we arrive,
    # and pad more the later we strike (more time for the enemy to react).
    reinforcements = _inbound(post, target.id, target.owner_id, dist)
    defence = ships + reinforcements + _production_by(target, dist)
    if pos.known_margins and dist <= known:
        margin = pos.known_attack
    else:
        margin = min(pos.enemy_far, pos.enemy_near + 0.1 * (dist - 1))
    return max(ships + 1, math.ceil(defence * margin))


def _evacuate(post, orc, pid, s, max_prod: int, pos: Posture):
    """Route a doomed system's whole garrison to the most useful place — or hold."""
    sysmap = post.systems
    ships = s.ships
    if ships <= 0:
        return None

    # (a) Step forward into the richest system we can still take with what's here.
    #     On the post-launch board that includes the home of whoever is attacking
    #     us, which they have just emptied to do it.
    caps = []
    for n in s.neighbors:
        o = sysmap[n]
        if o.owner_id != pid:
            dist = post.travel_turns(s.id, n) or 1
            if ships >= _required(post, orc, pid, o, dist, pos):
                caps.append((_richness(post, pid, o, max_prod, pos), -o.ships, n))
    if caps:
        caps.sort(reverse=True)
        return Order(pid, s.id, caps[0][2], ships)

    # (b) Retreat to the most defensible friend (biggest garrison, richest front).
    friends = [n for n in s.neighbors if sysmap[n].owner_id == pid]
    if friends:
        friends.sort(
            key=lambda n: (sysmap[n].ships, _front_pull(post, pid, n, max_prod, pos), -n),
            reverse=True,
        )
        return Order(pid, s.id, friends[0], ships)

    # (c) Cornered. Only sortie if truly overwhelmed; otherwise hold — a garrison
    #     kills more attackers than a doomed strike on a weak neighbour would.
    enemy_in = _incoming(post, s.id, pid, hostile=True)
    friend_in = _incoming(post, s.id, pid, hostile=False)
    if enemy_in > pos.overwhelm * (ships + friend_in):
        enemies = [n for n in s.neighbors if sysmap[n].owner_id != pid]
        if enemies:
            weakest = min(enemies, key=lambda n: (sysmap[n].ships, n))
            return Order(pid, s.id, weakest, ships)
    return None


def _front_pull(post, pid, sid, max_prod: int, pos: Posture) -> float:
    """How rich a prize the front at ``sid`` faces — its richest non-owned neighbour."""
    best = 0.0
    for n in post.systems[sid].neighbors:
        o = post.systems[n]
        if o.owner_id != pid:
            best = max(best, _richness(post, pid, o, max_prod, pos))
    return best


def _flow_to_front(post, owned, frontier, pid, max_prod, pos: Posture) -> dict[int, int]:
    """Multi-source BFS over owned territory: rear node -> next hop toward the front.

    Seeds are ordered by the richness of the prize each frontier faces, so a rear
    node adjacent to two fronts flows toward the *richer* one. Sorted throughout,
    so a rear system's next hop stays stable while the frontier does, rather than
    oscillating turn to turn.
    """
    parent: dict[int, int] = {}
    seen = set(frontier)
    seeds = sorted(frontier,
                   key=lambda sid: (-_front_pull(post, pid, sid, max_prod, pos), sid))
    queue = deque(seeds)
    while queue:
        cur = queue.popleft()
        for nbr in sorted(post.systems[cur].neighbors):
            if nbr in owned and nbr not in seen:
                seen.add(nbr)
                parent[nbr] = cur
                queue.append(nbr)
    return parent
