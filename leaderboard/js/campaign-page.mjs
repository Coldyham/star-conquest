import { configured, eq, select } from "./api.mjs";
import { GAME_URL } from "./config.mjs";
import { parseWeek, weekAfter, weekBefore, weekParam, weekStart } from "./crowns.mjs";
import {
  allowance, allowanceText, attemptLines, attemptStatus, fieldCounts, fold, foldWeek, keyOf, nodeRadius, nodeRef, nodeTitle,
  perDay, playerHue, WARP, warpText, weekHistory, weekQueries,
} from "./campaign.mjs";
import { deflate } from "./deflate-browser.mjs";
import { challengeSummary, clear, el, mapPageLink, relativeTime, showError, userHref } from "./format.mjs";
import { myName } from "./me.mjs";
import { mountNav } from "./nav.mjs";
import { encodeToken } from "./token-encode.mjs";
import { drawCampaignMap, fillFor as hueFill } from "/play/js/campaignmap.mjs";

const SVG = "http://www.w3.org/2000/svg";

const weeksNav = document.getElementById("weeks");
const bestBox = document.getElementById("best");
const campaignsNav = document.getElementById("campaigns");
const statusLine = document.getElementById("status");
const mapBox = document.getElementById("map");
const detailBox = document.getElementById("detail");
const standingsBox = document.getElementById("standings");
const feedBox = document.getElementById("feed");
const replayBox = document.getElementById("replay");
const territoryBox = document.getElementById("territory");
const movesBox = document.getElementById("moves");
const moreButton = document.getElementById("feed-more");

const params = new URLSearchParams(location.search);
const now = new Date();
const thisWeek = weekStart(now);
const week = parseWeek(params.get("week"), now);
// Only ever turns false, when the live week closes with the page open (tick).
let current = week.getTime() === thisWeek.getTime();
const me = myName();

let graph = null;
// The week (campaign.foldWeek): every campaign on this graph, and the week's
// best. `shown` is the campaign on screen, `state` its fold; everything below
// the selector is that campaign's.
let week_ = null;
let shown = Number.isInteger(Number(params.get("campaign"))) && Number(params.get("campaign")) > 0
  ? Number(params.get("campaign")) - 1 : null;
let state = null;
let boards = new Map();   // nodeId -> game_key, for the nodes somebody has posted on
let ticker = null;
let selected = params.has("node") ? Number(params.get("node")) : null;
let loreOpen = false;      // the selected node's crater card, shut again on choosing another
// The replay: one frame per move (campaign.weekHistory), and where the
// scrubber stands. `pos === frames.length` is now, the live map; anything less
// is the map just after move `pos` (0: before the first).
let frames = [];
let pos = 0;
let playing = null;
const live = () => pos === frames.length;
/** The campaign `me` plays in, or the one a home win would seat them in. */
const myCampaign = () => week_.seat.get(keyOf(me)) ?? week_.open;
const showingMine = () => shown === myCampaign();
const campaignName = (index) => `Campaign ${index + 1}`;
/**
 * Every home is taken and `me` has none: the picker offers the next campaign,
 * empty, which their home win would open. Only a live week has one.
 */
const offersNew = () => current && !week_.seat.has(keyOf(me)) && week_.open === week_.campaigns.length;
/** The campaigns the picker lists: the week's, plus the new one when offered. */
const pickable = () => week_.campaigns.length + (offersNew() ? 1 : 0);
// How the campaign works: open on a first visit, folded shut after that.
const INTRO_KEY = "campaign.introSeen";
function foldIntro() {
  try {
    if (localStorage.getItem(INTRO_KEY)) return;
    document.getElementById("intro").open = true;
    localStorage.setItem(INTRO_KEY, "1");
  } catch { /* storage blocked: it stays shut, one press away */ }
}
// The territory chart's x-axis, "time" or "move": a per-viewer preference.
const AXIS_KEY = "campaign.chartAxis";
let axis = (() => {
  try { return localStorage.getItem(AXIS_KEY) === "move" ? "move" : "time"; } catch { return "time"; }
})();
/** Who held what at the scrubber's moment. */
const holdersNow = () => (live() ? state.holders : pos ? frames[pos - 1].holders : new Map());
/** Who had passage through a node (a tie with its holder) at the scrubber's moment. */
const passersNow = (nodeId) => {
  const passage = live() ? state.passage : pos ? frames[pos - 1].passage : null;
  return [...(passage?.get(nodeId)?.values() || [])];
};

const dayLabel = (date) =>
  date.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
const weekHref = (start) =>
  start.getTime() === thisWeek.getTime() ? "campaign.html" : `campaign.html?week=${weekParam(start)}`;

