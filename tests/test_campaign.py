"""The weekly campaign generator (tools/campaign.py), offline: no database."""

from __future__ import annotations

import datetime as dt
import math
import random
from collections import deque
from typing import Any

from starconquest import config
from starconquest.settings import ROLL_FLOORS, Settings, build_state
from tools import campaign

START = dt.date(2026, 9, 28)   # a Monday


def _game(key: str, seed: int, first_seen: str = "2026-09-01T00:00:00+00:00", **changes) -> dict:
    settings = Settings.defaults()
    for attr, value in changes.items():
        setattr(settings, attr, value)
    settings.seed = seed
    return {"game_key": key, "settings_json": settings.token_dict(), "seed": seed,
            "first_seen_at": first_seen}


GAMES = [_game("a", 1), _game("b", 2, players=4, nodes=24), _game("c", 3, mode="symmetric")]


def _graph(active: int = 3, games=GAMES, seed: int = 7) -> dict:
    return campaign.build_campaign(START, games, active, random.Random(seed))


def _neighbours(graph: dict) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {n["id"]: set() for n in graph["nodes"]}
    for a, b in graph["lanes"]:
        out[a].add(b)
        out[b].add(a)
    return out


def test_week_start_is_the_monday_in_utc():
    sunday_late = dt.datetime(2026, 10, 4, 23, 59, tzinfo=dt.UTC)
    assert campaign.week_start(sunday_late) == START
    assert campaign.week_start(sunday_late + dt.timedelta(minutes=1)) == dt.date(2026, 10, 5)


def test_next_weeks_map_is_made_from_sunday():
    saturday_late = dt.datetime(2026, 10, 3, 23, 59, tzinfo=dt.UTC)
    assert campaign.weeks_to_make(saturday_late) == [START]
    next_week = dt.date(2026, 10, 5)
    sunday = saturday_late + dt.timedelta(minutes=1)
    assert campaign.weeks_to_make(sunday) == [START, next_week]
    assert campaign.weeks_to_make(sunday + dt.timedelta(hours=23, minutes=59)) == [START, next_week]
    assert campaign.weeks_to_make(dt.datetime(2026, 10, 5, 0, 17, tzinfo=dt.UTC)) == [next_week]


def test_the_map_scales_with_last_weeks_players():
    assert campaign.home_count(0) == campaign.HOMES_MIN
    assert campaign.home_count(6) == 8
    assert campaign.home_count(100) == campaign.HOMES_MAX
    assert campaign.field_count(0) == 12
    assert campaign.field_count(5) == 21
    assert campaign.field_count(100) == 36
    graph = _graph(active=5)
    kinds = [n["kind"] for n in graph["nodes"]]
    assert kinds.count("field") == 21 and kinds.count("home") == 7


def test_the_week_carries_its_allowance_of_moves_scaled_to_the_field():
    assert campaign.moves_per_day(12) == 3
    assert campaign.moves_per_day(20) == 5
    assert campaign.moves_per_day(21) == 6
    graph = _graph(active=5)
    assert graph["version"] == campaign.GRAPH_VERSION == 3
    assert graph["allowance"] == {"per_day": 6}


def test_the_graph_is_connected_and_every_home_has_two_lanes_into_the_field():
    for active, seed in ((3, 7), (5, 8), (10, 9), (12, 3)):
        graph = _graph(active=active, seed=seed)
        links = _neighbours(graph)
        seen, queue = {0}, deque([0])
        while queue:
            for nxt in links[queue.popleft()] - seen:
                seen.add(nxt)
                queue.append(nxt)
        assert seen == set(links)
        kind = {n["id"]: n["kind"] for n in graph["nodes"]}
        for node in graph["nodes"]:
            if node["kind"] == "home":
                entries = links[node["id"]]
                assert len(entries) == 2, (active, seed, node["id"])
                assert {kind[e] for e in entries} == {"field"}


