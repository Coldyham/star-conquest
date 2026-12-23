"""The oracle bot: `models/knower.py`.

Pure/headless (no pygame). knower is the one strategy that reads *other* seats —
it clones the board and runs their registered `decide` to learn their orders before
the engine asks for them — so these tests guard the two things that makes safe:
it must leave `state.rng` exactly where the seats after it expect to find it, and
it must survive any rival that raises, mutates its board, or is a knower itself.

Internals are reached through `sys.modules["sc_model_knower"]`, the synthetic name
`ai.load_models` imports each model file under (ai.py:109).
"""

from __future__ import annotations

import copy
import dataclasses
import sys
from typing import Any, cast

import pytest

from starconquest import ai, config, engine, mapgen
from starconquest.model import GameState, Order, Player, System
from tests import sim


@pytest.fixture(scope="module")
def kn():
    """The knower module itself, so the tests can poke at its internals."""
    assert "knower" in ai.load_models(), "models/knower.py failed to import"
    return sys.modules["sc_model_knower"]


@pytest.fixture(autouse=True)
def _clean_registry():
    """Drop any strategy a test registered, so tests can't leak into each other."""
    before = dict(ai.STRATEGIES)
    yield
    ai.STRATEGIES.clear()
    ai.STRATEGIES.update(before)


def _state(seed=3, nodes=24, players=3, knower_seat=2):
    """A generated board with one knower seat and thinker everywhere else."""
    state = mapgen.generate_random(seed, num_nodes=nodes, num_players=players)
    for p in state.players.values():
        p.is_human = False                    # headless: the engine drives every seat
        if not p.is_neutral:
            p.ai_strategy = "thinker"
    state.players[knower_seat].ai_strategy = "knower"
    return state


def _board(systems, lanes, seats=3, knower_seat=2):
    """A tiny hand-built board. ``systems`` is {sid: (owner, ships, production)}.

    ``knower_seat`` is stamped with the strategy, so `ai.decide` actually routes
    there rather than falling through to the default heuristic.
    """
    state = GameState.new(1)
    for sid, (owner, ships, production) in systems.items():
        state.systems[sid] = System(id=sid, pos=(float(sid) * 10.0, 0.0),
                                    owner_id=owner, ships=ships, production=production)
    for a, b, turns in lanes:
        state.add_lane(a, b, turns * 6.0, turns)
    state.rebuild_topology()
    state.players = {0: Player(0, "Neutral", (90, 90, 90), is_neutral=True)}
    for pid in range(1, seats + 1):
        state.players[pid] = Player(pid, f"P{pid}", (200, 60, 60))
    state.players[knower_seat].ai_strategy = "knower"
    return state


def _totals(orders):
    """Ships committed per destination, so a plan can be compared to another."""
    out: dict[int, int] = {}
    for o in orders:
        out[o.dest_id] = out.get(o.dest_id, 0) + o.ships
    return out


# --------------------------------------------------------------------------- #
# The invariants that make the oracle sound
# --------------------------------------------------------------------------- #
def test_knower_draws_nothing_from_state_rng(kn):
    """The load-bearing one: drawing would shift the stream for every later seat.

    Prediction is only bit-exact because the seats after us find `state.rng` where
    they expect it. A single stray draw here silently invalidates that.
    """
    state = _state()
    before = state.rng.getstate()
    ai.decide(state, 2)
    assert state.rng.getstate() == before


def test_the_oracle_is_actually_built(kn):
    """`decide` has to swallow everything, so a bug in it looks like a weak bot.

    Without this, a typo inside `_build_oracle` silently downgrades knower to blind
    thinker and every benchmark still "passes", just worse. (It happened.)
    """
    state = _state()
    kn.LAST_ERROR = None
    ai.decide(state, 2)
    assert kn.LAST_ERROR is None, f"knower fell back to blind play: {kn.LAST_ERROR!r}"
    assert kn.LAST_ORACLE is not None
    assert kn.LAST_ORACLE.trusted >= {0, 1, 3}, "no seat was successfully predicted"


def test_knower_does_not_mutate_state(kn):
    """models/README.md, "The contract": `state` is read-only — and knower hands the state to rivals."""
    state = _state()
    original = copy.deepcopy(state)
    ai.decide(state, 2)
    assert kn._fingerprint(state) == kn._fingerprint(original)
    assert state.turn == original.turn and state.winner == original.winner


def _predictions_hold(kn, state, knower, rivals, turns=30):
    """How many of ``rivals``' real decisions knower predicted order-for-order."""
    real: dict[int, list[Order]] = {}

    def spy(st, pid):
        orders = ai.STRATEGIES[st.players[pid].ai_strategy](st, pid)
        real[pid] = orders
        return orders

    checked = 0
    for _ in range(turns):
        if state.winner is not None:
            break
        real.clear()
        ai.decide(state, knower)                 # builds the oracle
        predicted = dict(kn.LAST_ORACLE.orders)
        engine.end_turn(state, decide=spy)
        for q in rivals:
            if q in real and state.players[q].alive:
                assert predicted.get(q) == real[q], f"seat {q} mispredicted on turn {state.turn}"
                checked += 1
    return checked


def test_prediction_of_a_later_seat_is_exact(kn):
    """A seat that decides after us is predicted order-for-order, every turn."""
    assert _predictions_hold(kn, _state(), 2, [3]) > 10, \
        "the test never actually exercised a prediction"


def test_prediction_of_an_earlier_seat_is_exact(kn):
    """Every seat decides from the same start of the rng (`engine.decide_seat`), so
    a seat that decides before us is predicted as exactly as one after."""
    state = _state(knower_seat=3)                 # seats 1 and 2 decide before us
    assert _predictions_hold(kn, state, 3, [1, 2]) > 20, \
        "the test never actually exercised a prediction"
    ai.decide(state, 3)
    assert kn.LAST_ORACLE.seats[2] == "exact" and 2 in kn.LAST_ORACLE.trusted