/** "4d 10h": how long the live week has left. */
function endsIn() {
  const left = Math.max(0, weekAfter(week).getTime() - Date.now());
  const days = Math.floor(left / 86400000);
  const hours = Math.floor((left % 86400000) / 3600000);
  return `${days ? `${days}d ` : ""}${hours}h`;
}

function drawWeeks() {
  const label = current
    ? ["This week", el("span", { class: "week-ends", text: ` · ends in ${endsIn()}` })]
    : [`Week of ${dayLabel(week)}`];
  clear(weeksNav).append(
    el("a", { class: "btn", href: weekHref(weekBefore(week)), "aria-label": "Previous week", text: "‹" }),
    el("span", { class: "week-label" }, label),
    current
      ? el("span", { class: "btn ghost", "aria-hidden": "true", text: "›" })
      : el("a", { class: "btn", href: weekHref(weekAfter(week)), "aria-label": "Next week", text: "›" }),
  );
}

function svg(tag, attrs = {}, children = []) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  for (const child of children) node.append(child);
  return node;
}

/** A player's colour (a holder, a standings row, a territory band), as the map fills their nodes. */
const fillFor = (holder) => hueFill(holder ? playerHue(holder.name) : null);
/** The same hue, lighter, for a name or an icon drawn on the page's dark ground. */
const inkFor = (name) => `hsl(${playerHue(name)} 85% 72%)`;

/** A player's name, in their colour, linking to their page. */
const playerLink = (name) =>
  el("a", { class: "player", href: userHref([name]), style: `color:${inkFor(name)}`, text: name });

/** This page with `node` selected, keeping the week and campaign. */
function nodeHref(nodeId) {
  const url = new URL(location.href);
  url.searchParams.set("node", String(nodeId));
  return `${url.pathname}${url.search}`;
}

/**
 * A node's name linking to `?node=`; a plain click selects it in place, as
 * pressing it on the map does, and brings the map into view. With `at`, the
 * click also takes the replay to just after that move.
 */
function nodeLink(nodeId, { text = refOf(nodeId), at = null } = {}) {
  const link = el("a", { class: "node-link", href: nodeHref(nodeId), text });
  link.addEventListener("click", (event) => {
    if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    chooseNode(nodeId, { reveal: true, at });
  });
  return link;
}

/**
 * Select a node: its ring on the map, its card, and `?node=` in the address;
 * with `at`, the replay moves there too.
 */
function chooseNode(nodeId, { reveal = false, at = null } = {}) {
  if (selected !== nodeId) loreOpen = false;
  selected = nodeId;
  const url = new URL(location.href);
  url.searchParams.set("node", String(nodeId));
  history.replaceState(null, "", url);
  if (at === null) {
    drawMap();
    drawDetail();
  } else {
    seek(at);
  }
  if (reveal) revealMap();
}

/** Scroll the map into view unless most of it is on screen already. */
function revealMap() {
  const box = mapBox.getBoundingClientRect();
  const seen = Math.min(box.bottom, innerHeight) - Math.max(box.top, 0);
  if (seen >= Math.min(box.height, innerHeight) * 0.6) return;
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  mapBox.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" });
}

function drawMap() {
  mapBox.classList.remove("loading");
  const shown = holdersNow();
  const moved = !live() && pos ? frames[pos - 1].move.nodeId : null;
  const nodes = graph.nodes.map((node) => {
    const holder = shown.get(node.id);
    const marks = [];
    // A warp could reach any node, so only what's in reach without one is ringed.
    if (current && live() && showingMine() && reachable(node.id)) marks.push("open");
    if (node.id === moved) marks.push("moved");
    if (selected === node.id) marks.push("selected");
    const label = node.mystery ? "?" : String(node.systems);
    const through = passersNow(node.id);
    const who = (holder ? `held by ${holder.name}` : "unclaimed") +
      (through.length ? `, matched by ${through.map((p) => p.name).join(", ")}` : "");
    return {
      key: node.id, x: node.x, y: node.y, r: nodeRadius(node.systems), hue: holder ? playerHue(holder.name) : null,
      kind: node.kind, text: label, title: node.name || "", marks, dots: through.map((p) => playerHue(p.name)),
      aria: `${node.name ? `${node.name}, ${node.kind === "home" ? "home" : "node"}` : nodeTitle(node)}, ${label} systems, ${who}`,
    };
  });
  drawCampaignMap(mapBox, { nodes, lanes: graph.lanes }, { onPress: chooseNode, label: "This week's campaign map" });
}

/** Could `me` move on `nodeId` now without their warp? */
function reachable(nodeId) {
  const status = attemptStatus(graph, state, nodeId, me, Date.now());
  return status.can && status.why !== WARP;
}

