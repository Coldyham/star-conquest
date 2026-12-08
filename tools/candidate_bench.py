#!/usr/bin/env python3
"""A bot tried as one more of knower's borrowed candidates, paired by seed.

    uv run python tools/candidate_bench.py --borrow actuary                 # Search, head to head
    uv run python tools/candidate_bench.py --borrow actuary:3 --stop 3      # ...at Council, beside Field
    uv run python tools/candidate_bench.py --borrow actuary --vs marshal thinker
    uv run python tools/candidate_bench.py --borrow actuary --report
    uv run python tools/candidate_bench.py --borrow actuary --time --seeds 3   # its cost
    uv run python tools/candidate_bench.py --borrow actuary:3 --instead actuary --stop 3
    uv run python tools/candidate_bench.py --borrow actuary:3 --with LOOKAHEAD=0 --instead actuary --stop 3
    uv run python tools/candidate_bench.py --borrow heuristic --params reserve_floor=0 \
        --params reserve_fraction=0 --stop 3 --vs marshal thinker   # beside stock heuristic

knower at ``--stop`` (2 Search, 3 Council) with the bot ``--borrow`` names
(``name:aux`` borrows a stop of its knob) appended after every other borrowed
opening (`knower._externals`), for the seats under test only. Appended last, it
changes nothing until its line outscores every other one, so a seat whose new
candidate is never picked plays exactly as knower does, and a bot knower
already borrows at the stop is refused: a second copy could never be picked.
Every other seat in the
game is untouched, a knower included, and models the seat under test as it
models any knower seat (`knower._surrogate`). At Council the candidate's line is
played on by the bot that proposed it, as every borrowed candidate's is
(`knower._policy_advance`). ``--instead NAME[:AUX]`` puts the candidate in the
place of a bot knower already borrows at that stop, in its slot and with its
salt, rather than after the rest: ``--borrow actuary:3 --instead actuary --stop
3`` is Council with its actuary at Hunt, and ``--borrow actuary:1 --instead
actuary`` is Council exactly. ``--with CONST=VALUE`` sets a constant of the
borrowed bot's module for the length of each of its calls for the seat under
test only (``LOOKAHEAD=0``: Hunt without its look-ahead), so the same bot
elsewhere in the game plays as it ships. ``--params FIELD=VALUE`` does the same
for an `AiParams` field of the seat the borrowed bot is asked about (the built-in
heuristic reads them; every candidate otherwise reads the seat under test's
own), so ``--borrow heuristic --params reserve_floor=0`` may sit beside the stock
heuristic knower already borrows.

``--vs knower`` (the default) plays that seat against knower at the same stop.
Two identical deterministic bots on every seating of a map score exactly the
fair share, so every point off it is the candidate's. Any other ``--vs`` plays
two arms on the same seeds and seatings, knower with the candidate and without,
and reports the difference seed by seed, in wins and in turns on the games
both arms won in the same seating.

Each decide of a seat under test also records which line the search picked, by
phase (`bot_distance.phase_of`: contested when we hold a system next to a live
rival's); whether the candidate's opening differed from the default's, and from
every other candidate's; whether its line changed the move played, against the best of the other lines;
and whether a new opening of its tied the pick, since a candidate listed last loses every tie
(docs/design/bots.md, "How differently two bots play"). Each seat's decide time
is kept too, a rough ratio from a loaded machine. ``--time`` is the cost figure:
positions from knower-only games at the stop, every ``TIME_EVERY`` turns, each
live seat timed in CPU on the same position with the candidate and without, in
one process; run it on a quiet machine.

Wall-clock guards are lifted (``ai.set_budget_scale(inf)``), so the result is the
same on any machine. Rows append to
``results/candidates/<label>/<borrow>_stop<stop>.jsonl`` and a rerun plays only
the games missing. As in `tools/win_turns.py`, every row carries ``rev``, a digest
of the code that decides a game (`win_turns.play_rev`); the label defaults to it,
so a changed tree starts a ledger of its own, and a named ledger refuses rows
from another tree. The default seeds start past the block evolved was trained and
selected on (2,000,000 to 5,400,000, docs/design/evolved.md, "Measuring it"), so a
borrowed evolved meets no map its weights were fitted to.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import json
import math
import multiprocessing
import os
import statistics
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import fields, replace
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from starconquest import ai, engine, replay
from starconquest.model import AiParams
from starconquest.settings import Settings, build_state
from tools.bot_distance import PHASES, phase_of
from tools.evo_bench import CELLS, Cell, Seat, load
from tools.win_turns import foreign_revs, git_hint, play_rev

RESULTS = ROOT / "results" / "candidates"
SEED_BASE = 7_200_000
MAX_TURNS = 600
TIME_EVERY = 10                 # `--time`: a position every this many turns
VARIANT, BASE = "variant", "base"
# knower's own openings by line index, ahead of the borrowed ones: the names
# `POSTURE_VARIANTS` gives them in its comments.
POSTURES = ("default", "timid", "all-in", "push-for-depth")

# --------------------------------------------------------------------------- #
# The patch on knower's module, once per worker
# --------------------------------------------------------------------------- #
_patched = None                 # the knower module the wrappers below sit on
_under_test: frozenset[int] = frozenset()
_borrow: tuple[str, float | None] = ("", None)
_instead: tuple[str, float | None] | None = None   # the entry `_borrow` replaces, if any
_with: dict[str, float] = {}    # the borrowed module's constants, set around its calls
_params: dict[str, float] = {}  # the borrowed bot's seat's AiParams, set around its calls
_deciding: int | None = None    # the seat under test whose search is running
_rec: dict | None = None        # that search's openings, their labels, its last lines
_tally: dict = {}               # this game's counts, by phase


def _patch():
    """Wrap knower's `_externals` (the candidate, for a seat under test) and,
    as pass-throughs, the four functions a search's record is read from."""
    global _patched
    k = sys.modules[ai.STRATEGIES["knower"].__module__]
    if _patched is k:
        return
    externals, search, candidates = k._externals, k._search, k._candidates
    external_plan, advance, policy_advance = k._external_plan, k._advance, k._policy_advance

    def _externals():
        out = externals()
        if _deciding is None:
            return out
        if _instead is None:
            return out + (_borrow,)
        return tuple(_borrow if e == _instead else e for e in out)

    def _search(state, pid, orc, turns, deadline):
        global _deciding, _rec
        if pid not in _under_test:
            return search(state, pid, orc, turns, deadline)
        _deciding, _rec = pid, {"plans": [], "labels": {}, "lines": None, "root": True}
        try:
            root = search(state, pid, orc, turns, deadline)
            try:
                _record(state, pid, root, _rec)
            except Exception:             # noqa: BLE001 — a count must never move a move
                _tally.setdefault("errors", 0)
                _tally["errors"] += 1
            return root
        finally:
            _deciding, _rec = None, None

    def _candidates(state, pid, orc, base):
        for plan in candidates(state, pid, orc, base):
            if _rec is not None:
                _rec["plans"].append(plan)
            yield plan

    def _external_plan(state, pid, borrowed, salt):
        if borrowed is _borrow and (_with or _params):
            with _constants(borrowed[0], _with), _seat_params(state, pid, _params):
                plan = external_plan(state, pid, borrowed, salt)
        else:
            plan = external_plan(state, pid, borrowed, salt)
        if _rec is not None and _rec["root"] and plan is not None:
            _rec["labels"][id(plan)] = borrowed
        return plan

    def _stepped(fn):
        def step(lines, pid, humans):
            if _rec is not None:
                _rec["root"] = False
            out = fn(lines, pid, humans)
            if _rec is not None:
                _rec["lines"] = out
            return out
        return step

    k._externals, k._search, k._candidates = _externals, _search, _candidates  # pyright: ignore[reportAttributeAccessIssue]
    k._external_plan = _external_plan  # pyright: ignore[reportAttributeAccessIssue]
    k._advance, k._policy_advance = _stepped(advance), _stepped(policy_advance)  # pyright: ignore[reportAttributeAccessIssue]
    _patched = k