def test_a_human_seat_is_modelled_and_the_bots_around_it_stay_exact(kn):
    """The engine never asks a person's seat to decide, so it is modelled from a
    private rng and never trusted; the bot seats are still predicted exactly."""
    state = _state(knower_seat=2, players=4)
    state.players[3].is_human = True
    ai.decide(state, 2)
    orc = kn.LAST_ORACLE
    assert orc.seats[3] == "modelled" and 3 not in orc.trusted
    assert orc.seats[4] == "exact" and 4 in orc.trusted


# --------------------------------------------------------------------------- #
# Recursion and hostile rivals
# --------------------------------------------------------------------------- #
def test_two_knower_seats_terminate(kn):
    """Each models the other with the blind planner, so the recursion bottoms out."""
    result = sim.play(5, "random", 24, 2, max_turns=400,
                      strategies=["knower", "knower"])
    assert result.winner is not None or result.timed_out
    assert kn._DEPTH == 0, "the depth guard leaked"


def test_sibling_oracle_is_proxied_not_recursed(kn):
    """A different module flagged IS_ORACLE is modelled blind, not called."""
    calls = []

    def other(state, pid):
        calls.append(pid)
        return []

    other.__module__ = "sc_model_fake_oracle"
    fake = type(sys)("sc_model_fake_oracle")
    fake.IS_ORACLE = True
    sys.modules["sc_model_fake_oracle"] = fake
    try:
        ai.register("fake_oracle", other)
        state = _state()
        state.players[3].ai_strategy = "fake_oracle"
        ai.decide(state, 2)
        assert calls == [], "the sibling oracle was called instead of proxied"
        assert 3 not in kn.LAST_ORACLE.trusted
    finally:
        del sys.modules["sc_model_fake_oracle"]


def _fake_oracle(calls, stand_in=None):
    """Register a fake oracle module's bot as ``fake_oracle``; it records the aux
    it was called at. ``stand_in`` becomes the module's ``stand_in_params``."""
    def other(state, pid):
        calls.append(state.players[pid].ai_params.aux)
        return []

    other.__module__ = "sc_model_fake_oracle"
    fake = type(sys)("sc_model_fake_oracle")
    fake.is_oracle_seat = lambda player: player.ai_params.aux >= 1
    if stand_in is not None:
        fake.stand_in_params = stand_in
    sys.modules["sc_model_fake_oracle"] = fake
    ai.register("fake_oracle", other)


def test_an_oracle_with_a_stand_in_is_run_at_it(kn):
    """An oracle seat whose module names a version of itself that doesn't predict
    is run at those params, on our copy, and believed under `TRUST_STAND_INS`."""
    calls = []
    _fake_oracle(calls, lambda player: dataclasses.replace(player.ai_params, aux=0.0))
    try:
        state = _state()
        state.players[3].ai_strategy = "fake_oracle"
        state.players[3].ai_params.aux = 2.0
        ai.decide(state, 2)
        assert calls == [0.0]
        assert state.players[3].ai_params.aux == 2.0, "the real seat's params moved"
        assert kn.LAST_ORACLE.seats[3] == "stand-in"
        assert (3 in kn.LAST_ORACLE.trusted) == kn.TRUST_STAND_INS
    finally:
        del sys.modules["sc_model_fake_oracle"]


@pytest.mark.parametrize("hook", [
    lambda player: player.ai_params,                    # still predicts: would recurse
    lambda player: None,
    lambda player: 1 / 0,
])
def test_a_stand_in_that_cannot_be_used_falls_back_to_blind(kn, hook):
    calls = []
    _fake_oracle(calls, hook)
    try:
        state = _state()
        state.players[3].ai_strategy = "fake_oracle"
        state.players[3].ai_params.aux = 2.0
        ai.decide(state, 2)
        assert calls == []
        assert 3 not in kn.LAST_ORACLE.trusted
    finally:
        del sys.modules["sc_model_fake_oracle"]


def test_a_learning_actuary_is_predicted_as_field():
    """actuary at Learning claims the oracle flag; knower runs it at Field."""
    assert "actuary" in ai.load_models()
    kn = sys.modules["sc_model_knower"]          # load_models re-imported it
    state = _state(knower_seat=2)
    state.players[3].ai_strategy = "actuary"
    state.players[3].ai_params.aux = 2.0
    for _ in range(12):
        field = copy.deepcopy(state)
        field.players[3].ai_params.aux = 1.0
        expected = ai.STRATEGIES["actuary"](field, 3)
        ai.decide(state, 2)
        assert kn.LAST_ORACLE.seats[3] == "stand-in" and 3 in kn.LAST_ORACLE.trusted
        assert kn.LAST_ORACLE.orders[3] == expected
        engine.end_turn(state, decide=ai.decide)


def test_a_search_rolls_an_oracle_out_at_its_stand_in(kn):
    calls = []
    _fake_oracle(calls, lambda player: dataclasses.replace(player.ai_params, aux=0.0))
    try:
        state = _state()
        state.players[3].ai_strategy = "fake_oracle"
        state.players[3].ai_params.aux = 2.0
        kn._rollout_decide(state, 3)
        assert calls == [0.0] and state.players[3].ai_params.aux == 2.0
    finally:
        del sys.modules["sc_model_fake_oracle"]


def test_knower_names_depth_zero_as_its_stand_in(kn):
    player = Player(1, "P1", (0, 0, 0))
    player.ai_params.aux = 2.0
    stand_in = kn.stand_in_params(player)
    assert stand_in.aux == 0.0 and player.ai_params.aux == 2.0
    player.ai_params = stand_in
    assert kn.is_oracle_seat(player) is False


