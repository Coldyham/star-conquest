#!/usr/bin/env python3
"""Generate a gauntlet of rising difficulty from a spec: deal, probe, pick.

    uv run python tools/gauntlet_gen.py --run sym8 --spec spec.json
    uv run python tools/gauntlet_gen.py --run quick --stages 5 --seed 41 \\
        --spec-json '{"rules": {"mode": {"fix": "symmetric"}}, "opponents": {"not": ["knower"]}}'
    uv run python tools/gauntlet_gen.py --run sym8 --targets --target-slack 3   # rerun: picks again, plays nothing

Deals candidates from the spec (`starconquest/dealer.py`) a round at a time, one
at each stage's depth with opponents for that depth, and plays each with every
probe in seat 1 (`gauntletgen.play`, the bot column's funnel; budgets lifted, so
a game is the same on any machine). It stops at the end of the first round the
pick settles (`gauntletgen.settled`), or after ``--rounds``. A candidate's difficulty is the share of probes that lose
it, as `tools/gauntlet_check.py` measures a stage, with the probes' mean winning
turns breaking ties. The candidates some probe won are ordered by difficulty and
one is taken at each of ``stages`` evenly spaced places, so the gauntlet rises
across the whole spread. The last stage may be a map no probe won (but every
probe game finished), unless ``--no-unwon-last``.

With ``--targets`` (or ``--targets fastest``) each stage some probe won gets a
target: the slowest (or the fastest) probe win plus ``--target-slack`` turns.
``--lives`` sets the lives a run of it starts with. ``--shape concertina`` or
``--shape cross-stitch`` joins the stages in a branching shape instead of a
line: ``--stages`` stays the run's length, the number of columns, and each wide
column holds a pair about as hard as each other but different in size, lane
length or layout (``gauntletgen.widths``, ``pick_shape``). ``--bonus N`` hangs
a bonus stage off every Nth column but the last: a dead end behind a gated lane
whose win in a run grants a life (``gauntletgen.pick_bonus``, ``build_shape``).
Design: docs/design/gauntlet-gen.md, "Generated gauntlets", *Shapes* and
*Bonus stages*.

Every game is a line in ``results/gauntlet_gen/<run>.jsonl`` the moment it
finishes; the run's spec, seed and rounds head the file, and a rerun plays only
the games not there; the shape and the bonus are in the header too, since they
change what is dealt. The pick is appended as its own line, its alike pairs named. The
gauntlet is written to
``results/gauntlet_gen/<run>.json`` (and ``--out``), the file a desktop player
drops in the game's gauntlets folder.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from starconquest import ai, dealer, gauntlet
from starconquest import gauntletgen as gg
from starconquest.gauntletgen import candidates, measure, pick, settled, target  # noqa: F401
from starconquest.settings import Settings, random_seed

RESULTS = ROOT / "results" / "gauntlet_gen"
PROBES = gg.PROBES
# Bots slow enough to make a probe game, or every turn of a game they sit in,
# take minutes: worth saying before a run with them starts. knower at Off is a
# probe and fast; only its oracle is slow.
SLOW = ("knower", "actuary")
MAX_TURNS = gg.MAX_TURNS


def _shown(path: Path) -> str:
    """``path`` relative to the repo when it is in it."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def play_one(key: str, stage: dict, bot: str) -> dict:
    if gg.probe_profile(bot)[0] not in ai.STRATEGIES:
        ai.load_models()
    ai.set_budget_scale(math.inf)
    return gg.play_one(key, stage, bot, MAX_TURNS)


def load(path: Path) -> tuple[dict | None, list[dict]]:
    """The run's header and its game rows. A line cut short by a killed run is
    skipped."""
    head, rows = None, []
    if not path.exists():
        return head, rows
    for line in path.read_text().splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("header"):
            head = row
        elif not row.get("pick"):
            rows.append(row)
    return head, rows


