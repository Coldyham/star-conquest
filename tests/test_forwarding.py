"""Forwarding rules: a system's hold, and a share of what is left per lane.

The share arithmetic is pure (`model`); the editing flow is `Ui` state, also
pygame-free; `app.auto_forward_orders` is where the two become this turn's orders.
"""

from __future__ import annotations

from starconquest import app, combat, config, model, replay
from starconquest.geometry import WorldView
from starconquest.model import Fleet, ForwardRule, GameState, Player, System
from starconquest.viewstate import CHOOSING, Ui


# --------------------------------------------------------------------------- #
# The share arithmetic
# --------------------------------------------------------------------------- #
def test_adding_lanes_splits_evenly():
    shares: dict[int, int] = {}
    for dest, want in ((7, {7: 100}), (8, {7: 50, 8: 50}), (9, {7: 34, 8: 33, 9: 33})):
        shares = model.shares_with(shares, dest)
        assert shares == want


def test_adding_a_lane_keeps_what_stays_home_and_the_others_proportions():
    assert model.shares_with({7: 50}, 8) == {7: 25, 8: 25}
    assert model.shares_with({7: 70, 8: 30}, 9) == {7: 47, 8: 20, 9: 33}


def test_a_rule_that_sends_nothing_splits_everything_when_a_lane_joins():
    assert model.shares_with({7: 0}, 8) == {7: 50, 8: 50}


def test_removing_a_lane_undoes_adding_it():
    assert model.shares_without({7: 50, 8: 50}, 8) == {7: 100}
    assert model.shares_without({7: 34, 8: 33, 9: 33}, 7) == {8: 50, 9: 50}
    assert model.shares_without({7: 47, 8: 20, 9: 33}, 9) == {7: 70, 8: 30}
    assert model.shares_without({7: 100}, 7) == {}


def test_raising_a_share_takes_from_home_first_then_the_other_lanes():
    assert model.shares_set({7: 50}, 7, 80) == {7: 80}
    assert model.shares_set({7: 50, 8: 50}, 7, 60) == {7: 60, 8: 40}
    assert model.shares_set({7: 50, 8: 25}, 7, 80) == {7: 80, 8: 20}
    assert model.shares_set({7: 40, 8: 30, 9: 30}, 7, 100) == {7: 100, 8: 0, 9: 0}


def test_lowering_a_share_gives_it_back_to_home():
    assert model.shares_set({7: 50, 8: 50}, 7, 40) == {7: 40, 8: 50}
    assert model.shares_set({7: 10}, 7, -30) == {7: 0}


def test_even_split_keeps_the_total():
    assert model.shares_even({7: 60, 8: 40}) == {7: 50, 8: 50}
    assert model.shares_even({7: 60, 8: 15}) == {7: 38, 8: 37}


def test_split_sends_shares_of_the_surplus_and_rounds_to_the_total():
    assert model.forward_split(9, {7: 50, 8: 50}, 0) == {7: 5, 8: 4}
    assert model.forward_split(12, {7: 34, 8: 33, 9: 33}, 0) == {7: 4, 8: 4, 9: 4}
    assert model.forward_split(12, {7: 50}, 0) == {7: 6}
    assert model.forward_split(-3, {7: 100}, 0) == {7: 0}


def test_an_odd_ship_alternates_rather_than_always_going_first():
    """"Keep half" now means half, every turn: a 50/50 tie goes round with the turn."""
    firsts = [model.forward_split(5, {7: 50, 8: 50}, t)[7] for t in range(4)]
    assert firsts == [3, 2, 3, 2]
    lone = [model.forward_split(1, {7: 50}, t)[7] for t in range(4)]
    assert lone == [1, 0, 1, 0]


def test_cycle_nodes_finds_loops_reachable_from_the_starts():
    assert model.cycle_nodes({1: [2], 2: [3], 3: [2]}, {1}) == {2, 3}
    assert model.cycle_nodes({1: [2, 3], 2: [], 3: [1]}, {1}) == {1, 3}
    assert model.cycle_nodes({1: [2], 2: [1]}, {3}) == set()
    assert model.cycle_nodes({1: [1]}, {1}) == {1}


