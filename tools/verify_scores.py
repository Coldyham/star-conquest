#!/usr/bin/env python3
"""Replay the log behind each posted score and record whether it checks out.

A score in a challenge link is unsigned: the token format is public, so a
hand-crafted impossible result is accepted by the board exactly as a real one is
(``leaderboard/README.md``, "Known limitations"). A *replay* is a different kind
of claim — it is the match's inputs, and feeding them back through the engine
either reproduces the posted turns, ships lost and by-hand count or it does not.
This is the offline job that does that feeding back.

    export SUPABASE_URL=https://<project>.supabase.co
    export SUPABASE_SECRET_KEY=sb_secret_...             # never a publishable key
    uv run python tools/verify_scores.py                 # check what's unchecked
    uv run python tools/verify_scores.py --recheck       # check everything again
    uv run python tools/verify_scores.py --stale         # only rows from older code
    uv run python tools/verify_scores.py --prune         # drop superseded uploads
    uv run python tools/verify_scores.py --dry-run       # decide, post nothing

The sibling of ``bot_replay.py`` and deliberately built out of it: the same
Supabase client, the same "a pure function of the inputs, so compute it once and
cache it" shape. It keys on ``replay_rev`` rather than ``engine_rev``, because a
replay never consults a bot and so a retuned one cannot change a verdict. The secret key is what makes it
possible at all — ``game_logs`` has no public read at all, so the uploaded replays
are readable here and nowhere else.

Four verdicts, stored in ``score_checks``:

    verified    the log replays and reproduces the score exactly
    mismatch    it replays and produces something else, or is for another setup,
                or its dice are not what its orders roll
    unreadable  the blob does not decode, or cannot be replayed
    missing     nothing was ever uploaded for this score's match_id

A stored ``verified`` is never taken back (``settle``): the score reproduced
under the code it was played under.

A log that replays also leaves a ``game_digest``: a hash of every board the
replay passed through, a record of which posts are the same game. Nothing counts
by it: ``counted_scores`` counts the same game posted under a fresh ``match_id``
again (docs/design/schema.md, "counted_scores and the crowns"). Anything that leaves every board the same, an order the engine
drops or a flipped ``"ai"`` flag, leaves the digest the same too.

Beside the verdict, ``outdated`` says whether the score is still comparable with
one posted today. It is what keeps this honest across a rules change. A stored log
never consults a bot (see ``replay_rev``), but a change to the engine itself — the
phase order, how a fight resolves, how a map is drawn from a seed — really can
make an old game replay to a different board. ``engine.RULES_VERSION`` is stamped
on every log when it is played, and a score that fails to reproduce having been
played under an older stamp is a ``mismatch`` flagged ``outdated``: unverifiable
rather than wrong. The check is made *after* the replay, not before, so the many
old games a rules change does not actually disturb still verify normally.

A lineup that disagrees is ``verified`` and ``outdated``. A log records the
bot each seat was built with (``GameLog.strategies``), and a seat left to chance
is dealt from the pool its seed's era names (``settings.pool_for``). A log dealt
from another pool, by a build from before the pool was fixed or a stale one that
does not know its seed's era, was played honestly against bots the map's other
scores did not face. A log that records no bots
cannot be checked, and is judged on its numbers alone.

The dice are checked too, where they can be. Since dice were keyed per fight
(``engine._Dice``), a turn's dice follow from its board and its orders, and a log
marks each such turn ``keyed``. Every keyed turn is fought again with its
recorded orders and fresh dice (``replay.dice_follow``), and a log whose recorded
dice differ — hand-picked rolls, like ``tools/par_search.py``'s lucky lines — is
a ``mismatch``. A turn from before keying drew its dice after its bots and cannot
be re-rolled, so it passes unchecked, and the verdict's detail counts how many
fighting turns did. Those can only come first: a game that was under way when
keying arrived is keyed from then on, so an unkeyed turn after a keyed one is a
``mismatch`` too. A log with every flag stripped reads as an old game, so it is
told apart by when it was posted: a score posted from ``KEYED_DICE_CUTOVER`` on
(keyed dice went live on 2026-10-08) whose log fought any unkeyed turn is a
``mismatch``. A stored ``verified`` is never taken back, so this judges only
scores checked after it. Nor does anything check the bots' orders, which the
board leaves free to move.

``missing`` is a fact, not an absence: a score posted before the game uploaded
logs, or by someone whose upload was blocked, is unverified rather than suspect,
and the board should be able to say which. Nothing here ever deletes a score —
a bad row is a decision for a person with the SQL editor.

Nothing imports pygame or anything off PyPI, so a bare runner can do the whole
job (same as ``bot_replay``).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from starconquest import engine, replay
from starconquest.settings import Settings, resolve_strategy
from tools.bot_replay import (
    MISSING_CREDENTIALS,
    Supabase,
    credentials,
    replay_rev,
)

VERDICTS = ("verified", "mismatch", "unreadable", "missing")

# A score posted from this moment on must have keyed every fighting turn.
KEYED_DICE_CUTOVER = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)


@dataclass
class Check:
    """One score's verdict, ready to store."""

    score_id: int
    verdict: str
    detail: str = ""
    # No longer comparable with a score posted today: older rules, or a lineup
    # the setup no longer deals. A separate question from the verdict.
    outdated: bool = False
    # The game_logs row the verdict was reached on; None when there was none.
    log_id: int | None = None
    # Every board the replay passed through, hashed; "" when it didn't replay.
    game_digest: str = ""

    def row(self, rev: str) -> dict:
        return {
            "score_id": self.score_id,
            "verdict": self.verdict,
            "detail": self.detail[:500],
            "engine_rev": rev,
            "log_id": self.log_id,
            "outdated": self.outdated,
            "game_digest": self.game_digest,
        }


