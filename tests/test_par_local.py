"""`tools/par_local.py`: playing a plan on from another plan's boards answers as playing it whole."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

from starconquest import ai
from starconquest.settings import Settings, build_state
from tools import par_local as pl

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module", autouse=True)
def _models():
    ai.load_models()
    ai.set_budget_scale(math.inf)


def test_a_plan_played_on_from_a_trace_scores_as_one_played_whole():
    data = json.loads((ROOT / "tools" / "par_inputs" / "2026-11-04_puzzle.json").read_text())
    cfg = Settings.from_dict(data["settings"])
    root = build_state(cfg, cfg.seed)
    me = root.human().id
    plan = [(2, 0, 4, 6), (6, 0, 4, 5), (6, 4, 3, None)]   # the 10-turn line, a relay as None
    horizon = 14
    score, played, trace = pl.evaluate(root, me, plan, horizon, trace=True)
    assert score[:3] == (0, 10, 3)
    assert len(trace.boards) == len(played) + 1 and trace.boards[0].turn == 0
    rng = random.Random(5)
    current = plan
    for _ in range(60):
        candidate = pl.mutate(current, root, me, horizon, rng)
        whole = pl.evaluate(root, me, candidate, horizon)
        on, on_played, on_trace = pl.evaluate(root, me, candidate, horizon, base=trace, trace=True)
        assert (on, on_played) == whole
        assert [b.turn for b in on_trace.boards] == list(range(len(on_played) + 1))
        if rng.random() < 0.5:   # walk on, as the search does when it keeps a change
            current, trace = candidate, on_trace
    assert pl.evaluate(root, me, plan, horizon, base=trace) == (score, played)


def test_a_launch_before_turn_0_does_not_play_on_from_the_last_board():
    data = json.loads((ROOT / "tools" / "par_inputs" / "2026-11-04_puzzle.json").read_text())
    cfg = Settings.from_dict(data["settings"])
    root = build_state(cfg, cfg.seed)
    me = root.human().id
    plan = [(2, 0, 4, 6), (6, 0, 4, 5), (6, 4, 3, None)]
    horizon = 14
    _, _, trace = pl.evaluate(root, me, plan, horizon, trace=True)
    # `mutate` can shift a turn-0 launch to turn -1; here the relay is dropped too, so the
    # candidate no longer wins and must not inherit the plan's winning board.
    candidate = [(-1, 0, 4, 6), (2, 0, 4, 6), (6, 0, 4, 5)]
    assert pl.evaluate(root, me, candidate, horizon, base=trace) == pl.evaluate(root, me, candidate, horizon)