def test_no_lane_crosses_another():
    """A home's second lane is drawn only where it crosses nothing, so the
    week's map stays as planar as the field mapgen drew."""
    from starconquest.geometry import segments_intersect
    for active, seed in ((3, 7), (5, 8), (10, 9), (12, 3)):
        graph = _graph(active=active, seed=seed)
        at = {n["id"]: (n["x"], n["y"]) for n in graph["nodes"]}
        lanes = graph["lanes"]
        for i, (a, b) in enumerate(lanes):
            for c, d in lanes[i + 1:]:
                if {a, b} & {c, d}:
                    continue
                assert not segments_intersect(at[a], at[b], at[c], at[d]), (active, seed, (a, b), (c, d))


def test_a_homes_two_lanes_are_equal_in_length_and_45_to_90_degrees_apart():
    for active, seed in ((3, 7), (5, 8), (10, 9), (12, 3)):
        graph = _graph(active=active, seed=seed)
        at = {n["id"]: (n["x"], n["y"]) for n in graph["nodes"]}
        links = _neighbours(graph)
        for node in graph["nodes"]:
            if node["kind"] != "home":
                continue
            home = at[node["id"]]
            a, b = (at[e] for e in sorted(links[node["id"]]))
            one, two = math.dist(home, a), math.dist(home, b)
            assert abs(one - two) <= 1.5, (active, seed, node["id"])   # positions are rounded
            cos = ((a[0] - home[0]) * (b[0] - home[0]) + (a[1] - home[1]) * (b[1] - home[1])) / one / two
            assert 44 <= math.degrees(math.acos(cos)) <= 91, (active, seed, node["id"])


def test_a_home_sits_outside_its_edge_node_and_the_rest_of_the_week_is_unchanged(monkeypatch):
    """Placing homes draws nothing from the rng: with every home left one lane
    off its edge node, as before, the same seed deals the same week but for the
    homes' places and lanes."""
    two = _graph(active=5, seed=8)

    def one_lane(pos, lanes, edges):
        return [((edge,), pos[edge]) for edge in edges]
    monkeypatch.setattr(campaign, "_place_homes", one_lane)
    one = _graph(active=5, seed=8)
    unplaced = [{k: v for k, v in n.items() if n["kind"] == "field" or k not in ("x", "y")}
                for n in one["nodes"]]
    assert unplaced == [{k: v for k, v in n.items() if n["kind"] == "field" or k not in ("x", "y")}
                        for n in two["nodes"]]
    homes = {n["id"] for n in two["nodes"] if n["kind"] == "home"}
    field_lanes = [lane for lane in two["lanes"] if not set(lane) & homes]
    assert field_lanes == [lane for lane in one["lanes"] if not set(lane) & homes]
    # Each home's first lane is still to the edge node it hung off.
    edge_of = {b: a for a, b in one["lanes"] if b in homes}
    assert all([edge_of[b], b] in two["lanes"] for b in homes)


def test_no_node_reuses_a_seed_on_the_board_or_another_node():
    graph = _graph()
    seeds = [(n["settings"].get("mode", "random"), n["settings"]["seed"]) for n in graph["nodes"]]
    assert len(seeds) == len(set(seeds))
    board = {(g["settings_json"].get("mode", "random"), g["seed"]) for g in GAMES}
    assert not board & set(seeds)


def test_every_node_builds_and_reports_its_real_system_count():
    for node in _graph()["nodes"]:
        settings = Settings.from_dict(node["settings"])
        assert settings.custom_map is None and not settings.autoplay
        assert settings.seed is not None
        assert len(build_state(settings, settings.seed).systems) == node["systems"]


def test_every_node_deals_the_default_bot_to_the_players_seat():
    """Seat 1 is the player's: a "?" node (every seat random) and a family copied
    from a setup posted with a bot watched in seat 1 both deal it the default,
    so a win played by hand keys to the node however the game was started. The
    other seats keep what they were dealt."""
    watched = Settings.defaults()
    watched.ai_strategy = ["knower", "thinker"] + watched.ai_strategy[2:]
    watched.ai[0].aux = 3.0
    games = [_game("w", 4, ai_strategy=watched.ai_strategy, ai=watched.ai)]
    plain = Settings()
    for seed in range(5):
        nodes = [n for n in _graph(games=games, seed=seed)["nodes"] if "settings" in n]
        assert any(n["mystery"] for n in nodes)
        for node in nodes:
            setup = Settings.from_dict(dict(node["settings"]))
            assert setup.ai_strategy[0] == plain.ai_strategy[0]
            assert setup.ai[0] == plain.ai[0]
            expected = ("random" if node["mystery"] else "thinker")
            assert setup.ai_strategy[1] == expected


