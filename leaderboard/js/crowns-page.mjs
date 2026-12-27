import { configured, inList, select } from "./api.mjs";
import { campaignMark } from "./campaign.mjs";
import { dailyMark, dayParam } from "./daily.mjs";
import {
  campaignBadge, clear, dailyBadge, el, mapSummary, relativeTime, showError, userHref,
} from "./format.mjs";
import {
  crownTable, parseWeek, stealFeed, stealMargin, weekAfter, weekBefore, weekParam, weekStart,
} from "./crowns.mjs";
import { mountNav } from "./nav.mjs";

const weeksNav = document.getElementById("weeks");
const target = document.getElementById("standings");
const feedTitle = document.getElementById("feed-title");
const feedBox = document.getElementById("feed");

const UNDEFINED_COLUMN = "42703";   // Postgres's code for it, passed on by PostgREST

const now = new Date();
const thisWeek = weekStart(now);
const week = parseWeek(new URLSearchParams(location.search).get("week"), now);
const current = week.getTime() === thisWeek.getTime();

/** "21 Sep" — a week's Monday, as the navigator labels it. */
const dayLabel = (date) =>
  date.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });

const weekHref = (start) =>
  start.getTime() === thisWeek.getTime() ? "crowns.html" : `crowns.html?week=${weekParam(start)}`;

function drawWeeks() {
  const label = current ? "This week" : `Week of ${dayLabel(week)}`;
  clear(weeksNav).append(
    el("a", { class: "btn", href: weekHref(weekBefore(week)), "aria-label": "Previous week", text: "‹" }),
    el("span", { class: "week-label", text: label }),
    current
      ? el("span", { class: "btn ghost", "aria-hidden": "true", text: "›" })
      : el("a", { class: "btn", href: weekHref(weekAfter(week)), "aria-label": "Next week", text: "›" }),
  );
}

function figures(row) {
  const crowns = `${row.crowns} ${row.crowns === 1 ? "crown" : "crowns"}`;
  const steals = `${row.steals} ${row.steals === 1 ? "steal" : "steals"}`;
  return `${crowns} · ${steals}`;
}

function drawStandings(rows) {
  target.classList.remove("loading");
  if (!rows.length) {
    clear(target).append(el("p", { class: "empty" }, [
      "No contested maps yet. Find a map somebody else has posted on in ",
      el("a", { href: "index.html", text: "the list" }),
      " and beat it.",
    ]));
    return;
  }
  clear(target).append(el("div", { class: "tally" }, rows.map((row) =>
    el("div", { class: "tally-row" }, [
      el("a", { class: "tally-name", href: userHref([row.name]), text: row.name }),
      el("span", { class: "tally-figs", text: figures(row) }),
    ]))));
}

/**
 * The week's steals. `lost` is newer than the view, and a deploy can run ahead
 * of schema.sql, so a board without the columns is asked for the rest.
 */
async function weekSteals() {
  const from = encodeURIComponent(week.toISOString());
  const to = encodeURIComponent(weekAfter(week).toISOString());
  const query = (columns) => select(
    `crown_steals?select=game_key,submitted_at,taker_name,from_name,turns,from_turns${columns}` +
      `&submitted_at=gte.${from}&submitted_at=lt.${to}&order=submitted_at.desc`,
  );
  try {
    return await query(",lost,from_lost");
  } catch (err) {
    if (err.code !== UNDEFINED_COLUMN) throw err;
    return query("");
  }
}

/**
 * What the feed says about each stolen map, by game_key: `games`, its row;
 * `campaigns` and `dailies`, the badge for the campaign node or daily it was
 * (the latest, if more than one). Those two are quiet on failure, as on a map's
 * own page: a board without the views just shows no badge.
 */
async function stolenMaps(steals) {
  const keys = [...new Set(steals.map((steal) => steal.game_key))];
  if (!keys.length) return { games: new Map(), campaigns: new Map(), dailies: new Map() };
  const among = `game_key=${inList(keys)}`;
  const [games, nodes, days] = await Promise.all([
    select(`games?select=game_key,mode,players,nodes,seed,settings_json&${among}`),
    select(`campaign_games?select=game_key,week_start,node_id,kind,node_name&${among}&order=week_start.asc`)
      .catch(() => []),
    select(`daily_games?select=game_key,day,kind&${among}&order=day.asc`).catch(() => []),
  ]);
  // Oldest first, so a map's latest row is the one its key keeps.
  const byKey = (rows, value) => new Map(rows.map((row) => [row.game_key, value(row)]));
  const today = dayParam(now);
  return {
    games: byKey(games, (game) => game),
    campaigns: byKey(nodes, (node) => campaignMark(node, thisWeek)),
    dailies: byKey(days, (day) => dailyMark(day, today)),
  };
}

function feedItem(steal, maps) {
  const game = maps.games.get(steal.game_key);
  return el("li", { class: "steal" }, [
    el("a", { href: userHref([steal.taker_name]), text: steal.taker_name }),
    " took ",
    el("a", {
      href: `game.html?key=${encodeURIComponent(steal.game_key)}`,
      text: game ? mapSummary(game) : "a map",
    }),
    " from ",
    el("a", { href: userHref([steal.from_name]), text: steal.from_name }),
    `, ${stealMargin(steal)} `,
    el("span", { class: "when", text: relativeTime(steal.submitted_at) }),
    el("div", { class: "card-tags" }, [
      campaignBadge(maps.campaigns.get(steal.game_key)), dailyBadge(maps.dailies.get(steal.game_key)),
    ]),
  ]);
}

function drawFeed(steals, maps) {
  feedTitle.textContent = current ? "Steals this week" : `Steals, week of ${dayLabel(week)}`;
  clear(feedBox).append(steals.length
    ? el("ol", { class: "steals" }, stealFeed(steals).map((steal) => feedItem(steal, maps)))
    : el("p", { class: "empty", text: current ? "Nothing stolen yet this week." : "Nothing was stolen that week." }));
}

async function load() {
  mountNav();
  drawWeeks();
  if (!configured()) {
    showError(target, "This leaderboard isn't connected to its database yet — see leaderboard/README.md.");
    return;
  }
  try {
    const [holders, steals] = await Promise.all([
      select("crown_holders?select=game_key,user_name"),
      weekSteals(),
    ]);
    const maps = await stolenMaps(steals);
    drawStandings(crownTable(holders, steals));
    drawFeed(steals, maps);
  } catch (err) {
    target.classList.remove("loading");
    showError(target, err.message);
  }
}

load();
