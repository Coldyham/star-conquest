"""The embargo in force (`game_embargoes`, leaderboard/schema.sql) against a real
Postgres: a map's own stored reveal date, the end of a live campaign week it
is a node of, or the end of a live day it is the daily of, whichever is latest.

Opt-in, like test_crowns_sql: set ``SC_TEST_PG``. Campaign weeks are placed
relative to the server's clock, since "live" is a question about now.
"""

from __future__ import annotations

import subprocess

import pytest

from tests.test_crowns_sql import AUTH_STUB, DSN, SCHEMA, _psql, pytestmark  # noqa: F401

DB = "sc_embargo_test"

# This week's Monday and the one before it, UTC — the campaign's own boundary.
_THIS_WEEK = "date_trunc('week', now() at time zone 'UTC')::date"
# Today, UTC — the daily's own boundary.
_TODAY = "(now() at time zone 'UTC')::date"


def _node(node_id: int, seed: int) -> str:
    return (f"jsonb_build_object('id', {node_id}, 'kind', 'field', 'settings',"
            f" '{{\"mode\":\"random\",\"players\":2,\"nodes\":18,\"seed\":{seed},"
            f"\"ship_ly_per_turn\":6.0}}'::jsonb)")


@pytest.fixture(scope="module")
def board():
    _psql(f"drop database if exists {DB}")
    _psql(f"create database {DB}")
    _psql("do $$ begin"
          " if not exists (select from pg_roles where rolname = 'anon') then create role anon; end if;"
          " if not exists (select from pg_roles where rolname = 'authenticated') then create role authenticated; end if;"
          " if not exists (select from pg_roles where rolname = 'service_role') then create role service_role; end if;"
          " end $$", DB)
    out = subprocess.run(["psql", f"{DSN} dbname={DB}", "-v", "ON_ERROR_STOP=1", "-q",
                          "-f", str(AUTH_STUB), "-f", str(SCHEMA)],
                         capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    # Seeds 1-3 are this week's nodes, 4 last week's; next week's is made, with
    # no nodes; 9 is on no campaign. The
    # game rows are browser-written (`6`, not the worker's `6.0`).
    _psql(f"""
      insert into campaigns (week_start, graph) values
        ({_THIS_WEEK}, jsonb_build_object('nodes',
           jsonb_build_array({_node(0, 1)}, {_node(1, 2)}, {_node(2, 3)}), 'lanes', '[]'::jsonb)),
        ({_THIS_WEEK} - 7, jsonb_build_object('nodes',
           jsonb_build_array({_node(0, 4)}), 'lanes', '[]'::jsonb)),
        ({_THIS_WEEK} + 7, jsonb_build_object('nodes', '[]'::jsonb, 'lanes', '[]'::jsonb));
      -- Seed 5 is today's daily, 6 yesterday's, 7 tomorrow's (already made),
      -- all boards (a row with no kind is one); 8 is today's puzzle.
      insert into dailies (day, settings, spec, probes, rules_version)
        select {_TODAY} + d, jsonb_build_object('mode', 'random', 'players', 2, 'nodes', 18,
                                               'seed', s, 'ship_ly_per_turn', 6.0),
               '{{}}'::jsonb, '[]'::jsonb, 2
        from (values (0, 5), (-1, 6), (1, 7)) v(d, s);
      insert into dailies (day, kind, settings, spec, probes, rules_version)
        values ({_TODAY}, 'puzzle', jsonb_build_object('mode', 'random', 'players', 2, 'nodes', 18,
                                                     'seed', 8, 'ship_ly_per_turn', 6.0),
                '{{}}'::jsonb, '[]'::jsonb, 2);
      -- alice has signed in and claimed her name; account b holds no name.
      insert into auth.users (id) values
        ('00000000-0000-0000-0000-00000000000a'), ('00000000-0000-0000-0000-00000000000b');
      insert into users (name, owner) values ('alice', '00000000-0000-0000-0000-00000000000a');
      insert into games (game_key, mode, players, nodes, seed, settings_json, embargo_until)
        select 'g' || s, 'random', 2, 18, s,
               jsonb_build_object('mode', 'random', 'players', 2, 'nodes', 18,
                                  'seed', s, 'ship_ly_per_turn', 6),
               e
        from (values (1, null::timestamptz), (2, now() + interval '30 days'),
                     (3, now() - interval '1 day'), (4, null), (5, null), (6, null),
                     (8, null), (9, null)) v(s, e);
      insert into scores (game_key, user_id, turns, lost, hand, raw_token, match_id)
        select 'g' || s, 1, 30, 0, 30, '', lpad(s::text, 16, '0')
        from unnest(array[1, 2, 3, 4, 5, 6, 8, 9]) s;
      insert into game_logs (match_id, game_key, turns, finished, won, hand, log)
        select lpad(s::text, 16, '0'), 'g' || s, 30, true, true, 30, 'x'
        from unnest(array[1, 2, 3, 4, 5, 6, 8, 9]) s;
    """, DB)
    yield DB
    _psql(f"drop database if exists {DB}")


def test_a_live_campaign_node_is_embargoed_until_its_week_ends(board):
    rows = _psql(f"""
      select game_key,
             case when embargo_until is null then 'none'
                  when embargo_until = ({_THIS_WEEK} + 7)::timestamp at time zone 'UTC' then 'week end'
                  when embargo_until = ({_TODAY} + 1)::timestamp at time zone 'UTC' then 'day end'
                  when embargo_until > now() then 'stored'
                  else 'lifted' end
      from game_summary order by game_key""", board)
    assert rows.splitlines() == [
        "g1|week end",   # a node with no embargo of its own
        "g2|stored",     # its own reveal is later than the week's: that one holds
        "g3|week end",   # its own reveal has passed; the week has not
        "g4|none",       # last week's campaign is over
        "g5|day end",    # today's daily, until midnight UTC
        "g6|none",       # yesterday's daily is over
        "g8|day end",    # today's puzzle, the same
        "g9|none",       # on no campaign at all
    ]


def test_only_replays_off_embargo_are_public(board):
    rows = _psql("select game_key from public_replays order by game_key", board)
    assert rows.splitlines() == ["g4", "g6", "g9"]


def _as(board: str, who: str, sql: str) -> str:
    uid = f"00000000-0000-0000-0000-00000000000{who}" if who else ""
    return _psql(f"set role authenticated; set request.jwt.claim.sub = '{uid}'; {sql}", board)


def test_a_player_may_watch_their_own_replay_under_embargo(board):
    embargoed = "0000000000000002"      # g2: its own reveal date, a month off
    got = _as(board, "a", f"select sc_my_replays(array['{embargoed}', '0000000000000009', 'ffffffffffffffff'])")
    assert f'"match_id": "{embargoed}"' in got and '"0000000000000009"' in got and "ffff" not in got
    assert _as(board, "a", f"select sc_my_replay('{embargoed}')").strip() == "x"


def test_nobody_else_watches_it(board):
    embargoed = "0000000000000002"
    assert _as(board, "b", f"select sc_my_replays(array['{embargoed}'])").strip() == "[]"
    assert _as(board, "b", f"select sc_my_replay('{embargoed}')").strip() == ""
    assert _as(board, "", f"select sc_my_replays(array['{embargoed}'])").strip() == "[]"   # signed out
    for sql in (f"select sc_my_replay('{embargoed}')", "select count(*) from match_replays"):
        out = subprocess.run(["psql", f"{DSN} dbname={board}", "-v", "ON_ERROR_STOP=1", "-qAt", "-c",
                              f"set role anon; {sql}"], capture_output=True, text=True, check=False)
        assert out.returncode != 0 and "permission denied" in out.stderr


def test_the_public_reads_a_daily_only_once_its_day_has_started(board):
    rows = _psql(f"set role anon; select day - {_TODAY}, kind from dailies order by day, kind", board)
    assert rows.splitlines() == ["-1|board", "0|board", "0|puzzle"]
    # Tomorrow's row is there for the worker, whose key bypasses row security
    # (Supabase's service_role; the owner here).
    assert _psql("select count(*) from dailies", board).strip() == "4"


def test_the_public_reads_a_campaign_week_only_once_it_has_started(board):
    rows = _psql(f"set role anon; select week_start - {_THIS_WEEK} from campaigns order by week_start", board)
    assert rows.splitlines() == ["-7", "0"]
    assert _psql("select count(*) from campaigns", board).strip() == "3"


def test_a_day_holds_one_daily_of_each_kind(board):
    rows = _psql("select game_key, kind from daily_games order by game_key", board)
    assert rows.splitlines() == ["g5|board", "g6|board", "g8|puzzle"]
    out = subprocess.run(["psql", f"{DSN} dbname={board}", "-q", "-c",
                          f"insert into dailies (day, kind, settings, spec, probes, rules_version)"
                          f" values ({_TODAY}, 'puzzle', '{{}}', '{{}}', '[]', 2)"],
                         capture_output=True, text=True, check=False)
    assert "dailies_pkey" in out.stderr
    out = subprocess.run(["psql", f"{DSN} dbname={board}", "-q", "-c",
                          f"insert into dailies (day, kind, settings, spec, probes, rules_version)"
                          f" values ({_TODAY} + 5, 'chess', '{{}}', '{{}}', '[]', 2)"],
                         capture_output=True, text=True, check=False)
    assert "dailies_kind_shape" in out.stderr
