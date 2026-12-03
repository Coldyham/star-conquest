/**
 * GET /api/campaign?token=<settings token>&name=<player>[&starting=1|&start=<stamp>]
 * — is the setup the game is about to play one of this week's campaign nodes,
 * and what would a win there do for `name` right now? `starting=1` asks for a
 * game about to begin (the menu), `start` for one under way that was stamped
 * with that answer at Start; both only matter to the grace (`attemptStatus`).
 *
 * The game asks this so it can confirm before Start and keep a countdown in
 * its top bar (`starconquest/campaign.py`). The answer is computed by the
 * campaign's own rules, `js/campaign.mjs` (`fold` and `attemptStatus`), so
 * there is one copy of them and the game and campaign.html can't disagree.
 * The game never reimplements a timer, only counts down to the times
 * returned here.
 *
 * Read-only, over the same public rows campaign.html reads with the same
 * publishable key (`js/config.mjs`), so this function holds no secret and
 * needs no environment. It is a function at all only because the game has no
 * PostgREST client and the rules are in JavaScript.
 *
 * A node is matched the way `campaign_games` matches one: the token's setup
 * against each node's stored `settings` by value (`setupIdentity`, after both
 * have been through JSON.parse, so Python's `1.0` and a browser's `1` agree),
 * never by `sc_config_key`.
 *
 * `around` is the node's neighbourhood (`around`), which the game draws on its
 * win screen once the node is yours, a press there playing a neighbour.
 *
 * 404 means "not a campaign node this week" (or no campaign yet), which the
 * game treats as nothing to show.
 */

import { inflateSync } from "node:zlib";

import { attemptStatus, foldWeek, keyOf, neighbours, nodeRadius, playerHue, stateFor, weekQueries } from "../../js/campaign.mjs";
import { SUPABASE_ANON_KEY, SUPABASE_URL } from "../../js/config.mjs";
import { weekParam, weekStart } from "../../js/crowns.mjs";
import { decodeToken, setupIdentity } from "../../js/token-decode.mjs";

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, OPTIONS",
};

// Generous for any real settings token (a few hundred characters), small
// enough that nobody can make this decompress something large.
const MAX_TOKEN = 4096;
const MAX_NAME = 60;

const inflate = (bytes) => new Uint8Array(inflateSync(bytes, { maxOutputLength: 1 << 16 }));

function reply(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...CORS, "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}

/** The node of `graph` whose stored setup is `setup`, or null. */
export function nodeFor(graph, setup) {
  const want = setupIdentity(setup);
  return graph.nodes.find((node) => setupIdentity(node.settings) === want) || null;
}

const holderOf = (state, nodeId, hue = false) => {
  const held = state.holders.get(nodeId);
  if (!held) return null;
  return { name: held.name, turns: held.turns, lost: held.lost, ...(hue ? { hue: playerHue(held.name) } : {}) };
};

/**
 * The node and its neighbours on the week's map, for the game's win screen
 * once the node is yours, drawn as campaign.html draws them
 * (/play/js/campaignmap.mjs): each at its map position (`x`, `y`) with its
 * circle's radius (`r`, `nodeRadius`) and what is written in it (`text`: its
 * systems, or "?" for a mystery node), its holder with their colour (`hue`,
 * `playerHue`), who else has passage through it (`passage`: a tie with the
 * holder, each with their colour), what a game started on it now would be for `name`
 * (`attemptStatus`, `starting`), and the stored setup a press plays; `lanes`
 * are the lanes among them. The node itself is first.
 */
export function around(graph, state, node, name, now) {
  const near = neighbours(graph).get(node.id) || new Set();
  const ids = new Set([node.id, ...near]);
  const nodes = [node, ...graph.nodes.filter((n) => near.has(n.id))].map((n) => ({
    id: n.id,
    kind: n.kind,
    ...(n.name ? { name: n.name } : {}),
    x: n.x ?? 0,
    y: n.y ?? 0,
    r: nodeRadius(n.systems),
    text: n.mystery ? "?" : String(n.systems ?? ""),
    holder: holderOf(state, n.id, true),
    passage: [...(state.passage.get(n.id)?.values() || [])].map((p) => ({ name: p.name, hue: playerHue(p.name) })),
    status: attemptStatus(graph, state, n.id, name, now, { starting: true }),
    settings: n.settings,
  }));
  const lanes = graph.lanes.filter(([a, b]) => ids.has(a) && ids.has(b));
  return { nodes, lanes };
}

/**
 * The reply for `name` on `node` at `now`: pure, so tests can call it. `game`
 * says which game is asking (attemptStatus's `start`/`starting`). Everything
 * is read in `name`'s own campaign (`stateFor`): `campaign` is its index, and
 * `campaigns` how many the week has.
 */
export function answer(graph, scores, node, name, now, game = {}) {
  const week = foldWeek(graph, scores);
  const state = stateFor(graph, week, name);
  return {
    week_start: graph.week_start,
    now,
    campaign: week.seat.get(keyOf(name)) ?? week.open,
    campaigns: week.campaigns.length,
    node: { id: node.id, kind: node.kind, ...(node.name ? { name: node.name } : {}) },
    holder: holderOf(state, node.id),
    status: attemptStatus(graph, state, node.id, name, now, game),
    around: around(graph, state, node, name, now),
  };
}

async function read(path) {
  const response = await fetch(`${SUPABASE_URL}/rest/v1/${path}`, {
    headers: { apikey: SUPABASE_ANON_KEY, Authorization: `Bearer ${SUPABASE_ANON_KEY}` },
  });
  if (!response.ok) throw new Error(`${path.split("?")[0]} ${response.status}`);
  return response.json();
}

export default async function handler(request) {
  if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
  if (request.method !== "GET") return reply(405, { error: "GET only" });

  const params = new URL(request.url).searchParams;
  const token = params.get("token") || "";
  const name = (params.get("name") || "").trim().slice(0, MAX_NAME);
  // The game in progress's stamp (`start`), or a game about to begin
  // (`starting=1`); the page sends neither.
  const start = /^[a-z-]{1,20}$/.test(params.get("start") ?? "") ? params.get("start") : "";
  const game = { start, starting: params.get("starting") === "1" };
  if (!token || token.length > MAX_TOKEN) return reply(400, { error: "bad token" });
  let decoded;
  try {
    decoded = await decodeToken(token, inflate);
  } catch {
    return reply(400, { error: "bad token" });
  }

  const now = Date.now();
  const day = weekParam(weekStart(new Date(now)));
  try {
    const reads = weekQueries(day);
    const rows = await read(reads.graph);
    if (!rows.length) return reply(404, { error: "no campaign" });
    const graph = rows[0].graph;
    const node = nodeFor(graph, decoded.setup);
    if (!node) return reply(404, { error: "not a node" });
    const scores = await read(reads.scores);
    return reply(200, answer(graph, scores, node, name, now, game));
  } catch (err) {
    console.error("campaign lookup failed", err.message);
    return reply(502, { error: "lookup failed" });
  }
}

export const config = { path: "/api/campaign" };
