"""The positional bot: `models/marshal.py`.

Pure/headless (no pygame). marshal is a non-oracle strategy — it reads no other
seat and predicts nothing — so these tests cover the drop-in contract every model
owes (legal orders, no mutation, reproducibility) plus the three things marshal
does that its ancestors don't: it reads the combat jitter live rather than
hardcoding it, it commits its surplus into a strike already going in, and it
reserves a stagger's nearer wave for the target that is counting on it.

Internals are reached through `sys.modules["sc_model_marshal"]`, the synthetic
name `ai.load_models` imports each model file under.
"""

from __future__ import annotations

import copy
import math
import sys

import pytest

from starconquest import ai, combat, config, engine, mapgen
from starconquest.model import Fleet, GameState, Player, System
from tests import sim


@pytest.fixture(scope="module")
def ma():
    """The marshal module itself, so the tests can poke at its internals."""
    assert "marshal" in ai.load_models(), "models/marshal.py failed to import"
    return sys.modules["sc_model_marshal"]


@pytest.fixture(autouse=True)
def _clean_registry():
    """Drop any strategy a test registered, so tests can't leak into each other."""
    before = dict(ai.STRATEGIES)
    yield
    ai.STRATEGIES.clear()
    ai.STRATEGIES.update(before)


@pytest.fixture(autouse=True)
def _restore_globals(ma):
    """Several tests tune module constants; none of them may leak."""
    names = ("FRONTIER_GUARD", "COMMIT_SURPLUS", "RESERVE_PINCER",
             "CONSOLIDATE", "AVOID_ABANDONED", "RISK_PARITY",
             "FLOW_AVOIDS_ABANDONED", "RELIEF_AWARE", "RELIEF_IN_FLIGHT", "FAST_GUARD_WEIGHT",
             "DENY_SWAP", "DENY_SWAP_SURPLUS_ONLY", "DENY_SWAP_MIN_TURNS",
             "RIVAL_REFLOOD_MIN_TURNS", "HOLD_FOLLOW", "REMNANT", "REMNANT_MAX_PLAYERS",
             "SPARE_TARGET", "FEED_MAX_TURNS", "STEP_RELIEF")
    before = {n: getattr(ma, n) for n in names}
    jitter = config.COMBAT_JITTER
    advantage = config.DEFENDER_ADVANTAGE
    yield
    for n, v in before.items():
        setattr(ma, n, v)
    config.COMBAT_JITTER = jitter
    config.DEFENDER_ADVANTAGE = advantage


def _state(seed=3, nodes=24, players=3, seat=2):
    """A generated board with one marshal seat and thinker everywhere else."""
    state = mapgen.generate_random(seed, num_nodes=nodes, num_players=players)
    for p in state.players.values():
        p.is_human = False                    # headless: the engine drives every seat
        if not p.is_neutral:
            p.ai_strategy = "thinker"
    state.players[seat].ai_strategy = "marshal"
    return state


def _board(systems, lanes, seats=3, seat=2):
    """A tiny hand-built board. ``systems`` is {sid: (owner, ships, production)}."""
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
    state.players[seat].ai_strategy = "marshal"
    return state


def _totals(orders):
    """Ships committed per destination, so a plan can be compared to another."""
    out: dict[int, int] = {}
    for o in orders:
        out[o.dest_id] = out.get(o.dest_id, 0) + o.ships
    return out


# --------------------------------------------------------------------------- #
# The drop-in contract
# --------------------------------------------------------------------------- #
def test_orders_are_legal():
    """Over live play: our ships, our systems, real lanes, never over-committed."""
    state = _state()
    for _ in range(20):
        if state.winner is not None:
            break
        for pid in (2,):
            per_source: dict[int, int] = {}
            for order in ai.decide(state, pid):
                assert order.owner_id == pid
                src = state.systems[order.source_id]
                assert src.owner_id == pid
                assert state.travel_turns(order.source_id, order.dest_id) is not None
                assert order.ships >= 1
                per_source[order.source_id] = per_source.get(order.source_id, 0) + order.ships
            for sid, total in per_source.items():
                assert total <= state.systems[sid].ships, f"over-committed {sid}"
        engine.end_turn(state, decide=ai.decide)


def test_marshal_does_not_mutate_state():
    """models/README.md, "The contract": `state` is read-only."""
    state = _state()

    def fingerprint(s):
        return (
            tuple((x.id, x.owner_id, x.ships, x.prod_progress)
                  for x in s.systems.values()),
            tuple((f.owner_id, f.source_id, f.dest_id, f.ships, f.turns_remaining)
                  for f in s.fleets),
            s.turn, s.winner,
        )

    before = fingerprint(copy.deepcopy(state))
    ai.decide(state, 2)
    assert fingerprint(state) == before


def test_decide_is_deterministic_given_the_state():
    """No clock, no id(), no PYTHONHASHSEED — and no draw from state.rng."""
    state = _state()
    rng_before = state.rng.getstate()
    first = _totals(ai.decide(state, 2))
    assert state.rng.getstate() == rng_before, "marshal drew from state.rng"
    assert _totals(ai.decide(state, 2)) == first


def test_game_is_reproducible_from_its_seed():
    a = sim.play(11, "random", 24, 3, max_turns=400,
                 strategies=["marshal", "thinker", "marshal"])
    b = sim.play(11, "random", 24, 3, max_turns=400,
                 strategies=["marshal", "thinker", "marshal"])
    assert (a.winner, a.turns) == (b.winner, b.turns)


def test_marshal_works_as_the_autoplayed_human_seat():
    """`app.resolve_turn` calls `ai.decide` for the human seat, out of pid order."""
    state = _state(seat=1)
    state.players[1].is_human = True
    for _ in range(5):
        orders = ai.decide(state, 1)
        assert all(o.owner_id == 1 for o in orders)
        engine.end_turn(state, human_orders=orders, decide=ai.decide)
    assert state.turn == 5


def test_marshal_declares_no_aux_slider():
    """marshal has no tunable knob, so the AI tab must show it none."""
    assert ai.aux_spec("marshal") is None


def test_marshal_is_not_an_oracle(ma):
    """It predicts nobody, so knower must call it for real rather than proxy it."""
    assert not getattr(ma, "IS_ORACLE", False)
    assert not hasattr(ma, "is_oracle_seat")


# --------------------------------------------------------------------------- #
# The margins track the live jitter
# --------------------------------------------------------------------------- #
def test_margins_are_built_on_the_shared_edges(ma):
    """marshal must price fights from `combat`, not from a constant of its own.

    The edges themselves are tested in tests/test_combat.py; what matters here is
    that marshal's margins actually move with them.
    """
    config.DEFENDER_ADVANTAGE = 1.0
    config.COMBAT_JITTER = 0.10
    assert ma._defend_margin() == pytest.approx(combat.edge_defending() + ma.DEFEND_PAD)

    config.COMBAT_JITTER = 0.30
    assert ma._defend_margin() == pytest.approx(combat.edge_defending() + ma.DEFEND_PAD)
    assert ma._neutral_margin() >= combat.edge_attacking()

    # The *enemy* margin deliberately does not: it carries the advantage half of
    # the edge and none of the jitter half, because a beatable garrison usually
    # evacuates rather than fighting. See `_enemy_margin` and docs/design/marshal-pricing.md.
    config.DEFENDER_ADVANTAGE = 1.4
    assert ma._enemy_margin() == pytest.approx(1.4)


