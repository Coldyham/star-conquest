// node --test leaderboard/tests/

import assert from "node:assert/strict";
import test from "node:test";

import {
  allowance, allowanceText, attemptLines, attemptStatus, campaignMark, canAttempt, fieldCounts, fold, GRACE_MS, nodeRadius, nodeRef, nodeTitle,
  warpText,
  foldWeek, playerHue, seatings, stateFor, waitLabel, weekBest,
  earned, perDay, utcTime, weekHistory, weekQueries,
} from "../js/campaign.mjs";

// Homes 10 and 11 hang off field nodes 0 and 2; the field is a line 0 - 1 - 2.
//
//   10 - 0 - 1 - 2 - 11
const graph = {
  nodes: [
    { id: 0, kind: "field" }, { id: 1, kind: "field" }, { id: 2, kind: "field" },
    { id: 10, kind: "home" }, { id: 11, kind: "home" },
  ],
  lanes: [[0, 1], [1, 2], [10, 0], [11, 2]],
};

// Two hours apart: past every grace period, so the tests of the basic rules
// read on their own. The timing tests below post at given minutes.
const STEP = 2 * 60 * 60 * 1000;
let clock = 0;
const win = (name, node, turns, lost = 0) => ({
  node_id: node, score_id: ++clock, user_name: name, turns, lost,
  submitted_at: new Date(Date.UTC(2026, 8, 28) + clock * STEP).toISOString(),
});
const holder = (state, node) => state.holders.get(node)?.name ?? null;

test("a home goes to the first win from a player without one, and stays", () => {
  const state = fold(graph, [win("ann", 10, 40), win("bo", 10, 20), win("ann", 11, 30)]);
  assert.equal(holder(state, 10), "ann");      // bo's better score doesn't take it
  assert.equal(holder(state, 11), null);       // ann already has a home
  assert.equal(state.homes.get("ann"), 10);
});

test("a field node is taken only from next to something you hold", () => {
  const state = fold(graph, [win("ann", 10, 40), win("ann", 1, 30), win("ann", 0, 30), win("ann", 1, 30)]);
  // The first win on 1 came before ann held 0, so only the second one counts.
  assert.equal(holder(state, 0), "ann");
  assert.equal(holder(state, 1), "ann");
  assert.deepEqual(state.captures.map((c) => c.nodeId), [10, 0, 1]);
});

test("taking a held node needs a strictly better score, so a tie defends", () => {
  const scores = [
    win("ann", 10, 40), win("ann", 0, 30, 2),
    win("bo", 11, 40), win("bo", 2, 30), win("bo", 1, 30),
    win("bo", 0, 30, 2),       // a dead heat: ann keeps it
  ];
  assert.equal(holder(fold(graph, scores), 0), "ann");
  assert.equal(holder(fold(graph, [...scores, win("bo", 0, 30, 1)]), 0), "bo");
});

// ann walls bo in: bo's home 11 has one way out, node 2, held at 20 turns, 1 lost.
const walled = () => [win("ann", 10, 40), win("ann", 0, 30), win("ann", 1, 30), win("ann", 2, 20, 1), win("bo", 11, 40)];

test("an exact tie gives passage: the node stays theirs, but the matcher moves on from it", () => {
  const tied = [...walled(), win("bo", 2, 20, 1)];
  const state = fold(graph, tied);
  assert.equal(holder(state, 2), "ann");
  assert.deepEqual([...state.passage.get(2).keys()], ["bo"]);
  assert.equal(attemptStatus(graph, state, 2, "bo").why, "passage");
  assert.ok(attemptStatus(graph, state, 2, "bo").can);  // a better score there still takes it
  assert.equal(attemptStatus(graph, state, 1, "bo").why, "adjacent");
  assert.equal(holder(fold(graph, [...tied, win("bo", 1, 25)]), 1), "bo");
  // Without the tie, node 1 is out of reach but for bo's warp.
  assert.equal(holder(fold(graph, [...walled(), win("bo", 1, 25)]), 1), "ann");
  assert.equal(attemptStatus(graph, fold(graph, walled()), 1, "bo").why, "warp");
});

test("passage needs the turns and the losses both, and access to post the tie", () => {
  assert.equal(fold(graph, [...walled(), win("bo", 2, 20, 2)]).passage.has(2), false);
  assert.equal(fold(graph, [...walled(), win("bo", 2, 21, 1)]).passage.has(2), false);
  // cy has no home, so no access to node 2, and a tie there is no passage.
  assert.equal(fold(graph, [...walled(), win("cy", 2, 20, 1)]).passage.has(2), false);
});

test("the holder bettering their score ends passage, and the grace runs from then", () => {
  const raised = [...walled(), win("bo", 2, 20, 1), win("ann", 2, 19, 1)];
  const state = fold(graph, raised);
  assert.equal(state.passage.has(2), false);
  assert.equal(state.lostAt.get("bo|2"), Date.parse(raised.at(-1).submitted_at));
  // Two hours on, past the grace, a win beside it is no longer a move.
  assert.equal(holder(fold(graph, [...raised, win("bo", 1, 25)]), 1), "ann");
  // Matching the new bar gives it back.
  assert.ok(fold(graph, [...raised, win("bo", 2, 19, 1)]).passage.get(2).has("bo"));
});

test("passage goes with the holder: a new holder's score is a new bar", () => {
  const taken = fold(graph, [...walled(), win("bo", 2, 20, 1), win("bo", 2, 18)]);
  assert.equal(holder(taken, 2), "bo");
  assert.equal(taken.passage.has(2), false);
  assert.equal(taken.lostAt.has("bo|2"), false);   // bo didn't lose a way in; they took the node
});

