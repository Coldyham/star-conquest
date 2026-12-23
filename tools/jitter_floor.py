#!/usr/bin/env python3
"""A bot with its `TUNED_SWING` floor against itself without it, at low jitter.

    uv run python tools/jitter_floor.py --bot marshal --jitter 0 0.05 --seeds 1-150
    uv run python tools/jitter_floor.py --bot marshal --vs actuary --jitter 0
    uv run python tools/jitter_floor.py --report

Every bot that prices a fight, but actuary and knower, floors the jitter half of
`combat.edge_*` at the swing its margins were fitted at (`TUNED_SWING`), so below the default jitter it
prices as if the dice were still at 0.10. The unfloored copy sets every
`*TUNED_SWING` in the bot's own module to 1.0 for the length of its own `decide`
only, so it prices the real jitter; any other bot's code it runs (knower's
predictions, Council's borrowed openings) keeps its own floor. The copy carries
the bot's module, so an oracle opponent models it as it would the bot.

Without `--vs` the two copies play each other, both seatings, and the report is
the unfloored copy's share of finished games. With `--vs NAME` each copy plays
NAME on the same seed and seating, and the report pairs them: games only the
unfloored copy won against games only the floored one won. An undecided game
is left out of the first and counts as a loss in the second.

Two seats; the cell is `--nodes` (24 by default, as the first reading) at each
`--jitter`. The bots' wall-clock guards are lifted (`--budget-scale`, 100 as in
the ladder), so no move depends on the machine. Each game is one JSON line in
`results/jitter-floor/games.jsonl`, written as it finishes; a rerun plays only
the games not yet there. Findings: docs/design/bots.md, "The floor at low
jitter, re-measured".
"""

from __future__ import annotations

import argparse
import functools
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from starconquest import ai, config

OUT = ROOT / "results" / "jitter-floor" / "games.jsonl"
SELF = "self"
MAX_TURNS = 600


def floor_names(module) -> list[str]:
    """The module's swing floors: `TUNED_SWING`, and any per-stop one such as
    thinker's `CB_TUNED_SWING`."""
    return sorted(n for n in vars(module) if n.endswith("TUNED_SWING"))


def unfloored(bot: str):
    """`bot`'s decide with its floors at 1.0 for the length of each call."""
    inner = ai.STRATEGIES[bot]
    module = sys.modules[inner.__module__]
    names = floor_names(module)
    if not names:
        raise SystemExit(f"{bot} has no TUNED_SWING: it has no floor to remove")

    @functools.wraps(inner)
    def decide(state, pid):
        held = {name: getattr(module, name) for name in names}
        for name in names:
            setattr(module, name, 1.0)
        try:
            return inner(state, pid)
        finally:
            for name, value in held.items():
                setattr(module, name, value)

    return decide


def _init(budget_scale: float) -> None:
    ai.load_models()
    ai.set_budget_scale(budget_scale)


def play(job: dict) -> dict:
    from tests import sim

    bot, vs, arm = job["bot"], job["vs"], job["arm"]
    nofloor = f"{bot}_nofloor"
    ai.register(nofloor, unfloored(bot))
    config.COMBAT_JITTER = job["jitter"]
    if vs == SELF:
        subject, rival = nofloor, bot
    else:
        subject, rival = (nofloor if arm == "nofloor" else bot), vs
    seats = [subject, rival] if job["seating"] == 0 else [rival, subject]
    aux = {}
    if job["aux"] is not None:
        aux[bot] = aux[nofloor] = job["aux"]
    if vs != SELF and job["vs_aux"] is not None:
        aux[vs] = job["vs_aux"]
    started = time.process_time()
    result = sim.play(seed=job["seed"], players=2, nodes=job["nodes"],
                      max_turns=MAX_TURNS, strategies=seats, aux=aux or None)
    return {**job, "won": result.winner == 1 + job["seating"],
            "winner": result.winner, "timed_out": result.timed_out,
            "turns": result.turns, "cpu": round(time.process_time() - started, 2)}


KEY = ("bot", "aux", "vs", "vs_aux", "jitter", "nodes", "budget_scale", "seed",
       "seating", "arm")


def _key(row: dict) -> tuple:
    return tuple(row[k] for k in KEY)


def _z(up: int, down: int) -> float:
    return (up - down) / math.sqrt(up + down) if up + down else 0.0