# --------------------------------------------------------------------------- #
# Editing, through Ui
# --------------------------------------------------------------------------- #
def _hub() -> GameState:
    """System 0 (12 ships) with owned neighbours 1-3 and an enemy neighbour 4."""
    s = GameState.new(0)
    s.players[0] = Player(0, "Neutral", (0, 0, 0), is_neutral=True)
    s.players[1] = Player(1, "P", (0, 0, 0), is_human=True)
    s.players[2] = Player(2, "E", (0, 0, 0))
    owners = {0: 1, 1: 1, 2: 1, 3: 1, 4: 2}
    for sid, owner in owners.items():
        s.systems[sid] = System(id=sid, pos=(sid * 10.0, 0.0), owner_id=owner, ships=12 if sid == 0 else 5)
    for nbr in (1, 2, 3, 4):
        s.add_lane(0, nbr, 1.0, 1)
    s.rebuild_topology()
    return s


def _ui() -> Ui:
    return Ui(view=WorldView((0.0, 0.0, 100.0, 100.0), (0.0, 0.0, 800.0, 600.0)), human_id=1)


def _forward(state, ui, src, dest) -> None:
    """Pick ``src``, aim at ``dest`` and switch the popup to the Forward tab."""
    ui.reset_selection()
    ui.selected = src
    ui.begin_send(state, dest)
    ui.set_forward_mode(state, True)


def test_a_second_lane_makes_the_rule_a_split_and_cancel_undoes_it():
    state, ui = _hub(), _ui()
    _forward(state, ui, 0, 1)
    assert ui.auto_forward[0].shares == {1: 100} and ui.pending == []
    ui.close_send()
    _forward(state, ui, 0, 2)
    assert ui.auto_forward[0].shares == {1: 50, 2: 50}
    ui.cancel_send()
    assert ui.auto_forward[0].shares == {1: 100}


def test_trying_the_forward_tab_and_going_back_restores_the_other_lanes():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 70}, 3)
    ui.forward_set_on[0] = state.turn
    _forward(state, ui, 0, 2)
    assert ui.auto_forward[0].shares == {1: 35, 2: 35}
    ui.set_forward_mode(state, False)
    assert ui.auto_forward[0] == ForwardRule({1: 70}, 3)
    assert [(o.dest_id, o.ships) for o in ui.pending] == [(2, 12)]


def test_a_lane_added_on_a_later_turn_replaces_the_rule():
    state, ui = _hub(), _ui()
    _forward(state, ui, 0, 1)
    ui.close_send()
    _forward(state, ui, 0, 2)
    ui.step_hold(2)
    ui.close_send()
    state.turn += 1
    _forward(state, ui, 0, 3)
    assert ui.auto_forward[0] == ForwardRule({3: 100}, 0)
    ui.close_send()
    _forward(state, ui, 0, 1)  # ...and a further lane that turn splits again
    assert ui.auto_forward[0].shares == {3: 50, 1: 50}


def test_cancelling_a_replacing_lane_puts_the_old_rule_back():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 50, 2: 50}, 3)
    _forward(state, ui, 0, 3)
    assert ui.auto_forward[0] == ForwardRule({3: 100}, 0)
    ui.cancel_send()
    assert ui.auto_forward[0] == ForwardRule({1: 50, 2: 50}, 3)
    assert not ui.forwarded_this_turn(state, 0)
    _forward(state, ui, 0, 3)
    ui.set_forward_mode(state, False)  # the Send tab puts it back too
    assert ui.auto_forward[0] == ForwardRule({1: 50, 2: 50}, 3)


def test_cancelling_a_second_lane_keeps_the_replacing_first():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 100}, 0)
    _forward(state, ui, 0, 2)
    ui.begin_send(state, 3, forward=True)  # straight on to another neighbour
    assert ui.auto_forward[0].shares == {2: 50, 3: 50}
    ui.cancel_send()
    assert ui.auto_forward[0].shares == {2: 100}


def test_a_lane_takes_out_an_older_lane_the_other_way():
    state, ui = _hub(), _ui()
    ui.auto_forward[1] = ForwardRule({0: 100}, 0)
    ui.auto_forward[0] = ForwardRule({1: 50, 2: 50}, 3)  # both from an earlier turn
    _forward(state, ui, 1, 0)  # 0's lane back to 1 goes, its share to the other
    assert ui.auto_forward[0] == ForwardRule({2: 100}, 3)
    ui.close_send()
    _forward(state, ui, 2, 0)  # and a rule that was only that lane goes with it
    assert 0 not in ui.auto_forward


def test_cancelling_a_lane_puts_back_the_lane_the_other_way():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 100}, 2)
    ui.auto_forward[3] = ForwardRule({0: 100}, 0)
    _forward(state, ui, 1, 0)
    assert list(ui.auto_forward) == [3, 1]
    ui.cancel_send()
    assert list(ui.auto_forward) == [0, 3]  # in its old place, so orders keep their order
    assert ui.auto_forward[0] == ForwardRule({1: 100}, 2)
    _forward(state, ui, 1, 0)
    ui.set_forward_mode(state, False)  # the Send tab puts it back too
    assert ui.auto_forward[0] == ForwardRule({1: 100}, 2)