def test_there_are_one_to_three_mystery_nodes_and_only_in_the_field():
    for seed in range(5):
        graph = _graph(seed=seed)
        mystery = [n for n in graph["nodes"] if n["mystery"]]
        assert campaign.MYSTERY_MIN <= len(mystery) <= campaign.MYSTERY_MAX
        assert all(n["kind"] == "field" for n in mystery)


def test_a_family_is_its_setup_by_value_not_as_posted():
    """The page posts ``3`` where Python writes ``3.0``, and an older token
    carries every key a newer one prunes: one family either way."""
    python = dict(SLOW_TURNS, ship_ly_per_turn=3.0, garrison_jitter=8.0)
    page = dict(SLOW_TURNS, ship_ly_per_turn=3, garrison_jitter=8)
    full = Settings.from_dict(dict(python)).to_dict()
    assert campaign.family_key(python) == campaign.family_key(page) == campaign.family_key(full)
    assert campaign.family_key(python) != campaign.family_key(dict(python, ship_ly_per_turn=2.5))


def test_a_config_whose_every_opponent_is_random_was_rolled():
    assert campaign.rolled(dict(SLOW_TURNS))
    assert not campaign.rolled(Settings.defaults().token_dict())
    one = Settings.defaults()
    one.ai_strategy[1:3] = ["random", "thinker"]
    one.players = 3
    assert not campaign.rolled(one.token_dict())


def test_a_rolled_config_is_re_dealt_only_as_a_mystery_node():
    """Cajal was a "?" dealt again as a plain node: a config with every
    opponent Random is now dealt only through a "?" slot, sometimes."""
    rolled = dict(SLOW_TURNS)
    rolled.pop("seed")
    row = {"game_key": "r", "settings_json": dict(rolled, seed=5),
           "seed": 5, "first_seen_at": "2026-09-01T00:00:00+00:00"}
    key = campaign.family_key(rolled)
    redealt = 0
    for seed in range(30):
        for node in _graph(games=GAMES + [row], seed=seed)["nodes"]:
            if campaign.family_key(node["settings"]) == key:
                assert node["mystery"] and node["kind"] == "field"
                redealt += 1
    assert redealt > 0


def test_hand_drawn_and_too_new_configs_are_never_picked():
    from starconquest.custommap import CustomMap, MapNode
    drawn = Settings.defaults()
    drawn.custom_map = CustomMap(
        nodes=[MapNode(100, 100, 3, 12, 1), MapNode(400, 100, 3, 12, 2),
               MapNode(250, 400, 4, 5, 0)],
        lanes=[(0, 1), (1, 2), (0, 2)])
    drawn.seed = 9
    hand = {"game_key": "h", "settings_json": drawn.token_dict(), "seed": 9,
            "first_seen_at": "2026-09-01T00:00:00+00:00"}
    late = _game("late", 4, first_seen="2026-09-28T00:00:01+00:00", players=5)
    pool = campaign.families([hand, late, *GAMES], START)
    assert len(pool) == 2   # a config's random and symmetric versions are one family
    assert all(not f.setup.get("custom_map") and f.setup.get("players", 3) != 5 for f in pool)


def test_a_config_past_the_standard_box_is_never_picked():
    big = _game("big", 5, nodes=120)
    edge = _game("edge", 6, nodes=config.STANDARD_MAX_NODES)
    pool = campaign.families([big, edge, *GAMES], START)
    assert [f.setup["nodes"] for f in pool].count(config.STANDARD_MAX_NODES) == 1
    assert all(f.setup["nodes"] <= config.STANDARD_MAX_NODES for f in pool)
    graph = _graph(games=[big])   # nothing left but the defaults
    assert all(n["systems"] <= config.CUSTOM_MAX_NODES for n in graph["nodes"])