def test_raising_opponent_does_not_crash(kn):
    """Nothing upstream catches a bot (engine.py:101), so knower must absorb it."""
    def boom(state, pid):
        raise RuntimeError("this bot is broken")

    ai.register("boom_test", boom)
    state = _state()
    state.players[3].ai_strategy = "boom_test"
    orders = ai.decide(state, 2)                  # must not raise
    assert isinstance(orders, list)
    assert kn.LAST_ORACLE.seats[3] == "raised"
    assert 3 not in kn.LAST_ORACLE.trusted        # believe nothing it implies


def test_mutating_opponent_cannot_corrupt_the_real_state(kn):
    """A rival that ignores the read-only contract only ever wrecks its own clone."""
    def vandal(state, pid):
        for s in state.systems.values():
            s.owner_id, s.ships = pid, 999
        state.fleets.clear()
        return []

    ai.register("vandal_test", vandal)
    state = _state()
    state.players[3].ai_strategy = "vandal_test"
    original = copy.deepcopy(state)
    ai.decide(state, 2)
    assert kn._fingerprint(state) == kn._fingerprint(original)
    assert kn.LAST_ORACLE.seats[3] == "mutated"
    assert 3 not in kn.LAST_ORACLE.trusted


def test_spoofed_order_cannot_drain_our_systems(kn):
    """A rival naming us as owner must not move our ships on the planning board.

    The engine refuses such an order too (`_own_orders`), so this is defence in
    depth — but it is also *fidelity*: honouring it here would have knower plan
    around a fleet that never launches.
    """
    state = _state()
    ours = next(sid for sid, s in state.systems.items() if s.owner_id == 2 and s.ships > 1)
    target = state.systems[ours].neighbors[0]

    def thief(st, pid):
        return [Order(2, ours, target, st.systems[ours].ships)]

    ai.register("thief_test", thief)
    state.players[3].ai_strategy = "thief_test"
    ai.decide(state, 2)
    assert kn.LAST_ORACLE.post.systems[ours].ships == state.systems[ours].ships


# --------------------------------------------------------------------------- #
# Determinism (a seed must still reproduce a whole match — CLAUDE.md)
# --------------------------------------------------------------------------- #
def test_decide_is_deterministic_given_the_state(kn):
    """No clock, no `id()`, no PYTHONHASHSEED — every private rng is state-derived."""
    state = _state()
    first = ai.decide(copy.deepcopy(state), 2)
    second = ai.decide(copy.deepcopy(state), 2)
    assert first == second


def test_game_is_reproducible_from_its_seed(kn):
    a = sim.play(11, "random", 24, 3, max_turns=400,
                 strategies=["knower", "thinker", "claudebot"])
    b = sim.play(11, "random", 24, 3, max_turns=400,
                 strategies=["knower", "thinker", "claudebot"])
    assert (a.winner, a.turns) == (b.winner, b.turns)


def test_orders_are_legal(kn):
    """Same contract every model owes: own the source, reach the dest, spend once."""
    state = _state()
    for _ in range(20):
        if state.winner is not None:
            break
        spent: dict[int, int] = {}
        for order in ai.decide(state, 2):
            assert order.owner_id == 2
            assert state.systems[order.source_id].owner_id == 2
            assert state.travel_turns(order.source_id, order.dest_id) is not None
            assert order.ships >= 1
            spent[order.source_id] = spent.get(order.source_id, 0) + order.ships
        for sid, ships in spent.items():
            assert ships <= state.systems[sid].ships, f"system {sid} over-committed"
        engine.end_turn(state, decide=ai.decide)


# --------------------------------------------------------------------------- #
# What the oracle actually buys — each pins one claim from the docstring
# --------------------------------------------------------------------------- #
def test_guard_is_freed_when_no_attack_is_coming(kn):
    """thinker pins a hedge against an idle neighbour; knower knows it is idle.

    Sized so the hedge is exactly what makes the strike unaffordable: our 20 ships
    can pay knower's known-horizon price for system 2 but not once thinker's
    30%-of-14 guard is deducted.
    """
    ai.register("idle_test", lambda state, pid: [])
    state = _board({1: (2, 20, 3), 2: (3, 14, 3)}, [(1, 2, 2)])
    state.players[3].ai_strategy = "idle_test"

    knower_orders = ai.decide(state, 2)
    thinker_orders = ai.STRATEGIES["thinker"](state, 2)

    assert _totals(knower_orders).get(2, 0) > 0, "knower should strike an idle neighbour"
    assert _totals(thinker_orders).get(2, 0) == 0, "thinker's blind hedge blocks it"


def test_vacated_source_is_sniped(kn):
    """System 2 sends its army to 3, so it is defenceless — for this turn only."""
    ai.register("allin_test", lambda state, pid: [Order(3, 2, 3, 19)])
    state = _board({1: (2, 12, 3), 2: (3, 20, 3), 3: (3, 1, 3)},
                   [(1, 2, 2), (2, 3, 2)])
    for pid in (3,):
        state.players[pid].ai_strategy = "allin_test"

    assert _totals(ai.decide(state, 2)).get(2, 0) > 0, "the empty system was not taken"
    assert _totals(ai.STRATEGIES["thinker"](state, 2)).get(2, 0) == 0


def test_a_human_seats_vacated_system_is_not_sniped(kn):
    """Defence-only: we never assume a human emptied anything (TRUST_HUMAN=False)."""
    ai.register("allin_test", lambda state, pid: [Order(3, 2, 3, 19)])
    systems, lanes = ({1: (2, 12, 3), 2: (3, 20, 3), 3: (3, 1, 3)},
                      [(1, 2, 2), (2, 3, 2)])

    bot = _board(systems, lanes)
    bot.players[3].ai_strategy = "allin_test"
    assert _totals(ai.decide(bot, 2)).get(2, 0) > 0        # a bot: snipe it

    human = _board(systems, lanes)
    human.players[3].ai_strategy = "allin_test"
    human.players[3].is_human = True
    assert _totals(ai.decide(human, 2)).get(2, 0) == 0     # a person: don't


