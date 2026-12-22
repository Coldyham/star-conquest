"""The AI strategy registry/dispatcher and per-seat params.

Pure/headless (no pygame). Guards the custom-AI seam: `ai.decide` routes each
seat to its named strategy, and per-seat `AiParams` actually change behaviour.
"""

from __future__ import annotations

import sys
from typing import Any, cast

from starconquest import ai, engine, mapgen
from starconquest.model import AiParams, Order


def test_decide_routes_to_named_strategy():
    state = mapgen.generate_random(1, num_nodes=18, num_players=3)
    sentinel = [Order(2, 0, 1, 1)]
    ai.register("dummy_test", lambda st, pid: list(sentinel))
    try:
        state.players[2].ai_strategy = "dummy_test"
        assert ai.decide(state, 2) == sentinel        # routed to the custom fn
        assert ai.decide(state, 3) == ai.compute_orders(state, 3)  # default heuristic
    finally:
        ai.STRATEGIES.pop("dummy_test", None)


def test_unknown_strategy_falls_back_to_heuristic():
    state = mapgen.generate_random(1, num_nodes=18, num_players=3)
    state.players[2].ai_strategy = "nope"
    assert ai.decide(state, 2) == ai.compute_orders(state, 2)   # no crash, falls back


def test_per_seat_params_change_behaviour():
    state = mapgen.generate_random(3, num_nodes=18, num_players=3)
    # A hoarder that reserves nearly everything issues no orders...
    state.players[2].ai_params = AiParams(reserve_fraction=0.99, reserve_floor=999)
    hoarder = ai.compute_orders(state, 2)
    # ...while an all-in seat commits its surplus.
    state.players[2].ai_params = AiParams(reserve_fraction=0.0, reserve_floor=0)
    aggressive = ai.compute_orders(state, 2)
    assert hoarder == []
    assert len(aggressive) > len(hoarder)


# --------------------------------------------------------------------------- #
# Drop-in model loading
# --------------------------------------------------------------------------- #
def test_load_models_registers_and_routes(tmp_path):
    (tmp_path / "sentinel_ai.py").write_text(
        "from starconquest.model import Order\n"
        "def decide(state, pid):\n"
        "    return [Order(pid, 0, 1, 1)]\n"
    )
    try:
        loaded = ai.load_models(tmp_path)
        assert loaded == ["sentinel_ai"]
        state = mapgen.generate_random(1, num_nodes=18, num_players=3)
        state.players[2].ai_strategy = "sentinel_ai"
        assert ai.decide(state, 2) == [Order(2, 0, 1, 1)]
    finally:
        ai.STRATEGIES.pop("sentinel_ai", None)


def test_load_models_skips_broken_and_underscore(tmp_path):
    (tmp_path / "broken.py").write_text("this is not python !!!\n")
    (tmp_path / "nodecide.py").write_text("x = 1\n")
    (tmp_path / "_private.py").write_text("def decide(s, p): return []\n")
    try:
        loaded = ai.load_models(tmp_path)
        assert loaded == []                       # nothing valid registered, no crash
        for name in ("broken", "nodecide", "_private"):
            assert name not in ai.STRATEGIES
    finally:
        for name in ("broken", "nodecide", "_private"):
            ai.STRATEGIES.pop(name, None)


def test_load_models_missing_dir_is_empty(tmp_path):
    assert ai.load_models(tmp_path / "does_not_exist") == []


def test_available_strategies_follows_ladder_order():
    ai.register("zzz_test", lambda st, pid: [])
    try:
        names = ai.available_strategies()
        ranked = [n for n in names if n in ai.LADDER_ORDER]
        unranked = [n for n in names if n not in ai.LADDER_ORDER]
        assert names == ranked + unranked                       # ranked names come first
        assert ranked == [n for n in ai.LADDER_ORDER if n in names]  # in ladder order
        assert unranked == sorted(unranked)                     # the rest are sorted
        assert "zzz_test" in unranked
    finally:
        ai.STRATEGIES.pop("zzz_test", None)


# --------------------------------------------------------------------------- #
# The bot-defined `aux` knob (menu labelling)
# --------------------------------------------------------------------------- #
def _register_aux_bot(name: str, **attrs):
    """Register a strategy whose module carries `attrs` (AUX_LABEL and friends),
    the way a real drop-in file does. Returns the module for cleanup."""
    modname = f"sc_model_{name}"
    module = type(ai)(modname)
    for key, value in attrs.items():
        setattr(module, key, value)
    fn = lambda st, pid: []
    fn.__module__ = modname
    sys.modules[modname] = module
    ai.register(name, fn)
    return modname


def _drop_aux_bot(name: str, modname: str) -> None:
    ai.STRATEGIES.pop(name, None)
    sys.modules.pop(modname, None)