@contextlib.contextmanager
def _constants(name: str, values: dict[str, float]):
    """``values`` set on the module that plays ``name``, put back after."""
    module = sys.modules[ai.STRATEGIES[name].__module__]
    held = {k: getattr(module, k) for k in values}
    try:
        for k, v in values.items():
            setattr(module, k, type(held[k])(v))
        yield
    finally:
        for k, v in held.items():
            setattr(module, k, v)


@contextlib.contextmanager
def _seat_params(state, pid: int, values: dict[str, float]):
    """``values`` set on ``pid``'s `AiParams` in ``state``, put back after. The
    borrowed bot is asked on a clone, which copies them (`knower._clone`)."""
    if not values:
        yield
        return
    player = state.players[pid]
    held = player.ai_params
    player.ai_params = replace(held, **{k: type(getattr(held, k))(v) for k, v in values.items()})
    try:
        yield
    finally:
        player.ai_params = held


def _tweaks(params: dict[str, float]) -> str:
    return ",".join(f"{k}={v:g}" for k, v in sorted(params.items()))


def _label(borrowed) -> str:
    name, aux = borrowed
    label = name if aux is None else f"{name}:{aux:g}"
    if borrowed is _borrow and _params:
        label += "+" + _tweaks(_params)
    return label


def _sig(plan):
    """An opening as what it sends where: one ship's difference is a different
    opening."""
    sent: Counter = Counter()
    for o in plan:
        sent[(o.source_id, o.dest_id)] += o.ships
    return tuple(sorted((k, v) for k, v in sent.items() if v > 0))