def pending(scores: list[dict], done: dict[int, dict], rev: str, *,
            recheck: bool = False, stale: bool = False) -> list[dict]:
    """The scores still owing a verdict, in the order given.

    A stored verdict is normally final: the log, the score and the engine are all
    fixed, so re-deriving it would spend a runner's minutes to reach the same
    answer. The two exceptions are opt-in. ``--stale`` re-checks rows decided by
    an older simulation, which is the one thing that can legitimately change a
    verdict; ``--recheck`` does the lot.

    ``outdated`` is re-decided on the same footing as any other stored verdict:
    the rules only ever move forward, so a row set aside by one bump stays set
    aside, and ``--stale`` is what looks again.

    ``missing`` is the exception to the exception: it is a statement about what
    had been *uploaded* by the time we looked, and that changes on its own. So a
    missing row is always retried, with no flag — an upload that arrived late, or
    was retried by the player, is exactly the case worth picking up.

    A row that names no ``log_id`` is retried too: it was decided before verdicts
    recorded their log, and until it names one ``--prune`` cannot tell which
    upload to keep and ``public_replays`` cannot tell which to serve. So is a
    ``verified`` row with no ``game_digest``, so every check records its game.
    """
    out = []
    for score in scores:
        previous = done.get(score["id"])
        if previous is not None and not recheck:
            older = stale and previous.get("engine_rev", "") != rev
            unnamed = previous.get("log_id") is None or (
                previous.get("verdict") == "verified" and not previous.get("game_digest"))
            if not older and not unnamed and previous.get("verdict") != "missing":
                continue
        out.append(score)
    return out


# The most uploads one score is replayed against. Anyone can upload under a
# public match_id, so this bounds what a flood of them costs a run; the uploads
# that arrived before the score are tried first, so a flood can't push them out.
MAX_TRIES = 8


def candidates(score: dict, uploads: list[dict]) -> list[dict]:
    """The uploads to try for ``score``, best evidence first.

    A ``match_id`` is public once a score names it, so an upload from before the
    score was posted is almost always the player's own. Those come first, longest
    first. Later ones follow, earliest first: a player whose upload failed can
    resend it by posting again, and anybody else's arrive after. Only a log that
    verifies is ever chosen, so the order bounds cost, not trust.
    """
    posted = str(score.get("submitted_at", ""))
    match = str(score.get("match_id", ""))
    mine = [r for r in uploads if r.get("match_id") == match]
    before = [r for r in mine if _when(r) <= _when(score)] if posted else []
    early = {int(r["id"]) for r in before}
    after = [r for r in mine if int(r["id"]) not in early]
    before.sort(key=lambda r: (-int(r.get("turns", 0)), -int(r["id"])))
    after.sort(key=lambda r: (_when(r), int(r["id"])))
    return (before + after)[:MAX_TRIES]


def _when(row: dict) -> dt.datetime:
    """A row's ``submitted_at``. PostgREST writes ``+00:00``; ``Z`` is read too."""
    return dt.datetime.fromisoformat(str(row["submitted_at"]))