def test_a_lane_set_up_this_turn_keeps_its_reverse():
    state, ui = _hub(), _ui()
    _forward(state, ui, 1, 0)
    ui.close_send()
    _forward(state, ui, 0, 1)  # both ways in one turn: what the player built
    ui.close_send()
    assert ui.auto_forward[1].shares == {0: 100} and ui.auto_forward[0].shares == {1: 100}


def test_a_rule_set_up_this_turn_opens_the_popup_on_forward():
    state, ui = _hub(), _ui()
    assert not ui.opens_on_forward(state, 0)
    ui.auto_forward[0] = ForwardRule({1: 100}, 0)  # from an earlier turn
    assert not ui.opens_on_forward(state, 0)
    _forward(state, ui, 0, 2)
    ui.close_send()
    assert ui.opens_on_forward(state, 0)
    state.turn += 1
    assert not ui.opens_on_forward(state, 0)
    state.systems[0].ships = 0
    assert ui.opens_on_forward(state, 0)


def test_a_third_lane_splits_three_ways():
    state, ui = _hub(), _ui()
    for dest in (1, 2, 3):
        _forward(state, ui, 0, dest)
        ui.close_send()
    assert ui.auto_forward[0].shares == {1: 34, 2: 33, 3: 33}


def test_deleting_one_lane_of_a_reopened_split_keeps_the_rest():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 34, 2: 33, 3: 33}, 2)
    ui.edit_forward(state, 0, 2)
    assert ui.dest == 2 and ui.editing_existing
    ui.cancel_send()
    assert ui.auto_forward[0] == ForwardRule({1: 50, 3: 50}, 2)
    assert ui.mode != CHOOSING


def test_focus_moves_between_lanes_without_closing_the_popup():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 50, 2: 50})
    ui.edit_forward(state, 0, 1)
    ui.popup_pos = (300, 300)
    ui.edit_forward(state, 0, 2)            # a click on the rule's other lane
    assert ui.dest == 2 and ui.popup_pos == (300, 300)
    ui.focus_lane(1)
    ui.step_share(1)
    assert ui.auto_forward[0].shares == {1: 50 + config.FORWARD_STEP_PCT, 2: 50 - config.FORWARD_STEP_PCT}
    ui.focus_lane(4)                        # not one of its lanes: ignored
    assert ui.dest == 1


def test_even_split_and_delete_all():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 80, 2: 20}, 1)
    ui.edit_forward(state, 0, 1)
    ui.even_split()
    assert ui.auto_forward[0] == ForwardRule({1: 50, 2: 50}, 1)
    ui.delete_all_forward()
    assert 0 not in ui.auto_forward and ui.mode != CHOOSING


def test_hold_is_the_systems_and_stays_in_range():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 50, 2: 50})
    ui.edit_forward(state, 0, 2)
    ui.step_hold(3)
    assert ui.auto_forward[0].hold == 3
    ui.step_hold(-10)
    assert ui.auto_forward[0].hold == 0
    ui.step_hold(config.FORWARD_HOLD_MAX + 5)
    assert ui.auto_forward[0].hold == config.FORWARD_HOLD_MAX


def _incoming(state, ships: int, turns: int, owner: int = 2, src: int = 4) -> None:
    """An enemy fleet of ``ships`` landing on system 0 in ``turns`` turns."""
    state.fleets.append(Fleet(owner_id=owner, source_id=src, dest_id=0,
                              ships=ships, turns_total=turns, turns_remaining=turns))


def test_smart_hold_is_the_edge_against_the_heaviest_wave(monkeypatch):
    monkeypatch.setattr(config, "COMBAT_JITTER", 0.10)
    monkeypatch.setattr(config, "DEFENDER_ADVANTAGE", 1.0)
    state, ui = _hub(), _ui()
    state.systems[0].production = 0                     # nothing built: the hold stands alone
    ui.auto_forward[0] = ForwardRule({1: 100}, 0, smart=True)
    assert ui.hold_of(state, 0) == 0                    # nothing coming: hold nothing
    _incoming(state, 2, 3)
    assert ui.hold_of(state, 0) == 3                    # a retaliatory 2 is held by 3
    # several 1s: those landing on the same turn are one wave, whatever their lane
    state.fleets.clear()
    _incoming(state, 1, 2)
    _incoming(state, 1, 2, owner=3)
    _incoming(state, 1, 2, src=1)
    assert combat.heaviest_wave(state, 0, 1) == 3
    assert ui.hold_of(state, 0) == combat.hold_count(3, 0.10, 1.0) == 4
    assert ui.forward_this_turn(state, 0) == {1: 12 - 4}
    # our own fleets flying in are no threat; landing by the wave, they fight it
    _incoming(state, 2, 2, owner=1, src=1)
    assert ui.hold_of(state, 0) == 2


