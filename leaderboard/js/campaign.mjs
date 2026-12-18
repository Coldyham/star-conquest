// The weekly campaign's rules (campaign.html): who holds which node, worked out
// by replaying the week's posted scores in the order they were posted.
//
// The week's map is stored (`campaigns.graph`, written once by
// tools/campaign.py); its state never is. `campaign_scores` hands this module
// every counted, hand-played score on one of the week's nodes, and `fold` is
// the whole game:
//
// - A *home* is claimed by the first win on it from a player with no home yet.
//   It is theirs for the week and can never be taken, which is what keeps a
//   seat open to newcomers and a way back for anyone who loses the field.
// - A *field* node is taken by a win posted while the player holds one of its
//   neighbours (their home included), or held that node or a neighbour up to
//   GRACE_MS before posting, so a node stolen while you were playing on or
//   beside it doesn't void the game. The grace only covers a game started
//   while the player still had that access: the game stamps attemptStatus's
//   answer at Start on the score (`campaign_start`), and a game started
//   without access gets none (`startedWithAccess`). An
//   unheld node falls to any such win; a held one only to a strictly better
//   result (fewer turns, then fewer lost), so a tie defends. The holder
//   bettering their own score fortifies the node.
// - A tie gives *passage*: a win that exactly matches the holder's turns and
//   lost, posted with access, leaves the node theirs but lets the matcher move
//   on from it as if they held it. A tie is always possible where a better
//   score may not be, so no score can wall a player in. The holder bettering
//   their score ends it, and that loss starts the grace like any other. A tie
//   that gives passage is a move in the week's history (`moves`), though it
//   takes nothing, and so is the holder bettering their own score.
// - A week dealt with an *allowance* (`graph.allowance.per_day`) caps the
//   moves: each UTC day of the week adds per_day, unused ones carry forward
//   within the week, and taking a field node or bettering your own score there
//   spends one. A home claim, a tie, and a win that counts only through the
//   grace spend nothing. A win posted with nothing left is not a move. A week
//   without an allowance is uncapped, as every week before it was.
// - A *warp*, once a week, takes a player with a home onto a field node they
//   can't reach. The game asks first and stamps the game "warp" at Start
//   (`WARP`); the first such win posted that makes a move (a take, which
//   spends an allowance move as any take does, or a tie that gives passage)
//   uses it. A stamped win that makes no move leaves it unused, and one posted
//   once the player can reach the node is an ordinary move. A player left with
//   only their home (no field node, no passage) gets a used warp back.
// - Anything else is still an ordinary leaderboard score. It just isn't a move.
//
// No DOM and no fetch, so tests/ and the game's endpoint
// (netlify/functions/campaign.mjs) can run it directly.

import { weekParam } from "./crowns.mjs";
import { compareScores } from "./standings.mjs";

/** How long after losing a node a win on it or beside it still counts. */
export const GRACE_MS = 30 * 60 * 1000;

/**
 * attemptStatus answers that, stamped on a score at Start, mean the game was
 * begun with no access to the node, so the grace can't carry it. Anything else
 * keeps the grace: "adjacent" and "own" were access, and a blank (no lookup:
 * an older score, the desktop build, a hand-written link) or an unknown value
 * is taken on trust. That costs nothing, since the grace still runs from the
 * moment access was lost: a forged stamp gets no more than the rule without
 * one. Starting inside a grace is not access, or a restart would carry it.
 */
const NO_ACCESS_AT_START = new Set(["grace", "late-start", "not-adjacent", "no-home", "warp"]);

/**
 * The stamp, and attemptStatus's answer, for a game started on a field node
 * the player can't reach but may warp to: once a week, onto any field node.
 */
export const WARP = "warp";

/** Was the game behind `score` started with access to its node, as far as we know? */
export const startedWithAccess = (score) => !NO_ACCESS_AT_START.has(score.campaign_start);

export const keyOf = (name) => String(name || "").trim().toLowerCase();

export const DAY_MS = 24 * 60 * 60 * 1000;

