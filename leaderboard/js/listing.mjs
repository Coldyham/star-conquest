// The main list's filters, sorts and search: URL <-> filter state <-> the
// PostgREST query. No DOM and no fetch, so tests/listing.test.mjs can check the
// exact query a view sends — the same split as standings.mjs and setup.mjs.
//
// Every filter lives in the URL, so every filtered view is a shareable link,
// and every filter runs server-side: filtering only the loaded page would
// silently hide older maps instead.

import { contains, eq } from "./api.mjs";

// Columns spelled out rather than `select=*`: game_summary carries
// settings_json for the badge label, and that's a real payload increase for a
// 50-row page — worth it, but worth stating rather than growing silently the
// next time a column is appended.
export const GAME_COLUMNS = [
  "game_key", "mode", "players", "nodes", "seed", "last_activity", "score_count",
  "best_turns", "best_lost", "best_hand", "best_by_name", "best_user_name", "best_holders",
  "settings_json", "config_key", "bots", "config_name", "config_tags",
  "bot_turns", "bot_lost", "bot_name", "embargo_until", "contenders", "fog",
  "bot_wins", "bot_runs", "difficulty",
].join(",");

// config_summary's columns are already a curated, fixed set (schema.sql), so
// select=* is fine here unlike game_summary above.
const CONFIG_COLUMNS = "*";

// Each sort names one column and the direction it reads best in (`dir`): the
// latest first, the most first, but the fewest turns first. `?dir=` flips it.
// Every order then ends on the view's own key, after last activity for the
// sorts that aren't already by it: ties (and nulls) on the sorted column, and
// offset paging over a tied order can repeat or skip a row between pages.
// Nulls (a map no score has a best on yet) go last either way round. `arrows`
// is how the direction picker words each way.
const COUNT = { desc: "Most first", asc: "Fewest first" };
const DATE = { desc: "Newest first", asc: "Oldest first" };
const EASE = { asc: "Easiest first", desc: "Hardest first" };
export const SORTS = {
  game: [
    { value: "recent", label: "Recent activity", column: "last_activity", dir: "desc", arrows: DATE },
    { value: "scores", label: "Scores", column: "score_count", dir: "desc", arrows: COUNT },
    { value: "players", label: "Players", column: "contenders", dir: "desc", arrows: COUNT },
    { value: "systems", label: "Systems", column: "nodes", dir: "desc", arrows: COUNT },
    { value: "turns", label: "Best turns", column: "best_turns", dir: "asc", arrows: COUNT },
    { value: "new", label: "Map added", column: "first_seen_at", dir: "desc", arrows: DATE },
    { value: "difficulty", label: "Difficulty (estimated)", column: "difficulty", dir: "asc", arrows: EASE },
  ],
  config: [
    { value: "recent", label: "Recent activity", column: "last_activity", dir: "desc", arrows: DATE },
    { value: "scores", label: "Scores", column: "score_count", dir: "desc", arrows: COUNT },
    { value: "maps", label: "Maps", column: "game_count", dir: "desc", arrows: COUNT },
    { value: "systems", label: "Systems", column: "nodes", dir: "desc", arrows: COUNT },
    { value: "turns", label: "Avg best turns", column: "avg_best_turns", dir: "asc", arrows: COUNT },
    { value: "difficulty", label: "Difficulty (estimated)", column: "avg_difficulty", dir: "asc", arrows: EASE },
  ],
  // Families are built in the page from every config at once (families.mjs),
  // so the one sort is applied there too: by a family's latest member activity.
  family: [
    { value: "recent", label: "Recent activity", column: "last_activity", dir: "desc", arrows: DATE },
  ],
};
export const GROUPS = ["game", "config", "family"];
export const DIRS = ["desc", "asc"];

/** The sort a view's filters ask for, falling back to its first. */
export function sortFor(filters) {
  const sorts = SORTS[viewKind(filters)];
  return sorts.find((s) => s.value === filters.sort) || sorts[0];
}

/** The `order=` a sort and direction make — see SORTS above. */
export function orderFor(sort, dir, key) {
  const tail = sort.column === "last_activity" ? key : `last_activity.desc.nullslast,${key}`;
  return `${sort.column}.${dir}.nullslast,${tail}`;
}

export const MODES = ["random", "symmetric"];
export const PLAYER_COUNTS = [2, 3, 4, 5, 6];

// The longest search kept. A search is a convenience over a name or a tag,
// and anything longer is a paste accident.
const MAX_QUERY = 40;

// Most of a player's maps listed by key in one `not.in` — a game_key is 16
// hex characters, so this keeps the query string well under any proxy's URL
// limit. Past it, the page drops the rest of what it already knows was played
// as rows arrive (`unplayedBy` in home.mjs).
export const MAX_EXCLUDED = 300;