def test_a_human_seats_attack_still_raises_the_guard(kn):
    """The other half of defence-only: their predicted strike is believed."""
    ai.register("strike_test", lambda state, pid: [Order(3, 2, 1, 18)])
    systems, lanes = ({1: (2, 10, 3), 2: (3, 18, 3), 3: (2, 8, 3)},
                      [(1, 2, 2), (1, 3, 2)])

    quiet = _board(systems, lanes)
    ai.register("idle_test", lambda state, pid: [])
    quiet.players[3].ai_strategy = "idle_test"

    attacked = _board(systems, lanes)
    attacked.players[3].ai_strategy = "strike_test"
    attacked.players[3].is_human = True

    # System 3 is our rear system; under attack on 1 it should send help there.
    assert _totals(ai.decide(attacked, 2)).get(1, 0) >= _totals(ai.decide(quiet, 2)).get(1, 0)


def test_knower_works_as_the_autoplayed_human_seat(kn):
    """`app.resolve_turn` drives the human seat via `ai.decide` before `end_turn`.

    That is the one path where knower runs for a seat the engine will *skip*
    (starconquest/main.py:298-304), and it runs before every AI seat rather than in pid order.
    Since knower draws nothing from `state.rng`, the later seats are still exactly
    where it predicted them.
    """
    state = _state(knower_seat=1)                 # seat 1 is the human seat
    state.players[1].is_human = True

    for _ in range(15):
        if state.winner is not None:
            break
        kn.LAST_ERROR = None
        human_orders = ai.decide(state, 1)        # exactly what main.py does
        assert kn.LAST_ERROR is None, kn.LAST_ERROR
        assert all(o.owner_id == 1 for o in human_orders)
        engine.end_turn(state, human_orders=human_orders, decide=ai.decide)
    assert state.turn > 0


def test_knower_beats_thinker_head_to_head(kn):
    """The whole point. Both seatings, so start-position luck cancels."""
    roster = ["knower", "thinker"]
    games = sim.run_ladder(range(1, 13), "random", 24, roster, 500)
    wins, _draws, _timeouts = sim._tally(games, roster)
    assert wins["knower"] > wins["thinker"], wins


# --------------------------------------------------------------------------- #
# The Oracle knob (`aux`): Off, Predict, and the rollout search on Search
# --------------------------------------------------------------------------- #
def test_aux_slider_is_declared_as_four_named_stops(kn):
    """The AI tab labels the generic aux knob from these, offers our range, and
    shows each stop's name in place of its number."""
    assert kn.AUX_LABEL and kn.AUX_INT
    assert ai.aux_spec("knower") == (kn.AUX_LABEL, 0.0, float(kn.COUNCIL), 1.0, True)
    assert ai.aux_names("knower") == ("Off", "Predict", "Search", "Council")
    assert ai.aux_stop_name("knower", 1.0) == "Predict"
    assert ai.aux_stop_name("knower", 12) == "Search", "an old depth reads as Search"


def test_seat_depth_is_tolerant(kn):
    """`aux` rides a hand-editable token, so nothing it can hold may raise."""
    class _P:
        ai_params: Any
        aux: Any

    p = _P()
    p.ai_params = _P()
    # Anything past Predict is Search: that is what every depth above 1 meant when
    # this was a 0-12 slider, so an old link keeps playing the search it asked for.
    for raw, want in ((0.0, 0), (1.0, 1), (2.0, 2), (3.0, 2), (12, 2),
                      (999.0, kn.SEARCH_DEPTH_MAX), (-5.0, 0)):
        p.ai_params.aux = raw
        assert kn._seat_depth(p) == want, raw

    p.ai_params.aux = "nonsense"
    assert kn._seat_depth(p) == kn.SEARCH_DEPTH_DEFAULT
    assert kn._seat_depth(_P()) == kn.SEARCH_DEPTH_DEFAULT   # no params at all


def test_depth_zero_is_the_blind_planner(kn):
    """Depth 0 must cost nothing: the same orders as `_blind`, and no oracle."""
    state = _state()
    state.players[2].ai_params.aux = 0.0
    kn.LAST_ORACLE = None

    assert _totals(ai.decide(state, 2)) == _totals(kn._plan(state, 2, None))
    assert kn.LAST_ORACLE is None, "depth 0 built an oracle it never uses"


def test_depth_one_matches_the_plain_oracle(kn):
    """The default. Depth 1 is the one-turn oracle, untouched by the search path."""
    state = _state()
    state.players[2].ai_params.aux = 1.0
    plain = _totals(ai.decide(state, 2))
    assert plain == _totals(kn._plan(state, 2, kn.LAST_ORACLE))


@pytest.mark.parametrize("depth", [2, 12])     # Search, and a legacy depth clamped to it
def test_search_is_deterministic_and_pure(kn, depth):
    """Common random numbers, state-derived rngs: same board in, same plan out.

    Also the invariant the whole rollout rests on — stepping cloned boards must not
    touch the real one, and must not advance `state.rng`, or every seat after us is
    predicted off-position.
    """
    state = _state()
    state.players[2].ai_params.aux = float(depth)
    fingerprint, rng_state = kn._fingerprint(state), state.rng.getstate()

    first = _totals(ai.decide(state, 2))
    second = _totals(ai.decide(state, 2))

    assert first == second, "the search is not reproducible"
    assert kn._fingerprint(state) == fingerprint, "the rollout leaked into the board"
    assert state.rng.getstate() == rng_state, "the rollout drew from the real rng"
    assert kn._DEPTH == 0, "the depth guard leaked"


def test_search_falls_back_when_a_rollout_raises(kn, monkeypatch):
    """A search is a luxury; a legal plan is not. Depth must never cost us a turn."""
    state = _state()
    state.players[2].ai_params.aux = 4.0

    def boom(*_args, **_kwargs):
        raise RuntimeError("rollout exploded")

    monkeypatch.setattr(kn, "_rollout", boom)
    kn.LAST_ERROR = None
    orders = ai.decide(state, 2)

    assert isinstance(kn.LAST_ERROR, RuntimeError), "the failure path was not taken"
    assert all(o.owner_id == 2 for o in orders)
    assert kn._DEPTH == 0, "the depth guard leaked through the failure path"

    # And it lands on the depth-1 plan — the search is lost, the oracle is not.
    monkeypatch.undo()
    state.players[2].ai_params.aux = 1.0
    assert _totals(orders) == _totals(ai.decide(state, 2))