test("a tie takes nothing, and says so in the node's lines", () => {
  const state = fold(graph, [...walled(), win("bo", 2, 20, 1)]);
  assert.deepEqual(state.captures.map((c) => c.nodeId), [10, 0, 1, 2, 11]);
  assert.equal(state.standings.find((row) => row.key === "bo").fields, 0);
  const lines = attemptLines(attemptStatus(graph, state, 2, "bo")).map((line) => line.text);
  assert.match(lines[0], /matched ann here, so you can move on from it/);
  assert.match(lines[1], /Beat 20 turns · 1 lost to take it/);
});

test("a tie that gives passage is in the week's history, with the passage it gave", () => {
  const scores = [...walled(), win("bo", 2, 20, 1), win("bo", 2, 20, 1), win("bo", 1, 25)];
  const state = fold(graph, scores);
  assert.deepEqual(state.moves.map((m) => [m.nodeId, m.taker, m.from, Boolean(m.tie)]), [
    [10, "ann", null, false], [0, "ann", null, false], [1, "ann", null, false], [2, "ann", null, false],
    [11, "bo", null, false], [2, "bo", "ann", true], [1, "bo", "ann", false],
  ]);  // posting the same tie again is no second move
  const frames = weekHistory(graph, scores);
  assert.equal(frames.length, state.moves.length);
  assert.equal(frames[4].passage.has(2), false);           // before the tie
  assert.deepEqual([...frames[5].passage.get(2).keys()], ["bo"]);
  assert.equal(frames[5].holders.get(2).name, "ann");      // the tie leaves the node ann's
  // Fortifying ends passage on the map, but the tie's frame keeps what it gave.
  const raised = [...walled(), win("bo", 2, 20, 1), win("ann", 2, 19, 1)];
  assert.ok(weekHistory(graph, raised)[5].passage.get(2).has("bo"));
  assert.equal(fold(graph, raised).passage.has(2), false);
});

test("bettering your own node fortifies it: an attacker must beat the new score", () => {
  const base = [win("ann", 10, 40), win("ann", 0, 30), win("ann", 1, 30),
    win("bo", 11, 40), win("bo", 2, 30)];
  const raised = fold(graph, [...base, win("ann", 1, 20), win("bo", 1, 25)]);
  assert.equal(holder(raised, 1), "ann");
  assert.equal(raised.holders.get(1).turns, 20);
  assert.equal(holder(fold(graph, [...base, win("bo", 1, 25)]), 1), "bo");
});

test("losing every field node leaves your home as the way back in", () => {
  const routed = [
    win("ann", 10, 40), win("ann", 0, 30),
    win("bo", 11, 40), win("bo", 2, 30), win("bo", 1, 30), win("bo", 0, 20),
  ];
  const state = fold(graph, routed);
  assert.equal(holder(state, 0), "bo");
  assert.equal(holder(state, 10), "ann");        // homes never fall
  assert.ok(canAttempt(graph, state, 0, "ann"));  // ...and it is next to node 0
  assert.equal(holder(fold(graph, [...routed, win("ann", 0, 10)]), 0), "ann");
});

test("standings rank field nodes held, then who got there first", () => {
  const state = fold(graph, [
    win("ann", 10, 40), win("bo", 11, 40), win("bo", 2, 30), win("ann", 0, 30),
  ]);
  assert.deepEqual(state.standings.map((p) => [p.name, p.fields]), [["bo", 1], ["ann", 1]]);
  const quiet = fold(graph, [win("cy", 10, 40)]);
  assert.deepEqual(quiet.standings.map((p) => [p.name, p.fields, p.home]), [["cy", 0, 10]]);
});

test("names fold case, the way the board folds them", () => {
  const state = fold(graph, [win("Ann", 10, 40), win("ann", 0, 30)]);
  assert.equal(holder(state, 0), "ann");
  assert.equal(state.standings.length, 1);
});

test("what you may attempt: an empty home once, or a node beside one you hold", () => {
  const state = fold(graph, [win("ann", 10, 40)]);
  assert.ok(canAttempt(graph, state, 0, "ann"));
  assert.equal(attemptStatus(graph, state, 1, "ann").why, "warp");   // only by warp
  assert.ok(!canAttempt(graph, state, 11, "ann"));   // already has a home
  assert.ok(canAttempt(graph, state, 11, "bo"));
  assert.ok(!canAttempt(graph, state, 0, ""));
});

// Timing: a score posted `m` minutes into the week.
const T0 = Date.UTC(2026, 8, 28);
let ids = 1000;
const at = (m, name, node, turns, lost = 0, start = "") => ({
  node_id: node, score_id: ++ids, user_name: name, turns, lost,
  submitted_at: new Date(T0 + m * 60000).toISOString(), campaign_start: start,
});
const MIN = 60000;

test("the grace is half an hour", () => {
  assert.equal(GRACE_MS, 30 * MIN);
  assert.equal(waitLabel(T0 + 12 * MIN, T0), "12 min");
  assert.equal(waitLabel(T0 + 65 * MIN, T0), "1 h 05 min");
});

test("a neighbour lost while you play still counts for half an hour", () => {
  // ann holds 0 and is playing 1; bo takes 0 from her at minute 200.
  const base = [
    at(0, "ann", 10, 40), at(70, "ann", 0, 30),
    at(1, "bo", 11, 40), at(70, "bo", 2, 30), at(140, "bo", 1, 30), at(200, "bo", 0, 20),
  ];
  const inTime = fold(graph, [...base, at(225, "ann", 1, 25)]);
  assert.equal(holder(inTime, 1), "ann");
  assert.equal(holder(fold(graph, [...base, at(230, "ann", 1, 25)]), 1), "ann");   // the edge counts
  const late = fold(graph, [...base, at(231, "ann", 1, 25)]);
  assert.equal(holder(late, 1), "bo");

  const status = attemptStatus(graph, fold(graph, base), 1, "ann", T0 + 210 * MIN);
  assert.equal(status.why, "grace");
  assert.equal(status.graceUntil, T0 + 230 * MIN);
  assert.deepEqual(status.beat, { turns: 30, lost: 0, name: "bo" });
  // The page agrees with fold on the last minute: a win posted at 230 counts,
  // and after it only ann's warp reaches the node.
  assert.equal(attemptStatus(graph, fold(graph, base), 1, "ann", T0 + 230 * MIN).why, "grace");
  assert.equal(attemptStatus(graph, fold(graph, base), 1, "ann", T0 + 231 * MIN).why, "warp");
});