/** Why `me` can or can't move on the selected node, and when, in a line or two. */
function attemptNote(node) {
  if (!current || !live()) return [];
  if (me && !showingMine()) {
    const seated = week_.seat.has(keyOf(me));
    const text = seated
      ? `You're in ${campaignName(myCampaign())}. A win counts as a move only there.`
      : myCampaign() < week_.campaigns.length
        ? `A home win would seat you in ${campaignName(myCampaign())}, not this one.`
        : `Every home here is taken. A home win would start ${campaignName(myCampaign())}.`;
    return [el("p", { class: "cannot", text })];
  }
  const now = Date.now();
  return attemptLines(attemptStatus(graph, state, node.id, me, now), { now })
    .map(({ tone, text }) => el("p", { class: tone, text }));
}

async function drawDetail() {
  const node = graph.nodes.find((n) => n.id === selected);
  if (!node) { clear(detailBox); return; }
  const holder = holdersNow().get(node.id);
  const title = nodeTitle(node);
  const setup = node.settings;
  let play = null;
  if (current && GAME_URL) {
    try {
      play = el("a", { class: "btn play", href: `${GAME_URL}#${await encodeToken(setup, deflate)}`, text: "Play this map" });
    } catch {
      play = null;
    }
  }
  const board = boards.get(node.id);
  const actions = [play, board ? mapPageLink(board) : null].filter(Boolean);
  clear(detailBox).append(
    ...heading(node, title),
    el("p", { text: node.mystery ? "Mystery map — settings randomised" : challengeSummary(setup) }),
    el("p", {}, holder
      ? [live() ? "Held by " : "Then held by ", playerLink(holder.name),
        ` — ${holder.turns} turns · ${holder.lost} lost`]
      : [live()
        ? node.kind === "home" ? "Unclaimed home — win it to join." : "Unclaimed."
        : "Unclaimed then."]),
    ...(passersNow(node.id).length ? [el("p", {}, [
      "Matched by ",
      ...passersNow(node.id).flatMap((p, i) => [i ? ", " : "", playerLink(p.name)]),
      " — a tie leaves it theirs, but lets the matcher move on from it.",
    ])] : []),
    ...attemptNote(node),
    ...(actions.length ? [el("div", { class: "map-actions" }, actions)] : []),
  );
}

/**
 * The card's heading, with an info button that opens what the IAU says about
 * the crater the node is named after, as a system's star card does in the game.
 */
function heading(node, title) {
  const kind = node.name && node.kind === "home" ? el("span", { class: "kind", text: " · home" }) : null;
  // The node's number, as a system card shows its number beside its name: a
  // name is flavour, the id is what logs, the database and a bug report say.
  const id = node.name ? el("span", { class: "node-id", text: ` #${node.id}` }) : null;
  const h3 = el("h3", {}, [title, id, kind].filter(Boolean));
  const lore = node.lore;
  if (!lore?.origin) return [h3];
  const facts = [
    lore.diameter_km ? `A lunar crater ${lore.diameter_km} km across` : "A lunar crater",
    lore.approved ? `, named in ${lore.approved}.` : ".",
  ].join("");
  const card = el("div", { class: "lore-card", id: `lore-${node.id}`, hidden: loreOpen ? null : "" },
    [el("p", { text: lore.origin }), el("p", { class: "dim", text: facts }),
      el("p", { class: "dim", text: "Source: IAU Gazetteer of Planetary Nomenclature" })]);
  const button = el("button", {
    type: "button", class: "lore", text: "i", "aria-label": `About ${node.name}`,
    "aria-expanded": String(loreOpen), "aria-controls": card.id,
  });
  button.addEventListener("click", () => {
    loreOpen = !loreOpen;
    card.hidden = !loreOpen;
    button.setAttribute("aria-expanded", String(loreOpen));
  });
  return [el("div", { class: "head-row" }, [h3, button]), card];
}

function drawStandings() {
  if (!state.standings.length) {
    clear(standingsBox).append(el("p", { class: "empty", text: "Nobody has claimed a home yet." }));
    return;
  }
  clear(standingsBox).append(el("div", { class: "tally" }, state.standings.map((row) =>
    el("div", { class: "tally-row" }, [
      el("a", { class: "tally-name", href: userHref([row.name]) }, [
        el("span", { class: "swatch", style: `background:${fillFor(row)}`, "aria-hidden": "true" }), row.name]),
      el("span", { class: "tally-figs" }, [
        `${row.fields} ${row.fields === 1 ? "node" : "nodes"} · home `,
        row.home == null ? "—" : nodeLink(row.home, { text: homeName(row.home) }),
      ]),
    ]))));
}