def test_a_depth_zero_seat_is_trusted_and_exploited(kn):
    """Depth 0 is the one seat we model *exactly*: its algorithm is `_blind` itself.

    So its predicted launches may be believed, which is what lets the vacated system
    be sniped. At depth 1 the same seat is an oracle we cannot read, and is not.
    """
    systems, lanes = ({1: (2, 12, 3), 2: (3, 20, 3), 3: (3, 1, 3)},
                      [(1, 2, 2), (2, 3, 2)])

    shallow = _board(systems, lanes)
    shallow.players[3].ai_strategy = "knower"
    shallow.players[3].ai_params.aux = 0.0
    ai.decide(shallow, 2)
    assert 3 in kn.LAST_ORACLE.trusted, "a depth-0 seat of our own module is exact"

    deep = _board(systems, lanes)
    deep.players[3].ai_strategy = "knower"
    deep.players[3].ai_params.aux = 1.0
    ai.decide(deep, 2)
    assert 3 not in kn.LAST_ORACLE.trusted, "an oracle seat cannot be believed"


def test_is_oracle_seat_tracks_depth(kn):
    """The public per-seat flag sibling oracles read in place of `IS_ORACLE`."""
    state = _state()
    player = state.players[2]

    player.ai_params.aux = 0.0
    assert kn.is_oracle_seat(player) is False
    player.ai_params.aux = 3.0
    assert kn.is_oracle_seat(player) is True
    assert kn.IS_ORACLE, "the module flag stays, as the fallback for older siblings"


def test_a_deep_game_stays_legal_and_reproducible(kn):
    """Cloning and stepping boards all game must not corrupt the real one."""
    def _run():
        state = _state(seed=11, nodes=18)
        for pid in (1, 2, 3):
            state.players[pid].ai_strategy = "knower"
            state.players[pid].ai_params.aux = 3.0
        for _ in range(25):
            if state.winner is not None:
                break
            engine.end_turn(state, decide=ai.decide)
            sim.check_invariants(state)
        return state.turn, state.winner, sim.player_stats(state)

    assert _run() == _run(), "a depth-3 game is not reproducible from its seed"


def test_search_works_for_the_autoplayed_human_seat(kn):
    """`_collect_orders` skips a human seat, so a rollout must not lose our plan.

    Under autoplay `main.py` calls `decide` for the human seat itself. If the rollout
    left `is_human` set on its clone, the engine would ignore our own orders and
    every candidate would score the same do-nothing board — a silently dead search.
    """
    def _seat(as_human):
        state = _state(seed=5, nodes=24)
        state.players[2].ai_params.aux = 4.0
        state.players[2].is_human = as_human
        return state, _totals(ai.decide(state, 2))

    ai_state, ai_orders = _seat(False)
    human_state, human_orders = _seat(True)

    assert human_orders == ai_orders, "the rollout dropped our plan for a human seat"
    assert human_state.players[2].is_human, "the clone's is_human leaked to the board"
    assert kn._fingerprint(human_state) == kn._fingerprint(ai_state)


# --------------------------------------------------------------------------- #
# The search: borrowed openings, and keeping every opening alive
# --------------------------------------------------------------------------- #
def test_external_candidates_are_offered_as_openings(kn):
    """The search must actually reach the other bots, not silently skip them.

    `ai.STRATEGIES` is read lazily precisely because `rusherplus` sorts *after*
    `knower` and is missing from the registry at our import time — a regression to an
    import-time lookup would leave the roster empty and cost nothing visible.
    """
    state = _state()
    orc = kn._build_oracle(state, 2)
    base = kn._plan(state, 2, orc)
    n = len(list(kn._candidates(state, 2, orc, base)))

    assert n > min(kn.SEARCH_WIDTH, len(kn.POSTURE_VARIANTS)), \
        "no borrowed opening survived — is the registry being read at import time?"
    assert kn._external_plan(state, 2, ("rusherplus", None), 11) is not None
    assert kn._external_plan(state, 2, ("no_such_bot", None), 11) is None, "unregistered must skip"
    assert kn._external_plan(state, 2, ("knower", None), 11) is None, "we are not our own candidate"


def test_an_external_candidate_never_touches_the_real_board(kn):
    """rusherplus and the heuristic both tie-break through `state.rng`.

    Running either for a candidate has to happen on a clone with a private stream, or
    every seat after us is predicted from the wrong rng position.
    """
    state = _state()
    fingerprint, rng_state = kn._fingerprint(state), state.rng.getstate()

    for name in kn.EXTERNAL_CANDIDATES:
        plan = kn._external_plan(state, 2, name, 11)
        assert all(o.owner_id == 2 for o in plan or []), "an order for someone else's seat"

    assert kn._fingerprint(state) == fingerprint, "a candidate mutated the board"
    assert state.rng.getstate() == rng_state, "a candidate drew from the real rng"


def test_an_external_candidate_reads_its_own_default_aux(kn):
    """`aux` means something different to every bot, so a borrowed candidate must
    not read ours: under Search it would take our Oracle stop (2) as its own knob."""
    seen = []

    def spy(state, pid):
        seen.append(state.players[pid].ai_params.aux)
        return []

    ai.register("aux_spy_test", spy)
    try:
        state = _state()
        state.players[2].ai_params.aux = 2
        kn._external_plan(state, 2, ("aux_spy_test", None), 11)
        assert seen == [config.AI_AUX], "a borrowed candidate read our Oracle stop"
        kn._external_plan(state, 2, ("aux_spy_test", 0.0), 11)
        assert seen[-1] == 0.0, "a pair that names a stop borrows that stop"
        assert state.players[2].ai_params.aux == 2, "the real seat's aux was touched"
    finally:
        ai.STRATEGIES.pop("aux_spy_test", None)


