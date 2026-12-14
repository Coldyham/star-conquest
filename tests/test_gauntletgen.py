"""Generating a gauntlet a slice at a time (`starconquest/gauntletgen.py`,
`docs/design/gauntlet-gen.md`, "Generated gauntlets")."""

from __future__ import annotations

import itertools

import pytest

from starconquest import ai, dealer, gauntlet, run
from starconquest import gauntletgen as gg

SMALL = {"stages": 2, "seed": 9, "rules": {"players": {"fix": 2}, "systems": {"range": [8, 10]}},
         "opponents": ["rusherplus", "heuristic"]}


@pytest.fixture(scope="module", autouse=True)
def _roster():
    ai.load_models()


def _finish(job: gg.Job) -> int:
    steps = 0
    while not job.done:
        job.step(0.0)        # one turn a step: the smallest slice there is
        steps += 1
    return steps


def test_a_stepped_job_plays_the_same_games_as_playing_them_whole():
    job = gg.job_from_link({**SMALL, "candidates": 2}, seed=0)
    assert job.total == len(job.cands) * len(gg.PROBES) and job.progress() == 0.0
    steps = _finish(job)
    assert steps > len(job.rows) and len(job.rows) % len(gg.PROBES) == 0
    whole = [gg.play_one(r["key"], next(c["stage"] for c in job.cands if c["key"] == r["key"]), r["bot"])
             for r in job.rows]
    strip = lambda rows: [{k: r[k] for k in ("key", "bot", "won", "turns", "lost")} for r in rows]
    assert strip(job.rows) == strip(whole)


def test_a_finished_job_is_a_gauntlet_the_game_reads():
    job = gg.job_from_link({**SMALL, "candidates": 2, "targets": True, "slack": 2, "name": "  My   run "}, seed=0)
    assert job.result() is None          # not before it is done
    _finish(job)
    data = job.result()
    g = gauntlet.Gauntlet.from_dict(data)
    assert g is not None and gauntlet.problems(g) == []
    assert g.name == "My run" and g.id == job.gid and g.id.startswith("gen-")
    assert all(s.target.lost is None for s in g.stages if s.target is not None)


def test_the_last_stage_may_be_unwon_unless_the_link_says_not():
    assert gg.job_from_link(SMALL, seed=0).unwon_last
    off = gg.job_from_link({**SMALL, "unwon_last": False}, seed=0)
    assert not off.unwon_last and off.gid != gg.job_from_link(SMALL, seed=0).gid


def test_only_a_ticked_listing_box_gives_the_run_an_author_to_send_under():
    assert gg.job_from_link(SMALL, seed=0).listing is None
    # A name alone is not consent: it rides only beside a ticked box.
    assert gg.job_from_link({**SMALL, "by_name": "Ann"}, seed=0).listing is None
    assert gg.job_from_link({**SMALL, "by_name": "Ann", "wants_listing": "yes"}, seed=0).listing is None
    asked = gg.job_from_link({**SMALL, "by_name": "  Ann   Lee " + "x" * 40, "wants_listing": True}, seed=0)
    assert asked.listing == ("Ann Lee " + "x" * 40)[:gauntlet.BY_NAME_MAX]
    assert gg.job_from_link({**SMALL, "wants_listing": True}, seed=0).listing == ""
    # Asking for a listing is not a different gauntlet.
    assert asked.gid == gg.job_from_link(SMALL, seed=0).gid


def test_the_id_follows_the_spec_and_seed():
    a = gg.job_from_link(SMALL, seed=0)
    assert a.seed == 9 and a.gid == gg.job_from_link(SMALL, seed=5).gid
    assert gg.job_from_link({**SMALL, "seed": 10}, seed=0).gid != a.gid
    unseeded = {k: v for k, v in SMALL.items() if k != "seed"}
    assert gg.job_from_link(unseeded, seed=4).seed == 4


@pytest.mark.parametrize("opts, rounds, targets, slack", [
    ({}, gg.LINK_ROUNDS, None, 0),
    ({"candidates": 99, "targets": "yes", "slack": -1}, gg.MAX_ROUNDS, None, 0),
    ({"candidates": True, "targets": True, "slack": 5}, gg.LINK_ROUNDS, "slowest", 5),
    ({"targets": "fastest"}, gg.LINK_ROUNDS, "fastest", 0),
])
def test_link_options_fall_back_when_unreadable(opts, rounds, targets, slack):
    job = gg.job_from_link({**SMALL, "stages": 1, **opts}, seed=0)
    assert job.rounds == rounds and (job.targets, job.slack) == (targets, slack)