def test_a_smart_hold_counts_what_is_built_before_each_wave(monkeypatch):
    monkeypatch.setattr(config, "COMBAT_JITTER", 0.10)
    monkeypatch.setattr(config, "DEFENDER_ADVANTAGE", 1.0)
    state = _hub()
    sys0 = state.systems[0]
    sys0.production, sys0.prod_progress = 1, 0          # a hull a turn, the landing turn's included
    _incoming(state, 2, 3)
    assert combat.smart_hold(state, 0, 1) == 0          # three hulls built by then hold off 2
    _incoming(state, 4, 1)
    assert combat.smart_hold(state, 0, 1) == combat.hold_count(4, 0.10, 1.0) - 1


def test_a_smart_hold_counts_reinforcements_landing_by_each_wave(monkeypatch):
    monkeypatch.setattr(config, "COMBAT_JITTER", 0.10)
    monkeypatch.setattr(config, "DEFENDER_ADVANTAGE", 1.0)
    state = _hub()
    state.systems[0].production = 0
    _incoming(state, 6, 2)
    need = combat.hold_count(6, 0.10, 1.0)
    assert combat.smart_hold(state, 0, 1) == need
    _incoming(state, 3, 1, owner=1, src=1)              # lands a turn before the wave
    assert combat.smart_hold(state, 0, 1) == need - 3
    _incoming(state, 30, 3, owner=1, src=2)             # lands after it: no help
    assert combat.smart_hold(state, 0, 1) == need - 3


def test_a_reinforcement_that_may_be_fought_on_its_lane_is_not_counted(monkeypatch):
    monkeypatch.setattr(config, "COMBAT_JITTER", 0.10)
    monkeypatch.setattr(config, "DEFENDER_ADVANTAGE", 1.0)
    state = _hub()
    state.systems[0].production = 0
    _incoming(state, 6, 2)
    _incoming(state, 3, 1, owner=1, src=1)
    state.fleets.append(Fleet(owner_id=2, source_id=0, dest_id=1, ships=1,
                              turns_total=2, turns_remaining=2))  # on the same lane, outbound
    need = combat.hold_count(6, 0.10, 1.0)
    monkeypatch.setattr(config, "IN_LANE_BATTLES", False)
    assert combat.smart_hold(state, 0, 1) == need - 3
    monkeypatch.setattr(config, "IN_LANE_BATTLES", True)
    assert combat.smart_hold(state, 0, 1) == need


def test_a_smart_hold_meets_each_wave_on_what_the_last_one_left(monkeypatch):
    """Two waves a turn apart: the second meets what the first left standing,
    so holding for the heavier alone is not enough."""
    monkeypatch.setattr(config, "COMBAT_JITTER", 0.10)
    monkeypatch.setattr(config, "DEFENDER_ADVANTAGE", 1.0)
    state = _hub()
    state.systems[0].production = 0
    _incoming(state, 5, 1)
    _incoming(state, 5, 2)
    hold = combat.smart_hold(state, 0, 1)
    assert hold > combat.hold_count(5, 0.10, 1.0)
    left = combat.preview_fight(5, hold, 0.10, 1.0).best.defender_survivors
    assert left >= combat.hold_count(5, 0.10, 1.0)
    left = combat.preview_fight(5, hold - 1, 0.10, 1.0).best.defender_survivors
    assert left < combat.hold_count(5, 0.10, 1.0)


def test_hold_count_clears_every_roll_including_a_mutual_wipe():
    for jitter, adv in ((0.1, 1.0), (0.2, 1.3), (0.0, 1.0)):
        for e in range(1, 30):
            d = combat.hold_count(e, jitter, adv)
            assert combat.preview_fight(e, d, jitter, adv).best.winner == combat.DEFENDER
            assert combat.preview_fight(e, d - 1, jitter, adv).best.winner != combat.DEFENDER or d - 1 <= e
    assert combat.hold_count(0, 0.1, 1.0) == 0


