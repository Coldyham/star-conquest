// node --test leaderboard/tests/

import assert from "node:assert/strict";
import test from "node:test";

import {
  cleanQuery, familyQueries, filtersFromParams, isFiltered, listQuery, pickRandom, RANDOM_POOL,
  randomPoolQuery, searchClause, SORTS, urlFor, viewKind,
} from "../js/listing.mjs";

const parse = (qs) => filtersFromParams(new URLSearchParams(qs));

test("the default view is the plain index, and round-trips to itself", () => {
  const filters = parse("");
  assert.equal(urlFor(filters), "index.html");
  assert.equal(isFiltered(filters), false);
});

test("every filter round-trips through the URL", () => {
  const qs = "bot=marshal&group=config&q=blitz&sort=maps&dir=asc&players=3&mode=symmetric&fog=on" +
    "&contested=1&botlead=1&unplayed=1&campaign=1&improve=1";
  assert.equal(urlFor(parse(qs)), `index.html?${qs}`);
});

test("unknown values are dropped rather than sent to the database", () => {
  const filters = parse("players=9&mode=hex&fog=maybe&sort=bogus&dir=up&contested=yes");
  assert.equal(urlFor(filters), "index.html");
});

test("a sort that belongs to the other view falls back to recent", () => {
  assert.equal(parse("sort=new").sort, "new");
  assert.equal(parse("group=config&sort=new").sort, "recent");
  // A config filter forces the per-game view, so its sorts apply.
  assert.equal(parse("group=config&config=abc&sort=new").sort, "new");
});

test("a sort or the grouping alone is not a filter", () => {
  assert.equal(isFiltered(parse("sort=scores&dir=asc&group=config")), false);
  assert.equal(isFiltered(parse("fog=off")), true);
});

test("the per-map filters become server-side conditions", () => {
  const { kind, query } = listQuery(parse("contested=1&botlead=1&fog=off&players=4&mode=random"));
  assert.equal(kind, "game");
  assert.match(query, /^game_summary\?select=[^&]*&score_count=gt\.0/);
  for (const part of ["&contenders=gte.2", "&bot_leads=is.true", "&fog=is.false", "&players=eq.4", "&mode=eq.random"]) {
    assert.ok(query.includes(part), part);
  }
  assert.ok(query.endsWith("&order=last_activity.desc.nullslast,game_key"));
});

test("the grouped view keeps the filters a config has and drops the per-map ones", () => {
  const { kind, query } = listQuery(parse("group=config&contested=1&botlead=1&unplayed=1&fog=on&sort=maps"),
    { me: 7 });
  assert.equal(kind, "config");
  assert.ok(query.startsWith("config_summary?select=*"));
  assert.ok(query.includes("&fog=is.true"));
  for (const absent of ["contenders", "bot_leads", "scores", "score_count=gt"]) {
    assert.ok(!query.includes(absent), absent);
  }
  assert.ok(query.endsWith("&order=game_count.desc.nullslast,last_activity.desc.nullslast,config_key"));
});

test("unplayed is an anti-join on the player's scores, with no cap, and inert without a player", () => {
  const { query } = listQuery(parse("unplayed=1"), { me: 7 });
  assert.match(query, /^game_summary\?select=[^&]*,unplayed:scores\(\)&score_count=gt\.0/);
  assert.ok(query.includes("&unplayed.user_id=eq.7&unplayed=is.null"));
  // A name with no score yet has played nothing: every map is unplayed.
  for (const me of [null, "7"]) {
    const plain = listQuery(parse("unplayed=1"), { me }).query;
    assert.ok(!plain.includes("scores") && !plain.includes("game_key="), String(me));
  }
});

test("unplayed and can improve together are two aliased embeds", () => {
  const { query } = listQuery(parse("unplayed=1&improve=1"), { me: 7 });
  assert.ok(query.includes(",unplayed:scores(),played:scores!inner()&"));
  assert.ok(query.includes("&unplayed.user_id=eq.7&unplayed=is.null"));
  assert.ok(query.includes("&played.user_id=eq.7&"));
});