def _value(score) -> float:
    return score.get() if hasattr(score, "get") else float(score)


def _record(state, pid, root, rec) -> None:
    """Count one search of a seat under test into this game's tally."""
    plans = rec["plans"]
    if not plans:
        return                  # a zero-ply search returns the default unsearched
    k = sys.modules[ai.STRATEGIES["knower"].__module__]
    labels = [_label(rec["labels"][id(p)]) if id(p) in rec["labels"]
              else _label(k._SOURCE[id(p)]) if id(p) in k._SOURCE
              else POSTURES[i]
              for i, p in enumerate(plans)]
    chosen = next((i for i, p in enumerate(plans) if p is root), None)
    phase = phase_of(state, pid)
    t = _tally.setdefault(phase, {"decides": 0, "picks": Counter(), "borrow": Counter()})
    t["decides"] += 1
    t["picks"][labels[chosen] if chosen is not None else "?"] += 1
    # The candidate's line, found by the entry that proposed it.
    b = next((i for i, p in enumerate(plans) if rec["labels"].get(id(p)) is _borrow), None)
    c = t["borrow"]
    if b is None:
        c["absent"] += 1
        return
    c["offered"] += 1
    sigs = [_sig(p) for p in plans]
    novel = sigs[b] not in sigs[:b] + sigs[b + 1:]
    c["differs"] += sigs[b] != sigs[0]
    c["novel"] += novel
    c["chosen"] += chosen == b
    lines = rec["lines"]
    if lines is None or len(lines) != len(plans):
        c["unscored"] += 1
        return
    values = [_value(line.score) for line in lines]
    # What the search plays without the candidate (or, in another's place, with
    # neither): the first best of the rest.
    without = max((i for i in range(len(plans)) if i != b), key=lambda i: (values[i], -i))
    c["changed"] += chosen == b and sigs[b] != sigs[without]
    c["tied"] += novel and chosen != b and values[b] >= values[cast(int, chosen)]


