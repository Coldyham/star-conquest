"""`tools/par_exhaustive.py`: its speedups must not change what the search sees."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

from starconquest import ai, engine
from starconquest.model import Order
from starconquest.settings import Settings, build_state
from tools import par_exhaustive as pe
from tools import par_search as ps

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module", autouse=True)
def _models():
    ai.load_models()
    ai.set_budget_scale(math.inf)


def _setup(nodes: int = 5, seed: int = 7) -> Settings:
    cfg = Settings(mode="random", players=2, nodes=nodes, seed=seed)
    cfg.ai_strategy[1] = "rusherplus"
    return cfg


def _random_orders(board, me, rng):
    orders = []
    for s in board.systems.values():
        if s.owner_id == me and s.ships > 0 and s.neighbors and rng.random() < 0.7:
            orders.append(Order(me, s.id, rng.choice(s.neighbors), rng.randint(1, s.ships)))
    return orders


def test_floor_table_equals_the_floor():
    cfg = _setup()
    board = build_state(cfg, cfg.seed)
    me = board.human().id
    table, rng = pe.FloorTable(), random.Random(1)
    for _ in range(12):
        for horizon in (15, 60):
            assert table.floor(board, me, horizon) == ps.floor(board, me, horizon)
        if board.winner is not None:
            break
        ps.step(board, _random_orders(board, me, rng))


def test_fast_clone_steps_like_clone():
    cfg = _setup()
    board = build_state(cfg, cfg.seed)
    me = board.human().id
    scratch, rng = random.Random(), random.Random(2)
    for _ in range(12):
        if board.winner is not None:
            break
        orders = _random_orders(board, me, rng)
        a, b = ps.clone(board), pe.fast_clone(board, scratch)
        ps.step(a, orders)
        ps.step(b, orders)
        assert ps.board_key(a) == ps.board_key(b)
        assert a.players[me].ships_lost == b.players[me].ships_lost
        assert a.winner == b.winner
        board = a


def test_rival_orders_handed_to_every_child_step_like_deciding():
    cfg = _setup()
    board = build_state(cfg, cfg.seed)
    me = board.human().id
    rng = random.Random(3)
    for _ in range(10):
        if board.winner is not None:
            break
        others = pe.rival_orders(board, me, random.Random())
        for _ in range(4):
            orders = _random_orders(board, me, rng)
            fresh, handed = ps.clone(board), pe.fast_clone(board, random.Random())
            ps.step(fresh, orders)
            engine.end_turn(handed, human_orders=orders, seat_orders=others)
            assert ps.board_key(fresh) == ps.board_key(handed)
            assert pe.pack(fresh) == pe.pack(handed)
        board = fresh


def test_a_packed_board_unpacks_to_the_same_board_and_steps_alike():
    cfg = _setup(6, 11)
    root = build_state(cfg, cfg.seed)
    board = ps.clone(root)
    me = board.human().id
    rng = random.Random(4)
    for turn in range(14):
        if board.winner is not None:
            break
        board.launches = turn   # what a launch-limited pass carries
        again = pe.unpack(root, pe.pack(board), random.Random())
        assert pe.pack(again) == pe.pack(board) and ps.board_key(again) == ps.board_key(board)
        assert getattr(again, "launches", 0) == turn and again.lanes is root.lanes
        orders = _random_orders(board, me, rng)
        ps.step(board, orders)
        ps.step(again, orders)
        assert pe.pack(again) == pe.pack(board)
        assert [vars(f) for f in again.fleets] == [vars(f) for f in board.fleets]


def test_launches_needed_never_exceeds_what_a_winning_line_has_left():
    """Along the 2026-11-04 line (three launches) every board is still winnable with what it has left."""
    plan_turns = {2: 1, 6: 2}
    for turns in range(10):
        board, me = _puzzle_board_after(turns)
        if board.winner is not None:
            break
        spent = sum(n for t, n in plan_turns.items() if t < turns)
        assert pe.launches_needed(board, me) <= 3 - spent
    board, me = _puzzle_board_after(0)
    rival = next(s for s in board.systems.values() if s.owner_id not in (0, me))
    assert pe.launches_needed(board, me) >= 1
    board.systems[rival.id].owner_id = 0   # no rival system left: nothing more is needed
    assert pe.launches_needed(board, me) == 0


def test_an_order_set_skipped_before_stepping_could_not_have_won():
    """`cannot_reach` only skips order sets whose child `launches_needed` would drop anyway."""
    skipped = 0
    for seed in (3, 7, 11, 19):
        cfg = _setup(7, seed)
        board = build_state(cfg, cfg.seed)
        me = board.human().id
        rng = random.Random(seed)
        for _ in range(12):
            if board.winner is not None:
                break
            need = pe.launch_need(board, me)
            for _ in range(20):
                orders = _random_orders(board, me, rng)
                for left in range(len(orders), len(orders) + 4):
                    if pe.cannot_reach(need, orders, left):
                        skipped += 1
                        child = ps.clone(board)
                        ps.step(child, orders)
                        assert child.winner != me
                        assert pe.launches_needed(child, me) > left - len(orders)
            ps.step(board, _random_orders(board, me, rng))
    assert skipped


def test_splits_add_two_lane_sends_and_nothing_else():
    cfg = _setup()
    board = build_state(cfg, cfg.seed)
    me = board.human().id
    plain, _ = pe.order_sets(board, me, "quarters", 10**9)
    split, ok = pe.order_sets(board, me, "quarters", 10**9, splits=True)
    plain = {tuple((o.source_id, o.dest_id, o.ships) for o in s) for s in plain}
    split = {tuple((o.source_id, o.dest_id, o.ships) for o in s) for s in split}
    assert ok and plain < split
    home = next(s for s in board.systems.values() if s.owner_id == me)
    for orders in split - plain:
        assert sum(n for s, _, n in orders if s == home.id) <= home.ships
        lanes = [d for s, d, _ in orders if s == home.id]
        assert len(lanes) == len(set(lanes))   # never two orders down one lane


def test_a_too_large_board_falls_back_and_says_so():
    cfg = _setup()
    board = build_state(cfg, cfg.seed)
    me = board.human().id
    _, ok = pe.order_sets(board, me, "all", 1, splits=True)
    assert not ok


def _run(tmp_path, workers: int) -> list[dict]:
    day = tmp_path / "day.json"
    day.write_text(json.dumps({"day": "t", "kind": "k", "settings": _setup(4, 3).to_dict()}))
    out = tmp_path / f"w{workers}"
    pe.main(["--daily", str(day), "--levels", "coarse", "--seed-budget", "1", "--budget", "60",
             "--max-turns", "11", "--workers", str(workers), "--results-dir", str(out)])
    rows = [json.loads(line) for line in (out / "t_k.jsonl").read_text().splitlines()]
    return [r for r in rows if r["event"] in ("layer", "done")]


def test_worker_count_does_not_change_the_search(tmp_path):
    one, two = _run(tmp_path, 1), _run(tmp_path, 2)
    assert one == two and one[-1]["event"] == "done" and sum(r["event"] == "layer" for r in one) >= 3


def test_ratio_rank_keeps_the_stronger_board_and_floor_rank_the_earlier_one():
    cfg = _setup()
    board = build_state(cfg, cfg.seed)
    me = board.human().id
    floors = pe.FloorTable()
    stronger = ps.clone(board)
    next(s for s in stronger.systems.values() if s.owner_id == me).ships += 8
    nxt = {1: (0, pe.pack(board), ()), 2: (0, pe.pack(stronger), ())}
    assert list(pe.trim(nxt, 1, me, 10, floors, "ratio", board)) == [2]
    assert pe.rank_key(stronger, me, 10, floors, "ratio") < pe.rank_key(board, me, 10, floors, "ratio")
    assert set(pe.trim(nxt, 5, me, 10, floors, "floor", board)) == {1, 2}   # under the cap: nothing dropped


def _puzzle_board_after(turns: int):
    """2026-11-04's puzzle on turn ``turns`` of the known line: home sends 6 on turn 2, 5 more on turn 6."""
    data = json.loads((ROOT / "tools" / "par_inputs" / "2026-11-04_puzzle.json").read_text())
    cfg = Settings.from_dict(data["settings"])
    board = build_state(cfg, cfg.seed)
    me = board.human().id
    plan = {2: [Order(me, 0, 4, 6)], 6: [Order(me, 0, 4, 5), Order(me, 4, 3, 3)]}
    for t in range(turns):
        ps.step(board, plan.get(t, []))
    return board, me