def judge(score: dict, uploads: list[dict], settings_json: dict | None) -> Check:
    """``score``'s verdict on the first of its candidates that verifies, or else
    on the first candidate, the best evidence there was."""
    first: Check | None = None
    for row in candidates(score, uploads):
        check = verify(score, row.get("log"), settings_json)
        check.log_id = int(row["id"])
        if check.verdict == "verified":
            return check
        first = first or check
    return first or Check(int(score["id"]), "missing")


def settle(check: Check, previous: dict | None) -> Check:
    """``check``, except that a stored ``verified`` is never taken back.

    A verified score reproduced under the code it was played under. If it no
    longer does, the engine has moved since (``RULES_VERSION`` has not always
    been bumped while the game was being built), which says nothing about the
    score: it stays verified and becomes ``outdated``. To have one judged afresh,
    delete its ``score_checks`` row.
    """
    if (not previous or previous.get("verdict") != "verified"
            or check.verdict == "verified"):
        return check
    log_id = previous.get("log_id")
    return Check(check.score_id, "verified", f"verified before; now {check.detail}",
                 outdated=True, log_id=check.log_id if log_id is None else int(log_id),
                 game_digest=check.game_digest)


def keepers(uploads: list[dict], scores: list[dict], checks: dict[int, dict]) -> set[int]:
    """The ``game_logs`` ids ``--prune`` must keep.

    Every log a verdict names; the longest of every match, which is all an
    unposted game has; and every upload of a match some score has no named log
    for yet, since which of them it needs is not known.
    """
    keep = {int(r["id"]) for r in best_logs(uploads).values()}
    keep |= {int(c["log_id"]) for c in checks.values() if c.get("log_id") is not None}
    unnamed = {str(s.get("match_id", "")) for s in scores
               if (checks.get(int(s["id"])) or {}).get("log_id") is None}
    keep |= {int(r["id"]) for r in uploads if r.get("match_id") in unnamed}
    return keep


def best_logs(rows: list[dict]) -> dict[str, dict]:
    """The longest uploaded log per ``match_id``.

    Uploads are append-only (``schema.sql``), so a match submitted, played on and
    submitted again has more than one row. The longest is the current one; the
    others are its own history, and ``--prune`` is what clears them.
    """
    best: dict[str, dict] = {}
    for row in rows:
        match = str(row.get("match_id", ""))
        if not match:
            continue
        if match not in best or int(row.get("turns", 0)) > int(best[match].get("turns", 0)):
            best[match] = row
    return best


def _aux_widened(cfg: Settings) -> Settings:
    """``cfg`` with every seat's ``aux`` a float.

    ``settings._ai_from_dict`` keeps an int ``aux`` as one, since a knob declaring
    ``AUX_INT`` is a whole number and ``challenge_key`` hashes JSON, where ``12``
    and ``12.0`` are different setups. A ``games`` row cannot hold that
    distinction: the site writes it from the browser, whose one number type turns
    ``12.0`` into ``12``, so a posted setup reads back as ints whatever the game
    sent, while an uploaded log is the game's own JSON and keeps it. So the two sides are compared with the distinction dropped rather
    than trusted; it is a repr, and no setup differs from another only by it.
    """
    for params in cfg.ai:
        params.aux = float(params.aux)
    return cfg


def same_setup(log: replay.GameLog, settings_json: dict | None) -> bool:
    """Whether ``log`` was played on the setup its score is filed under.

    Without this a log of an easy map could be attached to a hard map's score and
    verify perfectly. Both sides are hashed here, in Python, by the same code —
    so a key the *site* folded (``KEY_ALIASES``) or computed itself for a
    hand-written link never has to be reproduced; the two setups are compared
    directly, and ``challenge_keys`` covers a schema change on either side.
    """
    if not isinstance(settings_json, dict):
        return False
    try:
        posted = _aux_widened(Settings.from_dict(settings_json))
        played = _aux_widened(Settings.from_dict(log.settings))
    except Exception:  # noqa: BLE001 — an unreadable setup is not the same setup
        return False
    seed = posted.seed if posted.seed is not None else log.seed
    if seed != log.seed:
        return False
    posted.seed = played.seed = seed
    return bool(set(posted.challenge_keys()) & set(played.challenge_keys()))