# --------------------------------------------------------------------------- #
# Games
# --------------------------------------------------------------------------- #
def play_one(cell: Cell, seed: int, seats: tuple[str, ...], stop: int,
             borrow: tuple[str, float | None], opp: Seat | None,
             instead: tuple[str, float | None] | None = None,
             with_: dict[str, float] | None = None,
             params: dict[str, float] | None = None) -> dict:
    """One game; ``seats[i]`` holds pid ``i + 1`` and is VARIANT, BASE or the
    opponent's label. Returns the ledger row."""
    global _under_test, _borrow, _instead, _with, _params, _tally
    if "knower" not in ai.STRATEGIES:
        ai.load_models()
    _patch()
    ai.set_budget_scale(math.inf)       # every call: a forked worker inherits guards
    cfg = Settings(mode=cell.mode, nodes=cell.nodes, players=cell.players,
                   ship_ly_per_turn=cell.ly, autoplay=True)
    state = build_state(cfg, seed)
    for pid, seat in enumerate(seats, start=1):
        if seat in (VARIANT, BASE):
            name, aux = "knower", float(stop)
        else:
            assert opp is not None
            name, aux = opp.name, opp.aux
        player = state.players[pid]
        player.ai_strategy = name
        player.ai_params = replace(player.ai_params, aux=1.0 if aux is None else aux)
    _under_test = frozenset(pid for pid, seat in enumerate(seats, start=1) if seat == VARIANT)
    _borrow, _instead, _with, _tally = borrow, instead, dict(with_ or {}), {}
    _params = dict(params or {})
    ms: dict[int, float] = defaultdict(float)
    calls: Counter = Counter()

    def timed(st, q):
        t = time.perf_counter()
        try:
            return ai.decide(st, q)
        finally:
            ms[q] += (time.perf_counter() - t) * 1000
            calls[q] += 1

    t0 = time.perf_counter()
    while state.winner is None and state.turn < MAX_TURNS:
        replay.reseed(state)
        engine.end_turn(state, decide=timed)
    return {"cell": str(cell), "seed": seed, "seats": list(seats),
            "winner": state.winner, "turns": state.turn,
            "secs": round(time.perf_counter() - t0, 2),
            "ms": {str(q): [calls[q], round(ms[q], 1)] for q in sorted(calls)},
            "tally": {ph: v if ph == "errors" else
                      {"decides": v["decides"], "picks": dict(v["picks"]),
                       "borrow": dict(v["borrow"])} for ph, v in _tally.items()}}


def seatings(cell: Cell, arm: str, other: str):
    """Every seating of ``arm`` against ``other`` in ``cell``: both ways round in
    a duel, ``arm`` in each seat against copies of ``other`` in a free-for-all."""
    if cell.players == 2:
        return [(arm, other), (other, arm)]
    return [tuple(arm if i == k else other for i in range(cell.players))
            for k in range(cell.players)]


def schedule(cell: Cell, opp: str, seeds: range):
    for seed in seeds:
        if opp == "knower":
            for seats in seatings(cell, VARIANT, BASE):
                yield seed, seats
        else:
            for arm in (VARIANT, BASE):
                for seats in seatings(cell, arm, opp):
                    yield seed, seats


def _key(cell: str, seed: int, seats) -> str:
    return f"{cell}|{seed}|{','.join(seats)}"


def ledger(label: str, borrow: Seat, stop: int, instead: Seat | None = None,
           with_: dict[str, float] | None = None,
           params: dict[str, float] | None = None) -> Path:
    name = (str(borrow) + "".join(f"_{k}={v:g}" for k, v in sorted((with_ or {}).items()))
            + "".join(f"_{k}={v:g}" for k, v in sorted((params or {}).items()))
            + (f"_for_{instead}" if instead is not None else ""))
    return RESULTS / label / f"{name.replace(':', '@')}_stop{stop}.jsonl"


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
def _mean_z(xs: list[float], fair: float) -> tuple[float, float, int]:
    n = len(xs)
    if not n:
        return math.nan, math.nan, 0
    mean = sum(xs) / n
    var = sum((x - mean) ** 2 for x in xs) / max(1, n - 1)
    if var > 0:
        return mean, (mean - fair) / math.sqrt(var / n), n
    return mean, 0.0 if mean == fair else math.copysign(math.inf, mean - fair), n