def test_stepping_a_smart_hold_takes_it_back_by_hand_from_its_figure(monkeypatch):
    monkeypatch.setattr(config, "COMBAT_JITTER", 0.10)
    monkeypatch.setattr(config, "DEFENDER_ADVANTAGE", 1.0)
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 100}, 5)
    ui.edit_forward(state, 0, 1)
    _incoming(state, 2, 1)
    ui.toggle_smart_hold()
    assert ui.auto_forward[0].smart and ui.hold_of(state, 0) == 3
    ui.step_hold(1, state)
    assert ui.auto_forward[0] == ForwardRule({1: 100}, 4, smart=False)
    ui.toggle_smart_hold()
    ui.toggle_smart_hold()
    assert ui.auto_forward[0] == ForwardRule({1: 100}, 4, smart=False)


def test_a_smart_hold_survives_the_log_and_old_rules_read_as_by_hand():
    rules = {0: ForwardRule({1: 100}, 2, smart=True), 3: ForwardRule({1: 100}, 2)}
    raw = replay.rules_to_dict(rules)
    assert "smart" not in raw["3"]
    assert replay.rules_from_dict(raw) == rules


def test_clearing_dangerous_lanes_leaves_the_safe_ones():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 50, 4: 50})
    ui.auto_forward[2] = ForwardRule({0: 100})
    assert ui.rule_is_hostile(state, 0) and not ui.rule_is_hostile(state, 2)
    ui.clear_dangerous_forward(state)
    assert ui.auto_forward == {0: ForwardRule({1: 100}), 2: ForwardRule({0: 100})}
    assert ui.forward_lanes() == 2


# --------------------------------------------------------------------------- #
# What goes at the end of the turn
# --------------------------------------------------------------------------- #
def test_orders_send_each_lane_its_share_after_the_hold():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 50, 2: 50}, 3)
    orders = app.auto_forward_orders(state, ui)
    assert sorted((o.dest_id, o.ships) for o in orders) == [(1, 5), (2, 4)]
    assert ui.forward_this_turn(state, 0) == {1: 5, 2: 4}   # what the popup shows


def test_a_half_rule_sends_half_of_whatever_is_there():
    """The old Keep half stamped garrison // 2 when pressed; a share follows the
    garrison as it grows."""
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 50})
    assert [o.ships for o in app.auto_forward_orders(state, ui)] == [6]
    state.systems[0].ships = 30
    assert [o.ships for o in app.auto_forward_orders(state, ui)] == [15]


def test_manual_orders_come_out_of_the_surplus_first():
    from starconquest.model import Order

    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 100}, 2)
    ui.pending.append(Order(1, 0, 3, 4))
    assert [(o.dest_id, o.ships) for o in app.auto_forward_orders(state, ui)] == [(1, 6)]


def test_a_zero_share_lane_sends_nothing():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 0, 2: 100})
    assert [(o.dest_id, o.ships) for o in app.auto_forward_orders(state, ui)] == [(2, 12)]


def test_taking_a_split_lane_to_nothing_deletes_just_that_lane():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 50, 2: 30}, 1)
    ui.edit_forward(state, 0, 2)
    ui.set_share(0)
    assert ui.auto_forward[0] == ForwardRule({1: 50}, 1)
    assert ui.mode != CHOOSING


def test_a_lane_emptied_by_another_lanes_rise_stays_and_comes_back():
    state, ui = _hub(), _ui()
    ui.auto_forward[0] = ForwardRule({1: 50, 2: 50})
    ui.edit_forward(state, 0, 1)
    ui.set_share(100)
    assert ui.auto_forward[0].shares == {1: 100, 2: 0}
    ui.set_share(50)
    assert ui.auto_forward[0].shares == {1: 50, 2: 0}
    ui.focus_lane(2)
    ui.set_share(50)
    assert ui.auto_forward[0].shares == {1: 50, 2: 50}


def test_a_fraction_along_the_slider_sets_the_count_or_the_snapped_share():
    state, ui = _hub(), _ui()
    ui.reset_selection()
    ui.selected = 0
    ui.begin_send(state, 4)
    lo, hi, _ = ui.slider_range(state)
    ui.set_slider_fraction(state, 0.5)
    assert ui.slider_range(state)[2] == round(lo + 0.5 * (hi - lo))
    ui.set_slider_fraction(state, 7.0)      # clamped
    assert ui.slider_range(state)[2] == hi
    _forward(state, ui, 0, 1)
    ui.set_slider_fraction(state, 0.33)
    assert ui.edited_share() % config.FORWARD_SNAP_PCT == 0