def test_advantage_makes_taking_dearer_and_holding_cheaper(ma):
    """The edges are only worth splitting if the planner's margins follow them."""
    config.COMBAT_JITTER = 0.10
    state = _board({1: (2, 40, 3), 2: (1, 20, 3)}, [(1, 2, 1)])
    target = state.systems[2]

    config.DEFENDER_ADVANTAGE = 1.0
    take_flat, hold_flat = ma._required(state, 2, target, 1), ma._defend_margin()
    config.DEFENDER_ADVANTAGE = 1.5
    take_adv, hold_adv = ma._required(state, 2, target, 1), ma._defend_margin()

    assert take_adv > take_flat, "a fortified target must cost more to take"
    assert hold_adv < hold_flat, "our own systems must get cheaper to hold"


def test_holding_prices_the_jitter_but_taking_does_not(ma):
    """A wilder swing must buy a bigger margin where a fight is *certain* — our
    own garrison, which cannot decline the engagement — and must buy nothing where
    it is not. 86.7% of out-matched garrisons evacuate, so a premium against the
    dice on the attacking side is paid on a fight that mostly never happens.
    """
    state = _board({1: (2, 40, 3), 2: (1, 10, 3)}, [(1, 2, 1)])
    target = state.systems[2]
    config.DEFENDER_ADVANTAGE = 1.0

    config.COMBAT_JITTER = 0.10
    hold_default, take_default = ma._defend_margin(), ma._required(state, 2, target, 1)
    config.COMBAT_JITTER = 0.30
    hold_wild, take_wild = ma._defend_margin(), ma._required(state, 2, target, 1)

    assert hold_wild > hold_default, "defending must price a wilder swing"
    assert take_wild == take_default, "attacking must not pay for the dice"

def test_the_enemy_margin_is_the_advantage_and_nothing_else(ma):
    """No pad, no absolute, no distance ramp — `ENEMY_NEAR`, `ENEMY_FAR` and
    `NEAR_PAD` are gone, and the margin is recovered from the two public edges
    (their ratio is `advantage**2`) rather than read off `config`.
    """
    config.COMBAT_JITTER = 0.10
    for advantage in (0.75, 1.0, 1.25, 1.5):
        config.DEFENDER_ADVANTAGE = advantage
        assert ma._enemy_margin() == pytest.approx(max(1.0, advantage))
    for name in ("ENEMY_NEAR", "ENEMY_FAR", "NEAR_PAD"):
        assert not hasattr(ma, name), f"{name} is dead — delete it, don't strand it"

    config.DEFENDER_ADVANTAGE = 1.0
    assert ma._neutral_margin() == pytest.approx(ma.NEUTRAL_MARGIN)


# --------------------------------------------------------------------------- #
# The race for someone else's target
# --------------------------------------------------------------------------- #
def test_an_evacuated_system_is_priced_against_the_fleet_taking_it(ma):
    """Three seats: P1 abandons the centre, P3's stack is a turn from landing on
    it, and marshal is two turns away. The centre reads as 0 ships with nobody
    reinforcing it, so the old price was 1 and Phase 3b posted the whole garrison
    into a node that would be held by 12 ships by the time it arrived — losing the
    strike and leaving its own system empty for the counter.
    """
    ma.RELIEF_AWARE = 0.0  # isolate this from the calm-neighbour relief price
    state = _board({1: (1, 9, 4), 2: (1, 0, 3), 3: (2, 6, 4), 4: (3, 9, 4)},
                   [(2, 1, 1), (2, 3, 2), (2, 4, 1)])
    state.fleets.append(Fleet(owner_id=3, source_id=4, dest_id=2, ships=12,
                              turns_total=1, turns_remaining=1))

    assert ma._required(state, 2, state.systems[2], 2) > 12, "priced as if empty"
    assert ai.decide(state, 2) == [], "walked 6 ships into a 12-ship garrison"


def test_a_contested_neutral_is_deliberately_left_static(ma):
    """The rival-held case is repriced; the neutral one is knowingly not.

    Measured, not overlooked: the price is a *gate*, and Phase 3b sends far more
    than it. Under-pricing a contested neutral opens the gate and the surplus
    usually wins the race, where honest pricing cedes the node — see "Racing a
    third player for the same system" in `docs/design/marshal-pricing.md`.
    """
    lanes = [(1, 2, 2), (2, 3, 1)]
    quiet = _board({1: (2, 40, 3), 2: (0, 4, 3), 3: (3, 20, 4)}, lanes)
    contested = _board({1: (2, 40, 3), 2: (0, 4, 3), 3: (3, 20, 4)}, lanes)
    contested.fleets.append(Fleet(owner_id=3, source_id=3, dest_id=2, ships=20,
                                  turns_total=1, turns_remaining=1))

    static = math.ceil(4 * ma._neutral_margin())
    assert ma._required(quiet, 2, quiet.systems[2], 2) == static
    assert ma._required(contested, 2, contested.systems[2], 2) == static


def test_the_reprice_is_inert_in_a_duel(ma):
    """With two players, the only ships aimed at a rival's system are its own, and
    `_inbound` already counts those — so a duel is bit-identical to the pricing
    that predates this. That is what keeps the fix confined to the case it was
    measured on.
    """
    state = _board({1: (2, 40, 3), 2: (1, 5, 3), 3: (1, 20, 4)},
                   [(1, 2, 2), (2, 3, 1)], seats=2)
    state.fleets.append(Fleet(owner_id=1, source_id=3, dest_id=2, ships=7,
                              turns_total=1, turns_remaining=1))
    assert ma._rival_waves(state, 2, 2, 2) == []


def test_a_rival_landing_with_us_is_folded_too(ma):
    """A bloc arriving *with* us is one more side of the fight, not a
    softening-up we get for free — here a 30 we must beat before the garrison.
    """
    lanes = [(1, 2, 2), (2, 3, 2)]
    alone = _board({1: (2, 40, 3), 2: (1, 5, 3), 3: (3, 20, 4)}, lanes)
    shared = _board({1: (2, 40, 3), 2: (1, 5, 3), 3: (3, 20, 4)}, lanes)
    shared.fleets.append(Fleet(owner_id=3, source_id=3, dest_id=2, ships=30,
                               turns_total=2, turns_remaining=2))

    assert (ma._required(shared, 2, shared.systems[2], 2)
            > ma._required(alone, 2, alone.systems[2], 2))