def test_setup_warning_is_empty_without_a_hook():
    modname = _register_aux_bot("warn_none_test")
    try:
        assert ai.setup_warning("warn_none_test", None, [2]) == []
        assert ai.setup_warning("no_such_strategy", None, [2]) == []
    finally:
        _drop_aux_bot("warn_none_test", modname)


def test_setup_warning_passes_the_seats_and_keeps_only_real_lines():
    seen = []

    def hook(settings, seats):
        seen.append(seats)
        return ["too big", "", 7, "  "]

    modname = _register_aux_bot("warn_test", setup_warning=hook)
    try:
        assert ai.setup_warning("warn_test", "cfg", (2, 3)) == ["too big"]
        assert seen == [[2, 3]]
    finally:
        _drop_aux_bot("warn_test", modname)


def test_a_broken_setup_warning_never_blocks_a_start():
    def boom(settings, seats):
        raise RuntimeError("bug in a drop-in")

    for name, hook in (("warn_boom", boom), ("warn_junk", lambda s, q: "not a list")):
        modname = _register_aux_bot(name, setup_warning=hook)
        try:
            assert ai.setup_warning(name, None, [2]) == []
        finally:
            _drop_aux_bot(name, modname)


def test_setup_warning_tells_a_hook_who_the_people_are_only_if_it_asks():
    seen = []

    def asks(settings, seats, people=()):
        seen.append(people)
        return []

    modname = _register_aux_bot("warn_people", setup_warning=asks)
    try:
        ai.setup_warning("warn_people", None, [2], people={3, 1})
        ai.setup_warning("warn_people", None, [2])
        assert seen == [[1, 3], []]
    finally:
        _drop_aux_bot("warn_people", modname)
    # ...and a hook written before `people` existed is called exactly as before.
    modname = _register_aux_bot("warn_old", setup_warning=lambda s, q: ["old"])
    try:
        assert ai.setup_warning("warn_old", None, [2], people=[1]) == ["old"]
    finally:
        _drop_aux_bot("warn_old", modname)


def test_decide_ms_reads_the_hook_and_says_nothing_otherwise():
    modname = _register_aux_bot("cost_test", decide_ms=lambda settings, seat: 4.5 + seat)
    try:
        assert ai.decide_ms("cost_test", None, 2) == 6.5
    finally:
        _drop_aux_bot("cost_test", modname)
    assert ai.decide_ms("heuristic", None, 2) == 0.0
    assert ai.decide_ms("no_such_strategy", None, 2) == 0.0

    def boom(settings, seat):
        raise RuntimeError("bug in a drop-in")

    for i, hook in enumerate((boom, lambda s, q: "slow", lambda s, q: -3.0,
                              lambda s, q: float("nan"), lambda s, q: float("inf"))):
        modname = _register_aux_bot(f"cost_junk{i}", decide_ms=hook)
        try:
            assert ai.decide_ms(f"cost_junk{i}", None, 2) == 0.0
        finally:
            _drop_aux_bot(f"cost_junk{i}", modname)


def test_aux_spec_is_none_without_a_declaration():
    """The heuristic, an unknown name, and a bot that ignores `aux` all opt out."""
    assert ai.aux_spec("heuristic") is None
    assert ai.aux_spec("no_such_strategy") is None
    modname = _register_aux_bot("aux_silent_test")
    try:
        assert ai.aux_spec("aux_silent_test") is None
    finally:
        _drop_aux_bot("aux_silent_test", modname)


def test_aux_spec_reads_label_range_and_int():
    modname = _register_aux_bot(
        "aux_bot_test", AUX_LABEL="  Search depth  ", AUX_RANGE=(0, 4, 1), AUX_INT=True
    )
    try:
        assert ai.aux_spec("aux_bot_test") == ("Search depth", 0.0, 4.0, 1.0, True)
    finally:
        _drop_aux_bot("aux_bot_test", modname)


def test_aux_names_name_each_stop_of_an_integer_knob():
    modname = _register_aux_bot("aux_named_test", AUX_LABEL="Oracle", AUX_RANGE=(0, 2, 1),
                                AUX_INT=True, AUX_NAMES=("Off", " Predict ", "Search"))
    try:
        assert ai.aux_names("aux_named_test") == ("Off", "Predict", "Search")
        assert ai.aux_stop_name("aux_named_test", 0) == "Off"
        assert ai.aux_stop_name("aux_named_test", 1.0) == "Predict"
        assert ai.aux_stop_name("aux_named_test", 9) == "Search"     # clamped, as the slider is
    finally:
        _drop_aux_bot("aux_named_test", modname)