def test_a_broken_external_candidate_only_costs_its_own_slot(kn):
    """A drop-in bot may be anything at all; it must not take the search down."""
    def boom(state, pid):
        raise RuntimeError("candidate exploded")

    ai.register("exploding_bot_test", boom)
    kn.EXTERNAL_CANDIDATES, saved = (("exploding_bot_test", None),), kn.EXTERNAL_CANDIDATES
    try:
        state = _state()
        state.players[2].ai_params.aux = 2.0
        assert kn._external_plan(state, 2, ("exploding_bot_test", None), 11) is None
        assert all(o.owner_id == 2 for o in ai.decide(state, 2))   # search still ran
    finally:
        kn.EXTERNAL_CANDIDATES = saved


def test_every_opening_is_carried_to_the_bottom_in_candidate_order(kn, monkeypatch):
    """The invariant the whole search rests on: one line per opening, all the way down.

    The search compares openings, so every candidate has to reach the last ply, and
    in candidate order — the tuned default first, so an exact tie keeps it.
    """
    state = _state()
    orc = kn._build_oracle(state, 2)
    base = kn._plan(state, 2, orc)
    openings = list(kn._candidates(state, 2, orc, base))
    seen = []
    real_advance = kn._advance

    def advance(lines, pid, humans):
        out = real_advance(lines, pid, humans)
        seen.append([line.root for line in out])
        return out

    monkeypatch.setattr(kn, "_advance", advance)
    kn._search(state, 2, orc, 4, float("inf"))
    assert len(seen) == 3, "a ply was skipped"
    for roots in seen:
        assert len(roots) == len(openings), "an opening was dropped"
        assert roots[0] == base, "the tuned default must stay first, so ties favour it"


def test_a_decided_line_is_carried_not_stepped(kn):
    """Its verdict is already the score; stepping a finished game would only churn."""
    state = _state()
    board = kn._clone(state, kn._priv(state, 2, 1))
    board.winner = 1
    line = kn._Line(root=[], board=board, score=-kn.EVAL_DECIDED)

    out = kn._advance([line], 2, frozenset())
    assert out == [line], "a decided line was stepped"


# --------------------------------------------------------------------------- #
# What a setup costs (`ply_ms`, `_search_run`, `setup_warning`)
# --------------------------------------------------------------------------- #
def test_the_horizon_is_the_longest_lane_plus_the_cushion(kn):
    state = _state()
    longest = max(cast(int, state.travel_turns(a, b)) for a, nbrs in state.adjacency.items() for b in nbrs)
    assert kn._horizon(state) == longest + kn.LANE_CUSHION


def test_the_horizon_follows_the_ships_as_they_speed_up(kn, monkeypatch):
    """`SHIP_SPEED_GROWTH_PCT` shortens every lane as the game goes on, so the
    horizon is read per decide rather than fixed at the start."""
    from starconquest import config
    monkeypatch.setattr(config, "SHIP_SPEED_GROWTH_PCT", 10.0)
    state = _state()
    early = kn._horizon(state)
    state.turn += 40
    assert kn._horizon(state) < early


def test_the_cost_model_stops_where_the_real_guard_does(kn, monkeypatch):
    # A clock that moves only when a rollout runs — a root rollout costing its share
    # of `COST_ROOT_PLIES`, every later one its share of a ply — so `_search`'s own
    # guard can be compared with `_search_run` without timing anything.
    from types import SimpleNamespace
    state = _state(nodes=24, players=3)
    pid = 2
    state.players[pid].ai_params.aux = 2
    horizon = kn._horizon(state)
    base = kn._plan(state, pid, None)
    cands = len(list(kn._candidates(state, pid, None, base)))
    assert cands == kn.SEARCH_WIDTH + len(kn.EXTERNAL_CANDIDATES)
    real_rollout, real_advance = kn._rollout, kn._advance
    for ply in (7.0, 40.0, 70.0, 130.0, 149.0, 400.0):
        clock, calls, plies = [0.0], [0], [0]

        def rollout(*a, _ply=ply, _clock=clock, _calls=calls):
            share = kn.COST_ROOT_PLIES if _calls[0] < cands else 1.0
            _calls[0] += 1
            _clock[0] += _ply * share / cands / 1000
            return real_rollout(*a)

        def advance(*a, _n=plies):
            _n[0] += 1
            return real_advance(*a)

        monkeypatch.setattr(kn, "_rollout", rollout)
        monkeypatch.setattr(kn, "_advance", advance)
        monkeypatch.setattr(kn, "time", SimpleNamespace(perf_counter=lambda _c=clock: _c[0]))
        kn.decide(state, pid)
        assert 1 + plies[0] == kn._search_run(ply, horizon)[0], ply


def test_the_ply_that_crosses_the_budget_still_runs(kn):
    assert kn._search_run(1.0, 12)[0] == 12
    assert kn._search_run(100.0, 12)[0] == 2    # the root fits, so one ply more runs
    assert kn._search_run(1e6, 12)[0] == 1      # the root alone overruns: nothing more
    assert kn._search_run(1e6, 1) == (1, 1e6 * kn.COST_ROOT_PLIES)
    assert kn._search_run(5.0, 0) == (0, 0.0)


def test_a_ply_costs_more_on_bigger_maps_with_more_seats_and_slower_ships(kn):
    base = kn.ply_ms(40, 3, 6.0)
    assert kn.ply_ms(120, 3, 6.0) > base
    assert kn.ply_ms(40, 6, 6.0) > base
    assert kn.ply_ms(40, 3, 1.0) > base > kn.ply_ms(40, 3, 18.0)