/** Moves a day of `graph`'s week adds, or null for a week dealt without an allowance. */
export function perDay(graph) {
  const rate = Number(graph.allowance?.per_day);
  const start = Date.parse(`${graph.week_start}T00:00:00Z`);
  return Number.isInteger(rate) && rate > 0 && Number.isFinite(start) ? rate : null;
}

/** Which day of `graph`'s week `at` falls on, Monday (UTC) being 1, within 1 to 7. */
function dayOf(graph, at) {
  const start = Date.parse(`${graph.week_start}T00:00:00Z`);
  return Math.max(1, Math.min(7, Math.floor((at - start) / DAY_MS) + 1));
}

/** Moves earned by `at`: per_day for each day of the week begun; Infinity uncapped. */
export function earned(graph, at) {
  const rate = perDay(graph);
  return rate === null ? Infinity : rate * dayOf(graph, at);
}

/**
 * `name`'s allowance at `now` in `state` (fold's): `{left, perDay, nextAt}`,
 * nextAt being when the next day's moves arrive (null on the week's last day),
 * or null for a week without an allowance.
 */
export function allowance(graph, state, name, now = Date.now()) {
  const rate = perDay(graph);
  if (rate === null) return null;
  const day = dayOf(graph, now);
  const left = Math.max(0, earned(graph, now) - (state.spent?.get(keyOf(name)) || 0));
  const nextAt = day < 7 ? Date.parse(`${graph.week_start}T00:00:00Z`) + day * DAY_MS : null;
  return { left, perDay: rate, nextAt };
}

/** Every node's neighbours, from the graph's lane list. */
export function neighbours(graph) {
  const out = new Map(graph.nodes.map((node) => [node.id, new Set()]));
  for (const [a, b] of graph.lanes) {
    out.get(a)?.add(b);
    out.get(b)?.add(a);
  }
  return out;
}

/** Scores in the order they happened: posting time, then id for a dead heat. */
function inOrder(scores) {
  return [...scores].sort((a, b) =>
    Date.parse(a.submitted_at) - Date.parse(b.submitted_at) || a.score_id - b.score_id);
}

/**
 * Replay a week.
 *
 * @returns {holders: Map<nodeId, {key, name, turns, lost, since}>,
 *           passage: Map<nodeId, Map<playerKey, {key, name, since}>> (a tie with the holder),
 *           homes: Map<playerKey, nodeId>, captures: [{nodeId, taker, from, turns, lost, at}],
 *           moves: captures, ties and fortifications in order, a tie being
 *             {..., from: the holder, tie: true}, a fortification {..., fortify: true};
 *             a take and a fortification carry the score they beat, `was: {turns, lost}`,
 *             and the names whose passage they ended, `ended: [name]`, and whose
 *             warp they gave back, `warpBack: [name]` (each only when there are any),
 *           lostAt: Map<"key|nodeId", ms>, spent: Map<playerKey, moves spent>,
 *           warps: Map<playerKey, {nodeId, at}> (each player's warp, once used and
 *             not given back; the move it made carries `warp: true`),
 *           standings: [{key, name, fields, home}]}
 *
 * `onMove(move, holders, passage)` is called after each move (a capture, a
 * tie that gives passage, or a holder bettering their own score), with `holders` and `passage` as they stand then
 * (weekHistory's hook; nothing else needs it).
 */