def verify(score: dict, blob: str | None, settings_json: dict | None) -> Check:
    """Decide one score against its uploaded replay.

    The engine is never asked to *judge* anything: it replays the recorded orders
    and deals back the recorded dice (``replay.reconstruct``), and the position it
    lands on is simply read. A score matches when the same seat won on the same
    turn having lost the same ships, with the same number of turns played by hand,
    and every keyed turn's dice are what its orders roll (``_DiceAudit``).
    """
    sid = int(score["id"])
    if not blob:
        return Check(sid, "missing")
    try:
        log = replay.GameLog.decode(blob)
    except ValueError as err:
        return Check(sid, "unreadable", str(err))
    if not same_setup(log, settings_json):
        return Check(sid, "mismatch", "the replay is of a different setup")
    audit = _DiceAudit(log)
    trail = hashlib.blake2s(digest_size=16)

    def on_turn(board) -> None:
        audit(board)
        trail.update(replay.digest_hex(board).encode())

    try:
        state, _ = replay.reconstruct(log, on_turn=on_turn)
    except Exception as err:  # noqa: BLE001 — a log that won't replay is a verdict
        return Check(sid, "unreadable", f"replay failed: {err}")
    check = _outcome(score, log, state, audit)
    check.game_digest = trail.hexdigest()
    return check


def _outcome(score: dict, log: replay.GameLog, state, audit: _DiceAudit) -> Check:
    """``verify``'s verdict on a log that replayed to ``state``."""
    sid = int(score["id"])
    human = state.human()
    if human is None:
        return Check(sid, "unreadable", "the replay has no human seat")
    if state.winner != human.id:
        return Check(sid, "mismatch", "the replay is not a win for the human seat")
    if log.hinted_from is not None:
        # the game never offers to post a hinted result (`Ui.can_post`)
        return Check(sid, "mismatch", f"the player took a bot's hint on turn {log.hinted_from}")

    claimed = (int(score["turns"]), int(score["lost"]), int(score["hand"]))
    actual = (state.turn, human.ships_lost, log.hand_turns)
    if claimed != actual:
        detail = (f"posted {claimed[0]}/{claimed[1]}/{claimed[2]} turns/lost/hand, "
                  f"replay gives {actual[0]}/{actual[1]}/{actual[2]}")
        return Check(sid, *_disagreement(log, detail))
    if audit.fault:
        return Check(sid, *_disagreement(log, audit.fault))
    drift = _lineup_drift(log, human.id)
    if drift:
        return Check(sid, "verified", f"dealt a different lineup: {drift}", outdated=True)
    if audit.unchecked and score.get("submitted_at") and _when(score) >= KEYED_DICE_CUTOVER:
        return Check(sid, "mismatch", f"dice unkeyed on {audit.unchecked} fighting turn(s) "
                                      f"in a score posted after {KEYED_DICE_CUTOVER:%Y-%m-%d}")
    if audit.unchecked:
        return Check(sid, "verified", f"dice unchecked on {audit.unchecked} fighting "
                                      "turn(s) played before keyed dice")
    return Check(sid, "verified")


class _DiceAudit:
    """Checks each keyed turn's dice as ``replay.reconstruct`` reaches it.

    Called with the board at the start of every turn (``on_turn``), which is the
    board that turn was fought on, so re-rolling it costs one copy and one turn
    rather than a second replay. Stops at the first fault: ``fault`` says what was
    wrong and where, ``unchecked`` counts the fighting turns from before keying.
    """

    def __init__(self, log: replay.GameLog) -> None:
        self._log = log
        self._keyed_from: int | None = None
        self.fault = ""
        self.unchecked = 0

    def __call__(self, board) -> None:
        log, i = self._log, board.turn
        if self.fault or board.winner is not None or i >= log.turn_count:
            return
        if log.keyed_for(i):
            if self._keyed_from is None:
                self._keyed_from = i
            if not replay.dice_follow(board, log.script_for(i)):
                self.fault = f"turn {i + 1}'s dice are not what its orders roll"
        elif self._keyed_from is not None:
            self.fault = (f"turn {i + 1} rolled unkeyed dice after keyed turn "
                          f"{self._keyed_from + 1}")
        elif log.dice_for(i):
            self.unchecked += 1