test("can improve keeps the player's maps whose record isn't theirs or a bot leads", () => {
  const { query } = listQuery(parse("improve=1&q=blitz"), { me: 7 });
  assert.match(query, /^game_summary\?select=[^&]*,played:scores!inner\(\)&score_count=gt\.0/);
  assert.ok(query.includes("&played.user_id=eq.7&or=(best_user_id.neq.7,bot_leads.is.true)"));
  // The search's own or=(…) rides alongside; PostgREST ANDs the two.
  assert.equal(query.match(/&or=/g).length, 2);
  assert.equal(isFiltered(parse("improve=1")), true);
});

test("can improve matches nothing without a player, and leaves the grouped view alone", () => {
  for (const me of [null, undefined, "7", 1.5]) {
    const { query } = listQuery(parse("improve=1"), { me });
    assert.ok(query.includes("&game_key=is.null"), String(me));
    assert.ok(!query.includes("scores"), String(me));
  }
  const grouped = listQuery(parse("group=config&improve=1"), { me: 7 }).query;
  for (const absent of ["scores", "best_user_id", "game_key"]) assert.ok(!grouped.includes(absent), absent);
});

test("every order ends on the view's own key, so paging never repeats a row", () => {
  for (const dir of ["", "&dir=asc", "&dir=desc"]) {
    for (const { value } of SORTS.game) {
      assert.ok(listQuery(parse(`sort=${value}${dir}`)).query.endsWith(",game_key"), value);
    }
    for (const { value } of SORTS.config) {
      assert.ok(listQuery(parse(`group=config&sort=${value}${dir}`)).query.endsWith(",config_key"), value);
    }
  }
});

test("systems and best turns sort on their own columns, turns fewest first", () => {
  const order = (qs) => listQuery(parse(qs)).query.split("&order=")[1];
  assert.equal(order("sort=systems"), "nodes.desc.nullslast,last_activity.desc.nullslast,game_key");
  assert.equal(order("sort=turns"), "best_turns.asc.nullslast,last_activity.desc.nullslast,game_key");
  // The grouped view has no single best, so it sorts on the average of each map's.
  assert.equal(order("group=config&sort=turns"),
    "avg_best_turns.asc.nullslast,last_activity.desc.nullslast,config_key");
  assert.equal(order("group=config&sort=systems"),
    "nodes.desc.nullslast,last_activity.desc.nullslast,config_key");
});

test("difficulty sorts easiest first on the share of bots that lose, averaged when grouped", () => {
  const order = (qs) => listQuery(parse(qs)).query.split("&order=")[1];
  assert.equal(order("sort=difficulty"), "difficulty.asc.nullslast,last_activity.desc.nullslast,game_key");
  assert.equal(order("sort=difficulty&dir=desc"), "difficulty.desc.nullslast,last_activity.desc.nullslast,game_key");
  assert.equal(order("group=config&sort=difficulty"),
    "avg_difficulty.asc.nullslast,last_activity.desc.nullslast,config_key");
  assert.match(listQuery(parse("")).query, /select=[^&]*\bbot_wins,bot_runs,difficulty\b/);
});

test("dir flips only the sorted column, and its default stays out of the URL", () => {
  const order = (qs) => listQuery(parse(qs)).query.split("&order=")[1];
  assert.equal(order("dir=asc"), "last_activity.asc.nullslast,game_key");
  assert.equal(order("sort=turns&dir=desc"), "best_turns.desc.nullslast,last_activity.desc.nullslast,game_key");
  assert.equal(order("sort=scores&dir=asc"), "score_count.asc.nullslast,last_activity.desc.nullslast,game_key");
  // Asking for the sort's own direction is the plain link.
  assert.equal(urlFor(parse("sort=turns&dir=asc")), "index.html?sort=turns");
  assert.equal(urlFor(parse("dir=desc")), "index.html");
  assert.equal(urlFor(parse("sort=turns&dir=desc")), "index.html?sort=turns&dir=desc");
  // Switching view to one without the sort falls back to recent, the way it reads.
  assert.equal(urlFor(parse("sort=maps&dir=asc")), "index.html");
});