def test_candidates_come_a_round_at_a_time_the_ends_first():
    spec = dealer.Spec.from_dict({**SMALL, "stages": 5})
    cands = gg.candidates(spec, 9, 2)
    assert cands == gg.candidates(spec, 9, 2)
    assert [c["round"] for c in cands] == [0] * 5 + [1] * 5
    assert [c["depth"] for c in cands[:5]] == [0.0, 1.0, 0.25, 0.75, 0.5]


def test_probes_are_bots_stops_and_tweaks():
    assert gg.probe_profile("marshal") == ("marshal", gg.AiParams())
    assert gg.probe_profile("evolved:0") == ("evolved", gg.AiParams(aux=0.0))
    bot, params = gg.probe_profile("heuristic+lean")
    assert bot == "heuristic" and (params.reserve_floor, params.reserve_fraction) == (0, 0.0)
    params.reserve_floor = 9                 # a copy: the table is never written through
    assert gg.TWEAKS["heuristic+lean"][1].reserve_floor == 0
    assert all(gg.probe_profile(p)[0] in ai.STRATEGIES for p in gg.PROBES)


def _m(key, lost, played=4, depth=0.5, timeouts=0):
    wins = [{"bot": f"b{i}", "won": True, "turns": 50 + i, "lost": i} for i in range(played - lost)]
    return {"key": key, "played": played, "wins": wins, "difficulty": lost / played, "depth": depth,
            "timeouts": timeouts, "win_turns": 50 if wins else None, "stage": {}}


def test_a_run_settles_once_its_pick_is_complete_and_stops_rising():
    rising = [_m("a", 1), _m("b", 2), _m("c", 3), _m("hard", 4, depth=1.0)]
    # Every usable level the probes can show, the last unwon: settled at once.
    assert gg.settled(rising, 4, True, 4, None)[0]
    # Short of a level: not until a round adds nothing to what the pick shows.
    flat = [_m("a", 1), _m("b", 1), _m("c", 3), _m("hard", 4, depth=1.0)]
    stop, shown = gg.settled(flat, 4, True, 4, None)
    assert not stop and gg.settled(flat + [_m("d", 3)], 4, True, 4, shown)[0]
    assert gg.settled(flat + [_m("d", 2)], 4, True, 4, shown)[0]     # a level that fills it
    # A round that adds a level short of every one goes on.
    six = [_m("a", 0, 5), _m("b", 0, 5), _m("c", 2, 5), _m("d", 4, 5), _m("hard", 5, 5, depth=1.0)]
    stop, shown = gg.settled(six, 5, True, 5, None)
    assert not stop and not gg.settled(six + [_m("e", 3, 5)], 5, True, 5, shown)[0]
    # Incomplete: a stage short, or no unwon map for the last.
    assert gg.settled(rising[:3], 4, True, 4, None) == (False, None)
    assert gg.settled(rising[:3] + [_m("d", 3)], 4, True, 4, None) == (False, None)


def test_a_job_stops_at_the_end_of_a_round_that_settles(monkeypatch):
    calls = []
    real = gg.settled
    monkeypatch.setattr(gg, "settled", lambda *a: calls.append(len(a[0])) or (True, real(*a)[1]))
    job = gg.job_from_link({**SMALL, "candidates": 3}, seed=0)
    _finish(job)
    per_round = len([c for c in job.cands if c["round"] == 0])
    assert calls == [per_round] and len(job.rows) == per_round * len(gg.PROBES)
    result = job.result()
    assert result is None or result["stages"]


def test_a_spec_that_can_never_deal_is_refused():
    with pytest.raises(ValueError, match="no opponents"):
        gg.job_from_link({"opponents": []}, seed=0)