def _lineup_drift(log: replay.GameLog, human_id: int) -> str:
    """Each rival seat whose recorded bot is not the one its setup deals today,
    or ``""``. The human's seat is left out: whatever it was built with, a
    person played it."""
    cfg = Settings.from_dict(log.settings)
    drift = []
    for pid, played in sorted(log.strategies.items()):
        if pid == human_id:
            continue
        dealt = resolve_strategy(cfg.seat_strategy(pid), log.seed, pid)
        if played != dealt:
            drift.append(f"seat {pid} faced {played}, the setup deals {dealt}")
    return "; ".join(drift)


def _disagreement(log: replay.GameLog, detail: str) -> tuple[str, str, bool]:
    """A ``mismatch``, and whether it is a *wrong score* or an *unverifiable* one
    (``outdated``).

    Asked only once the replay has already disagreed, which is what keeps a rules
    change from wiping the board: a change to the engine disturbs some games and
    not others, and the ones it leaves alone still verify on their own merits.
    Only the ones it broke are set aside, and they are set aside rather than
    accused — the score may well have been honest under the rules it was played
    under, and nothing here can now tell.
    """
    if log.rules_version != engine.RULES_VERSION:
        return "mismatch", (f"played under rules v{log.rules_version}, now on "
                            f"v{engine.RULES_VERSION} — {detail}"), True
    return "mismatch", detail, False


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--recheck", action="store_true",
                        help="re-decide every score, not only the undecided ones")
    parser.add_argument("--stale", action="store_true",
                        help="also re-decide rows checked by a different engine_rev")
    parser.add_argument("--prune", action="store_true",
                        help="delete uploaded logs superseded by a longer one")
    parser.add_argument("--limit", type=int, default=0,
                        help="check at most this many scores (0 = no limit)")
    parser.add_argument("--deadline-minutes", type=float, default=10.0,
                        help="stop starting new checks after this long, so a run "
                             "always writes what it reached and the next one resumes")
    parser.add_argument("--dry-run", action="store_true",
                        help="decide and report, but write nothing")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    url, key = credentials()
    if not url or not key:
        print(MISSING_CREDENTIALS, file=sys.stderr)
        return 2

    api = Supabase(url, key)
    # `replay_rev`, not `engine_rev`: a verdict cannot depend on a bot, so tuning
    # one must not mark every score on the board stale.
    rev = replay_rev()
    print(f"replay_rev {rev}")

    scores = api.select("scores", "select=id,game_key,turns,lost,hand,match_id,submitted_at"
                                  "&order=id.asc")
    checked = {int(r["score_id"]): r for r in
               api.select("score_checks",
                          "select=score_id,verdict,engine_rev,log_id,game_digest"
                          "&order=score_id.asc")}
    todo = pending(scores, checked, rev, recheck=args.recheck, stale=args.stale)
    if args.limit > 0:
        todo = todo[: args.limit]
    if not todo:
        print(f"{len(scores)} scores, all checked — nothing to do.")
        return 0

    uploads = api.select("game_logs", "select=id,match_id,turns,submitted_at,log&order=id.asc")
    games = {r["game_key"]: r.get("settings_json") for r in
             api.select("games", "select=game_key,settings_json&order=game_key.asc")}

    print(f"{len(todo)} of {len(scores)} scores to check against {len(uploads)} uploads")
    deadline = time.monotonic() + args.deadline_minutes * 60
    results: list[Check] = []
    for score in todo:
        if time.monotonic() > deadline:
            print(f"  deadline reached after {len(results)} scores; the next run resumes")
            break
        check = settle(judge(score, uploads, games.get(score["game_key"])),
                       checked.get(int(score["id"])))
        results.append(check)
        note = f" — {check.detail}" if check.detail else ""
        print(f"  score {check.score_id}: {check.verdict}{note}")

    tally = {v: sum(1 for c in results if c.verdict == v) for v in VERDICTS}
    print("  " + " · ".join(f"{v} {tally[v]}" for v in VERDICTS)
          + f" · of which outdated {sum(1 for c in results if c.outdated)}")

    if args.dry_run:
        print("dry run — nothing written")
        return 0
    api.upsert("score_checks", [c.row(rev) for c in results])

    if args.prune:
        checked.update({c.score_id: c.row(rev) for c in results})
        keep = keepers(uploads, scores, checked)
        extra = [r for r in uploads if int(r["id"]) not in keep]
        for row in extra:
            api.delete("game_logs", f"id=eq.{int(row['id'])}")
        print(f"pruned {len(extra)} superseded upload(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