def test_an_empty_board_still_makes_a_playable_week():
    graph = _graph(games=[])
    assert graph["nodes"] and all(n["systems"] > 0 for n in graph["nodes"])


def test_generation_is_deterministic_given_the_rng():
    assert _graph(seed=3) == _graph(seed=3)


def test_the_layout_ignores_whatever_knobs_a_previous_build_left_in_config():
    before = config.NODE_JITTER
    try:
        first = _graph(seed=11)
        config.NODE_JITTER = 0.1
        assert _graph(seed=11) == first
    finally:
        config.NODE_JITTER = before


def test_a_symmetric_node_rolls_how_its_sectors_meet():
    from starconquest import mapgen
    seen = set()
    for seed in range(40):
        for node in _graph(seed=seed)["nodes"]:
            setup = node["settings"]
            if setup.get("mode") == "symmetric":
                seen.add(setup.get("layout", mapgen.SYMMETRIC_LAYOUTS[0]))
    assert seen == set(mapgen.SYMMETRIC_LAYOUTS)


def test_every_layout_of_a_config_is_one_family():
    plays = [_game("a", 1), _game("r", 5, mode="symmetric", layout="ring"),
             _game("w", 6, mode="symmetric", layout="wheel")]
    [family] = campaign.families(plays, dt.date(2026, 10, 5))
    assert family.plays == {"random": 1, "symmetric": 2}


def test_a_symmetric_family_deals_every_layout():
    from starconquest import mapgen
    ring = [_game("r", 5, mode="symmetric", layout="ring")]
    seen = set()
    for seed in range(10):
        for node in _graph(games=ring, seed=seed)["nodes"]:
            if node["kind"] == "home":   # never a "?", so always that family
                seen.add(node["settings"].get("layout", mapgen.SYMMETRIC_LAYOUTS[0]))
    assert seen == set(mapgen.SYMMETRIC_LAYOUTS)



def test_cut_nodes_finds_the_chokes_of_the_field_alone():
    # 0-1-2 triangle, 2-3 bridge, 3-4 tail; 5 is a home hanging off 4.
    lanes = [(0, 1), (1, 2), (0, 2), (2, 3), (3, 4), (4, 5)]
    assert campaign.cut_nodes(5, lanes) == {2, 3}


def test_the_field_has_fewer_choke_points_than_a_game_board():
    # On a 21-node field over 200 layouts, a game board's 0.4 averaged 7.9 cut
    # nodes and the field's 0.6 averaged 4.6.
    n_field = campaign.field_count(5)
    total = sum(len(campaign.cut_nodes(n_field, _graph(active=5, seed=seed)["lanes"]))
                for seed in range(20))
    assert total / 20 < 6


def test_cut_nodes_hold_the_biggest_maps_and_never_a_mystery():
    for seed in range(20):
        graph = _graph(active=5, seed=seed, games=SIZED)
        field = [n for n in graph["nodes"] if n["kind"] == "field"]
        cuts = campaign.cut_nodes(len(field), graph["lanes"])
        plain = sorted((n["systems"] for n in field if not n["mystery"]), reverse=True)
        on_cuts = sorted((n["systems"] for n in field if n["id"] in cuts), reverse=True)
        assert on_cuts == plain[:len(cuts)]
        assert not any(n["mystery"] for n in field if n["id"] in cuts)


SIZED = [_game(f"s{n}", 200 + n, nodes=n) for n in (7, 10, 13, 18, 24, 30)]


def test_no_node_is_dealt_sight_zero():
    """Sight 0 is opt-in only: a "?" never rolls it, and a played config with it
    (an earlier week's "?", say) is never a node."""
    blind = [_game("z", 9, fog_sight=0, fog_scout=3)]
    assert campaign.families(blind, START) == []
    for seed in range(40):
        graph = _graph(games=GAMES + blind, seed=seed)
        for node in graph["nodes"]:
            assert Settings.from_dict(dict(node["settings"])).fog_sight >= ROLL_FLOORS["fog_sight"]