def test_a_spec_fragment_round_trips_and_junk_is_none():
    frag = gg.spec_fragment(SMALL)
    assert frag.startswith(gg.SPEC_FRAGMENT) and gg.spec_from_fragment(frag) == SMALL
    for junk in ("", "g=abc", "gauntlet=eNo", gg.SPEC_FRAGMENT + "!!!", gg.SPEC_FRAGMENT + "WzFd"):
        assert gg.spec_from_fragment(junk) is None
    # Not a gauntlet file or a setup: the other fragment readers pass it by.
    assert gauntlet.inline_data(frag) is None and gauntlet.link_id(frag) is None


def test_nothing_won_is_no_gauntlet():
    job = gg.Job(dealer.Spec.from_dict({**SMALL, "stages": 1}), 9, rounds=1, probes=("heuristic",))
    job.queue.clear()
    job.rows = [{"key": job.cands[0]["key"], "bot": "heuristic", "won": False, "turns": 400,
                 "lost": 9, "timed_out": True}]
    assert job.done and job.result() is None


def test_the_boards_spec_link_is_a_run_the_game_reads_unchanged():
    """leaderboard/tests/fixtures/gauntlet-spec.json is a link the board's form
    built: the game decodes the same spec, keeps every rule, and deals within it."""
    import json
    from pathlib import Path

    fx = json.loads((Path(__file__).resolve().parent.parent / "leaderboard" / "tests" / "fixtures"
                     / "gauntlet-spec.json").read_text(encoding="utf-8"))
    data = gg.spec_from_fragment(fx["fragment"])
    assert data is not None and data == fx["spec"]
    spec = dealer.Spec.from_dict(data)
    assert set(spec.rules) == set(data["rules"]) and dealer.problems(spec) == []
    job = gg.job_from_link(data, seed=0)
    assert job.seed == 12 and job.targets and len(job.cands) == 3
    for c in job.cands:
        s = gg.Settings.from_dict(c["stage"])
        assert s.mode == "symmetric" and 2 <= s.players <= 3 and 13 <= s.system_count() <= 18
        assert 6 <= s.garrison_k <= 10 and s.defender_advantage == 1.1


def test_the_boards_sliders_are_the_games():
    """The generate form's sliders (gauntlet-spec.mjs's KNOB_TABS, copied into
    the fixture) are settings.py's ADV_* tables, tab for tab: the same knobs,
    labels, ends and steps, so a pin can never ask for what the dealer clamps."""
    import json
    from pathlib import Path

    from starconquest.settings import ADV_COMBAT, ADV_ECON, ADV_FOG, ADV_MAP, ADV_TRAVEL

    fx = json.loads((Path(__file__).resolve().parent.parent / "leaderboard" / "tests" / "fixtures"
                     / "gauntlet-spec.json").read_text(encoding="utf-8"))
    tabs = {t["tab"]: [k for g in t["groups"] for k in g["knobs"]] for t in fx["knobs"]}
    board = {tab: [(k["attr"], k["label"], k["lo"], k["hi"], k["step"]) for k in knobs]
             for tab, knobs in tabs.items()}
    game = {"Advanced": ADV_MAP + ADV_TRAVEL + ADV_FOG + ADV_ECON, "Combat": ADV_COMBAT}
    for tab, specs in game.items():
        assert board[tab] == [(attr, label, lo, hi, step) for _k, label, attr, lo, hi, step, _i in specs], tab
    assert {a for _t, ks in board.items() for a, *_ in ks} == set(dealer.KNOBS)
    assert {a for a, *_ in board["Advanced"]} == set(dealer.ROLLED)
    switches = {s["attr"] for t in fx["knobs"] for g in t["groups"] for s in g["switches"]}
    assert switches == {"neutral_produces", "in_lane_battles"} <= set(dealer.CHOICES)


def test_lives_ride_in_the_link_and_the_file_but_not_the_id():
    spec = {"stages": 2, "rules": {"players": {"fix": 2}, "systems": {"range": [8, 10]}},
            "opponents": ["rusherplus"]}
    plain, lived = gg.job_from_link(spec, 7), gg.job_from_link({**spec, "lives": 3}, 7)
    assert plain.lives == 1 and lived.lives == 3 and plain.gid == lived.gid
    assert gg.job_from_link({**spec, "lives": 40}, 7).lives == gauntlet.LIVES_MAX
    assert gg.job_from_link({**spec, "lives": "x"}, 7).lives == 1
    picked = [{"stage": {"players": 2, "nodes": 8, "seed": 1}, "wins": [], "played": 2}]
    assert "lives" not in gg.build("gen-x", "X", picked, None, 0)
    assert gg.build("gen-x", "X", picked, None, 0, lives=3)["lives"] == 3