def _joined(ships, turns):
    """Marshal (P2) two turns from a rival-held 20; P3's ``ships`` land in ``turns``."""
    state = _board({1: (2, 60, 3), 2: (1, 20, 3), 3: (3, 30, 4)},
                   [(1, 2, 2), (2, 3, 2)])
    state.fleets.append(Fleet(owner_id=3, source_id=3, dest_id=2, ships=ships,
                              turns_total=2, turns_remaining=turns))
    return state


def test_a_rival_landing_with_us_is_fought_by_us_not_the_garrison(ma):
    """A 16-ship bloc landing the same turn as us does not soften the garrison:
    attackers fold among themselves first and the garrison fights last, so it
    is *our* fleet those 16 grind down. Folding it into the garrison instead
    prices it as a discount (21 down to about 18)."""
    ma.RELIEF_AWARE = 0.0
    alone = _board({1: (2, 60, 3), 2: (1, 20, 3), 3: (3, 30, 4)},
                   [(1, 2, 2), (2, 3, 2)])
    base = ma._required(alone, 2, alone.systems[2], 2)
    joined = _joined(16, 2)

    price = ma._required(joined, 2, joined.systems[2], 2)
    assert price > base
    assert price == ma._through_pileup(base, [16])


def test_a_rival_landing_before_us_still_softens_the_garrison(ma):
    """One turn earlier, the same bloc hits the garrison alone — that fight is
    over before we arrive, so it is a discount."""
    ma.RELIEF_AWARE = 0.0
    early = _joined(16, 1)
    defence = ma._after_clash(20 + ma._production_by(early.systems[2], 2), 16)
    assert ma._required(early, 2, early.systems[2], 2) == max(
        defence + 1, math.ceil(defence * ma._enemy_margin()))
    alone = _board({1: (2, 60, 3), 2: (1, 20, 3), 3: (3, 30, 4)},
                   [(1, 2, 2), (2, 3, 2)])
    assert ma._required(early, 2, early.systems[2], 2) < ma._required(
        alone, 2, alone.systems[2], 2)


def test_through_pileup_is_the_fewest_ships_that_arrive_with_enough(ma):
    for need, rivals in ((10, [8]), (10, [20]), (10, [5, 5]), (1, [12])):
        x = ma._through_pileup(need, rivals)
        assert ma._pileup_survivors(x, rivals) >= need
        assert ma._pileup_survivors(x - 1, rivals) < need
    assert ma._through_pileup(10, []) == 10


def test_pileup_survivors_matches_the_engine_fold(ma):
    """At zero jitter the corners collapse, so the estimate must be exactly what
    `combat.resolve_arrival` leaves us against an empty garrison."""
    config.COMBAT_JITTER = 0.0
    for ours, rivals in ((20, [12]), (20, [12, 9]), (9, [12, 20]), (15, [15])):
        state = _board({1: (0, 0, 0)}, [], seats=4)
        fleets = [Fleet(owner_id=2, source_id=1, dest_id=1, ships=ours,
                        turns_total=1, turns_remaining=0)]
        fleets += [Fleet(owner_id=3 + i, source_id=1, dest_id=1, ships=n,
                         turns_total=1, turns_remaining=0)
                   for i, n in enumerate(rivals)]
        owner, left = combat.resolve_arrival(state, 1, fleets)
        assert ma._pileup_survivors(ours, rivals) == (left if owner == 2 else 0)


def test_the_owners_own_reinforcements_are_not_counted_twice(ma):
    """`_inbound` already prices the target owner's own fleets, so `_rival_waves`
    must exclude them — counting a garrison's reinforcement as a hostile bloc
    besieging it would inflate every price on the board.
    """
    ma.RELIEF_AWARE = 0.0  # isolate this from the calm-neighbour relief price
    state = _board({1: (2, 40, 3), 2: (1, 5, 3), 3: (1, 20, 4)},
                   [(1, 2, 2), (2, 3, 1)])
    state.fleets.append(Fleet(owner_id=1, source_id=3, dest_id=2, ships=7,
                              turns_total=1, turns_remaining=1))

    assert ma._rival_waves(state, 2, 2, 2) == []
    defence = 5 + 7 + ma._production_by(state.systems[2], 2)
    assert ma._required(state, 2, state.systems[2], 2) == max(
        defence + 1, math.ceil(defence * ma._enemy_margin()))


# --------------------------------------------------------------------------- #
# Commitment: the square law rewards the bigger strike
# --------------------------------------------------------------------------- #
def test_surplus_goes_in_with_the_wave(ma):
    """A big garrison next to a token enemy sends the army, not the entrance fee.

    `_required` prices a 1-ship enemy at 2. thinker sends exactly that and parks
    the other 28 — which is the behaviour this bot exists to fix.
    """
    ma.FAST_GUARD_WEIGHT = 1.0  # isolate this from the 1-turn-lane guard weighting
    state = _board({1: (2, 30, 3), 2: (1, 1, 3)}, [(1, 2, 1)])
    ma.COMMIT_SURPLUS = False
    lean = _totals(ai.decide(state, 2))[2]
    ma.COMMIT_SURPLUS = True
    committed = _totals(ai.decide(state, 2))[2]

    guard = math.ceil(ma.FRONTIER_GUARD * 1)          # one enemy ship next door
    assert lean == ma._required(state, 2, state.systems[2], 1), "baseline sent the price"
    assert committed == 30 - guard, "everything above the guard should go"
    assert committed > lean


def _swap_board(turns):
    """Our 30-stack one ``turns``-turn lane from a rival 6 — a strike whose
    source the target's own garrison could step straight back into."""
    return _board({1: (2, 30, 3), 2: (1, 6, 3)}, [(1, 2, turns)])


def test_deny_swap_keeps_enough_home_to_stop_the_step_in(ma):
    """Across a long lane, the surplus rides in only down to what the source
    needs to hold against the target's whole garrison coming the other way."""
    state = _swap_board(4)
    ma.DENY_SWAP = 0.0
    open_door = _totals(ai.decide(state, 2))[2]
    ma.DENY_SWAP = 1.0
    denied = _totals(ai.decide(state, 2))[2]

    hold = (math.ceil(6 * ma._defend_margin())
            - ma._production_by(state.systems[1], 4))
    assert denied >= ma._required(state, 2, state.systems[2], 4), "the strike still goes"
    assert 30 - denied >= hold, "the source can hold against the step-in"
    assert denied < open_door


def test_deny_swap_never_caps_the_priced_strike(ma):
    """Surplus-only: Phase 3's strike at its price is untouched even where the
    hold would eat into it — capping *that* measured 33% against stock."""
    state = _board({1: (2, 12, 3), 2: (1, 6, 3)}, [(1, 2, 4)])
    ma.DENY_SWAP = 1.0
    price = ma._required(state, 2, state.systems[2], 4)
    assert _totals(ai.decide(state, 2)).get(2, 0) >= price