function drawFeed() {
  // Newest first. Move i is frame i (campaign.weekHistory), so its node link
  // takes the scrubber to i + 1, the map just after it.
  const moves = state.moves.map((move, i) => [move, i + 1]).reverse();
  clear(feedBox).append(moves.length
    ? el("ol", { class: "steals campaign-moves" }, moves.map(([move, at]) => el("li", { class: "steal" }, [
      moveIcon(move),
      el("div", { class: "move-text" }, [
        ...moveParts(move, { at }),
        ...scoreParts(move),
        " ",
        el("span", { class: "when", text: relativeTime(new Date(move.at).toISOString()) }),
      ]),
    ])))
    : el("p", { class: "empty", text: current ? "No moves yet this week." : "Nobody moved that week." }));
  fitFeed();
}

/**
 * Past the height of the rest of the page, the moves column is cut short with
 * a Show more; only the wide layouts cap it (style.css), so elsewhere nothing
 * overflows and the button stays out of sight.
 */
function fitFeed() {
  if (movesBox.classList.contains("open")) return;
  movesBox.classList.toggle("overflows", feedBox.scrollHeight > feedBox.clientHeight + 1);
}

function toggleFeed() {
  const open = !movesBox.classList.contains("open");
  movesBox.classList.toggle("open", open);
  moreButton.textContent = open ? "Show less" : "Show more";
  moreButton.setAttribute("aria-expanded", String(open));
  if (open) return;
  fitFeed();
  if (movesBox.getBoundingClientRect().top < 0) movesBox.scrollIntoView({ block: "start" });
}

/** What kind of move it was, for its icon: home, claim, take, match or fortify. */
function moveKind(move) {
  if (move.tie) return "match";
  if (move.fortify) return "fortify";
  if (move.from) return "take";
  return nodeOf(move.nodeId).kind === "home" ? "home" : "claim";
}

// 16-unit line drawings, stroked in the mover's colour.
const MOVE_ICONS = {
  home: { label: "Claimed a home", d: "M2.5 8 8 3l5.5 5M4 6.75V13.5h8V6.75M6.8 13.5V10.5h2.4v3" },
  claim: { label: "Claimed a node", d: "M4 14V2.5M4 3h8.5l-2.25 2.75L12.5 8.5H4" },
  take: {
    label: "Took a node",
    d: "M2.5 2.5 10 10M8 12l4-4M10 10l3.5 3.5M13.5 2.5 6 10M4 8l4 4M6 10l-3.5 3.5",
  },
  match: { label: "Matched the holder", d: "M3.5 6h9M3.5 10h9" },
  fortify: { label: "Bettered their own score", d: "M3 14V2.5h2.5v2.25h1.5V2.5h2v2.25h1.5V2.5H13V14zM6.5 14v-3.5h3V14" },
};

function moveIcon(move) {
  const { label, d } = MOVE_ICONS[moveKind(move)];
  return svg("svg", {
    class: "move-icon", viewBox: "0 0 16 16", width: "20", height: "20", role: "img", "aria-label": label,
    style: `color:${inkFor(move.taker)}`,
  }, [svg("title", {}, [document.createTextNode(label)]), svg("path", { d })]);
}

// A swirl in the same 16-unit line style, drawn before the word "warp".
const WARP_SWIRL = "M6 8a2 2 0 0 1 4 0a4 4 0 0 1-8 0a6 6 0 0 1 12 0";

/** The word "warp", marked with its swirl and sheen wherever a move mentions it. */
const warpMark = () => el("span", { class: "warp" }, [
  svg("svg", { class: "warp-icon", viewBox: "0 0 16 16", "aria-hidden": "true" }, [svg("path", { d: WARP_SWIRL })]),
  "warp",
]);

/** One move as a sentence, its players in their colours and its node a link (to move `at`, if given). */
function moveParts(move, { at = null } = {}) {
  const who = playerLink(move.taker);
  const where = nodeLink(move.nodeId, { at });
  const by = move.warp ? [" by ", warpMark()] : [];
  if (move.tie) return [who, " matched ", playerLink(move.from), " on ", where, ", passage through it", ...by];
  if (move.fortify) return [who, " fortified ", where];
  if (move.from) return [who, " took ", where, " from ", playerLink(move.from), ...by];
  return [who, " claimed ", where, ...by];
}

/** Names as links in their colours: "a", "a and b", "a, b and c". */
function nameList(names) {
  return names.flatMap((name, i) =>
    [i === 0 ? "" : i === names.length - 1 ? " and " : ", ", playerLink(name)]).filter(Boolean);
}

/**
 * The move's score, and for a take or a fortification the score it beat, the
 * passage it ended (a match it displaced) and any warp it gave back.
 */
function scoreParts(move) {
  return [
    `, ${move.turns} turns · ${move.lost} lost`,
    move.was ? el("span", { class: "was", text: ` (was ${move.was.turns} · ${move.was.lost})` }) : null,
    ...(move.ended ? [", ending passage for ", ...nameList(move.ended)] : []),
    ...(move.warpBack ? [" · ", warpMark(), " back for ", ...nameList(move.warpBack)] : []),
  ].filter(Boolean);
}