# --------------------------------------------------------------------------- #
# Branching shapes
# --------------------------------------------------------------------------- #
WIDE = {"stages": 3, "seed": 4, "rules": {"players": {"fix": 2}, "systems": {"range": [8, 20]},
                                         "mode": {"in": ["random", "symmetric"]}},
        "opponents": ["rusherplus", "heuristic"]}


@pytest.mark.parametrize("shape, n, cols", [
    ("line", 4, [1, 1, 1, 1]),
    ("concertina", 7, [1, 2, 1, 2, 1, 2, 1]),
    ("concertina", 6, [1, 2, 1, 2, 1, 1]),
    ("concertina", 2, [1, 1]),
    ("cross-stitch", 6, [2, 2, 2, 2, 2, 1]),
    ("cross-stitch", 2, [2, 1]),
])
def test_each_shape_has_its_widths_and_ends_on_one_stage(shape, n, cols):
    assert gg.widths(shape, n) == cols and len(cols) == n


def test_a_line_jobs_id_is_what_it_always_was():
    assert gg.job_from_link(SMALL, seed=0).gid == "gen-aa0b009f0167"
    assert gg.job_from_link({**SMALL, "shape": "nope"}, seed=0).shape == "line"
    assert gg.job_from_link({**SMALL, "shape": "concertina"}, seed=0).gid != "gen-aa0b009f0167"


def test_a_line_deals_as_it_always_did():
    spec = dealer.Spec.from_dict(SMALL)
    assert gg.candidates(spec, 9, 2) == gg.candidates(spec, 9, 2, "line")
    assert all("axes" not in c for c in gg.candidates(spec, 9, 2))


def test_a_pairs_second_deal_differs_when_the_spec_leaves_an_axis_free():
    spec = dealer.Spec.from_dict(WIDE)
    assert dealer.free_axes(spec) == ["size", "lane length", "layout"]
    cands = gg.candidates(spec, 4, 2, "cross-stitch")
    assert cands == gg.candidates(spec, 4, 2, "cross-stitch")
    by = {}
    for c in cands:
        by.setdefault((c["round"], c["depth"]), []).append(c)
    pairs = [v for (_r, d), v in by.items() if d < 1.0]
    assert pairs and all(len(v) == 2 and gg.differ(v[0]["axes"], v[1]["axes"]) for v in pairs)


def test_free_axes_names_what_a_spec_leaves_to_differ():
    pinned = dealer.Spec.from_dict({**WIDE, "rules": {"players": {"fix": 2}, "systems": {"range": [12, 14]},
                                                       "mode": {"fix": "random"},
                                                       "lane_turns": {"range": [3, 4]}}})
    assert dealer.free_axes(pinned) == []
    assert dealer.free_axes(dealer.Spec.from_dict({"rules": {}})) == ["lane length"]


def test_differ_reads_the_axes_in_order():
    a = {"systems": 12, "lane": 4, "mode": "random"}
    assert gg.differ(a, {**a, "systems": 15}) == "size"
    assert gg.differ(a, {**a, "systems": 14, "lane": 6}) == "lane length"
    assert gg.differ(a, {**a, "lane": 5, "mode": "symmetric"}) == "layout"
    assert gg.differ(a, {**a, "systems": 14, "lane": 5}) is None


def _w(key, lost, systems=12, lane=4, mode="random", turns=50, depth=0.5):
    m = _m(key, lost, 4, depth)
    for w in m["wins"]:
        w["turns"] = turns
    return {**m, "win_turns": turns if m["wins"] else None, "axes": {"systems": systems, "lane": lane, "mode": mode}}


