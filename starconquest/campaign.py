"""Is the setup about to be played one of this week's campaign nodes?

The weekly campaign (``leaderboard/campaign.html``) is a meta-map of
challenges, and a win on a node is a campaign move only under its rules: next
to a node you hold, or to (or on) one held within the last half hour. Those rules live in
one place, ``leaderboard/js/campaign.mjs``, and this module never repeats
them. It asks the site (``/api/campaign``, which runs that same code) what a
win here would do for this player right now, then shows the answer: a confirm
before Start (``menu``) and a reminder heading the side panel (``render``).

The grace only covers a game started while the player still had access to the
node, so the game says which game is asking: the menu asks for a game about to
start (``starting=1``), and the answer it got at Start is stamped on the match
(``stamp``, ``Ui.campaign_start``), asked with during play (``start=``) and
posted with the score (``Challenge.campaign``). The board decides what each
stamp means; this module only carries it.

The one timer, the grace after losing this node or a neighbour, arrives as an absolute time
on the *server's* clock, alongside the server's own ``now``, and is counted
down here from the moment the answer landed (``time.monotonic``), so a phone
with its clock set wrong still counts the right number of minutes.

Nothing here is load-bearing, in the same way as ``share``: off the web, or
with the board unreachable, there is simply no status, and the game plays
exactly as it would have. A lookup never blocks a frame or a Start press.
Like ``share``, it only reads: a lookup sends the setup's own token and the
name this browser already gave the board (``webstore.pbp_name``), and
nothing else.

Pure core: no pygame.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import math
import time
from dataclasses import dataclass
from urllib.parse import urlencode

from . import pbp, webstore
from .paths import LEADERBOARD_CAMPAIGN_PATH, WEB_CAMPAIGN_NODES_KEY, is_web
from .settings import Settings

# How long a setup must sit unchanged on the menu before it is looked up, so
# stepping through seeds doesn't fire a request per press.
SETTLE_S = 0.6
# How often a node already found is asked about again, menu or game, so a
# neighbour lost mid-game starts its grace countdown without a reload.
REFRESH_S = 120.0
# How many nodes are remembered by name (`remember`): a few weeks' worth.
REMEMBER_MAX = 60


@dataclass(frozen=True)
class Near:
    """A node of the neighbourhood the board sends with its answer (``around``):
    the node asked about, or one a lane away, as a game started on it now."""

    node_id: int
    kind: str
    crater: str
    x: float
    y: float
    r: float                       # its circle's radius on the map (`nodeRadius`)
    text: str                      # what is written in its circle: its systems, or "?"
    hue: int | None                # its holder's colour (`playerHue`), None for nobody
    holder: str                    # who holds it, blank for nobody
    beat: tuple[int, int] | None   # the holder's (turns, lost)
    why: str                       # attemptStatus's reason for a game started there now
    can: bool                      # would a win there be a move?
    setup: dict                    # its stored setup (`Settings.from_dict`), what a press plays
    dots: tuple[int, ...] = ()     # the colours of everyone else with passage through it (a tie)
    # Your moves left and when the next arrive (server ms), as `Status`'s:
    # None for a week without an allowance, or a grace move, which spends none.
    left: int | None = None
    next_at: float | None = None

    @property
    def name(self) -> str:
        return self.crater or f"{'Home' if self.kind == 'home' else 'Node'} {self.node_id}"


@dataclass(frozen=True)
class Status:
    """What the board said about one node, for one player, at one moment."""

    node_id: int
    kind: str                      # "home" | "field"
    why: str                       # attemptStatus's reason, see campaign.mjs
    can: bool                      # would a win posted now be a move?
    server_now: float              # the server's clock when it answered, ms
    received: float                # time.monotonic() when the answer landed
    grace_until: float | None = None   # server ms: post by then, or it isn't a move
    beat: tuple[int, int, str] | None = None   # (turns, lost, holder) to beat
    crater: str = ""               # the node's name, a lunar crater; blank on older weeks
    # The node and its neighbours (`Near`, the node first) and the lanes among
    # them, for the win screen; empty from an older board.
    around: tuple[Near, ...] = ()
    lanes: tuple[tuple[int, int], ...] = ()
    week: str = ""                 # the week's first day, "2026-11-23"; blank from an older board
    # Moves left in the week's allowance, None for a week without one (or a
    # grace move, which spends nothing); and when the next day's arrive,
    # server ms, None on the week's last day.
    left: int | None = None
    next_at: float | None = None

    @property
    def mine(self) -> bool:
        """Is the node yours (a field node or your home)?"""
        return self.why in ("own", "own-home")

    @property
    def name(self) -> str:
        """The node as the board heads it: its crater, or "Home 3" / "Node 7"."""
        return self.crater or f"{'Home' if self.kind == 'home' else 'Node'} {self.node_id}"

    @property
    def heading(self) -> str:
        """"Campaign: Mädler", or "Campaign node 7" for an unnamed node."""
        return f"Campaign: {self.crater}" if self.crater else f"Campaign {self.name.lower()}"

    def left_ms(self, target: float | None, now: float | None = None) -> float | None:
        """Milliseconds until ``target`` (server ms), counted on our own clock
        from when the answer landed; None for no target."""
        if target is None:
            return None
        now = time.monotonic() if now is None else now
        return target - (self.server_now + (now - self.received) * 1000)


def parse(text: str, received: float) -> Status | None:
    """The endpoint's JSON, or None for anything that isn't a node answer.

    Tolerant like every reader of an untrusted body here: a shape it doesn't
    recognise is "no status", never an exception on a frame.
    """
    try:
        body = json.loads(text)
        node, status = body["node"], body["status"]
        beat = status.get("beat")

        def ms(value):
            return float(value) if isinstance(value, (int, float)) else None

        return Status(
            node_id=int(node["id"]),
            kind=str(node.get("kind", "field")),
            why=str(status.get("why", "")),
            can=bool(status.get("can")),
            server_now=float(body["now"]),
            received=received,
            grace_until=ms(status.get("graceUntil")),
            beat=(int(beat["turns"]), int(beat["lost"]), str(beat.get("name", "")))
            if isinstance(beat, dict) else None,
            crater=str(node.get("name") or ""),
            week=str(body.get("week_start") or ""),
            left=status["left"] if type(status.get("left")) is int else None,
            next_at=ms(status.get("nextAt")),
            **_around(body.get("around")),
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def _around(raw) -> dict:
    """``Status``'s ``around`` and ``lanes`` from the answer's ``around``, or
    neither: a neighbourhood it can't read is left out, never the answer."""
    try:
        nodes = []
        for n in raw["nodes"]:
            held, status = n.get("holder"), n["status"]
            nodes.append(Near(
                node_id=int(n["id"]), kind=str(n.get("kind", "field")), crater=str(n.get("name") or ""),
                x=float(n.get("x", 0)), y=float(n.get("y", 0)), r=float(n.get("r", 20)),
                text=str(n.get("text", "")),
                hue=int(held["hue"]) if isinstance(held, dict) and held.get("hue") is not None else None,
                holder=str(held.get("name", "")) if isinstance(held, dict) else "",
                beat=(int(held["turns"]), int(held["lost"])) if isinstance(held, dict) else None,
                why=str(status.get("why", "")), can=bool(status.get("can")),
                setup=dict(n.get("settings") or {}),
                left=status["left"] if type(status.get("left")) is int else None,
                next_at=float(status["nextAt"]) if isinstance(status.get("nextAt"), (int, float)) else None,
                dots=tuple(int(p["hue"]) for p in n.get("passage") or () if isinstance(p, dict) and "hue" in p)))
        ids = {n.node_id for n in nodes}
        lanes = tuple((int(a), int(b)) for a, b in raw.get("lanes", ()) if int(a) in ids and int(b) in ids)
        return {"around": tuple(nodes), "lanes": lanes}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}