test("a search loses PostgREST's own syntax but keeps letters in any script", () => {
  assert.equal(cleanQuery(' "Blitz", (ladder)* '), "Blitz ladder");
  assert.equal(cleanQuery("Zoë.Ståhl"), "Zoë Ståhl");
  assert.equal(cleanQuery("x".repeat(60)).length, 40);
  assert.equal(cleanQuery("..."), "");
});

test("a search matches name, tag and leader, and a bare number the seed too", () => {
  const words = decodeURIComponent(searchClause("Blitz", "game"));
  assert.equal(words, '&or=(config_name.ilike."*Blitz*",config_tags.cs.{"blitz"},best_user_name.ilike."*Blitz*")');
  assert.ok(decodeURIComponent(searchClause("42", "game")).endsWith(",seed.eq.42)"));
  // A config has neither a leader nor a seed.
  assert.equal(decodeURIComponent(searchClause("42", "config")),
    '&or=(config_name.ilike."*42*",config_tags.cs.{"42"})');
  assert.equal(searchClause("", "game"), "");
});

test("campaign narrows to this week's nodes, and to nothing in a week with none", () => {
  const { query } = listQuery(parse("campaign=1"), { nodes: ["n1", "n2"] });
  assert.ok(decodeURIComponent(query).includes('&game_key=in.("n1","n2")'));
  assert.ok(listQuery(parse("campaign=1")).query.includes("&game_key=is.null"));
  assert.ok(!listQuery(parse("group=config&campaign=1"), { nodes: ["n1"] }).query.includes("game_key"));
  const both = listQuery(parse("campaign=1&unplayed=1"), { nodes: ["n1"], me: 7 }).query;
  assert.ok(both.includes("&game_key=in.") && both.includes("&unplayed=is.null"));
});

test("a random setup draws from the grouped view's configs, hand-drawn maps excluded", () => {
  const query = randomPoolQuery(parse("group=config&fog=on&players=2&sort=maps&dir=asc&contested=1"));
  assert.ok(query.startsWith("config_summary?select=config_key,settings_json&"));
  for (const part of ["&fog=is.true", "&players=eq.2", "&settings_json->custom_map=is.null", `&limit=${RANDOM_POOL}`]) {
    assert.ok(query.includes(part), part);
  }
  assert.ok(!query.includes("contenders"));
  // A config filter would make the pool that one config; the button ignores it.
  assert.ok(!randomPoolQuery(parse("config=abc")).includes("config_key=eq"));
});

test("a random pick is uniform over the pool and null from an empty one", () => {
  const rows = ["a", "b", "c", "d"];
  assert.equal(pickRandom(rows, () => 0), "a");
  assert.equal(pickRandom(rows, () => 0.5), "c");
  assert.equal(pickRandom(rows, () => 0.9999), "d");
  assert.equal(pickRandom([], () => 0.5), null);
});

test("by family is a third grouping, kept in the URL, and only above one config's list", () => {
  assert.equal(urlFor(parse("group=family&players=2")), "index.html?group=family&players=2");
  assert.equal(viewKind(parse("group=family")), "family");
  assert.equal(viewKind(parse("group=family&config=abc")), "game");
  assert.equal(viewKind(parse("group=nonsense")), "game");
  assert.equal(isFiltered(parse("group=family")), false);
  assert.deepEqual(SORTS.family.map((s) => s.value), ["recent"]);
});

test("by family reads every config, and the grouped view's filter only to mark matches", () => {
  assert.deepEqual(familyQueries(parse("group=family")),
    { all: "config_summary?select=*&order=config_key.asc", match: null });
  const { all, match } = familyQueries(parse("group=family&fog=on&players=2&contested=1"));
  assert.equal(all, "config_summary?select=*&order=config_key.asc");
  assert.equal(match, "config_summary?select=config_key&players=eq.2&fog=is.true" +
    "&order=last_activity.desc.nullslast,config_key");
});