def test_aux_names_are_ignored_unless_they_fit_the_slider():
    """A bad tuple costs the bot its names and nothing else: the number shows."""
    good = {"AUX_LABEL": "Oracle", "AUX_RANGE": (0, 2, 1), "AUX_INT": True}
    for extra in ({"AUX_NAMES": ("Off", "On")},                    # one short
                  {"AUX_NAMES": ("Off", "", "Search")},             # a blank stop
                  {"AUX_NAMES": "OffPredictSearch"},                # not a sequence
                  {"AUX_NAMES": ("a", "b", "c"), "AUX_INT": False},  # a float knob
                  {"AUX_NAMES": ("a", "b", "c"), "AUX_RANGE": (0, 1, 0.5)}):
        modname = _register_aux_bot("aux_badnames_test", **{**good, **extra})
        try:
            assert ai.aux_names("aux_badnames_test") is None, extra
            assert ai.aux_stop_name("aux_badnames_test", 1) is None
        finally:
            _drop_aux_bot("aux_badnames_test", modname)
    assert ai.aux_names("heuristic") is None


def test_aux_spec_defaults_and_tolerates_junk():
    """A hand-written model must only ever cost itself the slider's range."""
    modname = _register_aux_bot("aux_plain_test", AUX_LABEL="Aggression")
    try:
        assert ai.aux_spec("aux_plain_test") == ("Aggression", *ai.AUX_RANGE_DEFAULT, False)
    finally:
        _drop_aux_bot("aux_plain_test", modname)

    for junk in ("wide", (1,), (2.0, 1.0, 0.5), (0.0, 1.0, 0.0), None, 7):
        modname = _register_aux_bot("aux_junk_test", AUX_LABEL="X", AUX_RANGE=junk)
        try:
            assert ai.aux_spec("aux_junk_test") == ("X", *ai.AUX_RANGE_DEFAULT, False)
        finally:
            _drop_aux_bot("aux_junk_test", modname)

    for bad_label in ("", "   ", 3, None):
        modname = _register_aux_bot("aux_badlabel_test", AUX_LABEL=bad_label)
        try:
            assert ai.aux_spec("aux_badlabel_test") is None
        finally:
            _drop_aux_bot("aux_badlabel_test", modname)


# --------------------------------------------------------------------------- #
# Cross-model: margins are floored at the swing they were tuned at
#
# Every bot in models/ now prices fights from `combat.edge_attacking`/
# `edge_defending`, which read `config.COMBAT_JITTER` live. That is a correctness
# fix, but it exposed a trap: a *gentler* jitter than the one a bot's pads were
# fitted at thins every margin below its tuning, and claudebot — which has no
# tuned absolutes to catch it — measured 8% against its own hardcoded self at
# zero jitter. A bot therefore passes its own `TUNED_SWING` as a floor, unless it
# measured better without (`_PRICES_THE_LIVE_JITTER`). This asserts the floor by
# its effect rather than by poking private helpers.
# --------------------------------------------------------------------------- #
def _decisions(state, pid, fn):
    """One seat's plan, as a comparable signature, leaving `state.rng` untouched."""
    saved = state.rng.getstate()
    try:
        return sorted((o.owner_id, o.source_id, o.dest_id, o.ships) for o in fn(state, pid))
    finally:
        state.rng.setstate(saved)


# Always a Search, which plays fights out at the real jitter, so its plan follows
# the jitter by design (as knower's does at aux 2; knower is checked at Predict).
_ROLLS_OUT_FIGHTS = {"council"}
# Unfloored on purpose: actuary's ledger projects what the others' pads cover, and
# it wins more pricing the real jitter (docs/design/bots.md, "The floor at low
# jitter, re-measured").
_PRICES_THE_LIVE_JITTER = {"actuary"}


def test_a_gentler_jitter_never_thins_a_tuned_margin():
    """At jitter below its tuning every floored bot must plan exactly as it does at 0.10.

    Decisions are compared on identical boards rather than across whole games,
    since the jitter legitimately changes how the fights themselves resolve.
    """
    from starconquest import config, engine

    names = ai.load_models()
    assert names, "no models to check"
    before = config.COMBAT_JITTER
    try:
        for name in names:
            if name in _ROLLS_OUT_FIGHTS | _PRICES_THE_LIVE_JITTER:
                continue
            fn = ai.STRATEGIES[name]
            state = mapgen.generate(4, "random", 24, 3)
            for p in state.players.values():
                p.is_human = False
                if not p.is_neutral:
                    p.ai_strategy = name
            for _ in range(15):
                if state.winner is not None:
                    break
                for pid in (1, 2, 3):
                    config.COMBAT_JITTER = 0.10
                    tuned = _decisions(state, pid, fn)
                    for gentler in (0.0, 0.05):
                        config.COMBAT_JITTER = gentler
                        assert _decisions(state, pid, fn) == tuned, (
                            f"{name} planned differently at jitter {gentler}")
                config.COMBAT_JITTER = 0.10
                engine.end_turn(state, decide=ai.decide)
    finally:
        config.COMBAT_JITTER = before