def report(measured: list[dict], picked: list[dict], probes: list[str], alike: list[int] = (),
           bonuses: dict[int, dict] | None = None) -> None:
    bonuses = bonuses or {}
    chosen = {m["key"] for m in picked} | {m["key"] for m in bonuses.values()}
    print(f"\n{len(measured)} candidates, {len(probes)} probes ({', '.join(probes)})")
    for m in sorted(measured, key=lambda m: (m["depth"], m["key"])):
        if m["difficulty"] is None:
            continue
        mark = "*" if m["key"] in chosen else " "
        turns = f"{m['win_turns']:.0f}t" if m["win_turns"] is not None else "-"
        print(f" {mark} depth {m['depth']:.2f}  {m['difficulty']:4.0%} lost  {turns:>5}  "
              f"{dealer.describe(Settings.from_dict(m['stage']))}")
    print(f"\nPicked {len(picked)}:")
    for i, m in enumerate(picked):
        turns = f"{m['win_turns']:.0f}t" if m["win_turns"] is not None else "-"
        print(f"  {i + 1:>2}  {m['difficulty']:4.0%} lost  {turns:>5}  "
              f"{dealer.describe(Settings.from_dict(m['stage']))}")
    for c, m in sorted(bonuses.items()):
        turns = f"{m['win_turns']:.0f}t" if m["win_turns"] is not None else "-"
        print(f"  bonus off column {c + 1}  {m['difficulty']:4.0%} lost  {turns:>5}  "
              f"{dealer.describe(Settings.from_dict(m['stage']))}")
    if picked and picked[0]["difficulty"] > 0:
        print("  note: some probe lost the first stage")
    if picked and picked[-1]["difficulty"] == 0:
        print("  note: every probe won the last stage")
    if picked and not picked[-1]["wins"]:
        print("  note: no probe won the last stage, so it has no target")
    for c in alike:
        print(f"  note: the pair in column {c + 1} is alike: no unused candidate near it differs")