def minutes(ms: float) -> str:
    """'34 min', '1 h 05 min', rounded up, the board's own `waitLabel`."""
    total = max(1, math.ceil(ms / 60000))
    if total < 60:
        return f"{total} min"
    return f"{total // 60} h {total % 60:02d} min"


def _live(status: Status, target: float | None, now: float | None) -> float | None:
    left = status.left_ms(target, now)
    return left if left is not None and left > 0 else None


def utc_time(ms: float) -> str:
    """'00:00 UTC': when a day's moves arrive, the board's `utcTime`."""
    return dt.datetime.fromtimestamp(ms / 1000, dt.UTC).strftime("%H:%M UTC")


def moves_left(left: int) -> str:
    return f"{left} move{'' if left == 1 else 's'} left"


# attemptStatus's answer for a field node out of reach that the week's one
# warp would take you onto; stamped at Start, it is how the board knows the
# game was played as the warp.
WARP = "warp"


def broke(status: Status) -> bool:
    """Would a win here be a move, but for the allowance having none left?"""
    return status.left == 0 and status.why in ("spent", "own", "passage", WARP)


def _next_moves(status: Status, now: float | None) -> str:
    """When the next moves arrive, for a sentence in the confirm."""
    if status.next_at is None:
        return "You've used this week's moves, and there are no more this week."
    wait = _live(status, status.next_at, now)
    when = f" (in {minutes(wait)})" if wait is not None else ""
    return f"You've used this week's moves so far. More arrive at {utc_time(status.next_at)}{when}."