def test_a_wilder_jitter_does_still_widen_the_ask():
    """The floor must not become a cap — past its tuning a bot demands more."""
    from starconquest import config

    ai.load_models()
    before = config.COMBAT_JITTER
    try:
        state = mapgen.generate(4, "random", 24, 3)
        for p in state.players.values():
            p.is_human = False
        moved = 0
        for name in ("thinker", "marshal", "claudebot"):
            if name not in ai.STRATEGIES:
                continue
            fn = ai.STRATEGIES[name]
            for p in state.players.values():
                if not p.is_neutral:
                    p.ai_strategy = name
            config.COMBAT_JITTER = 0.10
            tuned = _decisions(state, 1, fn)
            config.COMBAT_JITTER = 0.45
            if _decisions(state, 1, fn) != tuned:
                moved += 1
        assert moved, "no bot reacted to a jitter well past its tuning"
    finally:
        config.COMBAT_JITTER = before


# --------------------------------------------------------------------------- #
# Legacy names: a bot folded into a family as one of its stops
# --------------------------------------------------------------------------- #
def test_a_legacy_name_is_its_family_at_its_stop():
    """`ai.LEGACY` is the one place a stored name becomes a family and stop."""
    assert ai.canonical("council", 1.0) == ("knower", 3.0)
    assert ai.canonical("council", 0.0) == ("knower", 2.0)
    assert ai.canonical("council", 12.0) == ("knower", 3.0), "council read any 1+ as On"
    assert ai.canonical("council", cast(Any, "junk")) == ("knower", 3.0), "unreadable was On"
    assert ai.canonical("claudebot", 7.0) == ("thinker", 0.0)
    assert ai.canonical("knower", 12.0) == ("knower", 12.0), "a family is itself"
    assert ai.family("council") == "knower" and ai.family("marshal") == "marshal"


def test_a_legacy_name_is_never_registered_and_plays_through_its_family():
    ai.load_models()
    for name, (family, _) in ai.LEGACY.items():
        assert name not in ai.STRATEGIES, f"{name} would shadow its fold"
        assert family in ai.STRATEGIES and ai.known(name)
        assert name not in ai.available_strategies()
    assert not ai.known("no_such_bot")


def test_a_legacy_seat_decides_as_its_family_and_keeps_its_name():
    """claudebot was thinker's Claudebot stop exactly (tools/fold_check.py), and
    the seat is shown to thinker as a seat of its own only for the call."""
    ai.load_models()
    seen = []
    real = ai.STRATEGIES["thinker"]

    def spy(state, pid):
        p = state.players[pid]
        seen.append((p.ai_strategy, p.ai_params.aux))
        return real(state, pid)

    for name, aux in (("claudebot", 1.0), ("thinker", 0.0)):
        state = mapgen.generate_random(3, num_nodes=18, num_players=2)
        state.players[2].ai_strategy, state.players[2].ai_params.aux = name, aux
        for _ in range(8):
            engine.end_turn(state, decide=ai.decide)
        if name == "claudebot":
            legacy = [(o.source_id, o.dest_id, o.ships) for o in ai.decide(state, 2)]
            ai.STRATEGIES["thinker"] = spy
            try:
                ai.decide(state, 2)
            finally:
                ai.STRATEGIES["thinker"] = real
            assert seen == [("thinker", 0.0)]
            assert (state.players[2].ai_strategy, state.players[2].ai_params.aux) == ("claudebot", 1.0)
        else:
            assert [(o.source_id, o.dest_id, o.ships) for o in ai.decide(state, 2)] == legacy


def test_a_value_past_a_new_top_stop_reads_as_the_old_top():
    """knower's old depth slider ran to 12: a carried 12 must not become Council,
    nor an actuary 12 Hunt (`AUX_OVER`)."""
    ai.load_models()
    assert ai.aux_over("knower") == 2.0 and ai.aux_over("actuary") == 2.0
    assert ai.aux_over("thinker") is None and ai.aux_over("marshal") is None
    assert ai.aux_reads_as("knower", 12.0) == 2.0 and ai.aux_reads_as("knower", 3.0) == 3.0
    assert ai.aux_stop_name("actuary", 12.0) == "Learning"
    assert ai.aux_stop_name("actuary", 3.0) == "Hunt"
    assert ai.aux_stop_name("thinker", 12.0) == "Thinker"
    assert ai.aux_stop_name("claudebot", 1.0) == "Claudebot"