def report(rows: list[dict]) -> None:
    games = {_key(r): r for r in rows}
    cells: dict[tuple, list[dict]] = {}
    for key, row in games.items():
        cells.setdefault(key[:7], []).append(row)
    for cell in sorted(cells, key=str):
        bot, aux, vs, vs_aux, jitter, nodes, scale = cell
        rs = cells[cell]
        name = bot if aux is None else f"{bot}@{aux:g}"
        rival = vs if vs_aux is None else f"{vs}@{vs_aux:g}"
        seeds = sorted({r["seed"] for r in rs})
        head = (f"{name} vs {rival}, jitter {jitter:g}, {nodes} nodes, "
                f"seeds {seeds[0]}-{seeds[-1]} ({len(seeds)}), guards x{scale:g}")
        if vs == SELF:
            done = [r for r in rs if not r["timed_out"]]
            won = sum(r["won"] for r in done)
            n = len(done)
            z = (won - n / 2) / math.sqrt(n / 4) if n else 0.0
            print(f"{head}: unfloored won {won}/{n} finished "
                  f"({won / max(1, n):.0%}), z {z:+.2f}, {len(rs) - n} undecided")
            continue
        by = {(r["seed"], r["seating"], r["arm"]): r for r in rs}
        up = down = pairs = 0
        for (seed, seating, arm), r in by.items():
            other = by.get((seed, seating, "floor"))
            if arm != "nofloor" or other is None:
                continue
            pairs += 1
            up += r["won"] and not other["won"]
            down += other["won"] and not r["won"]
        rates = []
        for arm in ("floor", "nofloor"):
            ar = [r for r in rs if r["arm"] == arm]
            rates.append(f"{arm} {sum(r['won'] for r in ar) / max(1, len(ar)):.0%} "
                         f"({len(ar)})")
        print(f"{head}: {', '.join(rates)}; paired over {pairs}: "
              f"+{up} / -{down}, z {_z(up, down):+.2f}")


def _seeds(spec: str) -> range:
    lo, _, hi = spec.partition("-")
    return range(int(lo), int(hi or lo) + 1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--bot", default="marshal", help="the bot whose floor comes off")
    ap.add_argument("--aux", type=float, default=None,
                    help="its stop (both copies); default its default")
    ap.add_argument("--vs", default=SELF,
                    help="an opponent for both copies, paired; default: each other")
    ap.add_argument("--vs-aux", type=float, default=None, help="the opponent's stop")
    ap.add_argument("--jitter", type=float, nargs="+", default=[0.0],
                    help="COMBAT_JITTER cells (the floor binds only below 0.10)")
    ap.add_argument("--nodes", type=int, default=24)
    ap.add_argument("--seeds", default="1-50", help="LO-HI, inclusive")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2),
                    help="worker processes (default half the cores)")
    ap.add_argument("--budget-scale", type=float, default=100.0,
                    help="lift the bots' wall-clock guards (1 leaves them live)")
    ap.add_argument("--report", action="store_true", help="report on the recorded games only")
    args = ap.parse_args(argv)
    if args.vs == args.bot:
        ap.error("--vs names the bot itself: leave --vs out to play the two copies")

    rows = [json.loads(line) for line in OUT.open()] if OUT.exists() else []
    if not args.report:
        done = {_key(r) for r in rows}
        arms = ("nofloor",) if args.vs == SELF else ("floor", "nofloor")
        jobs = [{"bot": args.bot, "aux": args.aux, "vs": args.vs,
                 "vs_aux": None if args.vs == SELF else args.vs_aux,
                 "jitter": jitter, "nodes": args.nodes,
                 "budget_scale": args.budget_scale, "seed": seed,
                 "seating": seating, "arm": arm}
                for jitter in args.jitter for seed in _seeds(args.seeds)
                for seating in (0, 1) for arm in arms]
        jobs = [job for job in jobs if _key(job) not in done]
        print(f"{len(done)} games recorded, {len(jobs)} to play on {args.workers} "
              f"workers", flush=True)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        started = time.time()
        with ProcessPoolExecutor(args.workers, initializer=_init,
                                 initargs=(args.budget_scale,)) as pool, \
                OUT.open("a") as out:
            futures = [pool.submit(play, job) for job in jobs]
            for i, future in enumerate(as_completed(futures), 1):
                row = future.result()
                out.write(json.dumps(row) + "\n")
                out.flush()
                rows.append(row)
                if i % 25 == 0 or i == len(jobs):
                    print(f"  {i}/{len(jobs)} · {time.time() - started:.0f}s", flush=True)
    report(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