/**
 * The week's best: who had the best score on the most of the week's maps,
 * whatever campaign they played in. Shown only once the week has more than
 * one campaign; with one, the standings below say who's winning.
 */
function drawBest() {
  bestBox.hidden = week_.campaigns.length < 2;
  if (bestBox.hidden) return;
  const maps = graph.nodes.length;
  const rows = week_.best.standings;
  const top = rows.slice(0, 5);
  const lead = rows[0] ? ` · ${rows[0].name}, best on ${rows[0].nodes} of ${maps}` : "";
  // Collapsed until asked for, so the map stays near the top; the minute's
  // redraw keeps it as the viewer left it.
  const open = bestBox.querySelector("details")?.open ? "" : null;
  clear(bestBox).append(el("details", { class: "best-fold", open }, [
    el("summary", {}, [
      el("h2", { class: "section-title", text: current ? "The week's best so far" : "The week's best" }),
      el("span", { class: "best-lead", text: lead }),
    ]),
    el("p", { class: "dim", text: `The best score on each of the week's ${maps} maps, whatever campaign it was posted in.` }),
    rows.length
      ? el("div", { class: "tally" }, top.map((row) => el("div", { class: "tally-row" }, [
        el("a", { class: "tally-name", href: userHref([row.name]), text: row.name }),
        el("span", { class: "tally-figs", text: `best on ${row.nodes} of ${maps}` }),
      ])))
      : el("p", { class: "empty", text: "Nobody has posted on this week's maps yet." }),
    ...(rows.length > top.length ? [el("p", { class: "dim", text: `…and ${rows.length - top.length} more.` })] : []),
  ]));
}

/**
 * One button per campaign this week, yours marked, and the new one when
 * offered; hidden while there is only one to pick.
 */
function drawCampaigns() {
  campaignsNav.hidden = pickable() < 2;
  if (campaignsNav.hidden) return;
  const seated = week_.seat.get(keyOf(me));
  const shownList = offersNew() ? [...week_.campaigns, null] : week_.campaigns;
  clear(campaignsNav).append(...shownList.map((campaign, index) => {
    const players = campaign ? campaign.homes.size : 0;
    const label = campaign
      ? `${campaignName(index)} · ${players} ${players === 1 ? "player" : "players"}` +
        (index === seated ? " · yours" : "")
      : `${campaignName(index)} · new`;
    const button = el("button", {
      type: "button", class: `btn${index === shown ? "" : " ghost"}`, "aria-pressed": String(index === shown), text: label,
    });
    button.addEventListener("click", () => showCampaign(index));
    return button;
  }));
}

/** Put campaign `index` on screen: its map, replay, standings and moves. */
function showCampaign(index, { keepPos = false } = {}) {
  const wasLive = live();
  shown = Math.max(0, Math.min(index, pickable() - 1));
  state = week_.campaigns[shown] ?? fold(graph, []);
  frames = weekHistory(graph, week_.scores[shown] ?? []);
  stopPlaying();
  pos = keepPos && !wasLive ? Math.min(pos, frames.length) : frames.length;
  const url = new URL(location.href);
  if (pickable() > 1) url.searchParams.set("campaign", String(shown + 1));
  else url.searchParams.delete("campaign");
  history.replaceState(null, "", url);
  redraw();
}

function drawStatus() {
  if (!current) { statusLine.textContent = "Final standings for that week."; return; }
  drawWeeks();
  const nowMs = Date.now();
  // Your moves left and your warp, when the campaign shown is yours; the
  // intro explains both, so the header only counts.
  const mine = me && showingMine();
  const purse = mine ? allowanceText(allowance(graph, state, me, nowMs), nowMs) : "";
  const warp = mine ? warpText(graph, state, me) : "";
  const say = offersNew() && shown < week_.campaigns.length
    ? `Every home here is taken: win any home to start ${campaignName(week_.campaigns.length)}, ` +
      "a parallel campaign with its own winner."
    : offersNew()
      ? "A fresh campaign on this week's graph: win any home to start it."
      : "Dashed cyan rings are nodes you can attempt.";
  statusLine.textContent = [purse, say, warp].filter(Boolean).join(" ");
}

const nodeOf = (nodeId) => graph.nodes.find((n) => n.id === nodeId) ?? { id: nodeId };
const refOf = (nodeId) => nodeRef(nodeOf(nodeId));
const homeName = (nodeId) => nodeOf(nodeId).name ?? String(nodeId);
const momentLabel = (ms) => new Date(ms).toLocaleString(undefined,
  { weekday: "short", hour: "2-digit", minute: "2-digit" });

/** The week's first and last instants on the chart: Monday to now, or to the close. */
function span() {
  const start = week.getTime();
  const end = current ? Math.min(Date.now(), weekAfter(week).getTime()) : weekAfter(week).getTime();
  return [start, Math.max(end, start + 1)];
}