# Why a win here would not be a move, in the confirm's words.
_NOT_A_MOVE = {
    "home-taken": "This home is already claimed, and homes can't be taken.",
    "has-home": "You already have a home this week.",
    "no-home": "You haven't claimed a home this week, and a node is only taken "
               "from next to one you hold.",
    "not-adjacent": "You don't hold a node next to this one.",
    "late-start": "You've lost this node or the one next to it, and the grace "
                  "only covers a game started before that.",
}

# What a win would have done, had there been a move left for it.
_WOULD_HAVE = {
    "spent": "A win here won't be a campaign move.",
    "own": "A better score here won't fortify it.",
    "passage": "A better score here won't take it.",
    WARP: "A win here won't take it, so your warp stays unused.",
}


def confirm(status: Status | None, now: float | None = None) -> tuple[str, list[str]] | None:
    """(title, lines) for the confirm before Start, or None when nothing needs
    saying: not a node, a plain open move, your own node, or no name to judge by.
    """
    if status is None:
        return None
    title = status.heading
    if broke(status):
        return title, [_WOULD_HAVE[status.why], _next_moves(status, now),
                       "It still posts as an ordinary score."]
    if status.why in ("no-name", "own", "own-home"):
        return None
    if not status.can:
        reason = _NOT_A_MOVE.get(status.why)
        if reason is None:
            return None
        return title, [
            "A win here won't be a campaign move.",
            reason,
            "It still posts as an ordinary score.",
        ]
    if status.why == WARP:
        lines = ["You can't reach this node, so a win here uses your warp.",
                 "Once a week, a win on a node you can't reach still counts."]
        if status.beat is not None:
            turns, lost, holder = status.beat
            lines.append(f"Held by {holder}: beat {turns} turns, {lost} lost to take it, or match it to pass through.")
            lines.append("A win that does neither leaves your warp unused.")
        return title, lines
    if status.why != "grace":
        return None
    grace = _live(status, status.grace_until, now)
    if grace is None:
        return title, ["A win here won't be a campaign move.",
                       "The half hour after losing it or the node next to it is up."]
    lines = [f"Post a win within {minutes(grace)} or it won't be a move.",
             "You've lost this node or the one next to it, and a win here",
             "only counts for half an hour after."]
    if status.beat is not None:
        turns, lost, holder = status.beat
        lines.append(f"Held by {holder}: beat {turns} turns, {lost} lost.")
    return title, lines