def per_seed(rows: list[dict], cell: Cell, arm: str, other: str) -> dict[int, float]:
    """``{seed: arm's mean result over every seating}`` where all were played; a
    win 1, a game left unfinished at ``MAX_TURNS`` the fair share."""
    want = {tuple(s) for s in seatings(cell, arm, other)}
    by: dict[int, list[float]] = defaultdict(list)
    for r in rows:
        if r["cell"] != str(cell) or tuple(r["seats"]) not in want:
            continue
        w = r["winner"]
        by[r["seed"]].append(1.0 / cell.players if w is None else float(r["seats"][w - 1] == arm))
    return {s: sum(v) / len(v) for s, v in by.items() if len(v) == len(want)}


def _ms_per_decide(rows: list[dict], arm: str) -> float:
    n = total = 0.0
    for r in rows:
        for pid, seat in enumerate(r["seats"], start=1):
            if seat == arm and str(pid) in r["ms"]:
                c, m = r["ms"][str(pid)]
                n, total = n + c, total + m
    return total / n if n else math.nan


def report(rows: list[dict], cells: list[Cell], opps: list[str], title: str) -> None:
    print(f"\n{title}")
    for opp in opps:
        if opp == "knower":
            print("\nhead to head against knower at the same stop "
                  "(win share, fair = 1/players; points above fair, z over seeds)")
            pooled = []
            for cell in cells:
                ps = per_seed(rows, cell, VARIANT, BASE)
                fair = 1.0 / cell.players
                m, z, n = _mean_z(list(ps.values()), fair)
                pooled += [x - fair for x in ps.values()]
                sub = [r for r in rows if r["cell"] == str(cell)
                       and set(r["seats"]) == {VARIANT, BASE}]
                unf = sum(r["winner"] is None for r in sub)
                cost = _ms_per_decide(sub, VARIANT) / _ms_per_decide(sub, BASE)
                print(f"  {cell!s:<16} {m:6.1%}  {100 * (m - fair):+5.1f} pts  z {z:+5.2f}"
                      f"  n {n:3d}" + (f"  unfinished {unf}" if unf else "")
                      + f"   ms/decide x{cost:.2f}")
            m, z, n = _mean_z(pooled, 0.0)
            print(f"  {'pooled':<16} {'':6}  {100 * m:+5.1f} pts  z {z:+5.2f}  n {n:3d}")
            shares([r for r in rows if set(r["seats"]) == {VARIANT, BASE}], cells)
            continue
        print(f"\nagainst {opp}: knower without and with the candidate, paired by seed")
        diffs = []
        for cell in cells:
            v = per_seed(rows, cell, VARIANT, opp)
            b = per_seed(rows, cell, BASE, opp)
            d = [v[s] - b[s] for s in v if s in b]
            bm, _, _ = _mean_z([b[s] for s in v if s in b], 0.0)
            vm, _, _ = _mean_z([v[s] for s in v if s in b], 0.0)
            dm, dz, n = _mean_z(d, 0.0)
            diffs += d
            sub = [r for r in rows if r["cell"] == str(cell) and opp in r["seats"]]
            cost = _ms_per_decide(sub, VARIANT) / _ms_per_decide(sub, BASE)
            print(f"  {cell!s:<16} {bm:6.1%} -> {vm:6.1%}  {100 * dm:+5.1f} pts  z {dz:+5.2f}"
                  f"  n {n:3d}   ms/decide x{cost:.2f}")
        dm, dz, n = _mean_z(diffs, 0.0)
        print(f"  {'pooled':<16} {'':16}  {100 * dm:+5.1f} pts  z {dz:+5.2f}  n {n:3d}")
        turns_report(rows, cells, opp)
        shares([r for r in rows if opp in r["seats"]], cells)