export function fold(graph, scores, { onMove = null } = {}) {
  const kind = new Map(graph.nodes.map((node) => [node.id, node.kind]));
  const links = neighbours(graph);
  const holders = new Map();
  const homes = new Map();
  const names = new Map();
  const fields = new Map();     // playerKey -> field nodes held
  const reached = new Map();    // playerKey -> when they reached that count
  const lostAt = new Map();     // "playerKey|nodeId" -> when they last lost it (or passage through it)
  let passage = new Map();      // nodeId -> Map<playerKey, {key, name, since}>
  const best = new Map();       // nodeId -> Map<playerKey, their best win posted with access>
  const spent = new Map();      // playerKey -> moves spent from the allowance
  const warps = new Map();      // playerKey -> {nodeId, at}: the week's warp, once used and not given back
  const captures = [];
  const moves = [];

  // Spend one of `key`'s moves at `at`, if they have one left.
  const spend = (key, at) => {
    if (!canSpend(key, at)) return false;
    spent.set(key, (spent.get(key) || 0) + 1);
    return true;
  };
  const canSpend = (key, at) => (spent.get(key) || 0) < earned(graph, at);
  // Held it (or passage through it) now, or lost it no earlier than `since`.
  const heldSince = (key, nodeId, since) =>
    holders.get(nodeId)?.key === key || Boolean(passage.get(nodeId)?.has(key)) ||
    (lostAt.get(`${key}|${nodeId}`) ?? -Infinity) >= since;
  const record = (nodeId, key, score) => {
    if (!best.has(nodeId)) best.set(nodeId, new Map());
    const mine = best.get(nodeId).get(key);
    if (!mine || compareScores(score, mine) < 0) best.get(nodeId).set(key, score);
  };
  // Passage on `nodeId` after its holder or bar changed at `at`: everyone
  // whose best ties the holder's exactly; anyone it no longer covers lost it
  // then. Returns who newly has it, and who lost it (`ended`, their entries).
  const repass = (nodeId, at) => {
    const held = holders.get(nodeId);
    const before = passage.get(nodeId) || new Map();
    const after = new Map();
    const fresh = [];
    const ended = [];
    for (const [key, score] of best.get(nodeId) || []) {
      if (key === held.key || compareScores(score, held) !== 0) continue;
      if (!before.has(key)) fresh.push(key);
      after.set(key, before.get(key) || { key, name: score.user_name, since: at });
    }
    for (const [key, was] of before) {
      if (after.has(key) || key === held.key) continue;
      lostAt.set(`${key}|${nodeId}`, at);
      ended.push(was);
    }
    // A new map rather than an edit, so weekHistory's frames can keep a shallow copy.
    passage = new Map(passage);
    if (after.size) passage.set(nodeId, after);
    else passage.delete(nodeId);
    return { fresh, ended };
  };
  // A player whose warp is used and who is left with only their home (no
  // field node, no passage) gets it back. `move` names who, if anyone, and
  // the passage it ended, so the moves can say so.
  const aftermath = (move, losers, ended) => {
    if (ended.length) move.ended = ended.map((entry) => entry.name);
    const back = [];
    for (const { key, name } of losers) {
      if (!warps.has(key) || (fields.get(key) || 0) > 0) continue;
      if ([...passage.values()].some((through) => through.has(key))) continue;
      warps.delete(key);
      back.push(name);
    }
    if (back.length) move.warpBack = back;
    return move;
  };
  const bump = (key, by, at) => {
    fields.set(key, (fields.get(key) || 0) + by);
    if (by > 0) reached.set(key, at);
  };

  for (const score of inOrder(scores)) {
    const nodeId = score.node_id;
    if (!kind.has(nodeId)) continue;
    const key = keyOf(score.user_name);
    names.set(key, score.user_name);
    const at = Date.parse(score.submitted_at);
    const entry = { key, name: score.user_name, turns: score.turns, lost: score.lost, since: at };
    const held = holders.get(nodeId);

    if (kind.get(nodeId) === "home") {
      if (held || homes.has(key)) continue;
      holders.set(nodeId, entry);
      homes.set(key, nodeId);
      captures.push({ nodeId, taker: score.user_name, from: null, turns: score.turns, lost: score.lost, at });
      moves.push(captures.at(-1));
      onMove?.(captures.at(-1), holders, passage);
      continue;
    }

    if (held && held.key === key) {
      // Bettering your own result fortifies the node, the only way to raise
      // the score attackers must beat, and it spends a move: with none left it is an ordinary score.
      if (compareScores(score, held) < 0 && spend(key, at)) {
        holders.set(nodeId, { ...entry, since: held.since });
        const { ended } = repass(nodeId, at);
        moves.push(aftermath({
          nodeId, taker: score.user_name, from: null, turns: score.turns, lost: score.lost, at, fortify: true,
          was: { turns: held.turns, lost: held.lost },
        }, ended, ended));
        onMove?.(moves.at(-1), holders, passage);
      }
      continue;
    }
    // Access is holding the node or a neighbour; the node itself only matters
    // within the grace, since a holder never reaches this line. A game started
    // without access counts only with access now.
    const since = startedWithAccess(score) ? at - GRACE_MS : Infinity;
    const reach = [nodeId, ...links.get(nodeId)].some((other) => heldSince(key, other, since));
    const warp = !reach && score.campaign_start === WARP && homes.has(key) && !warps.has(key);
    if (!reach && !warp) continue;
    // A warp is access only for the move it makes, so a stamped win that makes
    // none is left out entirely, even of the bests a later passage reads.
    const tie = held && compareScores(score, held) === 0;
    if (warp && !tie && (held && compareScores(score, held) > 0 || !canSpend(key, at))) continue;
    const warped = warp ? { warp: true } : {};
    record(nodeId, key, score);
    if (held && compareScores(score, held) >= 0) {
      // A tie is a move when it gives passage the matcher didn't have.
      // Posting the same tie again, or a worse score, is not.
      if (repass(nodeId, at).fresh.includes(key)) {
        if (warp) warps.set(key, { nodeId, at });
        moves.push({ nodeId, taker: score.user_name, from: held.name, turns: score.turns, lost: score.lost, at, tie: true, ...warped });
        onMove?.(moves.at(-1), holders, passage);
      }
      continue;
    }
    // A move that counts only through the grace spends nothing: that game
    // couldn't be warned at Start. Any other spends one, or isn't a move.
    const direct = warp || [nodeId, ...links.get(nodeId)].some((other) => heldSince(key, other, Infinity));
    if (direct && !spend(key, at)) continue;
    if (warp) warps.set(key, { nodeId, at });
    holders.set(nodeId, entry);
    bump(key, 1, at);
    if (held) {
      bump(held.key, -1, at);
      lostAt.set(`${held.key}|${nodeId}`, at);
    }
    const { ended } = repass(nodeId, at);
    captures.push({ nodeId, taker: score.user_name, from: held ? held.name : null, turns: score.turns, lost: score.lost, at, ...warped });
    // A take keeps the score it beat, for the page's moves.
    if (held) captures.at(-1).was = { turns: held.turns, lost: held.lost };
    aftermath(captures.at(-1), held ? [held, ...ended] : ended, ended);
    moves.push(captures.at(-1));
    onMove?.(captures.at(-1), holders, passage);
  }

  const players = new Set([...homes.keys(), ...[...fields].filter(([, n]) => n > 0).map(([k]) => k)]);
  const standings = [...players]
    .map((key) => ({ key, name: names.get(key), fields: fields.get(key) || 0, home: homes.get(key) ?? null }))
    .sort((a, b) =>
      b.fields - a.fields || (reached.get(a.key) || 0) - (reached.get(b.key) || 0) ||
      a.name.localeCompare(b.name));
  return { holders, passage, homes, captures, moves, lostAt, spent, warps, standings };
}