def label(status: Status | None, now: float | None = None) -> str | None:
    """The side panel's one-line campaign reminder, or None for no node."""
    if status is None:
        return None
    name = status.name
    if broke(status):
        until = f" until {utc_time(status.next_at)}" if status.next_at is not None else " this week"
        return f"{name}: no moves left{until}"
    counted = status.left is not None and status.why in ("own", "adjacent", "passage", WARP)
    return _label(status, name, now) + (f" · {moves_left(status.left)}" if counted else "")


def _label(status: Status, name: str, now: float | None) -> str:
    if status.why in ("own", "own-home"):
        if status.beat is not None:
            turns, lost, _holder = status.beat
            return f"{name}: yours, beat {turns}t / {lost} lost"
        return f"{name}: yours"
    if status.why == "no-name":
        return status.heading
    if not status.can:
        return f"{name}: not a move"
    if status.why == "grace":
        grace = _live(status, status.grace_until, now)
        if grace is None:
            return f"{name}: grace over"
        if status.beat is not None:
            turns, lost, _holder = status.beat
            return f"{name}: post within {minutes(grace)}, beat {turns}t / {lost} lost"
        return f"{name}: post within {minutes(grace)}"
    by = " by warp" if status.why == WARP else ""
    if status.beat is not None:
        turns, lost, holder = status.beat
        who = f"{holder}'s " if holder else ""
        return f"{name}: beat {who}{turns}t / {lost} lost{by}"
    return f"{name}: open{by}"


def enabled() -> bool:
    """Only the web build asks. It shares the board's origin and the name the
    board knows the player by; a desktop build has neither by default."""
    return is_web() and bool(webstore.leaderboard_url(LEADERBOARD_CAMPAIGN_PATH))


def lookup_token(settings: Settings) -> str | None:
    """The token to ask about, or None for a setup that can't be a node: a
    campaign node always has a concrete seed and is never hand-drawn."""
    if settings.seed is None or settings.custom_map is not None:
        return None
    return settings.to_token()


def stamp(status: Status | None) -> str:
    """What to stamp a match with as it starts: the board's answer for this
    node, or blank when there was none to give."""
    return status.why if status is not None else ""


def query(token: str, name: str, start: str | None) -> str:
    """The lookup's query string. ``start`` None asks for a game about to
    begin; a string is the stamp of the one under way, blank for unstamped."""
    params = {"token": token, "name": name}
    if start is None:
        params["starting"] = "1"
    elif start:
        params["start"] = start
    return urlencode(params)


def fetch(token: str, name: str, start: str | None = None) -> pbp.Request | None:
    """Start one lookup. None if it can't be attempted."""
    endpoint = webstore.leaderboard_url(LEADERBOARD_CAMPAIGN_PATH)
    if not endpoint:
        return None
    return pbp.request(f"{endpoint}?{query(token, name, start)}")


def _kept() -> dict[str, tuple[str, str]]:
    """Challenge key -> ``(week, node name)``, oldest first."""
    try:
        data = json.loads(webstore.get(WEB_CAMPAIGN_NODES_KEY) or "{}")
    except ValueError:
        return {}
    return {key: (value[0], value[1]) for key, value in (data.items() if isinstance(data, dict) else ())
            if isinstance(value, list) and len(value) == 2 and all(isinstance(v, str) for v in value)}


def remember(settings: Settings, status: Status) -> None:
    """Keep that ``settings`` is ``status``'s node. Only its name: where the
    node stands is asked afresh each time."""
    if not status.week:
        return
    kept, key, node = _kept(), settings.challenge_key(), (status.week, status.name)
    if kept.get(key) == node:
        return
    kept.pop(key, None)
    kept[key] = node
    newest = list(kept.items())[-REMEMBER_MAX:]
    webstore.set(WEB_CAMPAIGN_NODES_KEY, json.dumps(dict(newest), separators=(",", ":")))


def node_of(settings: Settings) -> tuple[str, str]:
    """``(week, node name)`` of the campaign node ``settings`` is known to be,
    or ``("", "")``."""
    return _kept().get(settings.challenge_key(), ("", ""))