test("a node you lose while you play it still counts for half an hour", () => {
  // Node 2 touches both 0 and 1, so bo can take ann's whole field from it:
  //
  //   10 - 0 - 1
  //         \ /
  //    11 -- 2
  const tri = {
    nodes: [
      { id: 0, kind: "field" }, { id: 1, kind: "field" }, { id: 2, kind: "field" },
      { id: 10, kind: "home" }, { id: 11, kind: "home" },
    ],
    lanes: [[10, 0], [0, 1], [11, 2], [2, 0], [2, 1]],
  };
  // ann holds 0 and 1 and is replaying 1 to fortify it; bo takes 0 at
  // minute 200, then 1 itself at minute 210, leaving ann nothing next to it.
  const base = [
    at(0, "ann", 10, 40), at(70, "ann", 0, 30), at(140, "ann", 1, 30),
    at(1, "bo", 11, 40), at(71, "bo", 2, 30), at(200, "bo", 0, 20), at(210, "bo", 1, 20),
  ];
  assert.equal(holder(fold(tri, base), 1), "bo");
  assert.equal(holder(fold(tri, [...base, at(240, "ann", 1, 15)]), 1), "ann");   // the edge counts
  assert.equal(holder(fold(tri, [...base, at(241, "ann", 1, 15)]), 1), "bo");

  // Losing 0 at 200 alone would have lapsed at 230; losing 1 itself runs to 240.
  const status = attemptStatus(tri, fold(tri, base), 1, "ann", T0 + 235 * MIN);
  assert.equal(status.why, "grace");
  assert.equal(status.graceUntil, T0 + 240 * MIN);
  assert.equal(attemptStatus(tri, fold(tri, base), 1, "ann", T0 + 241 * MIN).why, "warp");
});

test("the grace only covers a game started with access", () => {
  // As above: ann holds 0 and is playing 1; bo takes 0 from her at minute 200.
  const base = [
    at(0, "ann", 10, 40), at(70, "ann", 0, 30),
    at(1, "bo", 11, 40), at(70, "bo", 2, 30), at(140, "bo", 1, 30), at(200, "bo", 0, 20),
  ];
  // Stamped at Start with access, or not stamped at all: the grace holds.
  assert.equal(holder(fold(graph, [...base, at(225, "ann", 1, 25, 0, "adjacent")]), 1), "ann");
  assert.equal(holder(fold(graph, [...base, at(225, "ann", 1, 25, 0, "")]), 1), "ann");
  assert.equal(holder(fold(graph, [...base, at(225, "ann", 1, 25, 0, "something-new")]), 1), "ann");
  // Started after losing 0, inside its grace or not: no grace for that game.
  for (const start of ["grace", "late-start", "not-adjacent", "no-home"]) {
    assert.equal(holder(fold(graph, [...base, at(225, "ann", 1, 25, 0, start)]), 1), "bo", start);
  }
  // ...but a game started without access still counts with access at posting.
  const retaken = [...base, at(210, "ann", 0, 10), at(225, "ann", 1, 25, 0, "not-adjacent")];
  assert.equal(holder(fold(graph, retaken), 1), "ann");
});

test("which game is asking decides what the grace says", () => {
  const state = fold(graph, [
    at(0, "ann", 10, 40), at(70, "ann", 0, 30),
    at(1, "bo", 11, 40), at(70, "bo", 2, 30), at(140, "bo", 1, 30), at(200, "bo", 0, 20),
  ]);
  const now = T0 + 210 * MIN;
  // With ann's warp used up, so a game begun now can't be one.
  const warped = { ...state, warps: new Map([["ann", { nodeId: 2, at: T0 }]]) };
  const ask = (game) => attemptStatus(graph, warped, 1, "ann", now, game);
  assert.equal(ask().why, "grace");                         // the page: on trust
  assert.equal(ask({ start: "adjacent" }).why, "grace");   // a game begun with access
  assert.equal(ask({ start: "" }).why, "grace");
  // A game begun now with the warp unused would be her warp.
  assert.equal(attemptStatus(graph, state, 1, "ann", now, { starting: true }).why, "warp");
  const late = ask({ starting: true });                     // the menu, before Start
  assert.deepEqual(late, { can: false, why: "late-start", graceUntil: T0 + 230 * MIN,
    beat: { turns: 30, lost: 0, name: "bo" }, left: null, nextAt: null });
  assert.equal(ask({ start: "late-start" }).why, "late-start");   // the game that started then
  assert.equal(ask({ start: "grace" }).why, "late-start");
  assert.ok(!canAttempt(graph, warped, 1, "ann", now, { starting: true }));
  // Holding a neighbour is access whoever asks.
  assert.equal(attemptStatus(graph, state, 2, "bo", now, { starting: true }).why, "own");
  assert.equal(attemptStatus(graph, state, 0, "ann", now, { starting: true }).why, "adjacent");
});