def _knower_setup(depth, **kw):
    from starconquest.model import AiParams
    from starconquest.settings import Settings
    s = Settings(**kw)
    s.ai_strategy = ["knower"] * len(s.ai_strategy)
    s.ai = [AiParams(aux=depth) for _ in s.ai]
    return s


def test_knower_never_warns_without_a_search(kn):
    # Off and Predict run no search, whatever the map.
    for depth in (0, 1):
        s = _knower_setup(depth, nodes=120, players=6, ship_ly_per_turn=1.0)
        assert kn.setup_warning(s, [2, 3, 4, 5, 6]) == []


def test_the_default_map_never_warns_even_at_the_top_of_the_slider(kn):
    s = _knower_setup(kn.SEARCH_DEPTH_MAX)
    assert kn.setup_warning(s, list(range(2, s.players + 1))) == []


def test_the_largest_map_warns_and_says_how_far_it_will_really_look(kn):
    s = _knower_setup(2, nodes=120, players=6, ship_ly_per_turn=1.0)
    lines = kn.setup_warning(s, [2, 3, 4, 5, 6])
    longest = kn._longest_lane(s)
    plies = min(kn.HORIZON_MAX, longest + kn.LANE_CUSHION)
    reach = kn._search_run(kn.ply_ms(120, 6, s.ship_ly_per_turn), plies)[0]
    assert reach < longest
    assert any(f"about {reach} turns ahead, short of its {longest}-turn lanes" in line
               for line in lines)
    assert any("5 Knower seats on Search" in line for line in lines)
    assert lines[0].startswith("Knower searching ") and " would need ~" in lines[0]
    assert lines[-1] == ('Set Knower\'s Oracle to "Predict", reduce System count '
                         "or increase ship speed to avoid this")


def test_a_search_that_covers_its_lanes_does_not_warn(kn, monkeypatch):
    """Losing some of the cushion is not worth interrupting Start for; only a search
    cut short of its own lanes, or a slow turn, is."""
    s = _knower_setup(2, nodes=40, players=2, ship_ly_per_turn=6.0)
    assert kn.setup_warning(s, [2]) == []
    monkeypatch.setattr(kn, "_longest_lane", lambda settings: 40)   # lanes no search could reach
    assert kn.setup_warning(s, [2])


def test_with_speed_growth_the_warning_says_when_the_clipping_ends(kn):
    """Every figure a warning quotes is turn one's, the slowest the game gets; with
    growth on it says so, and names the turn the search first sees past its lanes."""
    import math
    from starconquest import config
    s = _knower_setup(2, nodes=24, players=2, ship_ly_per_turn=1.0)
    assert not any("ships speed up" in line.lower() for line in kn.setup_warning(s, [2]))

    s.ship_speed_growth_pct = 2.0
    clear = kn._sees_lanes_from(s, 24)
    assert clear is not None and clear > 0
    assert any(f"from about turn {clear} it looks past its lanes" in line
               for line in kn.setup_warning(s, [2]))

    # ...and that turn is the first one the guarded search really does reach them.
    from starconquest.settings import lane_lengths
    longest_ly = max(lane_lengths(s))

    def reaches(turn):
        speed = min(config.SHIP_SPEED_MAX, 1.0 * 1.02 ** turn)
        longest = math.ceil(longest_ly / speed)
        plies = min(kn.HORIZON_MAX, longest + kn.LANE_CUSHION)
        return kn._search_run(kn.ply_ms(24, 2, speed), plies)[0] >= longest

    assert reaches(clear) and not reaches(clear - 1)


def test_the_menu_hears_knowers_warning(kn):
    from starconquest.settings import setup_warnings
    s = _knower_setup(2, nodes=120, players=6, ship_ly_per_turn=1.0)
    assert setup_warnings(s)
    assert setup_warnings(s) == kn.setup_warning(s, [2, 3, 4, 5, 6])
    s.ai_strategy[1:6] = ["thinker"] * 5
    assert setup_warnings(s) == []


def _rival_setup(rival, nodes=40, players=4):
    """A person in seat 1, one knower on Search in seat 2, ``rival`` elsewhere."""
    from starconquest.model import AiParams
    from starconquest.settings import Settings
    s = Settings(nodes=nodes, players=players, ship_ly_per_turn=6.0)
    s.ai_strategy = ["heuristic", "knower"] + [rival] * (len(s.ai_strategy) - 2)
    s.ai = [AiParams(aux=2.0 if i == 1 else 1.0) for i in range(len(s.ai))]
    return s


def test_a_rival_bot_that_thinks_is_paid_for_on_every_line(kn):
    """`ply_ms` was fitted against bots that answer in microseconds. A rival that
    declares a cost (`ai.decide_ms`) is run on every rolled turn of every line,
    so the same setup that is fine against marshal is cut short against it."""
    assert "actuary" in ai.load_models()
    quick = _rival_setup("marshal")
    assert kn.setup_warning(quick, [2], people=[1]) == []
    slow = _rival_setup("actuary")
    lines = kn.setup_warning(slow, [2], people=[1])
    rival_ms = 2 * ai.decide_ms("actuary", slow, 3)
    assert any(f"It replays 2 Actuary seats on every turn it looks ahead, adding "
               f"~{kn._secs(kn._lines() * rival_ms)} to each" in line for line in lines)
    assert any("short of its" in line for line in lines)
    assert lines[-1] == "A faster bot in place of Actuary (AI tab) also helps"


def test_only_the_bots_a_search_will_run_are_counted(kn):
    assert "actuary" in ai.load_models()
    s = _rival_setup("marshal")
    s.ai_strategy[0] = "actuary"                       # seat 1, but a person holds it
    assert kn._rivals(s, {2}, {1}) == {}
    assert set(kn._rivals(s, {2}, set())) == {"actuary"}   # ...unless nobody does
    s.ai_strategy[2] = "knower"                        # another knower: proxied, cheap
    s.ai_strategy[3] = "thinker"                       # declares no cost
    assert kn._rivals(s, {2}, {1}) == {}