function stopPlaying() {
  clearInterval(playing);
  playing = null;
}

/** Move the scrubber to `to` and redraw what follows from it. */
function seek(to, { keepPlaying = false } = {}) {
  pos = Math.max(0, Math.min(frames.length, to));
  if (!keepPlaying) stopPlaying();
  drawMap();
  drawDetail();
  drawReplay();
  drawTerritory();
}

function play() {
  if (playing) { stopPlaying(); drawReplay(); return; }
  if (live()) pos = 0;
  playing = setInterval(() => {
    seek(pos + 1, { keepPlaying: true });
    if (live()) { stopPlaying(); drawReplay(); }
  }, 700);
  seek(pos, { keepPlaying: true });
}

/**
 * The replay bar's controls, made once and only updated after: rebuilding the
 * scrubber while it is dragged would drop the drag after one step.
 */
let bar = null;
function replayBar() {
  if (bar) return bar;
  const step = (label, text, to) => {
    const button = el("button", { class: "btn", type: "button", "aria-label": label, title: label, text });
    button.addEventListener("click", () => seek(to()));
    return button;
  };
  const toggle = el("button", { class: "btn", type: "button" });
  toggle.addEventListener("click", play);
  const scrub = el("input", { type: "range", min: "0", step: "1", "aria-label": "Move" });
  scrub.addEventListener("input", () => seek(Number(scrub.value)));
  bar = {
    start: step("Back to the start", "⏮", () => 0),
    back: step("Previous move", "‹", () => pos - 1),
    toggle,
    next: step("Next move", "›", () => pos + 1),
    now: step("Now", "⏭", () => frames.length),
    scrub,
    caption: el("p", { class: "replay-caption", "aria-live": "polite" }),
  };
  replayBox.append(
    el("div", { class: "replay-controls" }, [bar.start, bar.back, toggle, bar.next, bar.now, scrub]),
    bar.caption,
  );
  return bar;
}

/** The replay bar under the map: play, step, a scrubber and what just happened. */
function drawReplay() {
  replayBox.hidden = !frames.length;
  if (!frames.length) return;
  const { start, back, toggle, next, now, scrub, caption } = replayBar();
  start.disabled = back.disabled = !pos;
  next.disabled = now.disabled = live();
  toggle.textContent = playing ? "❚❚" : "▶";
  toggle.setAttribute("aria-label", playing ? "Pause" : "Replay the week");
  toggle.title = playing ? "Pause" : "Replay the week, move by move";
  scrub.max = String(frames.length);
  if (Number(scrub.value) !== pos) scrub.value = String(pos);
  scrub.setAttribute("aria-valuetext", live() ? "Now" : `Move ${pos} of ${frames.length}`);
  // Every step, "now" included, says which move it shows: "now" is only the
  // last move, marked as the one moment the page is live.
  if (!pos) {
    clear(caption).append(`Before the first move · Move 0 of ${frames.length}`);
  } else {
    const { move } = frames[pos - 1];
    clear(caption).append(`${live() ? "Now · " : ""}Move ${pos} of ${frames.length} · ${momentLabel(move.at)} · `,
      ...moveParts(move), ...scoreParts(move));
  }
}

/** The latest frame at or before `ms`: what the map showed then. */
const frameAt = (ms) => {
  let index = 0;
  while (index < frames.length && frames[index].move.at <= ms) index += 1;
  return index;
};

/**
 * Field nodes held over the week, one stacked band per player in the
 * standings' order and their map colour, a step at each move. The unclaimed
 * rest is the empty space above, so the full height is the whole field.
 * Hovering reads a moment; a click or tap takes the map there.
 */