class Watcher:
    """Keeps ``status`` current for whatever setup it is pumped with.

    Pumped once a frame by the menu (with the setup being edited) and by the
    game (with the one being played, and its ``start`` stamp). A changed setup
    drops the old status at once, so a confirm is never raised from the
    previous setup's answer; it is looked up once it has settled, then
    refreshed every ``REFRESH_S``. A changed ``start`` (into a game, or back to
    the menu) keeps the status but asks again at once.

    A frame costs a field-by-field comparison with the setup last seen, nothing
    more: the token (deflated and base64'd) is only rebuilt when that differs,
    and ``enabled`` is asked once, since neither the platform nor the board's
    origin changes while the page is open.
    """

    def __init__(self) -> None:
        self.status: Status | None = None
        self._token: str | None = None
        self._request: pbp.Request | None = None
        self._changed = 0.0
        self._asked: float | None = None
        self._enabled: bool | None = None
        self._seen: Settings | None = None
        self._start: str | None = None

    def ask_again(self) -> None:
        """Ask about the setup at the next pump rather than at the next
        refresh: a score was just posted that may have taken the node. A
        lookup still in flight was asked before it, so it is dropped."""
        if self._asked is not None:
            self._asked, self._request = -math.inf, None

    def pump(self, settings: Settings, now: float | None = None,
             start: str | None = None) -> None:
        """``start`` None for a game about to begin (the menu), else the
        stamp of the one being played."""
        if self._enabled is None:
            self._enabled = enabled()
        if not self._enabled:
            return
        now = time.monotonic() if now is None else now
        if start != self._start:
            self._start, self._request = start, None
            if self._asked is not None:
                self._asked = now - REFRESH_S
        if settings != self._seen:
            # A copy, because the menu edits its Settings in place.
            self._seen = copy.deepcopy(settings)
            token = lookup_token(settings)
            if token != self._token:
                self._token, self.status, self._request = token, None, None
                self._changed, self._asked = now, None
        if self._request is not None:
            state, body = self._request.poll()
            if state == pbp.PENDING:
                return
            self._request = None
            if state == pbp.OK:
                self.status = parse(body, now)
                if self.status is not None:
                    remember(settings, self.status)
            elif state == pbp.MISSING:
                self.status = None     # not a node (any more): nothing to show
            # Any other failure keeps the last answer rather than flickering it.
            return
        if self._token is None:
            return
        due = (now - self._changed >= SETTLE_S) if self._asked is None else (now - self._asked >= REFRESH_S)
        if due:
            self._asked = now
            self._request = fetch(self._token, webstore.pbp_name(), self._start)


def _says(n: Near) -> str:
    """Where a node on the win screen's map stands for you, in the caption's
    words: the board's `attemptLines`, shortened."""
    if n.why == "grace":
        return "yours to retake"
    if n.why == "passage" and n.beat is not None:
        turns, lost = n.beat
        take = "beat it to take it" if n.can else f"beat it to take it once you have a move{_until(n)}"
        return f"{n.holder}'s, matched at {turns}t / {lost} lost: you can move on from it, {take}{_count(n)}"
    if n.can:
        by = ", using your warp" if n.why == WARP else ""
        if n.beat is not None:
            turns, lost = n.beat
            return f"{n.holder}'s, beat {turns}t / {lost} lost to take it{by}{_count(n)}"
        return f"open, a win takes it{by}{_count(n)}"
    if n.why == "own":
        held = f"yours at {n.beat[0]}t / {n.beat[1]} lost" if n.beat is not None else "yours"
        if n.left == 0:
            return f"{held}, but no moves left{_until(n)}: a better score won't fortify it till then"
        return f"{held}, a better score fortifies it{_count(n)}"
    if n.why in ("spent", WARP):
        return f"no moves left{_until(n)}"
    return _BLOCKED.get(n.why, "not a move for you now")


def _count(n: Near) -> str:
    """" (2 moves left)" after a move that would spend one, blank on a week
    without an allowance."""
    return f" ({moves_left(n.left)})" if n.left else ""


def _until(n: Near) -> str:
    """" until 00:00 UTC" when the next moves arrive, " this week" when none do."""
    return f" until {utc_time(n.next_at)}" if n.next_at is not None else " this week"