/**
 * "group=config" and "group=family" only mean something above a single
 * config's own game list, so a `config` filter always falls back to the
 * per-game view, whatever `?group=` says — that keeps a hand-edited URL from
 * landing on a grouped view of one group.
 */
export function viewKind(filters) {
  if (filters.config) return "game";
  return filters.group === "config" || filters.group === "family" ? filters.group : "game";
}

/** The filter state a query string asks for, with anything unknown dropped. */
export function filtersFromParams(params) {
  const group = GROUPS.includes(params.get("group")) ? params.get("group") : "game";
  const players = Number(params.get("players"));
  const mode = params.get("mode");
  const fog = params.get("fog");
  const filters = {
    config: params.get("config") || "",
    bot: params.get("bot") || "",
    group,
    q: cleanQuery(params.get("q") || ""),
    sort: "recent",
    dir: "",
    players: PLAYER_COUNTS.includes(players) ? players : 0,
    mode: MODES.includes(mode) ? mode : "",
    fog: fog === "on" || fog === "off" ? fog : "",
    contested: params.get("contested") === "1",
    botlead: params.get("botlead") === "1",
    unplayed: params.get("unplayed") === "1",
    campaign: params.get("campaign") === "1",
    improve: params.get("improve") === "1",
  };
  const sort = params.get("sort");
  const known = SORTS[viewKind(filters)].some((s) => s.value === sort);
  if (known) filters.sort = sort;
  // Blank is the sort's own direction, so a link without `dir` keeps reading
  // the way it always did, and changing the sort resets it. A sort this view
  // doesn't have (By setup's "maps" on By map) drops its direction with it.
  const dir = params.get("dir");
  if (DIRS.includes(dir) && (known || !sort) && dir !== sortFor(filters).dir) filters.dir = dir;
  return filters;
}

/** The link to a view: only the params that differ from the default view. */
export function urlFor(filters) {
  const params = new URLSearchParams();
  if (filters.config) params.set("config", filters.config);
  if (filters.bot) params.set("bot", filters.bot);
  if (filters.group === "config" || filters.group === "family") params.set("group", filters.group);
  if (filters.q) params.set("q", filters.q);
  if (filters.sort && filters.sort !== "recent") params.set("sort", filters.sort);
  if (filters.dir) params.set("dir", filters.dir);
  if (filters.players) params.set("players", String(filters.players));
  if (filters.mode) params.set("mode", filters.mode);
  if (filters.fog) params.set("fog", filters.fog);
  if (filters.contested) params.set("contested", "1");
  if (filters.botlead) params.set("botlead", "1");
  if (filters.unplayed) params.set("unplayed", "1");
  if (filters.campaign) params.set("campaign", "1");
  if (filters.improve) params.set("improve", "1");
  const qs = params.toString();
  return qs ? `index.html?${qs}` : "index.html";
}

/** True when anything narrows the list (a sort, its direction or the grouping does not). */
export function isFiltered(filters) {
  return Boolean(filters.config || filters.bot || filters.q || filters.players || filters.mode ||
    filters.fog || filters.contested || filters.botlead || filters.unplayed || filters.campaign ||
    filters.improve);
}

/**
 * A search term with PostgREST's own syntax taken out of it: letters (any
 * script), digits, spaces, `+`, `-` and `_`. Commas, dots, quotes, brackets
 * and `*` would otherwise be read as the `or=(…)` list's structure. A name with
 * other punctuation in it is still found by the part around it.
 */
export function cleanQuery(raw) {
  return raw.replace(/[^\p{L}\p{N} +_-]+/gu, " ").replace(/\s+/g, " ").trim().slice(0, MAX_QUERY).trim();
}

/**
 * The `or=(…)` for a search, or "" for none: the config's name, its tags, and
 * on the per-game view the leader's name and — for a bare number — the seed.
 * Values are double-quoted inside the list (cleanQuery has already removed
 * the quote character) and the whole list encoded once.
 */
export function searchClause(q, kind) {
  if (!q) return "";
  const like = `"*${q}*"`;
  const terms = [`config_name.ilike.${like}`, `config_tags.cs.{"${q.toLowerCase()}"}`];
  if (kind === "game") {
    terms.push(`best_user_name.ilike.${like}`);
    if (/^\d{1,9}$/.test(q)) terms.push(`seed.eq.${q}`);
  }
  return `&or=${encodeURIComponent(`(${terms.join(",")})`)}`;
}

const quoted = (keys) => keys.map((key) => encodeURIComponent(`"${key}"`)).join(",");