function drawTerritory() {
  const field = graph.nodes.filter((n) => n.kind !== "home").length;
  const bands = fieldCounts(graph, frames, state.standings.map((row) => row.key));
  territoryBox.hidden = !bands.length || !field;
  if (territoryBox.hidden) return;
  const width = Math.max(280, territoryBox.clientWidth || 640);
  const height = 170;
  const pad = { left: 28, right: 8, top: 10, bottom: 22 };
  const [t0, t1] = span();
  const plotW = width - pad.left - pad.right;
  const y = (n) => height - pad.bottom - (n / field) * (height - pad.top - pad.bottom);
  const counts = (band, i) => (i === 0 ? 0 : band.counts[i - 1]);
  const n = frames.length;
  // Frame i spans edges[i] to edges[i + 1] in plot pixels. By time, from its
  // move to the next (the last: to the chart's end); by move, one even step
  // each, so a busy evening is as wide as a quiet day.
  const byTime = (ms) => pad.left + ((ms - t0) / (t1 - t0)) * plotW;
  const byMove = (i) => pad.left + (i / (n + 1)) * plotW;
  const edges = axis === "time"
    ? [t0, ...frames.map((f) => f.move.at), t1].map(byTime)
    : Array.from({ length: n + 2 }, (_, i) => byMove(i));
  /** The frame under plot pixel `px`. */
  const frameAtPx = (px) => {
    if (axis === "time") return frameAt(t0 + ((px - pad.left) / plotW) * (t1 - t0));
    return Math.max(0, Math.min(n, Math.floor(((px - pad.left) / plotW) * (n + 1))));
  };

  const below = new Array(n + 1).fill(0);
  const names = [];
  const paths = bands.map((band) => {
    const top = [];
    const bottom = [];
    for (let i = 0; i <= n; i += 1) {
      const lo = below[i];
      const hi = lo + counts(band, i);
      top.push(`${edges[i]},${y(hi)}`, `${edges[i + 1]},${y(hi)}`);
      bottom.push(`${edges[i]},${y(lo)}`, `${edges[i + 1]},${y(lo)}`);
      below[i] = hi;
    }
    // Each band's name at its right-hand end where it is tall enough to hold it,
    // so a player is never told from another by colour alone.
    const lo = below.at(-1) - counts(band, n);
    if (y(lo) - y(below.at(-1)) >= 14) {
      names.push(svg("text", {
        class: "band-name", x: width - pad.right - 4, y: (y(lo) + y(below.at(-1))) / 2,
        "text-anchor": "end", "dominant-baseline": "central",
      }, [document.createTextNode(band.name)]));
    }
    return svg("polygon", {
      class: "band", points: [...top, ...bottom.reverse()].join(" "), fill: fillFor(band),
    }, [svg("title", {}, [document.createTextNode(band.name)])]);
  });

  // Gridlines at half and all of the field.
  const grid = [0.5, 1].map((share) => {
    const k = Math.round(field * share);
    return [
      svg("line", { class: "grid", x1: pad.left, x2: width - pad.right, y1: y(k), y2: y(k) }),
      svg("text", { class: "axis", x: pad.left - 4, y: y(k), "text-anchor": "end", "dominant-baseline": "central" },
        [document.createTextNode(String(k))]),
    ];
  }).flat();
  // Ticks: Monday to Sunday in UTC like the week itself, or every few moves.
  const ticks = [];
  const tick = (px, label, line, at = px + 2, anchor = "start") => {
    ticks.push(svg("text", { class: "axis", x: at, y: height - 6, "text-anchor": anchor },
      [document.createTextNode(label)]));
    if (line) ticks.push(svg("line", { class: "grid", x1: px, x2: px, y1: pad.top, y2: height - pad.bottom }));
  };
  if (axis === "time") {
    for (let d = 0; d < 7 && t0 + d * 86400000 <= t1; d += 1) {
      const ms = t0 + d * 86400000;
      tick(byTime(ms), new Date(ms).toLocaleDateString(undefined, { weekday: "short", timeZone: "UTC" }), d > 0);
    }
  } else {
    const fit = Math.max(1, Math.floor(plotW / 48));    // labels about 48px apart at most
    const every = [1, 2, 5, 10, 20, 25, 50, 100, 200, 500].find((e) => (n + 1) / e <= fit) ?? 1000;
    // A move's number sits under the middle of its step, where the cursor stands on it.
    for (let i = 0; i <= n; i += every) tick(byMove(i), String(i), i > 0, (byMove(i) + byMove(i + 1)) / 2, "middle");
  }

  // Where the replay stands: by time, the moment of its move (or now); by move, the middle of its step.
  const cursorX = axis === "time"
    ? (live() ? byTime(t1) : edges[pos])
    : (edges[pos] + edges[pos + 1]) / 2;
  const cursor = svg("line", {
    class: "cursor", x1: cursorX, x2: cursorX, y1: pad.top - 4, y2: height - pad.bottom,
  });
  const hover = svg("line", { class: "hover", x1: 0, x2: 0, y1: pad.top - 4, y2: height - pad.bottom, visibility: "hidden" });
  const chart = svg("svg", {
    width, height, viewBox: `0 0 ${width} ${height}`, role: "img",
    "aria-label": `Field nodes held over the week ${axis === "time" ? "by time" : "move by move"}, out of ${field}. ` +
      bands.map((band) => `${band.name}: ${band.counts.at(-1)} now, most ${Math.max(...band.counts)}`).join("; "),
  }, [...grid, ...paths, ...names, ...ticks, cursor, hover]);

  const tip = el("div", { class: "territory-tip", hidden: "" });
  const pxAt = (event) => {
    const box = chart.getBoundingClientRect();
    return Math.max(pad.left, Math.min(width - pad.right, ((event.clientX - box.left) / box.width) * width));
  };
  chart.addEventListener("pointermove", (event) => {
    const px = pxAt(event);
    const index = frameAtPx(px);
    hover.setAttribute("x1", px);
    hover.setAttribute("x2", px);
    hover.setAttribute("visibility", "visible");
    const title = axis === "time"
      ? momentLabel(t0 + ((px - pad.left) / plotW) * (t1 - t0))
      : index ? `Move ${index} · ${momentLabel(frames[index - 1].move.at)}` : "Before the first move";
    const held = bands.map((band) => [band, counts(band, index)]).filter(([, k]) => k);
    clear(tip).append(
      el("strong", { text: title }),
      ...(held.length
        ? held.sort((a, b) => b[1] - a[1]).map(([band, k]) => el("div", {}, [
          el("span", { class: "swatch", style: `background:${fillFor(band)}`, "aria-hidden": "true" }),
          `${band.name} ${k}`]))
        : [el("div", { text: "Nothing taken yet" })]),
    );
    tip.hidden = false;
    const left = (event.clientX - territoryBox.getBoundingClientRect().left);
    tip.style.left = `${Math.min(left + 12, territoryBox.clientWidth - tip.offsetWidth)}px`;
  });
  chart.addEventListener("pointerleave", () => { tip.hidden = true; hover.setAttribute("visibility", "hidden"); });
  chart.addEventListener("click", (event) => seek(frameAtPx(pxAt(event))));

  const switcher = el("div", { class: "axis-switch", role: "group", "aria-label": "Chart across" },
    [["time", "Time"], ["move", "Moves"]].map(([value, label]) => {
      const button = el("button", {
        type: "button", class: `btn${axis === value ? "" : " ghost"}`, "aria-pressed": String(axis === value), text: label,
      });
      button.addEventListener("click", () => {
        axis = value;
        try { localStorage.setItem(AXIS_KEY, value); } catch { /* storage blocked: back to time next visit */ }
        drawTerritory();
      });
      return button;
    }));

  clear(territoryBox).append(
    el("div", { class: "territory-head" }, [
      el("h3", { class: "territory-title", text: `Field nodes held, of ${field}` }), switcher]),
    chart, tip,
    el("p", { class: "territory-note", text: "Hover to read a moment; click to show it on the map." }),
  );
}