def won_turns(rows: list[dict], cell: Cell, arm: str, other: str) -> dict[tuple, int]:
    """``{(seed, seating index): turns}`` for each game ``arm`` won."""
    order = {tuple(s): i for i, s in enumerate(seatings(cell, arm, other))}
    out = {}
    for r in rows:
        seats = tuple(r["seats"])
        if r["cell"] != str(cell) or seats not in order or r["winner"] is None:
            continue
        if seats[r["winner"] - 1] == arm:
            out[(r["seed"], order[seats])] = r["turns"]
    return out


def turns_report(rows: list[dict], cells: list[Cell], opp: str) -> None:
    """Turns to win with the candidate and without, on the games both arms won in
    the same seating; z over those pairs."""
    print(f"\nturns to win against {opp}, games both arms won (paired by seed and seating)")
    pooled_d, pooled_rel = [], []
    for cell in cells:
        v = won_turns(rows, cell, VARIANT, opp)
        b = won_turns(rows, cell, BASE, opp)
        keys = [k for k in v if k in b]
        d = [v[k] - b[k] for k in keys]
        rel = [v[k] / b[k] - 1 for k in keys]
        pooled_d += d
        pooled_rel += rel
        if not keys:
            continue
        dm, dz, n = _mean_z(d, 0.0)
        bm = statistics.mean(b[k] for k in keys)
        fewer = sum(x < 0 for x in d)
        more = sum(x > 0 for x in d)
        print(f"  {cell!s:<16} {bm:6.1f} -> {bm + dm:6.1f}  {dm:+5.2f} turns "
              f"({100 * statistics.mean(rel):+5.1f}%)  z {dz:+5.2f}  n {n:3d}"
              f"  fewer {fewer} more {more}")
    if pooled_d:
        dm, dz, n = _mean_z(pooled_d, 0.0)
        print(f"  {'pooled':<16} {'':16}  {dm:+5.2f} turns "
              f"({100 * statistics.mean(pooled_rel):+5.1f}%)  z {dz:+5.2f}  n {n:3d}")


def shares(rows: list[dict], cells: list[Cell]) -> None:
    """The search's picks and the candidate's counts over every seat under test."""
    for phase in PHASES:
        picks: Counter = Counter()
        borrow: Counter = Counter()
        decides = 0
        for r in rows:
            if r["cell"] not in {str(c) for c in cells}:
                continue
            t = r.get("tally", {}).get(phase)
            if t:
                decides += t["decides"]
                picks.update(t["picks"])
                borrow.update(t["borrow"])
        if not decides:
            continue
        print(f"\n{phase} decisions: {decides}")
        print("  picked  " + "  ".join(f"{k} {v / decides:.1%}" for k, v in picks.most_common()))
        offered = borrow["offered"]
        if offered:
            print(f"  candidate offered {offered / decides:.1%}; of those its opening differs "
                  f"from the default's {borrow['differs'] / offered:.1%}, from every other "
                  f"line's {borrow['novel'] / offered:.1%}")
            print(f"  its line picked {borrow['chosen'] / offered:.1%}, changing the move "
                  f"played {borrow['changed'] / offered:.1%}; a new opening level with the "
                  f"pick, lost on list order {borrow['tied'] / offered:.1%}"
                  + (f"; unscored {borrow['unscored']}" if borrow["unscored"] else ""))
        if borrow["absent"]:
            print(f"  candidate absent (it raised, or is not registered) {borrow['absent']}")
    errors = sum(r.get("tally", {}).get("errors", 0) for r in rows)
    if errors:
        print(f"\n  {errors} searches not counted: the record raised")


# --------------------------------------------------------------------------- #
# Cost
# --------------------------------------------------------------------------- #
def positions(cell: Cell, seed: int, stop: int) -> list:
    """Boards from a game every seat of which is knower at ``stop``, each as its
    turn began, every ``TIME_EVERY`` turns."""
    cfg = Settings(mode=cell.mode, nodes=cell.nodes, players=cell.players,
                   ship_ly_per_turn=cell.ly, autoplay=True)
    state = build_state(cfg, seed)
    for player in state.non_neutral_players():
        player.ai_strategy = "knower"
        player.ai_params = replace(player.ai_params, aux=float(stop))
    out = []
    while state.winner is None and state.turn < MAX_TURNS:
        replay.reseed(state)
        if state.turn % TIME_EVERY == 0:
            out.append(copy.deepcopy(state))
        engine.end_turn(state, decide=ai.decide)
    return out