def read_spec(a) -> dict:
    if a.spec_json:
        return json.loads(a.spec_json)
    if a.spec:
        return json.loads(Path(a.spec).read_text(encoding="utf-8"))
    return {}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="name of this run (its results file)")
    ap.add_argument("--spec", help="a spec .json file")
    ap.add_argument("--spec-json", help="a spec as JSON text")
    ap.add_argument("--stages", type=int, help="overrides the spec's stage count")
    ap.add_argument("--seed", type=int, help="overrides the spec's seed (default: rolled, then kept)")
    ap.add_argument("--rounds", type=int, default=gg.ROUNDS,
                    help=f"most rounds of candidates, one per stage each (default {gg.ROUNDS})")
    ap.add_argument("--probes", nargs="*", default=list(PROBES), help="bots that measure difficulty")
    ap.add_argument("--name", help="the gauntlet's name (default: Generated <seed>)")
    ap.add_argument("--targets", nargs="?", const="slowest", choices=gg.TARGETS,
                    help="give each stage the slowest (or the fastest) probe win as a target")
    ap.add_argument("--no-unwon-last", action="store_true",
                    help="never make the last stage a map no probe won")
    ap.add_argument("--target-slack", type=int, default=0, help="turns added to each target")
    ap.add_argument("--shape", choices=gg.SHAPES, default="line",
                    help="how the stages are joined (default line); --stages counts columns")
    ap.add_argument("--bonus", type=int, default=0,
                    help="hang a bonus stage, won for a life, off every Nth column (default 0, none)")
    ap.add_argument("--lives", type=int, default=1,
                    help=f"lives a run of it starts with, 1 to {gauntlet.LIVES_MAX} (default 1)")
    ap.add_argument("--out", help="also write the gauntlet file here")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args()

    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{a.run}.jsonl"
    head, rows = load(path)
    ai.load_models()
    if head is not None:
        # A rerun deals what the first run dealt; flags that would change it are refused.
        if "rounds" not in head:
            sys.exit(f"{_shown(path)} was dealt per stage, before rounds: use a new --run")
        raw, seed, rounds = head["spec"], head["seed"], head["rounds"]
        shape, bonus = head.get("shape", "line"), head.get("bonus", 0)
        changed = (a.spec, a.spec_json, a.stages is not None, a.seed not in (None, seed),
                   a.rounds not in (ap.get_default("rounds"), rounds),
                   a.shape not in (ap.get_default("shape"), shape),
                   a.bonus not in (ap.get_default("bonus"), bonus))
        if any(changed):
            sys.exit(f"{_shown(path)} already holds a run: drop the spec flags or use a new --run")
    else:
        raw = read_spec(a)
        if a.stages is not None:
            raw = {**raw, "stages": a.stages}
        seed = a.seed if a.seed is not None else raw.get("seed")
        if not isinstance(seed, int):
            seed = random_seed()
        rounds = max(1, a.rounds)
        shape, bonus = a.shape, max(0, min(gg.BONUS_MAX, a.bonus))
    spec = dealer.Spec.from_dict(raw)
    if stuck := dealer.problems(spec):
        sys.exit("\n".join(stuck))
    if slow := [b for b in SLOW if any(o.partition(":")[0] == b for o in spec.opponents)]:
        print(f"note: {', '.join(slow)} may sit in these games and are slow: expect minutes a game")

    cols, free = gg.widths(shape, spec.stages), bool(dealer.free_axes(spec))
    if shape != "line" and not free:
        print("note: the two tracks may look alike: this spec fixes size, layout and lane length")
    cands = candidates(spec, seed, rounds, shape, bonus)
    extra = len(gg.bonus_columns(len(cols), bonus))
    if head is None:
        top = {"header": True, "spec": spec.to_dict(), "seed": seed, "rounds": rounds}
        if shape != "line":
            top["shape"] = shape
        if bonus:
            top["bonus"] = bonus
        with open(path, "a") as out:
            out.write(json.dumps(top) + "\n")
    done = {(r["key"], r["bot"]) for r in rows}
    print(f"seed {seed}: at most {rounds} rounds of {sum(cols) + extra} candidates, "
          f"{len(done)} games already in {_shown(path)}", flush=True)
    t0, shown = time.time(), None
    with ProcessPoolExecutor(a.workers) as pool:
        for r in range(rounds):
            dealt = [c for c in cands if c["round"] <= r]
            jobs = [(c, b) for c in dealt if c["round"] == r for b in a.probes if (c["key"], b) not in done]
            if jobs:
                print(f"round {r + 1}: {len(jobs)} games to play", flush=True)
                with open(path, "a") as out:
                    futures = [pool.submit(play_one, c["key"], c["stage"], b) for c, b in jobs]
                    for i, fut in enumerate(as_completed(futures), 1):
                        row = fut.result()
                        out.write(json.dumps(row) + "\n")
                        out.flush()
                        rows.append(row)
                        print(f"  {i}/{len(jobs)} {row['bot']}: {'won' if row['won'] else 'lost'} "
                              f"in {row['turns']}t ({time.time() - t0:.0f}s)", flush=True)
            stop, shown = settled(measure(dealt, rows, a.probes), spec.stages, not a.no_unwon_last,
                                  len(a.probes), shown, cols, free, bonus)
            if stop:
                print(f"settled after round {r + 1}", flush=True)
                cands = dealt
                break

    measured = measure(cands, rows, a.probes)
    name = a.name or f"Generated {seed}"
    bonuses: dict[int, dict] = {}
    if shape == "line" and not bonus:
        picked, alike = pick(measured, spec.stages, not a.no_unwon_last), []
        data = gg.build(f"gen-{a.run}", name, picked, a.targets, a.target_slack, a.lives)
    else:
        columns, alike = gg.pick_shape(measured, cols, not a.no_unwon_last)
        picked = [m for c in columns for m in c]
        bonuses = gg.pick_bonus(measured, columns, bonus)
        data = gg.build_shape(f"gen-{a.run}", name, columns, a.targets, a.target_slack, a.lives, bonuses)
        line = {"pick": True, "shape": shape, "columns": [[m["key"] for m in c] for c in columns],
                "alike": alike}
        if bonus:
            line["bonuses"] = {str(c): m["key"] for c, m in sorted(bonuses.items())}
        with open(path, "a") as out:
            out.write(json.dumps(line) + "\n")
    report(measured, picked, a.probes, alike, bonuses)
    if len(bonuses) < extra:
        print(f"  note: only {len(bonuses)} of {extra} bonus stages could be picked")
    if len(picked) < sum(cols):
        print(f"  note: only {len(picked)} candidates could be picked; "
              f"deal more with a new --run and a larger --rounds")
    g = gauntlet.Gauntlet.from_dict(data)
    if g is None or gauntlet.problems(g):
        sys.exit("the picked gauntlet does not read back: nothing written")
    for where in [RESULTS / f"{a.run}.json"] + ([Path(a.out)] if a.out else []):
        where.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {where}")


if __name__ == "__main__":
    main()