test("your own field node carries your best score, the one you'd be fortifying", () => {
  const state = fold(graph, [at(0, "ann", 10, 40), at(5, "ann", 0, 30, 2), at(9, "ann", 0, 25, 1)]);
  assert.deepEqual(attemptStatus(graph, state, 0, "ann", T0 + 10 * MIN),
    { can: false, why: "own", graceUntil: null, beat: { turns: 25, lost: 1, name: "ann" }, left: null, nextAt: null });
  assert.equal(attemptStatus(graph, state, 10, "ann", T0 + 10 * MIN).beat, null);   // a home is never fortified
});

test("moves come as fast as they are posted", () => {
  const state = fold(graph, [at(0, "ann", 10, 40), at(5, "ann", 0, 30), at(6, "ann", 1, 30)]);
  assert.deepEqual(state.captures.map((c) => c.nodeId), [10, 0, 1]);
});

test("what you may attempt", () => {
  const state = fold(graph, [at(0, "ann", 10, 40)]);
  const now = T0 + 20 * MIN;
  assert.deepEqual(attemptStatus(graph, state, 0, "ann", now),
    { can: true, why: "adjacent", graceUntil: null, beat: null, left: null, nextAt: null });
  assert.equal(attemptStatus(graph, state, 10, "ann", now).why, "own-home");
  assert.equal(attemptStatus(graph, state, 11, "ann", now).why, "has-home");
  assert.equal(attemptStatus(graph, state, 11, "bo", now).why, "home-open");
  assert.equal(attemptStatus(graph, state, 0, "bo", now).why, "no-home");
  assert.equal(attemptStatus(graph, state, 1, "ann", now).why, "warp");
  assert.equal(attemptStatus(graph, { ...state, warps: new Map([["ann", {}]]) }, 1, "ann", now).why, "not-adjacent");
  assert.equal(attemptStatus(graph, state, 0, "", now).why, "no-name");
});

test("bigger maps draw bigger, and one name is one colour", () => {
  assert.ok(nodeRadius(120) > nodeRadius(40) && nodeRadius(40) > nodeRadius(12));
  assert.equal(playerHue("Ann"), playerHue("ann"));
});

test("a map's campaign badge points at its node, in its own week", () => {
  const monday = new Date(Date.UTC(2026, 8, 28));
  assert.deepEqual(campaignMark({ week_start: "2026-09-28", node_id: 15, kind: "home" }, monday), {
    current: true, label: "Campaign · Home 15", button: "Campaign page", href: "campaign.html?node=15",
  });
  assert.deepEqual(campaignMark({ week_start: "2026-09-21", node_id: 3, kind: "field" }, monday), {
    current: false, label: "Past campaign · Node 3", button: "Campaign page", href: "campaign.html?week=2026-09-21&node=3",
  });
  assert.equal(campaignMark({ week_start: "2026-09-28", node_id: 3, kind: "field", node_name: "Mädler" }, monday).label,
    "Campaign · Mädler");
});

test("a node goes by its crater name, or by its number on an older week", () => {
  assert.equal(nodeTitle({ id: 3, kind: "field", name: "Mädler" }), "Mädler");
  assert.equal(nodeTitle({ id: 15, kind: "home" }), "Home 15");
  assert.equal(nodeRef({ id: 15, kind: "home", name: "Keldysh" }), "home Keldysh");
  assert.equal(nodeRef({ id: 3, kind: "field", name: "Mädler" }), "Mädler");
  assert.equal(nodeRef({ id: 3, kind: "field" }), "node 3");
});

test("every reason reads as one line, and a grace adds its countdown", () => {
  const status = (why, more = {}) => ({ can: false, why, graceUntil: null, beat: null, ...more });
  for (const why of ["no-name", "own-home", "own", "home-taken", "has-home", "not-adjacent", "no-home", "late-start"]) {
    const lines = attemptLines(status(why));
    assert.equal(lines.length, 1, why);
    assert.ok(lines[0].text, why);
    assert.equal(lines[0].tone, why === "own" || why === "own-home" ? "can" : "cannot", why);
  }
  const beat = { turns: 25, lost: 2, name: "bo" };
  assert.deepEqual(attemptLines({ can: true, why: "adjacent", graceUntil: null, beat }),
    [{ tone: "can", text: "You can make this move. Beat 25 turns · 2 lost to take it." }]);
  const now = T0;
  const lines = attemptLines({ can: true, why: "grace", graceUntil: now + 12 * MIN, beat: null },
    { now, clock: () => "10:42" });
  assert.deepEqual(lines.map((l) => l.tone), ["can", "timer"]);
  assert.match(lines[1].text, /within 12 min \(by 10:42\)/);
});

test("a week is read as its graph and its moves in fold's order", () => {
  assert.deepEqual(weekQueries("2026-09-28"), {
    graph: "campaigns?select=week_start,graph&week_start=eq.2026-09-28",
    scores: "campaign_scores?select=node_id,score_id,user_name,turns,lost,submitted_at,campaign_start" +
      "&week_start=eq.2026-09-28&order=submitted_at.asc,score_id.asc",
  });
});

test("the replay has a frame per move, each the map as it stood then", () => {
  const scores = [
    win("ann", 10, 40), win("ann", 0, 30), win("ann", 1, 30),
    win("ann", 1, 20),                      // bettering her own: a move that takes nothing
    win("bo", 11, 40), win("bo", 2, 30), win("bo", 1, 15),
  ];
  const frames = weekHistory(graph, scores);
  const final = fold(graph, scores);
  assert.deepEqual(frames.map((f) => f.move), final.moves);
  assert.deepEqual(final.moves.filter((m) => !m.fortify), final.captures);
  assert.equal(frames[2].holders.get(1).name, "ann");
  assert.ok(frames[3].move.fortify);
  assert.equal(frames[3].holders.get(1).turns, 20);
  assert.equal(frames[2].holders.has(2), false);
  assert.equal(frames.at(-1).holders.get(1).name, "bo");
  for (const [node, held] of final.holders) assert.equal(frames.at(-1).holders.get(node).key, held.key);
});