def test_deny_swap_is_off_below_its_lane_length(ma):
    """A lane shorter than ``DENY_SWAP_MIN_TURNS`` plays exactly as with the
    knob off, which is what keeps the default-speed game untouched."""
    state = _swap_board(ma.DENY_SWAP_MIN_TURNS - 1)
    ma.DENY_SWAP = 0.0
    off = ai.decide(state, 2)
    ma.DENY_SWAP = 1.0
    assert ai.decide(state, 2) == off


def _capture_board():
    """Our 12 are two turns out from rival 3 (4 ships). Rival 4 sits beside it
    with 15, four turns away. Our 5 (20 ships) is three turns from 3, so a send
    lands after the strike and before the counter; our 6 is one turn away, so a
    send from there would land alone ahead of the strike."""
    state = _board({1: (2, 0, 3), 3: (1, 4, 3), 4: (1, 15, 3), 5: (2, 20, 3),
                    6: (2, 20, 3), 7: (1, 30, 3)},
                   [(1, 3, 3), (3, 4, 4), (3, 5, 3), (3, 6, 1), (4, 7, 2)])
    state.fleets.append(Fleet(owner_id=2, source_id=1, dest_id=3, ships=12,
                              turns_total=3, turns_remaining=2))
    return state


def test_hold_follow_lands_between_the_capture_and_the_counter(ma):
    state = _capture_board()
    ma.HOLD_FOLLOW = 0.0
    off = {(o.source_id, o.dest_id): o.ships for o in ai.decide(state, 2)}
    ma.HOLD_FOLLOW = 1.0
    on = {(o.source_id, o.dest_id): o.ships for o in ai.decide(state, 2)}
    assert on.get((5, 3), 0) > off.get((5, 3), 0), "the timed lane sends"
    assert on.get((6, 3), 0) == off.get((6, 3), 0), "a lane that lands early does not"
    p = combat.preview_fight(12, 4 + ma._production_by(state.systems[3], 2),
                             config.COMBAT_JITTER, config.DEFENDER_ADVANTAGE)
    hold = math.ceil(15 * ma._defend_margin()) - p.worst.survivors
    assert on[(5, 3)] - off.get((5, 3), 0) <= hold, "sized to the counter, no more"


def test_hold_follow_waits_for_a_sure_capture(ma):
    """A strike that may still fail is Phase 3's to price, not a capture to hold."""
    state = _capture_board()
    state.systems[3].ships = 11
    ma.HOLD_FOLLOW = 0.0
    off = ai.decide(state, 2)
    ma.HOLD_FOLLOW = 1.0
    assert ai.decide(state, 2) == off


def _remnant_board(rival_ships, seats=2):
    """Neutral 3 holds 9. Rival 1's fleet lands on it next turn; our 2 (10
    ships) is three turns out, so we would fight whatever is left."""
    state = _board({1: (1, 0, 3), 2: (2, 10, 3), 3: (0, 9, 3)},
                   [(1, 3, 1), (2, 3, 3)], seats=seats)
    state.fleets.append(Fleet(owner_id=1, source_id=1, dest_id=3, ships=rival_ships,
                              turns_total=1, turns_remaining=1))
    return state


def test_remnant_prices_a_broken_neutral_cheaper(ma):
    state = _remnant_board(10)              # 10 on 9 leaves about 4
    ma.REMNANT = False
    static = ma._required(state, 2, state.systems[3], 3)
    assert static > 10
    ma.REMNANT = True
    assert ma._required(state, 2, state.systems[3], 3) < static
    assert _totals(ai.decide(state, 2)).get(3, 0) > 0, "the cheaper price opens the strike"


def test_remnant_never_prices_a_neutral_dearer(ma):
    state = _remnant_board(30)              # a big stack leaves a big remnant
    ma.REMNANT = False
    static = ma._required(state, 2, state.systems[3], 3)
    ma.REMNANT = True
    assert ma._required(state, 2, state.systems[3], 3) == static


def test_remnant_is_off_while_three_players_are_alive(ma):
    """Leaning worse in three-seat games with knower, so it waits for a duel."""
    state = _remnant_board(10, seats=3)
    ma.REMNANT = False
    static = ma._required(state, 2, state.systems[3], 3)
    ma.REMNANT = True
    assert ma._required(state, 2, state.systems[3], 3) == static
    state.players[3].alive = False          # down to two: it applies again
    assert ma._required(state, 2, state.systems[3], 3) < static


def test_commitment_only_ever_adds(ma):
    """Phase 3b is a top-up. It must never reduce or redirect a planned strike.

    Not "every strike >= its price": a staggered far wave is deliberately under
    price on the turn it launches, and converges with the nearer wave later.
    """
    state = _state()
    for _ in range(12):
        if state.winner is not None:
            break
        ma.COMMIT_SURPLUS = False
        lean = _totals(ai.decide(state, 2))
        ma.COMMIT_SURPLUS = True
        committed = _totals(ai.decide(state, 2))
        for dest, ships in lean.items():
            assert committed.get(dest, 0) >= ships, f"3b took ships off {dest}"
        engine.end_turn(state, decide=ai.decide)


def test_commitment_does_not_re_flood_an_already_covered_target(ma):
    """A neutral already fully covered by a wave still travelling must not be
    topped up again every turn until it lands.

    Without the `shortfall > 0` guard, Phase 3's horizon search still finds
    `chosen_h` from pre-existing inbound alone and marks the target `struck`,
    and Phase 3b then dumps the source's *entire* remaining budget into it —
    every turn, for as long as the original wave is still in transit.
    """
    state = _board({1: (2, 32, 3), 2: (0, 6, 3)}, [(1, 2, 3)])
    state.fleets.append(Fleet(owner_id=2, source_id=1, dest_id=2, ships=10,
                              turns_total=3, turns_remaining=2))
    assert ma._required(state, 2, state.systems[2], 3) <= 10, \
        "test board's existing wave should already cover the target"

    orders = [o for o in ai.decide(state, 2) if o.dest_id == 2]
    assert orders == [], f"re-flooded an already-covered target: {orders}"


def test_a_settled_dead_end_frontier_flows_its_surplus_onward(ma):
    """A frontier system whose only non-owned neighbour is a neutral already
    fully covered (see the previous test) is a dead end, not a front: nothing
    there can ever reinforce, so there is nothing left to hold a standing
    reserve against, and its surplus should leapfrog to a real front instead
    of idling at home.

    1 (ours) borders 2 (neutral, already covered by an in-transit wave) and 3
    (ours); 3 borders 4 (a real rival). Without the fix, 1 is unconditionally
    "frontier" and Phase 4 leaves its whole 40-ship surplus sitting at home;
    with it, 1 is not a *live* front and the surplus flows to 3, the system
    actually bordering an enemy.
    """
    config.DEFENDER_ADVANTAGE = 1.0
    config.COMBAT_JITTER = 0.10
    state = _board({1: (2, 40, 3), 2: (0, 6, 3), 3: (2, 5, 3), 4: (3, 50, 3)},
                   [(1, 2, 3), (1, 3, 1), (3, 4, 1)])
    state.fleets.append(Fleet(owner_id=2, source_id=1, dest_id=2, ships=10,
                              turns_total=3, turns_remaining=2))
    assert ma._required(state, 2, state.systems[2], 3) <= 10, \
        "test board's existing wave should already cover the neutral"

    totals = _totals(ai.decide(state, 2))
    assert totals.get(2, 0) == 0, "must not re-flood the already-covered neutral"
    assert totals.get(3, 0) == 40, f"1's surplus should flow to 3, the live front: {totals}"