def test_a_wide_column_takes_a_pair_that_differs_over_a_nearer_alike_one():
    measured = [_w("easy", 0), _w("mid", 2), _w("twin", 2, turns=51), _w("other", 2, systems=20, turns=60),
                _w("hard", 3), _w("unwon", 4, depth=1.0)]
    columns, alike = gg.pick_shape(measured, [1, 2, 1, 1])
    assert [[m["key"] for m in c] for c in columns] == [["easy"], ["twin", "other"], ["hard"], ["unwon"]]
    assert alike == []
    # With nothing unlike left, the nearest stands in, and the pair is marked alike.
    columns, alike = gg.pick_shape([m for m in measured if m["key"] != "other"], [1, 2, 1, 1])
    assert [m["key"] for m in columns[1]] == ["twin", "mid"] and alike == [1]


def test_a_shape_settles_only_once_every_column_is_full_and_its_pairs_differ():
    measured = [_w("easy", 0), _w("mid", 2), _w("twin", 2, turns=51), _w("hard", 3), _w("unwon", 4, depth=1.0)]
    cols = [1, 2, 1, 1]
    stop, shown = gg.settled(measured, 4, True, 4, None, cols, free=True)
    assert not stop                                   # alike, and the spec leaves an axis free
    assert gg.settled(measured, 4, True, 4, None, cols, free=False)[0]
    fixed = measured + [_w("other", 2, systems=20, turns=60)]
    assert gg.settled(fixed, 4, True, 4, shown, cols, free=True)[0]
    assert gg.settled(measured[:2], 4, True, 4, None, cols) == (False, None)


def test_a_pairs_titles_name_how_they_differ():
    big, small = _w("a", 1, systems=20), _w("b", 1, systems=12)
    assert gg.titles([[big], [big, small], [small]]) == [
        "Stage 1", "Stage 2: more systems", "Stage 2: fewer systems", "Stage 3"]
    assert gg.titles([[_w("a", 1, lane=3), _w("b", 1, lane=6)]]) == [
        "Stage 1: shorter lanes", "Stage 1: longer lanes"]
    assert gg.titles([[_w("a", 1, mode="random"), _w("b", 1, mode="symmetric")]]) == [
        "Stage 1: scattered", "Stage 1: symmetric"]
    assert gg.titles([[_w("a", 1), _w("b", 1)]]) == ["Stage 1a", "Stage 1b"]
    assert all(len(t) <= gauntlet.TITLE_MAX for t in gg.titles([[big, small]] * 16))


@pytest.mark.parametrize("cols, start", [([1, 2, 1, 2, 1], [0]), ([2, 2, 1], [0, 1])])
def test_a_shaped_file_joins_each_column_to_the_next_and_lays_out_by_column(cols, start):
    columns, i = [], 0
    for w in cols:
        columns.append([_w(f"s{i + j}", 1, systems=12 + 10 * j) for j in range(w)])
        i += w
    for c in columns:
        for m in c:
            m["stage"] = {"players": 2, "nodes": 8, "seed": 1}
    data = gg.build_shape("gen-x", "X", columns, None, 0)
    assert data["start"] == start
    g = gauntlet.Gauntlet.from_dict(data)
    assert g is not None and gauntlet.problems(g) == [] and gauntlet.goals(g) == {len(data["stages"]) - 1}
    cells = gauntlet.layout(g)
    at = 0
    for n, w in enumerate(cols):
        assert [cells[at + j] for j in range(w)] == [(n, j) for j in range(w)]   # "a" above "b"
        at += w
    assert len(g.lanes) == sum(a * b for a, b in itertools.pairwise(cols))
    assert run.offered(g)


def test_a_shaped_job_makes_a_gauntlet_the_game_reads():
    job = gg.job_from_link({**WIDE, "stages": 2, "candidates": 1, "shape": "cross-stitch"}, seed=0)
    assert job.cols == [2, 1] and job.free
    _finish(job)
    data = job.result()
    assert data is not None
    g = gauntlet.Gauntlet.from_dict(data)
    assert g is not None and gauntlet.problems(g) == []


# --------------------------------------------------------------------------- #
# Bonus stages
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("columns, every, at", [
    (6, 0, []), (6, 1, [0, 1, 2, 3, 4]), (6, 2, [1, 3]), (6, 3, [2]), (6, 6, []), (2, 1, [0]),
])
def test_a_bonus_hangs_off_every_nth_column_but_never_the_goal(columns, every, at):
    assert gg.bonus_columns(columns, every) == at