test("the territory chart counts field nodes per player, in the order asked", () => {
  const scores = [win("ann", 10, 40), win("ann", 0, 30), win("ann", 1, 30),
    win("Bo", 11, 40), win("bo", 2, 30), win("bo", 1, 25)];
  const frames = weekHistory(graph, scores);
  const bands = fieldCounts(graph, frames, ["bo"]);
  assert.deepEqual(bands.map((b) => b.key), ["bo", "ann"]);
  assert.deepEqual(bands[0].counts, [0, 0, 0, 0, 1, 2]);   // homes don't count
  assert.deepEqual(bands[1].counts, [0, 1, 2, 2, 2, 1]);
  assert.equal(bands[0].name, "bo");                       // the latest spelling
});

test("a full campaign opens another on the same graph, seated by home claim", () => {
  const scores = [
    win("ann", 10, 40), win("bo", 11, 40),       // campaign 0 is full
    win("cy", 10, 30),                           // opens campaign 1
    win("ann", 11, 20),                          // ann has a home: nothing
    win("di", 10, 35),                           // 10 is taken in campaign 1
    win("di", 11, 35),
    win("ed", 10, 50),                           // campaign 1 full: opens campaign 2
  ];
  const { seat, count } = seatings(graph, scores);
  assert.deepEqual(Object.fromEntries(seat), { ann: 0, bo: 0, cy: 1, di: 1, ed: 2 });
  assert.equal(count, 3);
  const week = foldWeek(graph, scores);
  assert.equal(week.campaigns.length, 3);
  assert.equal(holder(week.campaigns[1], 10), "cy");
  assert.equal(holder(week.campaigns[1], 11), "di");
  assert.equal(week.open, 2);
});

test("a campaign folds only its own players, so a record elsewhere takes nothing", () => {
  const scores = [
    win("ann", 10, 40), win("bo", 11, 40), win("ann", 0, 30),
    win("cy", 10, 30), win("cy", 0, 10),
  ];
  const week = foldWeek(graph, scores);
  assert.equal(holder(week.campaigns[0], 0), "ann");   // cy's better score is in campaign 1
  assert.equal(holder(week.campaigns[1], 0), "cy");
  assert.deepEqual(week.campaigns[0].standings.map((r) => r.name), ["ann", "bo"]);
  assert.deepEqual(week.campaigns[1].standings.map((r) => r.name), ["cy"]);
});

test("a home won before you were seated never counts in your campaign", () => {
  // di's win on 10 was refused (taken in campaign 0); di is seated on 11.
  const scores = [win("ann", 10, 40), win("di", 10, 30), win("di", 11, 30)];
  const week = foldWeek(graph, scores);
  assert.equal(week.seat.get("di"), 0);
  assert.equal(holder(week.campaigns[0], 10), "ann");
  assert.equal(week.campaigns[0].homes.get("di"), 11);
});

test("one campaign folds exactly as fold does", () => {
  const scores = [...walled(), win("bo", 2, 20, 1), win("bo", 1, 10)];
  const week = foldWeek(graph, scores);
  assert.equal(week.campaigns.length, 1);
  assert.deepEqual(week.campaigns[0], fold(graph, scores));
  assert.deepEqual(foldWeek(graph, []).campaigns, [fold(graph, [])]);
});

test("someone unseated is asked about the campaign a home win would seat them in", () => {
  const scores = [win("ann", 10, 40), win("bo", 11, 40)];
  const week = foldWeek(graph, scores);
  assert.equal(attemptStatus(graph, stateFor(graph, week, "cy"), 10, "cy").why, "home-open");
  assert.equal(attemptStatus(graph, stateFor(graph, week, "ann"), 10, "ann").why, "own-home");
  const seated = foldWeek(graph, [win("ann", 10, 40)]);
  assert.equal(attemptStatus(graph, stateFor(graph, seated, "ann"), 11, "ann").why, "has-home");
  assert.equal(attemptStatus(graph, stateFor(graph, seated, "cy"), 10, "cy").why, "home-taken");
});

test("the week's best is the best score on each map, whoever posted it", () => {
  const scores = [
    win("ann", 10, 40), win("ann", 0, 30), win("ann", 1, 30),
    win("zed", 1, 20),               // no home anywhere: still counts here
    win("ann", 1, 20),               // a tie: zed keeps it
    win("bo", 2, 25),
  ];
  const best = weekBest(graph, scores);
  assert.equal(best.holders.get(1).name, "zed");
  assert.deepEqual(best.standings.map((r) => [r.name, r.nodes]), [["ann", 2], ["zed", 1], ["bo", 1]]);
  assert.deepEqual(foldWeek(graph, scores).best, best);
});

test("the week's best moves a node from one player to another", () => {
  const best = weekBest(graph, [win("ann", 0, 30), win("bo", 0, 20), win("ann", 0, 25)]);
  assert.equal(best.holders.get(0).name, "bo");
  assert.deepEqual(best.standings.map((r) => [r.name, r.nodes]), [["bo", 1]]);
});

// The same line with an allowance: Monday 2026-09-28 is day 1, two moves a day.
//
//   10 - 0 - 1 - 2 - 11
const capped = { ...graph, week_start: "2026-09-28", allowance: { per_day: 2 } };
const MON = Date.UTC(2026, 8, 28);
const HOUR = 60 * 60 * 1000;
const when = (hours, name, node, turns, lost = 0) => ({
  node_id: node, score_id: ++clock, user_name: name, turns, lost,
  submitted_at: new Date(MON + hours * HOUR).toISOString(),
});