def _as_sets(sets) -> set[tuple]:
    return {tuple(sorted((o.source_id, o.dest_id, o.ships) for o in s)) for s in sets}


def test_launch_budget_keeps_exactly_the_small_order_sets():
    board, me = _puzzle_board_after(6)   # I hold home and Dust-Ball, both with ships
    assert sum(1 for s in board.systems.values() if s.owner_id == me and s.ships > 0) == 2
    everything, _ = pe.order_sets(board, me, "quarters", 10**9, splits=True)
    everything = _as_sets(everything)
    for limit in (0, 1, 2, 3):
        limited, ok = pe.order_sets(board, me, "quarters", 10**9, splits=True, limit=limit)
        assert ok and _as_sets(limited) == {s for s in everything if len(s) <= limit}
    assert () in _as_sets(pe.order_sets(board, me, "all", 10, limit=0)[0])   # holding is always allowed


def test_a_forwarding_rule_costs_one_launch_and_binds_its_source():
    board, me = _puzzle_board_after(6)   # home (0) and Dust-Ball (4), neighbours, both with ships
    home, dust = board.systems[0], board.systems[4]
    assert home.owner_id == dust.owner_id == me and dust.id in home.neighbors
    plain = _as_sets(pe.order_sets(board, me, "all", 10**9, limit=1)[0])
    ruled = list(pe.order_sets(board, me, "all", 10**9, limit=1, rules=True)[0])
    rules = {(o.source_id, o.dest_id, o.ships) for s in ruled for o in s if isinstance(o, pe.Rule)}
    assert rules == {(0, 4, home.ships), (4, 0, dust.ships)}
    assert _as_sets(s for s in ruled if not any(isinstance(o, pe.Rule) for o in s)) == plain
    bound = _as_sets(pe.order_sets(board, me, "all", 10**9, relays=frozenset({(0, 4)}))[0])
    assert all(src != 0 for s in bound for src, _, _ in s)   # a source under a rule makes no move
    assert pe.relay_sends(board, me, frozenset({(0, 4)})) == [Order(me, 0, 4, home.ships)]