/**
 * Which campaign each player is seated in: `{seat: Map<playerKey, index>,
 * claims: Map<playerKey, score_id>, count}`, from the week's home wins in
 * posting order. Every campaign is the same stored graph; campaign 0 fills
 * first, and once every home in the newest is taken, the next home win opens
 * another. A player gets one home a week, so a later home win from someone
 * seated is nothing. `count` is how many campaigns have a player.
 */
export function seatings(graph, scores) {
  const homes = new Set(graph.nodes.filter((n) => n.kind === "home").map((n) => n.id));
  const seat = new Map();
  const claims = new Map();
  let open = 0;
  let taken = new Set();
  for (const score of inOrder(scores)) {
    if (!homes.has(score.node_id)) continue;
    const key = keyOf(score.user_name);
    if (seat.has(key)) continue;
    if (taken.size === homes.size) { open += 1; taken = new Set(); }
    if (taken.has(score.node_id)) continue;
    taken.add(score.node_id);
    seat.set(key, open);
    claims.set(key, score.score_id);
  }
  return { seat, claims, count: seat.size ? open + 1 : 0 };
}

/**
 * The whole week: every campaign folded from its own players' scores, and the
 * week's best over every score on the week's maps.
 *
 * @returns {campaigns: [fold's state], scores: [each campaign's scores, as its
 *           fold read them], seat: Map<playerKey, index>, open: the index a
 *           home win from someone unseated would join, best: weekBest's answer}
 *
 * A campaign's fold sees its players' field scores and each player's one home
 * claim, so a home they won earlier, while another campaign's home was free or
 * taken, never counts there. With one campaign this is `fold` exactly.
 */