test("a week without an allowance is uncapped", () => {
  assert.equal(perDay(graph), null);
  assert.equal(earned(graph, MON), Infinity);
  assert.equal(allowance(graph, fold(graph, []), "ann", MON), null);
  assert.equal(perDay({ ...capped, week_start: undefined }), null);
});

test("each day of the week adds its moves, and unused ones carry forward", () => {
  assert.equal(earned(capped, MON + HOUR), 2);
  assert.equal(earned(capped, MON + 30 * HOUR), 4);
  assert.equal(earned(capped, MON + 6 * 24 * HOUR + HOUR), 14);
  assert.equal(earned(capped, MON + 9 * 24 * HOUR), 14);      // after the week: no more
  assert.equal(earned(capped, MON - HOUR), 2);                 // clamped to Monday
});

test("taking a field node spends a move; a home claim doesn't; a win with none left isn't a move", () => {
  const state = fold(capped, [
    when(1, "ann", 10, 40), when(2, "ann", 0, 30), when(3, "ann", 1, 30), when(4, "ann", 2, 30),
  ]);
  assert.equal(holder(state, 1), "ann");
  assert.equal(holder(state, 2), null);                        // a third move on Monday
  assert.equal(state.spent.get("ann"), 2);
  assert.deepEqual(allowance(capped, state, "ann", MON + 5 * HOUR), { left: 0, perDay: 2, nextAt: MON + 24 * HOUR });
  // Tuesday's moves arrive at midnight, and the same win then takes it.
  const later = fold(capped, [
    when(1, "ann", 10, 40), when(2, "ann", 0, 30), when(3, "ann", 1, 30), when(25, "ann", 2, 30),
  ]);
  assert.equal(holder(later, 2), "ann");
  assert.equal(allowance(capped, later, "ann", MON + 26 * HOUR).left, 1);
});

test("a latecomer has every day's moves so far waiting", () => {
  const thursday = 3 * 24 + 1;
  const state = fold(capped, [when(thursday, "bo", 11, 40), when(thursday, "bo", 2, 30),
    when(thursday, "bo", 1, 30), when(thursday, "bo", 0, 30)]);
  assert.equal(state.standings[0].fields, 3);
  assert.equal(allowance(capped, state, "bo", MON + thursday * HOUR).left, 5);
});

test("fortifying your own node spends a move; with none left it fortifies nothing", () => {
  const state = fold(capped, [when(1, "ann", 10, 40), when(2, "ann", 0, 30), when(3, "ann", 0, 20), when(4, "ann", 0, 10)]);
  assert.equal(state.holders.get(0).turns, 20);
  assert.equal(state.spent.get("ann"), 2);
  // The fortification that spent the move is in the history; the one with none left isn't.
  assert.deepEqual(state.moves.filter((m) => m.fortify).map((m) => m.turns), [20]);
});

test("a take and a fortification keep the score they beat; a claim and a tie have none", () => {
  const scores = [...walled(), win("bo", 2, 20, 1), win("bo", 1, 25), win("bo", 1, 22)];
  const state = fold(graph, scores);
  const was = (m) => [m.nodeId, m.taker, m.tie ? "tie" : m.fortify ? "fortify" : "move", m.was ?? null];
  assert.deepEqual(state.moves.slice(4).map(was), [
    [11, "bo", "move", null],
    [2, "bo", "tie", null],
    [1, "bo", "move", { turns: 30, lost: 0 }],
    [1, "bo", "fortify", { turns: 25, lost: 0 }],
  ]);
});

test("a tie and a grace move spend nothing", () => {
  // ann walls bo in at node 2; bo ties it (free) and moves on to 1.
  const tie = fold(capped, [
    when(1, "ann", 10, 40), when(2, "ann", 0, 30), when(3, "ann", 1, 30),
    when(26, "ann", 2, 20, 1), when(27, "bo", 11, 40), when(28, "bo", 2, 20, 1),
  ]);
  assert.ok(tie.passage.get(2).has("bo"));
  assert.equal(tie.spent.get("bo") ?? 0, 0);
  // ann spends all four of Monday's and Tuesday's; bo takes 2 and then 1 from
  // her, and her win on 2, through the grace alone, takes 2 back for nothing.
  const grace = fold(capped, [
    when(1, "ann", 10, 40), when(1.1, "ann", 0, 30), when(1.2, "ann", 1, 30),
    when(25, "ann", 2, 30), when(25.5, "ann", 0, 20),
    when(26, "bo", 11, 40), when(26.1, "bo", 2, 20), when(26.2, "bo", 1, 20),
    when(26.3, "ann", 2, 10),
  ]);
  assert.equal(holder(grace, 2), "ann");
  assert.equal(grace.spent.get("ann"), 4);
});