def test_a_rule_in_force_sends_in_every_child_and_stays_in_the_key():
    board, me = _puzzle_board_after(6)
    data = json.loads((ROOT / "tools" / "par_inputs" / "2026-11-04_puzzle.json").read_text())
    cfg = Settings.from_dict(data["settings"])
    pe.configure(cfg.to_dict(), cfg.seed, me, "coarse", 10**9, False, 0.0, 120, True)
    board.relays = frozenset({(0, 4)})
    sent = (0, 4, board.systems[0].ships)
    children, wins, _, expanded = pe.expand_chunk(([pe.pack(board)], 99, 99, 5))
    assert expanded and children
    assert all(sent in packed for *_, packed in children) and all(sent in w[3] for w in wins)
    assert all((0, 4) in child[-1] and key[1] == child[-1] for key, _, child, _, _ in children)


def test_three_launches_reach_ten_turns_on_the_daily_puzzle(tmp_path):
    """The line a person found, reached by counting launches instead of turns (~25 s)."""
    out = tmp_path / "res"
    pe.main(["--daily", str(ROOT / "tools" / "par_inputs" / "2026-11-04_puzzle.json"), "--levels", "all",
             "--max-launches", "3", "--assume-turn", "11", "--seed-budget", "1", "--budget", "280",
             "--workers", "1", "--results-dir", str(out)])
    rows = [json.loads(line) for line in (out / "2026-11-04_puzzle.jsonl").read_text().splitlines()]
    done = next(r for r in rows if r["event"] == "done")
    assert (done["turn"], done["lost"], done["exact"]) == (10, 3, True)


def test_a_search_killed_after_a_checkpoint_resumes_to_the_same_answer(tmp_path, monkeypatch):
    day = tmp_path / "day.json"
    day.write_text(json.dumps({"day": "t", "kind": "k", "settings": _setup(4, 3).to_dict()}))
    argv = ["--daily", str(day), "--levels", "coarse", "--seed-budget", "1", "--budget", "60",
            "--max-turns", "11", "--workers", "1", "--checkpoint-secs", "0.001"]
    straight = tmp_path / "straight"
    pe.main([*argv, "--results-dir", str(straight)])

    real, saves = pe.save_checkpoint, []

    def die_after_two(path, state):
        real(path, state)
        saves.append(state["depth"])
        if len(saves) == 2:
            raise KeyboardInterrupt

    out = tmp_path / "killed"
    monkeypatch.setattr(pe, "save_checkpoint", die_after_two)
    with pytest.raises(KeyboardInterrupt):
        pe.main([*argv, "--results-dir", str(out)])
    assert (out / "t_k.ckpt.pkl").exists()
    monkeypatch.setattr(pe, "save_checkpoint", real)
    pe.main([*argv, "--results-dir", str(out)])
    assert not (out / "t_k.ckpt.pkl").exists()

    def final(path):
        rows = [json.loads(line) for line in (path / "t_k.jsonl").read_text().splitlines()]
        return next(r for r in rows if r["event"] == "done")

    assert final(out) == final(straight)
    layers = [r["depth"] for r in map(json.loads, (out / "t_k.jsonl").read_text().splitlines())
              if r["event"] == "layer"]
    assert layers.count(saves[-1] + 1) >= 1   # it went on from the saved layer


def test_a_checkpoint_round_trips_in_chunks_and_reads_the_single_pickle_form(tmp_path, monkeypatch):
    signature = {"seed": 1}
    state = {"signature": signature, "limit": None, "depth": 3, "layer": [(i, ()) for i in range(7)],
             "incumbent": (10, 3), "exact": True, "elapsed": 5.0}
    monkeypatch.setattr(pe, "CHECKPOINT_CHUNK", 3)
    pe.save_checkpoint(tmp_path / "c.pkl", state)
    assert pe.load_checkpoint(tmp_path / "c.pkl", signature) == state
    with (tmp_path / "old.pkl").open("wb") as f:
        pe.pickle.dump(state, f)
    assert pe.load_checkpoint(tmp_path / "old.pkl", signature) == state