def _dead_end_branch(cover_both=True):
    """A dead-end branch several systems wide, off a real front.

    Our 1 and 5 both border neutral 2, which already has a sufficient wave from
    1 in flight; 1 also borders neutral 6, covered likewise when ``cover_both``.
    Neutral 7 sits past 2, out of reach of any of ours. Both 1 and 5 also border
    our 3, which faces rival 4.
    """
    config.DEFENDER_ADVANTAGE = 1.0
    config.COMBAT_JITTER = 0.10
    state = _board({1: (2, 40, 3), 2: (0, 6, 3), 5: (2, 20, 3), 6: (0, 5, 2),
                    3: (2, 5, 3), 4: (3, 50, 3), 7: (0, 9, 1)},
                   [(1, 2, 3), (5, 2, 3), (1, 6, 2), (1, 3, 1), (5, 3, 1),
                    (3, 4, 1), (2, 7, 2)])
    state.fleets.append(Fleet(owner_id=2, source_id=1, dest_id=2, ships=10,
                              turns_total=3, turns_remaining=2))
    if cover_both:
        state.fleets.append(Fleet(owner_id=2, source_id=1, dest_id=6, ships=8,
                                  turns_total=2, turns_remaining=1))
    return state


def test_a_multi_system_dead_end_flows_every_surplus_onward(ma):
    """Two of our systems sharing one covered neutral, and one of them bordering a
    second covered neutral: nothing re-floods either neutral, and both sources
    count as dead ends, so both surpluses go to 3, the system facing a rival.
    A neutral past the branch (7) touches none of ours and changes nothing."""
    state = _dead_end_branch()
    assert ma._required(state, 2, state.systems[2], 3) <= 10
    assert ma._required(state, 2, state.systems[6], 2) <= 8

    totals = _totals(ai.decide(state, 2))
    assert totals.get(2, 0) == 0 and totals.get(6, 0) == 0, f"re-flooded: {totals}"
    assert totals.get(3, 0) == 40 + 20, f"both surpluses should reach 3: {totals}"


def test_one_live_neutral_keeps_a_dead_end_source_a_front(ma):
    """Leave neutral 6 uncovered and 1 is a front again: it strikes 6 and keeps
    the rest home, while 5 (whose only non-owned neighbour is still the settled
    2) keeps flowing onward."""
    state = _dead_end_branch(cover_both=False)
    orders = ai.decide(state, 2)
    totals = _totals(orders)
    assert totals.get(2, 0) == 0, f"re-flooded the covered neutral: {totals}"
    assert totals.get(6, 0) > 0, "the uncovered neutral should be struck"
    assert not any(o.source_id == 1 and o.dest_id == 3 for o in orders), \
        f"1 borders a live neutral, so it holds its reserve: {orders}"
    assert any(o.source_id == 5 and o.dest_id == 3 and o.ships == 20 for o in orders)


def _covered_siege(lane):
    """Our 40 one ``lane``-turn lane from a rival 6, with a wave of 30 already
    on the way — enough to take it on its own."""
    state = _board({1: (2, 40, 3), 2: (1, 6, 3)}, [(1, 2, lane)], seats=2)
    state.fleets.append(Fleet(owner_id=2, source_id=1, dest_id=2, ships=30,
                              turns_total=lane, turns_remaining=lane - 1))
    return state


def test_a_covered_rival_siege_is_fed_with_the_gate_off(ma):
    """At 0 the gate is scoped to neutrals: a rival siege already covered keeps
    drawing the surplus on any lane, since `_enemy_margin` carries no jitter
    cushion and that surplus is where one comes from. See `_gates_reflood`."""
    ma.RIVAL_REFLOOD_MIN_TURNS = 0
    for lane in (2, 5):
        state = _covered_siege(lane)
        assert ma._required(state, 2, state.systems[2], lane) <= 30
        assert _totals(ai.decide(state, 2)).get(2, 0) > 0, f"lane {lane}"


def test_rival_reflood_gate_only_bites_at_its_horizon(ma):
    """A covered rival siege stops being fed once its horizon reaches
    `RIVAL_REFLOOD_MIN_TURNS` and not before — so no default-speed lane is
    touched. The source still borders a live rival, so the ships stay home
    rather than flow."""
    assert ma.RIVAL_REFLOOD_MIN_TURNS == 5
    assert _totals(ai.decide(_covered_siege(2), 2)).get(2, 0) > 0
    assert ai.decide(_covered_siege(5), 2) == []


def test_commitment_does_not_touch_an_unstruck_target(ma):
    """Too strong to crack: the ships mass at home rather than feeding it."""
    state = _board({1: (2, 5, 3), 2: (1, 60, 3)}, [(1, 2, 1)])
    assert ai.decide(state, 2) == [], "must not trickle into a hopeless attack"


def test_commitment_respects_the_defensive_hold(ma):
    """Phase 1 clamps a threatened garrison to what it can spare. 3b must obey it."""
    #  3 strikes our 1 with 10; 1 holds, but only 7 of its 20 ships are spare.
    state = _board({1: (2, 20, 3), 2: (1, 1, 3), 3: (1, 40, 3)},
                   [(1, 2, 2), (1, 3, 2)])
    state.fleets.append(Fleet(owner_id=1, source_id=3, dest_id=1, ships=10,
                              turns_total=2, turns_remaining=1))
    needed = math.ceil(10 * ma._defend_margin())
    spare = 20 - needed
    assert 0 < spare < 20, "test board should leave a real but partial surplus"

    sent = sum(o.ships for o in ai.decide(state, 2) if o.source_id == 1)
    assert sent <= spare, f"spent {sent} of a garrison that can spare {spare}"