def _versus(here: Near, result: tuple[int, int] | None) -> str:
    """This game's win against the score held on the node it was played on:
    " This game: 17t / 15 lost, short of it." Blank for no win."""
    if result is None:
        return ""
    turns, lost = result
    game = f" This game: {turns}t / {lost} lost"
    if here.beat is None:
        return f"{game}."
    if result < here.beat:          # fewer turns, then fewer lost: the board's compareScores
        return f"{game}, better than it."
    return f"{game}, level with it." if result == here.beat else f"{game}, short of it."


# Why a win on a node of the win screen's map would not be a move.
_BLOCKED = {
    "own-home": "your home, which can't be taken",
    "home-taken": "a claimed home, and homes can't be taken",
    "has-home": "a home, and you already have one this week",
    "not-adjacent": "not next to anything you hold yet",
    "no-home": "claim a home first",
    "late-start": "you've lost your way in here, and a game started now won't take it",
    "no-name": "post a score once so the board knows you",
}


def node_key(node_id: int) -> str:
    """A node's key on the win screen's map, and the action a press sends."""
    return f"node_{node_id}"


def playable(status: Status | None) -> dict[int, Near]:
    """The nodes a second press on the win screen's graph plays: those a win
    on would be a move, and your own field nodes, whose score a win betters."""
    if status is None or not status.around:
        return {}
    return {n.node_id: n for n in status.around if n.can or n.why == "own"}


def pickable(status: Status | None) -> set[int]:
    """The nodes a press on the win screen's graph selects: every one drawn."""
    return {n.node_id for n in status.around} if status is not None else set()


def graph(status: Status | None, pick: int | None = None,
          result: tuple[int, int] | None = None) -> dict | None:
    """The end screen's picture of the campaign node just played and its
    neighbours, drawn as the board's campaign page draws the week's map
    (`webapp/js/campaignmap.mjs`): circles at their map positions in their
    holders' colours, the node played ringed in gold, a dot for each player
    with passage through a node, a neighbour a win on would be a move ringed
    as open, the pick selected; and a caption naming the pick and where it
    stands for you, or with no pick, where the node played stands, its score
    against this game's ``result`` (turns, lost; None for no win). None when
    the board sent no neighbourhood. A press on any node picks it; a second
    plays it when that is `playable` (`play.over_node`)."""
    if status is None or not status.around:
        return None
    can = playable(status)
    here = status.around[0]
    nodes = []
    for i, n in enumerate(status.around):
        # A warp reaches any node, so only what's in reach without one is ringed.
        marks = ["moved"] if i == 0 else ["open"] if n.can and n.why != WARP else []
        if n.node_id == pick:
            marks.append("selected")
        who = f"held by {n.holder}" if n.holder else "unclaimed"
        nodes.append({"key": node_key(n.node_id), "x": n.x, "y": n.y, "r": n.r, "hue": n.hue, "kind": n.kind,
                      "text": n.text, "title": n.name, "marks": marks, "dots": list(n.dots),
                      "aria": f"{n.name}, {'home' if n.kind == 'home' else 'node'}, {n.text} systems, {who}"})
    lanes = [[node_key(a), node_key(b)] for a, b in status.lanes]
    picked = next((n for n in status.around if n.node_id == pick), None) if pick is not None else None
    if picked is not None:
        again = " — choose it again to play it" if picked.node_id in can else ""
        caption = f"{picked.name} · {_says(picked)}{again}"
    else:
        if here.why == "own-home":
            yours = f"{here.name} is your home."
        elif here.why == "passage":
            yours = f"You matched {here.holder} on {here.name}: it stays theirs, but you can move on from it."
        else:
            yours = f"{here.name} · {_says(here)}."
        ringed = " Ringed: a win there takes it." if any(n.can and n.why != WARP for n in status.around[1:]) else ""
        caption = f"{yours}{_versus(here, result)} Choose any node to see where it stands.{ringed}"
    return {"nodes": nodes, "lanes": lanes, "caption": caption}