/** `not.in.("a","b")` over a player's own maps, capped at MAX_EXCLUDED. */
function notIn(keys) {
  return `not.in.(${quoted(keys.slice(0, MAX_EXCLUDED))})`;
}

/**
 * The list query for a view: `{kind, query}`, where kind is "game" or
 * "config". `played` is the game_keys this browser's player has a score on,
 * newest first — only read when `filters.unplayed` is set. `nodes` is this
 * week's campaign maps' game_keys (a handful), read when `filters.campaign`
 * is; a week with none on the board matches nothing rather than everything.
 * `me` is this browser's player's users.id, read when `filters.improve` is;
 * without one, "Can improve" matches nothing.
 * The per-map-only filters (contested, bot leads, unplayed, campaign, can
 * improve) are dropped on the grouped view: a config has no single record to
 * be contested or led, and is never itself a campaign node.
 */
export function listQuery(filters, { played = [], nodes = [], me = null } = {}) {
  const kind = viewKind(filters);
  const sort = sortFor(filters);
  const improve = kind === "game" && filters.improve && Number.isInteger(me);
  let query = kind === "config"
    ? `config_summary?select=${CONFIG_COLUMNS}`
    : `game_summary?select=${GAME_COLUMNS}${improve ? ",scores!inner()" : ""}&score_count=gt.0`;
  if (kind === "game" && filters.config) query += `&config_key=${eq(filters.config)}`;
  if (filters.bot) query += `&bots=${contains([filters.bot])}`;
  if (filters.players) query += `&players=eq.${filters.players}`;
  if (filters.mode) query += `&mode=${eq(filters.mode)}`;
  if (filters.fog) query += `&fog=is.${filters.fog === "on"}`;
  if (kind === "game") {
    if (filters.contested) query += "&contenders=gte.2";
    if (filters.botlead) query += "&bot_leads=is.true";
    if (filters.unplayed && played.length) query += `&game_key=${notIn(played)}`;
    if (filters.campaign) query += nodes.length ? `&game_key=in.(${quoted(nodes)})` : "&game_key=is.null";
    // Can improve: a map `me` has a score on (the empty `scores!inner()` embed
    // above, filtered to them) whose record is someone else's, or that a bot
    // leads, a tie included as bot_leads counts one. A tie with a player who
    // got there first is theirs: only a strictly better score takes it.
    if (improve) query += `&scores.user_id=eq.${me}&or=(best_user_id.neq.${me},bot_leads.is.true)`;
    else if (filters.improve) query += "&game_key=is.null";
  }
  query += searchClause(filters.q, kind);
  query += `&order=${orderFor(sort, filters.dir || sort.dir, kind === "config" ? "config_key" : "game_key")}`;
  return { kind, query };
}

// How many configs a random pick draws from. Far more setups than the board
// has today; past it the pick is among the most recently active.
export const RANDOM_POOL = 1000;

/**
 * The configs "Random setup" picks among: every config the grouped view would
 * list under these filters, minus hand-drawn maps — the same pool
 * tools/campaign.py's `families` draws a node from, since a fresh seed on a
 * hand-drawn map changes only its star names and dice.
 */
export function randomPoolQuery(filters) {
  const { query } = listQuery({ ...filters, config: "", group: "config", sort: "recent", dir: "" });
  return query.replace("config_summary?select=*", "config_summary?select=config_key,settings_json") +
    `&settings_json->custom_map=is.null&limit=${RANDOM_POOL}`;
}

/** One row, uniformly — or null from an empty pool. `random` is injectable for tests. */
export function pickRandom(rows, random = Math.random) {
  if (!rows.length) return null;
  return rows[Math.min(rows.length - 1, Math.floor(random() * rows.length))];
}

/**
 * The two queries "By family" needs: `all`, every config, unfiltered — a family
 * tree needs every member even when a filter hides some — and `match`, the
 * keys of the configs the grouped view's filters would show, or null when
 * nothing narrows the list. The page dims a member outside `match` and drops
 * a family with no member in it. `select=*` on both because `first_seen` is
 * appended to config_summary and a board not yet re-pasted lacks it.
 */
export function familyQueries(filters) {
  const all = `config_summary?select=${CONFIG_COLUMNS}&order=config_key.asc`;
  if (!isFiltered(filters)) return { all, match: null };
  const { query } = listQuery({ ...filters, config: "", group: "config", sort: "recent", dir: "" });
  return { all, match: query.replace(`config_summary?select=${CONFIG_COLUMNS}`, "config_summary?select=config_key") };
}

/** Every scored map's config and first sighting, for families.mjs's
 * withFirstSeen on a board whose config_summary has no `first_seen` yet. */
export const FIRST_SEEN_QUERY = "game_summary?select=config_key,first_seen_at&score_count=gt.0&order=game_key.asc";