def test_a_random_rival_is_counted_once_its_seed_is_fixed(kn):
    from starconquest.settings import RANDOM_STRATEGY, resolve_strategy
    assert "actuary" in ai.load_models()
    s = _rival_setup("marshal", players=3)
    s.ai_strategy[2] = RANDOM_STRATEGY
    assert kn._rivals(s, {2}, {1}) == {}
    seed = next(n for n in range(500) if resolve_strategy(RANDOM_STRATEGY, n, 3) == "actuary")
    s.seed = seed
    assert set(kn._rivals(s, {2}, {1})) == {"actuary"}


def test_the_menu_counts_rival_bots_for_knower(kn):
    from starconquest.settings import setup_warnings
    assert "actuary" in ai.load_models()
    assert setup_warnings(_rival_setup("marshal")) == []
    assert setup_warnings(_rival_setup("actuary"))


def test_a_hand_map_is_priced_on_the_systems_it_actually_has(kn, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(kn, "_longest_lane", lambda settings: 4)
    s = _knower_setup(2, nodes=18, players=6, ship_ly_per_turn=1.0)
    assert kn.setup_warning(s, [2, 3, 4, 5, 6]) == []
    s.custom_map = cast(Any, SimpleNamespace(nodes=[None] * 120))
    lines = kn.setup_warning(s, [2, 3, 4, 5, 6])
    assert "on 120 systems" in lines[0]
    assert "use a smaller map" in lines[-1]


# --------------------------------------------------------------------------- #
# A doomed garrison leaves whole (`_flee`)
# --------------------------------------------------------------------------- #
def _doomed(kn, left, wave, human=False):
    """Our system 1 (seat 2) under a ``wave`` from system 2 (seat 3) that lands
    this turn, with ``left`` of its 16 ships still there after the opening; 3 is
    a friend behind it. The oracle is built as Search builds it."""
    ai.register("strike_test", lambda state, pid: [Order(3, 2, 1, wave)])
    state = _board({1: (2, 16, 3), 2: (3, wave, 3), 3: (2, 4, 3)},
                   [(1, 2, 1), (1, 3, 2)])
    state.players[3].ai_strategy = "strike_test"
    state.players[3].is_human = human
    state.players[2].ai_params.aux = 2.0
    root = [Order(2, 1, 3, 16 - left)] if left < 16 else []
    return state, kn._build_oracle(state, 2), root


def test_a_doomed_garrison_leaves_with_the_fleet_already_leaving(kn):
    """3 left behind against 20 kill nobody (round(sqrt(400 - 9)) = 20): they go
    with the 13 the opening already sends."""
    state, orc, root = _doomed(kn, left=3, wave=20)
    assert kn._flee(state, orc, 2, root) == [Order(2, 1, 3, 16)]


def test_a_doomed_garrison_with_no_fleet_leaving_goes_as_evacuate_sends_it(kn):
    """Nothing leaves 1 in the opening, so `_evacuate` picks the way out: here
    the attacker's home, which the strike has just emptied."""
    state, orc, root = _doomed(kn, left=16, wave=40)
    assert kn._flee(state, orc, 2, root) == [Order(2, 1, 2, 16)]


def test_a_garrison_that_could_hold_or_sells_itself_dearly_stays(kn):
    # 10 against 12: the best roll holds it (10.8 against 11).
    state, orc, root = _doomed(kn, left=10, wave=12)
    assert kn._flee(state, orc, 2, root) == root
    # 10 against 13: lost whatever the dice, but it takes 5 down with it.
    state, orc, root = _doomed(kn, left=10, wave=13)
    assert kn._flee(state, orc, 2, root) == root


def test_a_persons_predicted_strike_never_empties_a_system(kn):
    state, orc, root = _doomed(kn, left=3, wave=20, human=True)
    assert 3 not in orc.trusted
    assert kn._flee(state, orc, 2, root) == root


def test_a_doomed_system_is_not_reinforced_into_the_same_fight(kn):
    """A launch of ours that lands on 1 this turn would only die with it."""
    state, _, _ = _doomed(kn, left=3, wave=20)
    state.systems[4] = System(id=4, pos=(40.0, 0.0), owner_id=2, ships=2, production=3)
    state.add_lane(1, 4, 6.0, 1)
    state.rebuild_topology()
    orc = kn._build_oracle(state, 2)
    out = kn._flee(state, orc, 2, [Order(2, 1, 3, 13), Order(2, 4, 1, 2)])
    assert out == [Order(2, 1, 3, 16)]


def test_flee_runs_on_search_alone(kn, monkeypatch):
    calls = []
    real = kn._flee
    monkeypatch.setattr(kn, "_flee", lambda *a: calls.append(a) or real(*a))
    for aux, runs in ((0.0, False), (1.0, False), (2.0, True), (3.0, False)):
        calls.clear()
        state, _, _ = _doomed(kn, left=3, wave=20)
        state.players[2].ai_params.aux = aux
        ai.decide(state, 2)
        assert bool(calls) == runs, aux
    monkeypatch.setattr(kn, "FLEE_BELOW", 0.0)
    state, orc, root = _doomed(kn, left=3, wave=20)
    assert real(state, orc, 2, root) == root


def test_the_margins_price_the_live_jitter_with_no_floor(kn, monkeypatch):
    """No `TUNED_SWING` under the edge: below 0.10 knower measured level or better
    at every stop without it (docs/design/bots.md, "The floor at low jitter,
    re-measured")."""
    monkeypatch.setattr(config, "DEFENDER_ADVANTAGE", 1.0)
    for jitter in (0.0, 0.05, 0.10, 0.20):
        monkeypatch.setattr(config, "COMBAT_JITTER", jitter)
        swing = (1 + jitter) / (1 - jitter)
        assert kn._posture().defend_margin == pytest.approx(swing + kn.DEFEND_PAD)