def test_a_bonus_moves_the_id_and_the_deal_only_when_asked_for():
    assert gg.job_from_link({**SMALL, "bonus": 0}, seed=0).gid == "gen-aa0b009f0167"
    assert gg.job_from_link({**SMALL, "bonus": "x"}, seed=0).bonus == 0
    assert gg.job_from_link({**SMALL, "bonus": 99}, seed=0).bonus == gg.BONUS_MAX
    assert gg.job_from_link({**SMALL, "bonus": 1}, seed=0).gid != "gen-aa0b009f0167"
    spec = dealer.Spec.from_dict({**SMALL, "stages": 4})
    plain, more = gg.candidates(spec, 9, 2), gg.candidates(spec, 9, 2, bonus=2)
    assert plain == gg.candidates(spec, 9, 2, bonus=0)
    # Each round ends with one more deal, at the depth of the column after column 2.
    assert len(more) == len(plain) + 2
    assert [c["depth"] for c in more if c["round"] == 0][-1] == round(2 / 3, 4)


def test_a_bonus_is_about_as_hard_as_the_column_after_it():
    measured = [_w("easy", 0), _w("mid", 1), _w("mid2", 1, turns=52), _w("hard", 2), _w("hard2", 2, turns=53),
                _w("top", 3), _w("unwon", 4, depth=1.0)]
    columns, _alike = gg.pick_shape(measured, [1, 1, 1, 1])
    assert [c[0]["key"] for c in columns] == ["easy", "mid2", "top", "unwon"]
    bonuses = gg.pick_bonus(measured, columns, 1)
    assert {c: m["key"] for c, m in bonuses.items()} == {0: "mid", 1: "hard", 2: "hard2"}
    assert gg.pick_bonus(measured, columns, 0) == {}
    # Too few left to fill every bonus: settling waits for another round.
    few = [m for m in measured if m["key"] not in ("mid", "hard2")]
    assert not gg.settled(few, 4, True, 4, None, [1, 1, 1, 1], bonus=1)[0]
    assert gg.settled(measured, 4, True, 4, None, [1, 1, 1, 1], bonus=1)[0]


@pytest.mark.parametrize("cols", [[1, 1, 1], [1, 2, 1]])
def test_a_bonus_is_a_gated_dead_end_that_grants_a_life_and_is_no_goal(cols):
    columns, i = [], 0
    for w in cols:
        columns.append([_w(f"s{i + j}", 1, systems=12 + 10 * j) for j in range(w)])
        i += w
    extra = _w("bonus", 1)
    for m in [*(m for c in columns for m in c), extra]:
        m["stage"] = {"players": 2, "nodes": 8, "seed": 1}
    data = gg.build_shape("gen-x", "X", columns, None, 2, bonuses={0: extra})
    g = gauntlet.Gauntlet.from_dict(data)
    assert g is not None and gauntlet.problems(g) == []
    bonus = next(s for s in g.stages if s.title == "Stage 1 bonus")
    goal = len(data["stages"]) - 1
    assert gauntlet.goals(g) == {goal} and gauntlet.grants_life(g, bonus.id)
    assert [s.id for s in g.stages if gauntlet.grants_life(g, s.id)] == [bonus.id]
    # Gated at the source's fastest probe win plus the slack, labelled a bonus.
    assert g.lane_targets[(0, bonus.id)].turns == 52
    assert gauntlet.lane_label(g, 0, bonus.id) == gauntlet.BONUS
    # Drawn in the column after its source, below that column's stages.
    cells = gauntlet.layout(g)
    assert cells[bonus.id] == (1, cols[1])
    assert "earns a life" in bonus.briefing[-1]
    assert run.offered(g) and not run.linear(g)


def test_a_line_job_with_a_bonus_makes_a_gauntlet_the_game_reads():
    job = gg.job_from_link({**SMALL, "stages": 3, "candidates": 2, "bonus": 1}, seed=0)
    _finish(job)
    data = job.result()
    assert data is not None
    g = gauntlet.Gauntlet.from_dict(data)
    assert g is not None and gauntlet.problems(g) == [] and len(gauntlet.goals(g)) == 1
    assert sum(gauntlet.grants_life(g, s.id) for s in g.stages) == len(g.stages) - 3