# --------------------------------------------------------------------------- #
# The stagger's nearer wave
# --------------------------------------------------------------------------- #
def test_pincer_reserves_the_nearer_wave(ma):
    """A source promised to next turn's converging wave can't fund another target.

    System 1 is 1 turn from both targets; system 2 is 2 turns from target 4.
    Target 4 is richer and too strong for system 1 alone, so it is massed at
    horizon 2 and system 1 is its nearer wave. Target 3 must not spend it.
    """
    ma.FAST_GUARD_WEIGHT = 1.0  # isolate this from the 1-turn-lane guard weighting
    state = _board({1: (2, 12, 3), 2: (2, 30, 3), 3: (1, 2, 5), 4: (1, 10, 2)},
                   [(1, 3, 1), (1, 4, 1), (2, 4, 2)])
    ma.RESERVE_PINCER = True
    held = _totals(ai.decide(state, 2))
    ma.RESERVE_PINCER = False
    loose = _totals(ai.decide(state, 2))

    assert loose.get(3, 0) > 0, "test board should tempt the poorer target"
    assert held.get(3, 0) == 0, "spent a source promised to the pincer"
    assert held.get(4, 0) >= loose.get(4, 0)


# --------------------------------------------------------------------------- #
# Standing aside: don't become the wall between two rivals
# --------------------------------------------------------------------------- #
def test_wedge_is_inert_in_a_duel(ma):
    """Two players can never put a second rival past the first."""
    state = _board({1: (2, 20, 3), 2: (1, 3, 3), 3: (0, 3, 3)},
                   [(1, 2, 1), (1, 3, 1), (2, 3, 1)], seats=2)
    assert ma._wedge(state, 2, state.systems[2]) == 0
    assert ma._wedge(state, 2, state.systems[3]) == 0


def test_wedge_counts_rivals_past_the_first(ma):
    """A node touching two rivals would make us their wall; one is just a border."""
    #  target 4 borders rivals 1 and 3; target 5 borders only rival 1.
    state = _board({1: (1, 5, 3), 2: (2, 20, 3), 3: (3, 5, 3),
                    4: (0, 3, 3), 5: (0, 3, 3)},
                   [(2, 4, 1), (2, 5, 1), (1, 4, 1), (3, 4, 1), (1, 5, 1)],
                   seats=4)  # the term is gated on a crowd; see the next test
    assert ma._wedge(state, 2, state.systems[4]) == 1
    assert ma._wedge(state, 2, state.systems[5]) == 0


def test_wedge_needs_a_crowd(ma):
    """Gated on the field: it measured negative at three players, positive at four."""
    state = _board({1: (1, 5, 3), 2: (2, 20, 3), 3: (3, 5, 3), 4: (0, 3, 3)},
                   [(2, 4, 1), (1, 4, 1), (3, 4, 1)], seats=3)
    assert ma._wedge(state, 2, state.systems[4]) == 0, "3 players: must stay off"

    state.players[4] = state.players[3].__class__(4, "P4", (60, 60, 200))
    assert ma._wedge(state, 2, state.systems[4]) == 1, "4 players: must switch on"


def test_wedge_deprioritises_the_wall(ma):
    """The penalty has to actually reach target selection, not just exist."""
    state = _board({1: (1, 5, 3), 2: (2, 20, 3), 3: (3, 5, 3),
                    4: (0, 3, 3), 5: (0, 3, 3)},
                   [(2, 4, 1), (2, 5, 1), (1, 4, 1), (3, 4, 1), (1, 5, 1)],
                   seats=4)
    wedged = ma._richness(state, 2, state.systems[4], 5)
    clear = ma._richness(state, 2, state.systems[5], 5)
    assert clear > wedged, "equal production, but 4 walls us between two rivals"


def test_a_dead_rival_stops_counting(ma):
    """`alive` gates the field, so a knocked-out seat can't keep the term on."""
    state = _board({1: (1, 5, 3), 2: (2, 20, 3), 3: (3, 5, 3), 4: (0, 3, 3)},
                   [(2, 4, 1), (1, 4, 1), (3, 4, 1)], seats=4)
    assert ma._wedge(state, 2, state.systems[4]) == 1
    state.players[4].alive = False
    assert ma._wedge(state, 2, state.systems[4]) == 0


# --------------------------------------------------------------------------- #
# Two doomed neighbours
# --------------------------------------------------------------------------- #
def _besieged(lane=3, ours=(6, 7), incoming=(9, 9), prods=(3, 2)):
    """Our 1 and 2 side by side, each with a stack inbound that out-guns it.

    Enemy 3 and 4 sit behind 20-ship garrisons, so `_evacuate` can never step
    forward and the choice really is between holding, retreating and pooling.
    """
    a, b = ours
    pa, pb = prods
    state = _board({1: (2, a, pa), 2: (2, b, pb), 3: (1, 20, 3), 4: (1, 20, 3)},
                   [(1, 2, lane), (1, 3, 4), (2, 4, 4)])
    for dest, (src, ships) in zip((1, 2), zip((3, 4), incoming)):
        state.fleets.append(Fleet(owner_id=1, source_id=src, dest_id=dest,
                                  ships=ships, turns_total=4, turns_remaining=4))
    return state


def test_two_doomed_neighbours_do_not_trade_garrisons(ma):
    """The bug this phase exists for, kept as the null case beside the fix.

    `_evacuate` retreats to the friend with the biggest garrison, which for each
    of a pair of doomed neighbours is the other one — so both empty into the lane
    between them and both systems are taken by fleets that were already on their
    way.
    """
    ma.CONSOLIDATE = False
    ma.AVOID_ABANDONED = False
    ma.RISK_PARITY = 1e9   # isolate the bug from the unrelated hold-at-parity path
    swapped = {(o.source_id, o.dest_id) for o in ai.decide(_besieged(), 2)}
    assert swapped == {(1, 2), (2, 1)}, "the board no longer reproduces the bug"

    ma.RISK_PARITY = 1.0
    ma.CONSOLIDATE = True
    ma.AVOID_ABANDONED = True
    orders = ai.decide(_besieged(), 2)
    moves = {(o.source_id, o.dest_id) for o in orders}
    assert (1, 2) not in moves or (2, 1) not in moves, f"still trading: {moves}"


def test_the_richer_of_two_doomed_neighbours_is_the_one_held(ma):
    """Pooled, the pair holds one of the two systems; separately it holds neither.

    1 produces faster, so 1 is the system kept and 2 is the garrison spent on it.
    """
    state = _besieged()
    need, deadline = 11 - 6, 4          # ceil(9 * defend margin) - production - ships
    assert ma._defend_margin() > 1.0 and state.systems[2].ships >= need
    assert (state.travel_turns(1, 2) or 99) <= deadline

    orders = ai.decide(state, 2)
    assert [(o.source_id, o.dest_id, o.ships) for o in orders] == [(2, 1, 7)]


def test_consolidation_will_not_send_ships_that_arrive_too_late(ma):
    """Relief has to land by the deadline Phase 1 measured, or it is not relief.

    Same board, but the lane between the two runs longer than the siege does.
    Neither can help the other, and neither may retreat into the other either.
    """
    orders = ai.decide(_besieged(lane=5), 2)
    assert not [o for o in orders if {o.source_id, o.dest_id} == {1, 2}], orders