export function foldWeek(graph, scores, options = {}) {
  const { seat, claims, count } = seatings(graph, scores);
  const kind = new Map(graph.nodes.map((node) => [node.id, node.kind]));
  const theirs = Array.from({ length: Math.max(1, count) }, () => []);
  for (const score of scores) {
    const key = keyOf(score.user_name);
    if (!seat.has(key)) continue;
    if (kind.get(score.node_id) === "home" && claims.get(key) !== score.score_id) continue;
    theirs[seat.get(key)].push(score);
  }
  const campaigns = theirs.map((mine) => fold(graph, mine, options));
  const homes = graph.nodes.filter((n) => n.kind === "home").length;
  const last = campaigns.length - 1;
  const open = campaigns[last].homes.size < homes ? last : last + 1;
  return { campaigns, scores: theirs, seat, open, best: weekBest(graph, scores) };
}

/**
 * The campaign `name` plays in, as fold's state: their own, or for someone
 * with no home yet the one a home win would seat them in (empty when that
 * win would open a new one).
 */
export function stateFor(graph, week, name) {
  const index = week.seat.get(keyOf(name)) ?? week.open;
  return week.campaigns[index] ?? fold(graph, []);
}

/**
 * Who had the best score on the most of the week's maps, whatever campaign
 * they played in or whether they played in one at all: per node (homes
 * included), the best score posted, a tie going to the earlier, as the crowns
 * credit it. `{holders: Map<nodeId, {key, name, turns, lost, since}>,
 * standings: [{key, name, nodes}]}`, ranked by nodes, then who reached that
 * count first.
 */
export function weekBest(graph, scores) {
  const ids = new Set(graph.nodes.map((node) => node.id));
  const holders = new Map();
  const counts = new Map();
  const reached = new Map();
  const names = new Map();
  for (const score of inOrder(scores)) {
    if (!ids.has(score.node_id)) continue;
    const key = keyOf(score.user_name);
    const at = Date.parse(score.submitted_at);
    const held = holders.get(score.node_id);
    if (held && compareScores(score, held) >= 0) continue;
    names.set(key, score.user_name);
    holders.set(score.node_id, { key, name: score.user_name, turns: score.turns, lost: score.lost, since: at });
    if (held?.key === key) continue;
    counts.set(key, (counts.get(key) || 0) + 1);
    reached.set(key, at);
    if (held) counts.set(held.key, counts.get(held.key) - 1);
  }
  const standings = [...counts]
    .filter(([, nodes]) => nodes > 0)
    .map(([key, nodes]) => ({ key, name: names.get(key), nodes }))
    .sort((a, b) => b.nodes - a.nodes || reached.get(a.key) - reached.get(b.key) || a.name.localeCompare(b.name));
  return { holders, standings };
}

/**
 * The week move by move, for the page's replay: one frame per move (a capture,
 * a tie that gave passage: `move.tie`, or a holder bettering their own score:
 * `move.fortify`), each `{move, holders, passage}` as the map stood just after
 * that move. Derived from the same fold, so the replay can never disagree with
 * the map, and nothing about it is stored.
 */
export function weekHistory(graph, scores) {
  const frames = [];
  // fold replaces a holder's entry and passage's map rather than editing
  // either, so a shallow copy of holders, and passage as it is, are snapshots.
  fold(graph, scores, {
    onMove: (move, holders, passage) => frames.push({ move, holders: new Map(holders), passage }),
  });
  return frames;
}

/**
 * Field nodes each player holds in every frame: `[{key, name, counts}]`,
 * `counts[i]` being after frame i, in the order `keys` gives (the standings',
 * so a band keeps its place), anyone else after them. Homes are left out, as
 * the standings leave them out: field nodes are what wins the week.
 */