SLOW: dict[str, Any] = {"home_production": 7, "home_start_ships": 5, "garrison_base": 16, "garrison_k": 35, "garrison_jitter": 6}


def test_a_config_whose_home_cannot_match_the_neutrals_in_time_is_never_a_node():
    """A home making a ship every 7 turns from 5 can't match neutrals of 25-30
    for well over a hundred turns: a "?" never rolls it, and a played config
    with it is never a node."""
    slow = _game("s", 9, **SLOW)
    assert not campaign.starts_in_time(Settings.from_dict(dict(slow["settings_json"])))
    assert campaign.starts_in_time(Settings.defaults())
    assert campaign.families([slow], START) == []
    for seed in range(40):
        for node in _graph(games=GAMES + [slow], seed=seed)["nodes"]:
            assert campaign.starts_in_time(Settings.from_dict(dict(node["settings"])))


def _craters(count: int) -> dict:
    return {f"Crater{i:03d}": _crater(i) for i in range(count)}


def _crater(i: int):
    from tools.craters import Crater
    return Crater(f"Somebody {i}, astronomer.", 10.0 + i % 20, "1935")


def test_names_are_drawn_last_so_they_never_move_a_map(monkeypatch):
    """Naming draws from the rng after every map is dealt, as stars are named
    after the board: with names or without, the week's maps are the same."""
    monkeypatch.setattr(campaign, "CRATERS", {})
    bare = _graph(seed=5)
    monkeypatch.setattr(campaign, "CRATERS", _craters(200))
    named = _graph(seed=5)
    assert [{k: v for k, v in n.items() if k not in ("name", "lore")} for n in named["nodes"]] == bare["nodes"]
    names = [n["name"] for n in named["nodes"]]
    assert len(set(names)) == len(names)
    first = named["nodes"][0]
    assert first["lore"] == {"origin": _craters(200)[first["name"]].origin,
                             "diameter_km": _craters(200)[first["name"]].diameter_km, "approved": "1935"}


def test_too_few_names_leaves_every_node_unnamed(monkeypatch):
    monkeypatch.setattr(campaign, "CRATERS", _craters(3))
    assert not any("name" in n for n in _graph()["nodes"])


def test_size_bands_scale_with_the_field():
    assert campaign.band_limits(12) == [(2, 4), (2, 6), (2, 5), (1, 4)]
    assert campaign.band_limits(40) == [(6, 14), (6, 20), (6, 17), (3, 14)]
    assert [campaign.band_of(n) for n in (5, 9, 10, 19, 20, 29, 30, 40)] == [0, 0, 1, 1, 2, 2, 3, 3]


SPREAD = [_game(f"w{n}", 300 + n, nodes=n) for n in (5, 8, 12, 15, 22, 26, 32, 38)]


def _field_bands(graph: dict) -> list[int]:
    counts = [0] * len(campaign.SIZE_BANDS)
    for node in graph["nodes"]:
        if node["kind"] == "field":
            counts[campaign.band_of(node["systems"])] += 1
    return counts


def test_the_field_keeps_within_its_size_bands():
    for active in (3, 10):
        limits = campaign.band_limits(campaign.field_count(active))
        for seed in range(12):
            graph = _graph(active=active, seed=seed, games=SPREAD)
            mystery = [0] * len(campaign.SIZE_BANDS)
            for node in graph["nodes"]:
                if node["mystery"]:
                    mystery[campaign.band_of(node["systems"])] += 1
            for band, (count, (lo, hi)) in enumerate(zip(_field_bands(graph), limits)):
                assert lo <= count <= max(hi, mystery[band]), (active, seed, band, count)


def test_a_band_the_pool_lacks_owes_nothing_and_the_week_still_fills():
    small = [_game(f"t{n}", 400 + n, nodes=n) for n in (5, 7, 8)]
    for seed in range(5):
        graph = _graph(seed=seed, games=small)
        assert sum(_field_bands(graph)) == campaign.field_count(3)