def test_a_retreat_never_goes_into_a_system_being_abandoned(ma):
    """Consolidation off: the garrison still has to leave, but not into the pair.

    3 is a small rear system and 2 is a big doomed one. The old rule ranked
    refuges by garrison size alone and picked 2, which was emptying itself.
    """
    ma.CONSOLIDATE = False
    state = _board({1: (2, 3, 3), 2: (2, 20, 3), 3: (2, 2, 3), 4: (1, 40, 3)},
                   [(1, 2, 1), (1, 3, 1), (1, 4, 1), (2, 4, 1)])
    for dest, ships in ((1, 20), (2, 40)):
        state.fleets.append(Fleet(owner_id=1, source_id=4, dest_id=dest, ships=ships,
                                  turns_total=1, turns_remaining=1))

    ma.AVOID_ABANDONED = False
    assert (1, 2) in {(o.source_id, o.dest_id) for o in ai.decide(state, 2)}, \
        "the board no longer reproduces the bug"

    ma.AVOID_ABANDONED = True
    moves = {(o.source_id, o.dest_id) for o in ai.decide(state, 2)}
    assert (1, 2) not in moves, "must not retreat into a system being abandoned"


# --------------------------------------------------------------------------- #
# A non-oracle successor to marshal: FLOW_AVOIDS_ABANDONED, RELIEF_AWARE,
# FAST_GUARD_WEIGHT — see docs/design/marshal-flow.md
# --------------------------------------------------------------------------- #
def _flow_case_state():
    """R (rear, 20) -> D (frontier, doomed, unsaveable) and R -> F (calm front).

    D's only friendly neighbour is R, two turns away; a 12-stack already one
    turn from D makes the deadline one turn, which excludes R as Phase 1
    relief (it is two turns out) and is far more than D's garrison of 3 can
    ever match — D is unsaveable and evacuates via `_evacuate`. F borders a
    much poorer rival system and keeps its own guard, so it stays a live,
    calm front all turn: the choice Phase 4 faces is real, not a fluke of an
    otherwise-empty board.
    """
    state = _board({10: (1, 20, 3), 11: (1, 3, 3), 12: (1, 1, 3),
                    13: (2, 50, 2), 14: (2, 5, 5)},
                   [(10, 11, 2), (10, 12, 1), (11, 13, 1), (12, 14, 1)], seat=1)
    state.fleets = [Fleet(owner_id=2, source_id=13, dest_id=11, ships=12,
                          turns_total=1, turns_remaining=1)]
    return state


def test_flow_avoids_a_system_being_abandoned_this_turn(ma):
    ma.FLOW_AVOIDS_ABANDONED = True
    orders = {(o.source_id, o.dest_id, o.ships) for o in ai.decide(_flow_case_state(), 1)}
    assert (10, 11, 20) not in orders, "R's surplus must not flow into D"
    assert (11, 10, 3) in orders, "D still evacuates to R regardless"
    assert any(o[0] == 10 and o[1] == 12 for o in orders), (
        "R's surplus should reach the calm front F instead")


def test_flow_flag_off_reproduces_the_leak(ma):
    """The bug this mechanism fixes, pinned so a future edit can't silently
    remove it."""
    ma.FLOW_AVOIDS_ABANDONED = False
    orders = {(o.source_id, o.dest_id, o.ships) for o in ai.decide(_flow_case_state(), 1)}
    assert (10, 11, 20) in orders, "flag off still shows the leak"


def _relief_state():
    """T (rival, 10) with one calm neighbour H (rival, 6) one turn away."""
    return _board({20: (2, 10, 3), 21: (2, 6, 3)}, [(20, 21, 1)], seat=1)


def test_relief_aware_raises_the_price_of_a_two_turn_strike(ma):
    """One turn of visibility (dist=2) is exactly the window H has to help."""
    state = _relief_state()
    target = state.systems[20]
    ma.RELIEF_AWARE = 0.0
    base = ma._required(state, 1, target, dist=2)
    ma.RELIEF_AWARE = 1.0
    with_relief = ma._required(state, 1, target, dist=2)
    assert with_relief - base == math.ceil(6), "H's whole garrison should price in"


def test_relief_aware_scales_by_weight(ma):
    state = _relief_state()
    target = state.systems[20]
    ma.RELIEF_AWARE = 0.0
    base = ma._required(state, 1, target, dist=2)
    ma.RELIEF_AWARE = 0.5
    half = ma._required(state, 1, target, dist=2)
    assert half - base == math.ceil(0.5 * 6)


def test_relief_aware_does_not_touch_a_one_turn_strike(ma):
    """d=1 gives the defender zero turns of warning — untouched regardless of weight."""
    state = _relief_state()
    target = state.systems[20]
    ma.RELIEF_AWARE = 0.0
    base = ma._required(state, 1, target, dist=1)
    ma.RELIEF_AWARE = 1.0
    same = ma._required(state, 1, target, dist=1)
    assert same == base


def test_relief_capacity_ignores_a_neighbour_too_far_to_help(ma):
    state = _relief_state()
    target = state.systems[20]
    assert ma._relief_capacity(state, target, warning=0) == 0
    assert ma._relief_capacity(state, target, warning=1) == 6


def _doomed_step(striker):
    """Our 10 at M (1) doomed by 30 inbound; U (2, rival 1, 4 ships) one turn
    away, with the rival's 10 at R (3) one turn from U; our 4 is a refuge.

    ``striker`` owns the 30: rival 1 from R, or rival 3 from its own 5.
    """
    state = _board({1: (2, 10, 2), 2: (1, 4, 2), 3: (1, 10, 2), 4: (2, 3, 2),
                    5: (3, 20, 2)},
                   [(1, 2, 1), (2, 3, 1), (1, 3, 2), (1, 4, 1), (1, 5, 2)])
    src = 3 if striker == 1 else 5
    state.fleets.append(Fleet(owner_id=striker, source_id=src, dest_id=1, ships=30,
                              turns_total=2, turns_remaining=2))
    return state


def test_a_doomed_step_without_step_relief_walks_into_the_bait(ma):
    """The bait: R's relief launched with the step is invisible, so 10 go into U."""
    ma.STEP_RELIEF = 0.0
    orders = ai.decide(_doomed_step(striker=1), 2)
    assert [(o.source_id, o.dest_id, o.ships) for o in orders] == [(1, 2, 10)]


def test_step_relief_prices_the_strikers_same_turn_relief(ma):
    """Rival 1 dooms M, so it knows the step is coming and R can land with it."""
    ma.STEP_RELIEF = 1.0
    orders = ai.decide(_doomed_step(striker=1), 2)
    assert [(o.source_id, o.dest_id, o.ships) for o in orders] == [(1, 4, 10)]


def test_step_relief_leaves_a_player_not_striking_alone(ma):
    """Rival 3 dooms M; U's owner has no reason to expect the step."""
    ma.STEP_RELIEF = 1.0
    orders = ai.decide(_doomed_step(striker=3), 2)
    assert [(o.source_id, o.dest_id, o.ships) for o in orders] == [(1, 2, 10)]