export function fieldCounts(graph, frames, keys = []) {
  const field = new Set(graph.nodes.filter((n) => n.kind !== "home").map((n) => n.id));
  const order = [...keys];
  const names = new Map();
  const perFrame = frames.map(({ holders }) => {
    const counts = new Map();
    for (const [nodeId, holder] of holders) {
      names.set(holder.key, holder.name);
      if (!field.has(nodeId)) continue;
      counts.set(holder.key, (counts.get(holder.key) || 0) + 1);
      if (!order.includes(holder.key)) order.push(holder.key);
    }
    return counts;
  });
  return order
    .filter((key) => perFrame.some((counts) => counts.has(key)))
    .map((key) => ({ key, name: names.get(key), counts: perFrame.map((counts) => counts.get(key) || 0) }));
}

/**
 * Where `name` stands on `nodeId` at `now`, for the page and the game alike.
 *
 * `can` says whether a win posted now would be a move.
 * `why` is one of "no-name", "home-open", "home-taken", "has-home", "own-home",
 * "own", "passage", "adjacent", "grace", "late-start", "no-home", "not-adjacent",
 * "spent", "warp".
 * "passage" is a node you tied the holder on: you may move on from it, and a
 * better score there takes it (`can` false when you have no move left for it).
 * "spent" is a node you could take but for the allowance: no move left.
 * "warp" is a field node out of your reach that your unused warp would take
 * you onto (`can` false when you have no move left for it).
 * `left` is how many moves you have left (null on a week without an
 * allowance), and `nextAt` when the next day's arrive (null on the last day).
 * `graceUntil` is when a "grace" claim lapses; `beat` is the score to beat on
 * a held field node, your own included, since bettering it fortifies the node.
 *
 * Which game is asking decides the grace. `start` is the stamp of a game
 * already under way (its attemptStatus answer at Start); `starting` asks for a
 * game about to begin, which would be stamped with this very answer. Either
 * one without access turns "grace" into "late-start". Neither (the page, which
 * can't know about a game in progress) gives the grace on trust, as fold does
 * for an unstamped score.
 */
export function attemptStatus(graph, state, nodeId, name, now = Date.now(), { start = "", starting = false } = {}) {
  const key = keyOf(name);
  const blank = { can: false, why: "no-name", graceUntil: null, beat: null, left: null, nextAt: null };
  if (!key) return blank;
  const purse = allowance(graph, state, name, now);
  const out = { ...blank, left: purse?.left ?? null, nextAt: purse?.nextAt ?? null };
  const broke = purse !== null && purse.left <= 0;
  const node = graph.nodes.find((n) => n.id === nodeId);
  if (!node) return { ...out, why: "not-adjacent" };
  const held = state.holders.get(nodeId);
  if (node.kind === "home") {
    if (held && held.key === key) return { ...out, why: "own-home" };
    if (held) return { ...out, why: "home-taken" };
    if (state.homes.has(key)) return { ...out, why: "has-home" };
    return { ...out, can: true, why: "home-open" };
  }
  const beat = held ? { turns: held.turns, lost: held.lost, name: held.name } : null;
  if (held && held.key === key) return { ...out, why: "own", beat };
  const through = (other) => Boolean(state.passage?.get(other)?.has(key));
  if (through(nodeId)) return { ...out, can: !broke, why: "passage", beat };
  const others = [...neighbours(graph).get(nodeId)];
  if (others.some((other) => state.holders.get(other)?.key === key || through(other))) {
    return { ...out, can: !broke, why: broke ? "spent" : "adjacent", beat };
  }
  const lapse = Math.max(...[nodeId, ...others].map((other) =>
    state.lostAt.get(`${key}|${other}`) ?? -Infinity)) + GRACE_MS;
  const fresh = starting || NO_ACCESS_AT_START.has(start);
  if (lapse >= now && !fresh) {
    // A grace move spends nothing, so only the grace's own timer is shown.
    return { ...out, left: null, nextAt: null, can: true, why: "grace", graceUntil: lapse, beat };
  }
  // Only a game stamped "warp" can be one (fold reads the stamp), so a game
  // under way with any other stamp is never told it is.
  const warpable = state.homes.has(key) && !state.warps?.has(key) && (start === WARP || !start);
  if (warpable) return { ...out, can: !broke, why: WARP, beat };
  if (lapse >= now) return { ...out, left: null, nextAt: null, why: "late-start", graceUntil: lapse, beat };
  return { ...out, why: state.homes.has(key) ? "not-adjacent" : "no-home" };
}