test("the node's status says when a move is spent, and when the next arrives", () => {
  const state = fold(capped, [when(1, "ann", 10, 40), when(2, "ann", 0, 30), when(3, "ann", 1, 30)]);
  const now = MON + 5 * HOUR;
  const status = attemptStatus(capped, state, 2, "ann", now);
  assert.deepEqual(status, { can: false, why: "spent", graceUntil: null, beat: null, left: 0, nextAt: MON + 24 * HOUR });
  assert.ok(!canAttempt(capped, state, 2, "ann", now));
  assert.match(attemptLines(status, { now })[0].text, /until 00:00 UTC \(in 19 h 00 min\)/);
  const own = attemptLines(attemptStatus(capped, state, 1, "ann", now), { now })[0].text;
  assert.match(own, /won't fortify it until 00:00 UTC/);
  // With moves left, the count rides along.
  const fresh = fold(capped, [when(1, "ann", 10, 40)]);
  const open = attemptStatus(capped, fresh, 0, "ann", now);
  assert.equal(open.left, 2);
  assert.equal(attemptLines(open, { now })[0].text, "You can make this move (2 moves left).");
  assert.match(attemptLines(attemptStatus(capped, fresh, 11, "bo", now), { now })[0].text, /^You can make this move\.$/);
  // Sunday has no next day.
  const sunday = MON + 6 * 24 * HOUR + HOUR;
  assert.equal(attemptStatus(capped, fresh, 0, "ann", sunday).nextAt, null);
});

test("a tie's passage stays, but a better score there waits for a move", () => {
  const now = MON + 30 * HOUR;
  // bo ties 2 (free), takes 1 and 0, and fortifies both: Tuesday's four spent.
  const spentOut = fold(capped, [
    when(1, "ann", 10, 40), when(2, "ann", 0, 30), when(3, "ann", 1, 30),
    when(26, "ann", 2, 20, 1), when(27, "bo", 11, 40), when(28, "bo", 2, 20, 1),
    when(28.2, "bo", 1, 20), when(28.4, "bo", 0, 20), when(28.6, "bo", 1, 10), when(28.8, "bo", 0, 10)]);
  assert.equal(allowance(capped, spentOut, "bo", now).left, 0);
  const status = attemptStatus(capped, spentOut, 2, "bo", now);
  assert.equal(status.why, "passage");
  assert.equal(status.can, false);
  const lines = attemptLines(status, { now });
  assert.match(lines[0].text, /matched ann/);
  assert.match(lines[1].text, /won't take it until/);
});

test("the page's header line counts moves and names the next day's", () => {
  const now = Date.UTC(2026, 8, 29, 18, 48);
  const next = Date.UTC(2026, 8, 30);
  assert.equal(allowanceText(null), "");
  assert.equal(allowanceText({ left: 2, perDay: 4, nextAt: next }, now), "2 moves left · +4 in 5 h 12.");
  assert.equal(allowanceText({ left: 0, perDay: 4, nextAt: next }, now), "No moves left · +4 in 5 h 12.");
  assert.equal(allowanceText({ left: 1, perDay: 4, nextAt: null }, now), "1 move left, the last of the week.");
  assert.equal(allowanceText({ left: 0, perDay: 4, nextAt: null }, now), "No moves left this week.");
  assert.equal(allowanceText({ left: 2, perDay: 4, nextAt: next }, next - 34 * 60000), "2 moves left · +4 in 34 min.");
  assert.equal(utcTime(next), "00:00 UTC");
});

// A warp: a win stamped "warp" at Start, on a node out of reach.
const warp = (hours, name, node, turns, lost = 0) => ({ ...when(hours, name, node, turns, lost), campaign_start: "warp" });

test("a warp takes a node out of reach once a week, and spends a move as any take does", () => {
  // bo is walled in at node 2; a warp win on 0, two nodes away, takes it from ann.
  const walledIn = [when(1, "ann", 10, 40), when(2, "ann", 0, 30), when(3, "ann", 1, 30),
    when(25, "ann", 2, 20, 1), when(26, "bo", 11, 40)];
  const state = fold(capped, [...walledIn, warp(27, "bo", 0, 25)]);
  assert.equal(holder(state, 0), "bo");
  assert.deepEqual(state.warps.get("bo"), { nodeId: 0, at: MON + 27 * HOUR });
  assert.equal(state.spent.get("bo"), 1);
  assert.equal(state.moves.at(-1).warp, true);
  assert.equal(state.moves.at(-1).from, "ann");
  // From 0 bo now reaches 1 by the ordinary rule, and the warp stays used while bo holds 0.
  assert.equal(attemptStatus(capped, state, 1, "bo", MON + 28 * HOUR).why, "adjacent");
  assert.equal(warpText(capped, state, "bo"), "Warp used on Node 0.");
});

test("a player left with only their home gets a used warp back, and the move that did it says so", () => {
  const walledIn = [when(1, "ann", 10, 40), when(2, "ann", 0, 30), when(3, "ann", 1, 30),
    when(25, "ann", 2, 20, 1), when(26, "bo", 11, 40)];
  // ann retakes 0, bo's one field node: bo is back to their home, warp and all.
  const routed = [...walledIn, warp(27, "bo", 0, 25), when(27.5, "ann", 0, 10)];
  const state = fold(capped, routed);
  assert.equal(state.warps.has("bo"), false);
  assert.deepEqual(state.moves.at(-1).warpBack, ["bo"]);
  assert.equal(warpText(capped, state, "bo"), "Warp ready.");
  assert.equal(attemptStatus(capped, state, 1, "bo", MON + 29 * HOUR).why, "warp");   // past the grace on 0
  // ...and a second warp takes 1.
  const again = fold(capped, [...routed, warp(29, "bo", 1, 20)]);
  assert.equal(holder(again, 1), "bo");
  assert.equal(again.warps.get("bo").nodeId, 1);
});

test("passage is a way out too: the warp comes back only when it ends", () => {
  // bo ties 2 for passage, then warps onto 0; ann retakes 0, but bo still has passage.
  const scores = [when(1, "ann", 10, 40), when(2, "ann", 0, 30), when(3, "ann", 1, 30),
    when(25, "ann", 2, 20, 1), when(26, "bo", 11, 40), when(26.5, "bo", 2, 20, 1),
    warp(27, "bo", 0, 25), when(27.5, "ann", 0, 10)];
  const state = fold(capped, scores);
  assert.ok(state.warps.has("bo"));
  assert.equal(state.moves.at(-1).warpBack, undefined);
  // ann fortifies 2 (Wednesday's moves): bo's passage ends, and with it bo's last way out.
  const raised = fold(capped, [...scores, when(49, "ann", 2, 19, 1)]);
  const fortify = raised.moves.at(-1);
  assert.equal(fortify.fortify, true);
  assert.deepEqual([fortify.ended, fortify.warpBack], [["bo"], ["bo"]]);
  assert.equal(raised.warps.has("bo"), false);
});

test("a fortification or take names the match it displaced", () => {
  const tied = [...walled(), win("bo", 2, 20, 1)];
  const raised = fold(graph, [...tied, win("ann", 2, 19, 1)]).moves.at(-1);
  assert.deepEqual([raised.fortify, raised.ended, raised.warpBack], [true, ["bo"], undefined]);  // bo's warp was never used
  // A take with a better score ends the matcher's passage too; the old holder isn't listed.
  const three = { nodes: [...graph.nodes, { id: 12, kind: "home" }], lanes: [...graph.lanes, [12, 2]] };
  const taken = fold(three, [...tied, win("cy", 12, 40), win("cy", 2, 18)]).moves.at(-1);
  assert.deepEqual([taken.from, taken.ended], ["ann", ["bo"]]);
  // A fortification that leaves the tie standing ends nothing.
  assert.equal(fold(graph, [...walled(), win("ann", 2, 19, 1)]).moves.at(-1).ended, undefined);
});

test("a warp win that makes no move leaves the warp unused, and records nothing", () => {
  const walledIn = [when(1, "ann", 10, 40), when(2, "ann", 0, 30), when(26, "bo", 11, 40), when(26.5, "bo", 2, 30)];
  // Short of ann's 30 turns: not a move, so the warp is still there for the next try.
  const short = fold(capped, [...walledIn, warp(27, "bo", 0, 35)]);
  assert.equal(holder(short, 0), "ann");
  assert.equal(short.warps.has("bo"), false);
  const retry = fold(capped, [...walledIn, warp(27, "bo", 0, 35), warp(28, "bo", 0, 25)]);
  assert.equal(holder(retry, 0), "bo");
  // Unstamped, a win on a node out of reach is still no move.
  assert.equal(holder(fold(capped, [...walledIn, when(27, "bo", 0, 25)]), 0), "ann");
  // With no move left (Monday's two spent on 2) the warp doesn't take, and stays unused.
  const broke = fold(capped, [when(1, "ann", 10, 40), when(2, "ann", 0, 30),
    when(3, "bo", 11, 40), when(4, "bo", 2, 30), when(5, "bo", 2, 20), warp(6, "bo", 0, 25)]);
  assert.equal(broke.spent.get("bo"), 2);
  assert.equal(holder(broke, 0), "ann");
  assert.equal(broke.warps.has("bo"), false);
});

test("a warp tie gives passage, uses the warp and spends no move", () => {
  const scores = [when(1, "ann", 10, 40), when(2, "ann", 0, 30, 2), when(26, "bo", 11, 40), warp(27, "bo", 0, 30, 2)];
  const state = fold(capped, scores);
  assert.equal(holder(state, 0), "ann");
  assert.ok(state.passage.get(0).has("bo"));
  assert.equal(state.warps.get("bo").nodeId, 0);
  assert.equal(state.spent.get("bo") ?? 0, 0);
  assert.deepEqual([state.moves.at(-1).tie, state.moves.at(-1).warp], [true, true]);
  assert.equal(attemptStatus(capped, state, 1, "bo", MON + 28 * HOUR).why, "adjacent");
});

test("a warp needs a home, and a stamped win with reach at posting is an ordinary move", () => {
  // cy has no home: a warp stamp gets cy nothing.
  assert.equal(holder(fold(capped, [when(1, "ann", 10, 40), warp(2, "cy", 1, 20)]), 1), null);
  assert.equal(attemptStatus(capped, fold(capped, []), 1, "cy", MON + HOUR).why, "no-home");
  // bo started on 1 as a warp but took 2 first: the win on 1 is ordinary, the warp unused.
  const state = fold(capped, [when(1, "bo", 11, 40), when(2, "bo", 2, 30), warp(3, "bo", 1, 30)]);
  assert.equal(holder(state, 1), "bo");
  assert.equal(state.warps.has("bo"), false);
  assert.equal(state.moves.at(-1).warp, undefined);
});

test("the status and the page word the warp, and only a warp-stamped game is told it is one", () => {
  const state = fold(capped, [when(1, "ann", 10, 40)]);
  const now = MON + 2 * HOUR;
  const status = attemptStatus(capped, state, 2, "ann", now);
  assert.deepEqual(status, { can: true, why: "warp", graceUntil: null, beat: null, left: 2, nextAt: MON + 24 * HOUR });
  assert.equal(attemptStatus(capped, state, 2, "ann", now, { start: "warp" }).why, "warp");
  assert.equal(attemptStatus(capped, state, 2, "ann", now, { start: "not-adjacent" }).why, "not-adjacent");
  assert.equal(attemptStatus(capped, state, 2, "ann", now, { start: "adjacent" }).why, "not-adjacent");
  const lines = attemptLines(status, { now });
  assert.equal(lines[0].text, "Out of your reach, but you can use your warp to take it.");
  assert.equal(lines[1].text, "You can make this move (2 moves left).");
  // With no move left, a warp waits like any other move.
  const spent = attemptStatus(capped, { ...state, spent: new Map([["ann", 2]]) }, 2, "ann", now);
  assert.deepEqual([spent.why, spent.can], ["warp", false]);
  assert.match(attemptLines(spent, { now })[0].text, /won't take it until 00:00 UTC/);
  // The header.
  assert.equal(warpText(capped, state, "ann"), "Warp ready.");
  assert.equal(warpText(capped, state, "bo"), "");
  const used = fold(capped, [when(1, "ann", 10, 40), warp(2, "ann", 2, 30)]);
  assert.equal(warpText(capped, used, "ann"), "Warp used on Node 2.");
});