function redraw() {
  drawBest();
  drawCampaigns();
  drawStatus();
  drawMap();
  drawDetail();
  drawReplay();
  drawStandings();
  drawTerritory();
  drawFeed();
}

/**
 * Once a minute on the live week, so a grace countdown moves without a reload.
 * When the week closes with the page open, the page becomes that week's final
 * standings, read afresh so the last moves before the close are in them.
 */
function tick() {
  if (Date.now() < weekAfter(week).getTime()) {
    redraw();
    return;
  }
  current = false;
  clearInterval(ticker);
  drawWeeks();
  fetchWeek();
}

/** Read the week's map and moves, and draw them. */
async function fetchWeek() {
  try {
    const day = weekParam(week);
    const reads = weekQueries(day);
    const [rows, posted, games] = await Promise.all([
      select(reads.graph),
      select(reads.scores),
      select(`campaign_games?select=node_id,game_key&week_start=${eq(day)}`).catch(() => []),
    ]);
    if (!rows.length) {
      mapBox.classList.remove("loading");
      clear(mapBox).append(el("p", { class: "empty", text: current
        ? "This week's map hasn't been made yet — it appears within the hour after Monday 00:00 UTC."
        : "There was no campaign that week." }));
      return;
    }
    graph = rows[0].graph;
    week_ = foldWeek(graph, posted);
    document.getElementById("intro-allowance").hidden = perDay(graph) === null;
    boards = new Map(games.map((row) => [row.node_id, row.game_key]));
    // Your own campaign first (or the one a home win would seat you in); on a
    // refresh, stay on the campaign and, unless watching "now", the move shown.
    const first = shown === null;
    // Stay where the scrubber was; a new move arriving while you watch "now" shows it.
    showCampaign(first ? Math.min(myCampaign(), week_.campaigns.length - 1) : shown, { keepPos: !first });
  } catch (err) {
    mapBox.classList.remove("loading");
    showError(mapBox, err.message);
  }
}

async function load() {
  mountNav();
  foldIntro();
  moreButton.addEventListener("click", toggleFeed);
  new ResizeObserver(fitFeed).observe(feedBox);
  drawWeeks();
  if (!configured()) {
    showError(mapBox, "This leaderboard isn't connected to its database yet — see leaderboard/README.md.");
    return;
  }
  await fetchWeek();
  if (current && graph) ticker = setInterval(tick, 60000);
  let width = territoryBox.clientWidth;
  addEventListener("resize", () => {
    if (!graph || territoryBox.clientWidth === width) return;
    width = territoryBox.clientWidth;
    drawTerritory();
  });
}

load();