// attemptStatus's reasons a win wouldn't take the node, or wouldn't need to.
const NOT_A_MOVE = {
  "no-name": "Post a score once and this page will know which nodes are yours to attempt.",
  "own-home": "Your home. Homes can't be taken, so it's yours for the week.",
  own: "Yours. A better score here fortifies it.",
  "home-taken": "Claimed — homes can't be taken.",
  "has-home": "You already have a home this week.",
  "not-adjacent": "Not next to anything you hold yet.",
  "late-start": "You've lost your way in here, and the grace only covers a game started before that.",
  "no-home": "Win a home first — that's how you join.",
};

const WARP_LINE = "Out of your reach, but you can use your warp to take it.";

const timeOfDay = (ms) => new Date(ms).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });

/** "00:00 UTC": when a day's moves arrive, always midnight on the week's clock. */
export const utcTime = (ms) => `${new Date(ms).toISOString().slice(11, 16)} UTC`;

const movesLeft = (left) => `${left} move${left === 1 ? "" : "s"} left`;

/**
 * The allowance in brief, for the campaign page's header: "2 moves left · +4
 * in 5 h 12", "No moves left · +4 in …", or on the week's last day, that the
 * week's are all there are. `purse` is allowance's. The intro explains it.
 */
export function allowanceText(purse, now = Date.now()) {
  if (!purse) return "";
  if (purse.nextAt === null) {
    return purse.left ? `${movesLeft(purse.left)}, the last of the week.` : "No moves left this week.";
  }
  const left = purse.left ? movesLeft(purse.left) : "No moves left";
  return `${left} · +${purse.perDay} in ${shortWait(purse.nextAt, now)}.`;
}

/**
 * The warp in brief, for the campaign page's header: unused, or where it
 * went. Blank for someone with no home, who has no warp yet.
 */
export function warpText(graph, state, name) {
  const key = keyOf(name);
  if (!state.homes.has(key)) return "";
  const used = state.warps?.get(key);
  if (!used) return "Warp ready.";
  const node = graph.nodes.find((n) => n.id === used.nodeId);
  return `Warp used on ${node ? nodeTitle(node) : `node ${used.nodeId}`}.`;
}

/** Why a move you could otherwise make won't count yet: none left, and when more come. */
const brokeText = (what, status, now) => (status.nextAt === null
  ? `You've used this week's moves, so ${what} this week.`
  : `You've used this week's moves so far, so ${what} until ${utcTime(status.nextAt)} ` +
    `(in ${waitLabel(status.nextAt, now)}).`);

/**
 * attemptStatus in the board's words: one or two `{tone, text}` lines, tone
 * "can", "cannot" or "timer". campaign.html's node panel and game.html's note
 * on a live node both show these, so the two pages never word a rule
 * differently. `clock` writes graceUntil as a time of day.
 */
export function attemptLines(status, { now = Date.now(), clock = timeOfDay } = {}) {
  const counted = Number.isInteger(status.left);
  if (status.why === "passage" && !status.can) {
    return [
      { tone: "can", text: `You've matched ${status.beat.name} here, so you can move on from it. It stays theirs.` },
      { tone: "cannot", text: brokeText("a better score here won't take it", status, now) },
    ];
  }
  if (status.why === "spent" || (status.why === WARP && !status.can)) {
    return [{ tone: "cannot", text: brokeText("a win here won't take it", status, now) }];
  }
  if (status.why === "own" && counted) {
    return [status.left
      ? { tone: "can", text: `Yours. A better score here fortifies it, using one of your ${movesLeft(status.left)}.` }
      : { tone: "can", text: `Yours. ${brokeText("a better score here won't fortify it", status, now)}` }];
  }
  if (status.can) {
    const beat = status.beat ? ` Beat ${status.beat.turns} turns · ${status.beat.lost} lost to take it.` : "";
    const count = counted && status.why !== "home-open" ? ` (${movesLeft(status.left)})` : "";
    const lines = [{ tone: "can", text: `You can make this move${count}.${beat}` }];
    if (status.why === "passage") {
      lines.unshift({ tone: "can", text: `You've matched ${status.beat.name} here, so you can move on from it. It stays theirs.` });
    }
    if (status.why === WARP) lines.unshift({ tone: "can", text: WARP_LINE });
    if (status.why === "grace") {
      lines.push({
        tone: "timer",
        text: "You've lost this node or the one next to it. A game you'd already started here " +
          `still counts if you post the win within ${waitLabel(status.graceUntil, now)} ` +
          `(by ${clock(status.graceUntil)}); one started now won't.`,
      });
    }
    return lines;
  }
  const own = status.why === "own" || status.why === "own-home";
  return [{ tone: own ? "can" : "cannot", text: NOT_A_MOVE[status.why] }];
}