# The node of the week of 2026-12-07 (b622edd7eb7f8742): its random seats dealt
# Knower at Search on 19-turn lanes.
SLOW_TURNS: dict[str, Any] = {
    "mode": "random", "seed": 20399347, "nodes": 15, "players": 5, "fog_scout": 3, "fog_sight": 2,
    "garrison_k": 35, "ai_strategy": ["heuristic", "random", "random", "random", "random"],
    "node_jitter": 0.8, "lloyd_passes": 2, "garrison_base": 19, "garrison_jitter": 8,
    "home_start_ships": 44, "ship_ly_per_turn": 1.5, "relax_min_sep_frac": 0.05,
    "extra_edge_fraction": 0.45, "max_edge_length_frac": 0.35, "ship_speed_growth_pct": 1.85}


def test_lanes_up_to_twenty_turns_with_one_short_enough_to_start_on_are_dealt():
    """The 2026-12-07 node and Cajal (2026-12-21) share a config: lanes of 8 or
    9 turns up to 19, about the longest a node should fly."""
    for seed in (SLOW_TURNS["seed"], 20648504):
        node = Settings.from_dict(dict(SLOW_TURNS, seed=seed))
        assert campaign.lane_spread(node)[2] <= campaign.MAX_LANE_TURNS
        assert campaign.starts_in_time(node) and campaign.lanes_fit(node)


def test_a_config_whose_lanes_are_too_long_is_never_a_node():
    """At 1.25 ly a turn its longest lane is 23 turns; at 1 ly no lane is
    short enough to land a capture within ``FIRST_MOVE_TURNS``."""
    plain = dict(SLOW_TURNS, ai_strategy=["heuristic"] * 5)
    for speed, starts, fits in ((1.25, True, False), (1.0, False, False)):
        node = Settings.from_dict(dict(plain, ship_ly_per_turn=speed))
        assert (campaign.starts_in_time(node), campaign.lanes_fit(node)) == (starts, fits)
        row = {"game_key": "k", "settings_json": dict(plain, ship_ly_per_turn=speed),
               "seed": 1, "first_seen_at": "2026-09-01T00:00:00+00:00"}
        assert campaign.families([row], START) == []
    for seed in range(40):
        for node in _graph(seed=seed)["nodes"]:
            assert campaign.lanes_fit(Settings.from_dict(dict(node["settings"])))


def test_a_seed_whose_bots_would_play_slowly_is_never_dealt():
    """Its random seats are judged on the seed: that one warns, and the config
    still deals on a seed whose bots don't."""
    assert not campaign.plays_quickly(Settings.from_dict(dict(SLOW_TURNS)))
    row = {"game_key": "k", "settings_json": dict(SLOW_TURNS), "seed": SLOW_TURNS["seed"],
           "first_seen_at": "2026-09-01T00:00:00+00:00"}
    assert len(campaign.families([row], START)) == 1
    for seed in range(10):
        for node in _graph(games=[row], seed=seed)["nodes"]:
            assert campaign.plays_quickly(Settings.from_dict(dict(node["settings"])))


def test_a_config_whose_chosen_bots_would_play_slowly_is_never_a_node():
    """The same bots chosen by hand (Knower at Search replaying Actuary) warn
    on any seed."""
    slow = dict(SLOW_TURNS, ai_strategy=["heuristic", "knower", "actuary", "knower", "thinker"])
    slow["ai"] = [{}, {"aux": 2.0}, {"aux": 3.0}, {"aux": 2.0}, {}]
    row = {"game_key": "k", "settings_json": slow, "seed": 1, "first_seen_at": "2026-09-01T00:00:00+00:00"}
    assert not campaign.plays_quickly(Settings.from_dict(dict(slow, seed=None)))
    assert campaign.families([row], START) == []


def test_no_mystery_node_plays_slowly():
    for seed in range(20):
        for node in _graph(seed=seed)["nodes"]:
            if node["mystery"]:
                assert campaign.plays_quickly(Settings.from_dict(dict(node["settings"])))
