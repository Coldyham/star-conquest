#!/usr/bin/env python3
"""Paired duels of actuary at Style: Learning against its temporary arms.

    uv run python tools/learning_arms.py --pilot                # a few games, timed
    uv run python tools/learning_arms.py --jobs 8               # the run, then the report
    uv run python tools/learning_arms.py --report               # the report alone

Every (cell, opponent, seed, seating) is played once by stock Learning and once
by each arm, so an arm is compared with stock on the same board. An arm is a set
of `models/actuary.py` flags (`ARMS`), set in the worker before its game; only a
Learning seat reads them, and every opponent here plays without them. An
undecided game counts as a loss for both sides. Each game is one JSON line in
`results/learning-arms/games.jsonl`, written as it finishes; a rerun plays only
the games not yet there. Findings: docs/design/learning.md.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from starconquest import ai
from starconquest.model import AiParams
from tools.sweep import BUDGET_SCALE, Seat, parse_cell, play_duel

OUT = ROOT / "results" / "learning-arms" / "games.jsonl"
ARMS = {
    "stock": {},
    "exposure": {"LEARN_EXPOSURE": True},
    "pooled": {"LEARN_POOLED": True},
    "both": {"LEARN_EXPOSURE": True, "LEARN_POOLED": True},
}
OPPONENTS = {"marshal": ("marshal", None), "knower Off": ("knower", 0.0),
             "actuary Field": ("actuary", 1.0)}
CELLS = ("random:18:6", "random:40:6")
LEARNING = 2.0
MAX_TURNS = 600


def _init() -> None:
    ai.load_models()
    ai.set_budget_scale(BUDGET_SCALE)


def _seat(strategy: str, aux: float | None) -> Seat:
    params = AiParams()
    if aux is not None:
        params.aux = aux
    return Seat(strategy, params)


def play(job: tuple[str, str, str, int, int]) -> dict:
    arm, cell_spec, opponent, seed, seating = job
    actuary = sys.modules["sc_model_actuary"]
    for flag in {f for flags in ARMS.values() for f in flags}:
        setattr(actuary, flag, ARMS[arm].get(flag, False))
    me = _seat("actuary", LEARNING)
    them = _seat(*OPPONENTS[opponent])
    seats = (me, them) if seating == 0 else (them, me)
    started = time.process_time()
    result = play_duel(parse_cell(cell_spec), seed, seats, MAX_TURNS)
    return {"arm": arm, "cell": cell_spec, "opponent": opponent, "seed": seed,
            "seating": seating, "won": result["winner"] == 1 + seating,
            "timed_out": result["timed_out"], "turns": result["turns"],
            "digest": result["digest"], "cpu": round(time.process_time() - started, 2)}


def _key(row: dict) -> tuple:
    return (row["arm"], row["cell"], row["opponent"], row["seed"], row["seating"])


def report(rows: list[dict]) -> None:
    games = {_key(r): r for r in rows}
    print(f"{len(games)} games; undecided {sum(r['timed_out'] for r in games.values())}; "
          f"cpu {sum(r['cpu'] for r in games.values()) / 3600:.1f} worker-h")
    stock = {k[1:]: r for k, r in games.items() if k[0] == "stock"}
    print("\nwin rate by arm and opponent (both cells, both seatings):")
    for arm in ARMS:
        line = []
        for opp in OPPONENTS:
            rs = [r for k, r in games.items() if k[0] == arm and k[2] == opp]
            line.append(f"{opp} {sum(r['won'] for r in rs) / max(1, len(rs)):.1%} ({len(rs)})")
        print(f"  {arm:<9}" + "   ".join(line))
    print("\neach arm against stock on the same game: arm-only wins / stock-only wins, z;"
          " identical boards")
    for arm in ARMS:
        if arm == "stock":
            continue
        print(f"  {arm}")
        for opp in OPPONENTS:
            cells = []
            pooled = [0, 0, 0, 0]
            for cell in CELLS:
                up = down = same = n = 0
                for k, r in games.items():
                    if k[0] != arm or k[1] != cell or k[2] != opp or k[1:] not in stock:
                        continue
                    s = stock[k[1:]]
                    n += 1
                    up += r["won"] and not s["won"]
                    down += s["won"] and not r["won"]
                    same += r["digest"] == s["digest"]
                pooled = [a + b for a, b in zip(pooled, (up, down, same, n))]
                cells.append(f"{cell.split(':')[1]}: +{up} / -{down} z {_z(up, down):+.2f}")
            up, down, same, n = pooled
            print(f"    {opp:<14}" + "   ".join(cells)
                  + f"   pooled +{up} / -{down} z {_z(up, down):+.2f}   same {same}/{n}")


def _z(up: int, down: int) -> float:
    return (up - down) / math.sqrt(up + down) if up + down else 0.0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--seeds", default="13001-13200")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--pilot", action="store_true", help="two seeds, timed, not recorded")
    ap.add_argument("--report", action="store_true", help="report on the recorded games only")
    args = ap.parse_args(argv)
    lo, hi = (int(x) for x in args.seeds.split("-"))
    seeds = range(lo, lo + 2) if args.pilot else range(lo, hi + 1)
    rows = [json.loads(line) for line in OUT.open()] if OUT.exists() else []
    if not args.report:
        done = {_key(r) for r in rows}
        jobs = [(arm, cell, opp, seed, seating) for seed in seeds for cell in CELLS
                for opp in OPPONENTS for seating in (0, 1) for arm in ARMS
                if args.pilot or (arm, cell, opp, seed, seating) not in done]
        print(f"{len(done)} games recorded, {len(jobs)} to play on {args.jobs} workers", flush=True)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        started = time.time()
        with ProcessPoolExecutor(args.jobs, initializer=_init) as pool, \
                (open("/dev/null", "w") if args.pilot else OUT.open("a")) as out:
            futures = [pool.submit(play, job) for job in jobs]
            by_cell: dict[tuple, list[float]] = defaultdict(list)
            for i, fut in enumerate(as_completed(futures), 1):
                row = fut.result()
                out.write(json.dumps(row) + "\n")
                out.flush()
                rows.append(row)
                by_cell[(row["cell"], row["opponent"])].append(row["cpu"])
                if i % 50 == 0 or i == len(jobs):
                    print(f"  {i}/{len(jobs)} · {time.time() - started:.0f}s", flush=True)
        if args.pilot:
            for k, v in sorted(by_cell.items()):
                print(f"  {k}: {sum(v) / len(v):.2f} cpu-s a game over {len(v)}")
            return 0
    report(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