/**
 * The two reads a week is folded from, `day` being its "YYYY-MM-DD": the graph,
 * and the moves in the order fold replays them. One copy for campaign.html,
 * game.html and netlify/functions/campaign.mjs.
 */
export function weekQueries(day) {
  return {
    graph: `campaigns?select=week_start,graph&week_start=eq.${day}`,
    scores: "campaign_scores?select=node_id,score_id,user_name,turns,lost,submitted_at,campaign_start" +
      `&week_start=eq.${day}&order=submitted_at.asc,score_id.asc`,
  };
}

/** "34 min", "1 h 05 min": how long until `then`, rounded up to the minute. */
export function waitLabel(then, now = Date.now()) {
  const minutes = Math.max(1, Math.ceil((then - now) / 60000));
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
}

/** "34 min", "1 h 05": waitLabel for a header, where space is short. */
export function shortWait(then, now = Date.now()) {
  const minutes = Math.max(1, Math.ceil((then - now) / 60000));
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
}

/**
 * Could `name` make a move on `nodeId` right now? A home, only while it is
 * empty and they have none; a field node, only while they hold a neighbour or
 * lost it or a neighbour within GRACE_MS (and for somebody else's, only by
 * beating the score `holders` shows). `game` is attemptStatus's last argument.
 */
export function canAttempt(graph, state, nodeId, name, now = Date.now(), game = {}) {
  return attemptStatus(graph, state, nodeId, name, now, game).can;
}

/**
 * What a map's campaign badge says and where it goes, for one `campaign_games`
 * row (`{current, label, button, href}`): that node on the campaign page,
 * preselected, in its own week; `button` is game.html's, as `dailyMark`'s.
 */
export function campaignMark(entry, thisWeek) {
  const current = entry.week_start === weekParam(thisWeek);
  const node = nodeTitle({ id: entry.node_id, kind: entry.kind, name: entry.node_name });
  const week = current ? "" : `week=${entry.week_start}&`;
  return {
    current,
    label: `${current ? "Campaign" : "Past campaign"} · ${node}`,
    button: "Campaign page",
    href: `campaign.html?${week}node=${entry.node_id}`,
  };
}

/**
 * A node as a heading: its crater name (`tools/campaign.py`'s `name_nodes`), or
 * "Home 3" / "Node 7" for a week made before nodes were named. Flavour only: a
 * node is keyed by its id everywhere.
 */
export function nodeTitle(node) {
  if (node?.name) return node.name;
  return `${node?.kind === "home" ? "Home" : "Node"} ${node?.id}`;
}

/** A node inside a sentence: "home Tycho" or "Mädler", else "home 3" or "node 7". */
export function nodeRef(node) {
  const home = node?.kind === "home";
  if (node?.name) return home ? `home ${node.name}` : node.name;
  return `${home ? "home" : "node"} ${node?.id}`;
}

/** A node's circle radius in the page's own units, growing with its systems. */
export function nodeRadius(systems) {
  return Math.round(12 + 2.6 * Math.sqrt(Math.max(1, systems)));
}

/** A stable colour per player, so one name is one colour all week. */
export function playerHue(name) {
  let hash = 0;
  for (const ch of keyOf(name)) hash = (hash * 31 + ch.codePointAt(0)) >>> 0;
  return hash % 360;
}