def _cpu_ms(board, pid: int, under: frozenset[int]) -> float:
    global _under_test
    board = copy.deepcopy(board)
    _under_test = under
    t = time.process_time()
    engine.decide_seat(board, pid, ai.decide)
    return (time.process_time() - t) * 1000


def time_cost(cells: list[Cell], seeds: range, stop: int, borrow, instead=None,
              with_=None, params=None) -> None:
    """CPU ms of a decide with the candidate and without, on the same positions,
    which go first alternating, in this process."""
    global _borrow, _instead, _with, _params
    _patch()
    ai.set_budget_scale(math.inf)
    _borrow, _instead, _with, _params = borrow, instead, dict(with_ or {}), dict(params or {})
    what = (_label(borrow) + "".join(f" {k}={v:g}" for k, v in _with.items())
            + (f" in place of {_label(instead)}" if instead else ""))
    print(f"CPU ms a decide, knower at stop {stop}, without and with {what}; "
          f"load average {os.getloadavg()[0]:.2f}")
    for cell in cells:
        base, more = [], []
        for seed in seeds:
            for k, board in enumerate(positions(cell, seed, stop)):
                for player in board.non_neutral_players():
                    if not player.alive or not board.systems_of(player.id):
                        continue
                    arms = (frozenset(), frozenset({player.id}))
                    first, second = arms if k % 2 == 0 else arms[::-1]
                    a, b = _cpu_ms(board, player.id, first), _cpu_ms(board, player.id, second)
                    base.append(a if k % 2 == 0 else b)
                    more.append(b if k % 2 == 0 else a)
        if not base:
            continue
        p75 = lambda xs: sorted(xs)[int(0.75 * (len(xs) - 1))]
        extra = [m - b for b, m in zip(base, more)]
        print(f"  {cell!s:<16} n {len(base):4d}   median {statistics.median(base):6.1f} -> "
              f"{statistics.median(more):6.1f}   p75 {p75(base):6.1f} -> {p75(more):6.1f}   "
              f"x{sum(more) / sum(base):.2f} in total, +{statistics.median(extra):.1f} ms median")
    print(f"  load average {os.getloadavg()[0]:.2f}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--borrow", required=True, help="name[:aux] of the bot to borrow")
    ap.add_argument("--stop", type=int, default=2, choices=(2, 3),
                    help="knower's Oracle stop: 2 Search (default), 3 Council")
    ap.add_argument("--with", dest="with_", action="append", default=[],
                    help="CONST=VALUE on the borrowed bot's module, around its calls only")
    ap.add_argument("--params", action="append", default=[],
                    help="FIELD=VALUE on the borrowed bot's seat's AiParams, around its calls only")
    ap.add_argument("--instead", default=None,
                    help="name[:aux] of a bot knower borrows at the stop, for the candidate to replace")
    ap.add_argument("--vs", nargs="*", default=["knower"],
                    help="knower (head to head, the default) or opponents, name[:aux]")
    ap.add_argument("--cell", action="append", default=[], help="mode:nodes:ly:players")
    ap.add_argument("--seeds", type=int, default=50)
    ap.add_argument("--seed-base", type=int, default=SEED_BASE)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--label", default=None, help="ledger name (default: this tree's rev)")
    ap.add_argument("--report", action="store_true", help="re-print from the ledger only")
    ap.add_argument("--time", action="store_true",
                    help="time the candidate on matched positions instead (try --seeds 3)")
    args = ap.parse_args(argv)

    ai.load_models()
    borrow = Seat.parse(args.borrow)
    for name in [borrow.name, *(Seat.parse(s).name for s in args.vs)]:
        if name not in ai.STRATEGIES:
            ap.error(f"unknown bot {name!r}; known: {', '.join(sorted(ai.STRATEGIES))}")
    instead = Seat.parse(args.instead) if args.instead else None
    swap = (instead.name, instead.aux) if instead else None
    with_ = {}
    module = sys.modules[ai.STRATEGIES[borrow.name].__module__]
    for item in args.with_:
        const, _, value = item.partition("=")
        if not isinstance(getattr(module, const, None), (bool, int, float)) or not value:
            ap.error(f"--with {item}: {borrow.name} has no number or flag {const!r}")
        with_[const] = float(value)
    params = {}
    for item in args.params:
        field, _, value = item.partition("=")
        if field not in {f.name for f in fields(AiParams)} or field == "aux" or not value:
            ap.error(f"--params {item}: not an AiParams field (aux is the borrow's own stop)")
        params[field] = float(value)
    k = sys.modules[ai.STRATEGIES["knower"].__module__]
    borrowed = k.EXTERNAL_CANDIDATES + (k.COUNCIL_CANDIDATES if args.stop == k.COUNCIL else ())
    if swap is not None and swap not in borrowed:
        ap.error(f"knower does not borrow {instead} at stop {args.stop}; it borrows "
                 + ", ".join(_label(e) for e in borrowed))
    if swap is None and not params and (borrow.name, borrow.aux) in borrowed:
        ap.error(f"knower already borrows {borrow} at stop {args.stop}; a second copy "
                 "could never be picked")
    cells = [Cell.parse(c) for c in (args.cell or CELLS)]
    if args.time:
        time_cost(cells, range(args.seed_base, args.seed_base + args.seeds), args.stop,
                  (borrow.name, borrow.aux), swap, with_, params)
        return 0
    rev = play_rev()
    path = ledger(args.label or rev, borrow, args.stop, instead, with_, params)
    rows = load(path)
    if not args.report and foreign_revs(rows, rev):
        ap.error(f"{path} holds games played by rev {', '.join(foreign_revs(rows, rev))}, and "
                 f"this tree is rev {rev}: name a new --label, or delete the ledger")
    stamp = {"rev": rev, "git": git_hint()}
    seeds = range(args.seed_base, args.seed_base + args.seeds)
    print(f"this tree: rev {rev}" + (f", git {stamp['git']}" if stamp["git"] else "")
          + f" · {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    if not args.report:
        done = {_key(r["cell"], r["seed"], r["seats"]) for r in rows}
        jobs = [(c, s, seats, Seat.parse(o) if o != "knower" else None)
                for c in cells for o in args.vs for s, seats in schedule(c, o, seeds)
                if _key(str(c), s, seats) not in done]
        print(f"{len(jobs)} games to play ({len(done)} already in the ledger), "
              f"{args.jobs} workers")
        if jobs:
            path.parent.mkdir(parents=True, exist_ok=True)
            t0 = time.perf_counter()
            with ProcessPoolExecutor(args.jobs, mp_context=multiprocessing.get_context("spawn")) as pool, \
                    open(path, "a") as fh:
                futures = [pool.submit(play_one, c, s, seats, args.stop, (borrow.name, borrow.aux),
                                       o, swap, with_, params) for c, s, seats, o in jobs]
                for i, fut in enumerate(as_completed(futures), 1):
                    row = {**fut.result(), **stamp}
                    fh.write(json.dumps(row) + "\n")
                    fh.flush()
                    rows.append(row)
                    if i % 50 == 0 or i == len(futures):
                        print(f"  {i}/{len(futures)}  {time.perf_counter() - t0:.0f}s", flush=True)
    rows = [r for r in rows if r["seed"] in seeds]
    if not rows:
        print("no games in the ledger for these seeds")
        return 1
    what = (str(borrow) + "".join(f" {k}={v:g}" for k, v in with_.items())
            + (f"+{_tweaks(params)}" if params else "")
            + (f" in place of {instead}" if instead else ""))
    report(rows, cells, args.vs, f"knower at stop {args.stop} + {what}, "
                                 f"seeds {args.seed_base}+{args.seeds}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