def _bait_state(neighbour=(0, 5, 3), sent=11):
    """T (rival, 1) emptied onto N: the rival's ``sent`` ships land on N next
    turn, and the lane back to T is 2 turns. Our 12 at S are 3 turns from T."""
    state = _board({20: (2, 1, 3), 21: neighbour, 22: (1, 12, 3)},
                   [(20, 21, 2), (22, 20, 3)], seats=2, seat=1)
    state.fleets.append(Fleet(owner_id=2, source_id=20, dest_id=21, ships=sent,
                              turns_total=2, turns_remaining=1))
    return state


def test_relief_in_flight_counts_a_fleet_that_can_turn_round_in_time(ma):
    """Landing in 1 and 2 turns back is 3: in time for a 3-turn strike
    (warning 2), too late for a 2-turn one."""
    state = _bait_state(neighbour=(0, 8, 3))
    target = state.systems[20]
    expected = combat.preview_fight(11, 8, config.COMBAT_JITTER,
                                    config.DEFENDER_ADVANTAGE).best.attacker_survivors
    assert 0 < expected < 11
    assert ma._relief_in_flight(state, target, warning=2) == expected
    assert ma._relief_in_flight(state, target, warning=1) == 0


def test_relief_in_flight_needs_to_win_where_it_lands(ma):
    state = _bait_state(neighbour=(0, 20, 3), sent=5)
    assert ma._relief_in_flight(state, state.systems[20], warning=2) == 0


def test_relief_in_flight_counts_in_full_onto_its_own_system(ma):
    state = _bait_state(neighbour=(2, 0, 3))
    assert ma._relief_in_flight(state, state.systems[20], warning=2) == 11


def test_relief_in_flight_prices_the_strike_by_weight(ma):
    state = _bait_state()
    target = state.systems[20]
    ma.RELIEF_IN_FLIGHT = 0.0
    base = ma._required(state, 1, target, dist=3)
    ma.RELIEF_IN_FLIGHT = 1.0
    full = ma._required(state, 1, target, dist=3)
    assert full - base >= ma._relief_in_flight(state, target, warning=2)


def _guard_state(lane_turns):
    return _board({30: (1, 5, 3), 31: (2, 20, 3)}, [(30, 31, lane_turns)], seat=1)


def test_fast_guard_weight_zeroes_a_one_turn_lane_rival(ma):
    state = _guard_state(lane_turns=1)
    ma.FAST_GUARD_WEIGHT = 0.0
    assert ma._max_adjacent_enemy(state, 1, state.systems[30]) == 0.0


def test_fast_guard_weight_leaves_a_two_turn_lane_rival_alone(ma):
    """The mechanism is scoped to exactly-1-turn lanes: a strike across a
    2-turn lane is visible for a turn, so the guard still has a job to do."""
    state = _guard_state(lane_turns=2)
    ma.FAST_GUARD_WEIGHT = 0.0
    assert ma._max_adjacent_enemy(state, 1, state.systems[30]) == 20.0


def test_fast_guard_weight_at_1_matches_the_unweighted_figure(ma):
    state = _guard_state(lane_turns=1)
    ma.FAST_GUARD_WEIGHT = 1.0
    assert ma._max_adjacent_enemy(state, 1, state.systems[30]) == 20.0


def test_fast_guard_weight_half_scales_the_one_turn_rival(ma):
    state = _guard_state(lane_turns=1)
    ma.FAST_GUARD_WEIGHT = 0.5
    assert ma._max_adjacent_enemy(state, 1, state.systems[30]) == 10.0


# --------------------------------------------------------------------------- #
# Is the guard a pool? — docs/design/marshal.md, Step 0
# --------------------------------------------------------------------------- #
def _triangle(prod, launched):
    """Rival 1's 10-ship stack at one end of a 4-lane; our 2 at the other, our
    corner 3 on two 3-lanes. Both of ours hold the 0.55 guard, 6 each."""
    state = _board({1: (1, 0 if launched else 10, 0), 2: (2, 6, prod), 3: (2, 6, 0)},
                   [(1, 2, 4), (2, 3, 3), (1, 3, 3)], seats=2)
    if launched:
        state.fleets.append(Fleet(owner_id=1, source_id=1, dest_id=2, ships=10,
                                  turns_total=4, turns_remaining=3))
    return state


def test_a_launch_releases_the_corner_guard_into_relief(ma):
    """The stack's launch takes its garrison off the board, so the corner's guard
    falls to 0 at the next decide and Phase 1 sends what that frees. Two guards
    are 1.1 of the stack against a 1.22 ask: the pair holds only where the 4-end's
    production over the 3 turns left closes the gap. ``SPARE_TARGET`` is off:
    with it the unlaunched stack is struck (next test)."""
    ma.FRONTIER_GUARD = 0.55            # ceil(0.55 * 10) == 6: the board's arithmetic
    ma.SPARE_TARGET = False
    for prod in (0, 1, 2, 3):
        assert ai.decide(_triangle(prod, launched=False), 2) == [], "guard not held"
    # Production closes the gap: the corner's whole released guard goes in.
    for prod in (2, 3):                 # (0 + 3) // prod == 1 built by the strike
        sends = {(o.source_id, o.dest_id): o.ships
                 for o in ai.decide(_triangle(prod, launched=True), 2)}
        assert sends == {(3, 2): 6}, (prod, sends)
    # It doesn't: nothing relieves, and both guards counter-strike the empty home.
    sends = {(o.source_id, o.dest_id): o.ships
             for o in ai.decide(_triangle(0, launched=True), 2)}
    assert sends == {(2, 1): 6, (3, 1): 6}, sends


def test_two_guards_against_one_stack_strike_it(ma):
    """Each corner keeps 6 against the same 10-ship stack, and together they
    are 12 against its price of 11. With ``SPARE_TARGET`` a strike on the stack
    spends the guard kept against it: the 4-lane corner launches the far wave
    now (11 less the 6 the 3-lane corner sends next turn), and without it the
    guards hold and nothing moves."""
    assert ma.SPARE_TARGET
    for prod in (0, 3):
        sends = {(o.source_id, o.dest_id): o.ships
                 for o in ai.decide(_triangle(prod, launched=False), 2)}
        assert sends == {(2, 1): 5}, (prod, sends)
    ma.SPARE_TARGET = False
    assert ai.decide(_triangle(0, launched=False), 2) == []


def test_spare_target_keeps_the_guard_against_another_stack(ma):
    """Only the part of the guard the target itself called for is released: a
    second, larger rival stack next door still holds the source at its guard."""
    state = _board({1: (1, 10, 0), 2: (2, 12, 0), 4: (1, 20, 0)},
                   [(1, 2, 3), (2, 4, 3)], seats=2)
    assert ai.decide(state, 2) == []          # 12 - ceil(0.55 * 20) = 1 to spend
