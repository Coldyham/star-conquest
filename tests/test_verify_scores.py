"""The leaderboard's score verifier, end to end against a real match.

A posted score is a claim; the log behind it is evidence. Every case here plays
an actual game headlessly, encodes its log the way the game uploads it, and asks
``verify`` what it makes of a score — so the test exercises the whole path a real
submission takes (``GameLog.encoded`` -> the ``game_logs`` row -> ``reconstruct``)
rather than a hand-built fixture that could agree with a bug.

No network: ``verify`` takes the rows it judges as plain dicts, which is what
keeps the decision logic testable at all.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, cast

import pytest

from starconquest import ai, engine, replay
from starconquest.settings import Settings, build_state
from tests.test_replay import _preserve_config
from tools import verify_scores


def _won_match(max_turns: int = 400):
    """Play seeds until the human's seat takes the board, and return that match.

    The verifier only ever sees wins — the game offers the submit button after
    one — so a loss would be testing a path the board cannot reach.
    """
    for seed in range(1, 40):
        settings = Settings(players=3, nodes=14, seed=seed, autoplay=True)
        with _preserve_config():
            state = build_state(settings, seed)
            log = replay.new_log(settings, seed, state)
            hid = replay.HUMAN_SEAT
            turns = 0
            while state.winner is None and turns < max_turns:
                # `autoplay=True` above means there is no human seat to begin with
                # (`settings.build_state`), and the first turn recorded as
                # hand-played is what claims it — so the flags below are not free
                # labelling: they have to be applied to the run as it happens, the
                # way `app.resolve_turn` does, or the log describes a different
                # game from the one being played.
                by_hand = turns < 2
                claim = hid if by_hand and state.human() is None else None
                record = engine.end_turn(state, human_orders=ai.decide(state, hid),
                                         decide=ai.decide, claim_seat=claim)
                # Claim a couple of turns as hand-played: `hand` is disclosure, and
                # the verifier recomputes it, so it has to be a real number here.
                log.record_turn(record, human_ai=not by_hand)
                turns += 1
        if state.winner == hid:
            log.mark_finished(state.winner)
            return settings, state, log, hid
    pytest.skip("no seed in range produced a win for the human seat")


@pytest.fixture(scope="module")
def match():
    return _won_match()


@pytest.fixture
def posted(match):
    """The score, the log blob and the setup, exactly as the three tables hold
    them: the score row from the game's own token, the log from the upload, and
    settings_json from the game row the submit page created."""
    settings, state, log, hid = match
    score = {
        "id": 1,
        "game_key": settings.challenge_key(),
        "turns": state.turn,
        "lost": state.players[hid].ships_lost,
        "hand": log.hand_turns,
        "match_id": log.match_id,
    }
    return score, log.encoded(), settings.to_dict()


# --------------------------------------------------------------------------- #
# The verdicts
# --------------------------------------------------------------------------- #
def test_an_honest_score_verifies(posted):
    score, blob, setup = posted
    with _preserve_config():
        assert verify_scores.verify(score, blob, setup).verdict == "verified"


@pytest.mark.parametrize("field", ["turns", "lost", "hand"])
def test_a_score_that_the_replay_contradicts_is_a_mismatch(posted, field):
    """Flattering any one of the three numbers has to be caught — turns is the
    score, lost breaks a tie, and hand is the disclosure that stops an autoplayed
    game passing as a played one."""
    score, blob, setup = posted
    score = {**score, field: score[field] - 1}
    with _preserve_config():
        check = verify_scores.verify(score, blob, setup)
    assert check.verdict == "mismatch" and "replay gives" in check.detail


def test_a_game_played_with_a_bots_hint_is_a_mismatch(posted):
    """The game never offers to post a hinted win (`Ui.can_post`); a score that
    arrives with one anyway is not counted."""
    score, blob, setup = posted
    log = replay.GameLog.decode(blob)
    log.hinted_from = 2
    with _preserve_config():
        check = verify_scores.verify(score, log.encoded(), setup)
    assert check.verdict == "mismatch" and "hint" in check.detail


def test_a_replay_of_another_map_cannot_back_a_score(posted):
    """The attack the setup check exists for: an easy map's log attached to a hard
    map's score would otherwise replay perfectly and verify."""
    score, blob, _ = posted
    other = Settings(players=3, nodes=14, seed=999).to_dict()
    with _preserve_config():
        check = verify_scores.verify(score, blob, other)
    assert check.verdict == "mismatch" and "different setup" in check.detail


def test_a_board_setup_that_lost_its_trailing_zeros_is_still_the_same_setup(posted):
    """The site writes `settings_json` from the browser, which turns ``12.0`` into
    ``12``, so it reads back with integer ``aux`` values whatever the game sent,
    while the uploaded log is the game's own JSON and keeps the float. One setup, two reprs — and `challenge_key`
    hashes JSON, so the comparison has to drop the distinction (`_aux_widened`)
    or every posted score carrying an aux reads as somebody else's map."""
    score, blob, setup = posted
    as_jsonb = {**setup, "ai": [{**seat, "aux": int(seat["aux"])} for seat in setup["ai"]]}
    assert any(isinstance(seat["aux"], float) for seat in setup["ai"])  # a real difference
    with _preserve_config():
        assert verify_scores.verify(score, blob, as_jsonb).verdict == "verified"


def test_a_log_that_left_its_seed_to_the_log_is_still_the_same_setup(posted):
    """A game started on a fresh seed records ``seed: None`` in the log's settings
    and the concrete seed on the log itself, which is the board it was built
    from. `challenge_key` hashes the seed, so the comparison has to fill it in,
    or every such score reads as somebody else's map (score 67 on
    ``4222d9e81bd86a17``, a real 25-turn win, was filed as a mismatch this way)."""
    score, blob, setup = posted
    log = replay.GameLog.decode(blob)
    log.settings = {**log.settings, "seed": None}
    with _preserve_config():
        assert verify_scores.verify(score, log.encoded(), setup).verdict == "verified"


def test_a_rules_change_sets_a_score_aside_rather_than_accusing_it(posted, monkeypatch):
    """The one thing that can legitimately break an old replay is the *engine*
    moving — never a bot. A score played under the old rules that no longer
    reproduces is unverifiable, not wrong, and must be reported as such."""
    score, blob, setup = posted
    score = {**score, "turns": score["turns"] - 1}      # ...now it disagrees
    # A bump raises the *current* version; the stored log keeps the one it was
    # played under, which is what makes it older.
    monkeypatch.setattr(verify_scores.engine, "RULES_VERSION",
                        verify_scores.engine.RULES_VERSION + 1)
    with _preserve_config():
        check = verify_scores.verify(score, blob, setup)
    assert (check.verdict, check.outdated) == ("mismatch", True)
    assert "rules v" in check.detail and "replay gives" in check.detail


def test_a_rules_change_does_not_excuse_a_score_that_still_reproduces(posted, monkeypatch):
    """A bump disturbs some games and not others; the ones it leaves alone go on
    verifying on their own merits, or one engine change would blank the board."""
    score, blob, setup = posted
    monkeypatch.setattr(verify_scores.engine, "RULES_VERSION",
                        verify_scores.engine.RULES_VERSION + 1)
    with _preserve_config():
        assert verify_scores.verify(score, blob, setup).verdict == "verified"


def test_a_wrong_score_played_under_current_rules_is_still_a_mismatch(posted):
    score, blob, setup = posted
    score = {**score, "lost": score["lost"] + 7}
    with _preserve_config():
        assert verify_scores.verify(score, blob, setup).verdict == "mismatch"


def _rewritten(blob, edit):
    """``blob``'s log with ``edit(turn_entry, index)`` applied to every turn."""
    log = replay.GameLog.decode(blob)
    for i, entry in enumerate(log.turns):
        edit(entry, i)
    return log


def _as_replayed(score, log):
    """``score`` with the numbers ``log`` really replays to, so only its dice
    can be wrong."""
    state, _ = replay.reconstruct(log)
    human = state.human()
    assert human is not None and state.winner == human.id
    return {**score, "turns": state.turn, "lost": human.ships_lost, "hand": log.hand_turns}


def test_dice_its_orders_do_not_roll_are_a_mismatch(posted):
    """A lucky line: hand-picked rolls, posted with the numbers they replay to.
    Before dice were keyed this verified; now every keyed turn is fought again."""
    score, blob, setup = posted
    fought = [i for i, e in enumerate(replay.GameLog.decode(blob).turns) if e["dice"]]
    assert fought

    def nudge(entry, i):
        if i == fought[-1]:
            entry["dice"][0] += 1e-9          # changes nothing on the board

    log = _rewritten(blob, nudge)
    with _preserve_config():
        check = verify_scores.verify(_as_replayed(score, log), log.encoded(), setup)
    assert check.verdict == "mismatch"
    assert f"turn {fought[-1] + 1}'s dice" in check.detail


def test_every_honest_turn_is_keyed_and_rerolls(posted):
    _, blob, _ = posted
    log = replay.GameLog.decode(blob)
    audit = verify_scores._DiceAudit(log)
    with _preserve_config():
        replay.reconstruct(log, on_turn=audit)
    assert all(log.keyed_for(i) for i in range(log.turn_count))
    assert not audit.fault and audit.unchecked == 0


def test_a_log_from_before_keyed_dice_verifies_with_its_dice_unchecked(posted):
    """Its dice were drawn after its bots and cannot be re-rolled, which is a
    limit of the evidence, not a sign of forgery."""
    score, blob, setup = posted
    log = _rewritten(blob, lambda entry, _: entry.pop("keyed"))
    fought = sum(1 for e in log.turns if e["dice"])
    with _preserve_config():
        check = verify_scores.verify(score, log.encoded(), setup)
    assert check.verdict == "verified"
    assert check.detail == f"dice unchecked on {fought} fighting turn(s) played before keyed dice"


def test_an_unkeyed_log_posted_after_the_cutover_is_a_mismatch(posted):
    """A log with every flag stripped reads as an old game; only when it was
    posted tells it apart."""
    score, blob, setup = posted
    log = _rewritten(blob, lambda entry, _: entry.pop("keyed"))
    fought = sum(1 for e in log.turns if e["dice"])
    cutover = verify_scores.KEYED_DICE_CUTOVER
    with _preserve_config():
        before = verify_scores.verify(
            {**score, "submitted_at": (cutover - dt.timedelta(seconds=1)).isoformat()},
            log.encoded(), setup)
        after = verify_scores.verify(
            {**score, "submitted_at": cutover.isoformat()}, log.encoded(), setup)
    assert before.verdict == "verified"
    assert after.verdict == "mismatch"
    assert after.detail == (f"dice unkeyed on {fought} fighting turn(s) "
                            f"in a score posted after {cutover:%Y-%m-%d}")


def test_an_unkeyed_turn_after_a_keyed_one_is_a_mismatch(posted):
    """A game under way when keying arrived is keyed from then on, so dropping
    the flag from one later turn — to slip a forged roll past — is caught."""
    score, blob, setup = posted

    def drop_late(entry, i):
        if i >= 5:
            entry["keyed"] = False

    log = _rewritten(blob, drop_late)
    with _preserve_config():
        check = verify_scores.verify(score, log.encoded(), setup)
    assert check.verdict == "mismatch"
    assert check.detail == "turn 6 rolled unkeyed dice after keyed turn 1"


def _with_strategies(blob, strategies):
    log = replay.GameLog.decode(blob)
    log.strategies = strategies
    return log.encoded()


def test_a_score_dealt_a_different_lineup_is_set_aside(posted):
    """A build dealing from another pool (one from before it was fixed, or before
    an edit to it) played honestly against bots this map's other scores did not
    face: it reproduces, but is not comparable with them."""
    score, blob, setup = posted
    log = replay.GameLog.decode(blob)
    assert log.strategies, "the fixture records its lineup"
    rival = next(pid for pid in log.strategies if pid != replay.HUMAN_SEAT)
    drifted = _with_strategies(blob, {**log.strategies, rival: "rusherplus"})
    with _preserve_config():
        check = verify_scores.verify(score, drifted, setup)
    assert (check.verdict, check.outdated) == ("verified", True)
    assert f"seat {rival} faced rusherplus" in check.detail


def test_a_random_seat_is_checked_against_the_pool(posted, monkeypatch):
    """The case the check exists for: the setup says "random", so the lineup it
    deals comes from its seed's pool, and a log dealt from another (a stale build)
    is set aside."""
    from starconquest import settings as settings_module
    from starconquest.settings import RANDOM_STRATEGY
    score, blob, setup = posted
    setup = {**setup, "ai_strategy": [RANDOM_STRATEGY] * len(setup["ai_strategy"])}
    log = replay.GameLog.decode(blob)
    log.settings = setup
    log.strategies = {pid: settings_module.resolve_strategy(RANDOM_STRATEGY, log.seed, pid)
                      for pid in log.strategies}
    blob = log.encoded()
    with _preserve_config():
        assert verify_scores.verify(score, blob, setup).verdict == "verified"
        monkeypatch.setattr(settings_module, "RANDOM_POOLS", (("alpha",),))
        check = verify_scores.verify(score, blob, setup)
    assert (check.verdict, check.outdated) == ("verified", True)
    assert "the setup deals alpha" in check.detail


def test_the_human_seat_and_an_unrecorded_lineup_are_not_checked(posted):
    """The human's seat was played by a person whatever it was built with, and a
    log from before lineups were recorded has nothing to compare."""
    score, blob, setup = posted
    log = replay.GameLog.decode(blob)
    human_renamed = _with_strategies(blob, {**log.strategies, replay.HUMAN_SEAT: "knower"})
    with _preserve_config():
        assert verify_scores.verify(score, human_renamed, setup).verdict == "verified"
        assert verify_scores.verify(score, _with_strategies(blob, {}), setup).verdict == "verified"


def test_a_score_with_no_uploaded_log_is_missing_not_suspect(posted):
    score, _, setup = posted
    assert verify_scores.verify(score, None, setup).verdict == "missing"
    assert verify_scores.verify(score, "", setup).verdict == "missing"


def test_an_undecodable_blob_is_unreadable(posted):
    score, _, setup = posted
    assert verify_scores.verify(score, "not a log!!", setup).verdict == "unreadable"


def test_a_log_the_human_did_not_win_is_a_mismatch(match):
    """Only a win is postable, so a truncated log — the same match stopped before
    it was decided — must not pass as one."""
    settings, state, log, hid = match
    short = replay.GameLog.from_dict(log.to_dict())
    short.truncate(max(1, log.turn_count - 3))
    score = {"id": 2, "game_key": settings.challenge_key(), "turns": state.turn,
             "lost": state.players[hid].ships_lost, "hand": log.hand_turns,
             "match_id": log.match_id}
    with _preserve_config():
        check = verify_scores.verify(score, short.encoded(), settings.to_dict())
    assert check.verdict == "mismatch"


def test_a_setup_the_worker_cannot_read_is_never_taken_as_a_match(posted):
    """`Settings.from_dict` is tolerant by design and answers a non-dict with a
    default 18-node map — which would silently verify a score against the wrong
    setup. Same trap `bot_replay._settings_for` documents."""
    score, blob, _ = posted
    for junk in (None, "nonsense", []):
        with _preserve_config():
            assert verify_scores.verify(score, blob, cast(Any, junk)).verdict == "mismatch"


# --------------------------------------------------------------------------- #
# Work selection
# --------------------------------------------------------------------------- #
def _scores(*ids):
    return [{"id": i} for i in ids]


def test_a_decided_score_is_not_rechecked():
    done = {1: {"verdict": "verified", "engine_rev": "abc", "log_id": 5, "game_digest": "ff"}}
    assert verify_scores.pending(_scores(1, 2), done, "abc") == [{"id": 2}]


def test_missing_is_always_retried_without_a_flag():
    """The one verdict that changes on its own: an upload can still arrive."""
    done = {1: {"verdict": "missing", "engine_rev": "abc"}}
    assert verify_scores.pending(_scores(1), done, "abc") == [{"id": 1}]


def test_stale_picks_up_rows_decided_by_older_code():
    done = {1: {"verdict": "verified", "engine_rev": "old", "log_id": 5, "game_digest": "ff"}}
    assert verify_scores.pending(_scores(1), done, "new") == []
    assert verify_scores.pending(_scores(1), done, "new", stale=True) == [{"id": 1}]


def test_a_verdict_that_names_no_log_is_decided_again():
    """Rows from before verdicts named their log: until one is named, the prune
    can't tell which upload to keep."""
    done = {1: {"verdict": "verified", "engine_rev": "abc", "log_id": None},
            2: {"verdict": "mismatch", "engine_rev": "abc"}}
    assert verify_scores.pending(_scores(1, 2), done, "abc") == [{"id": 1}, {"id": 2}]


def test_recheck_takes_everything():
    done = {1: {"verdict": "verified", "engine_rev": "abc"}}
    assert verify_scores.pending(_scores(1), done, "abc", recheck=True) == [{"id": 1}]


def test_the_longest_upload_of_a_match_is_the_current_one():
    """Uploads are append-only, so a match posted twice has two rows; the later
    one is longer, and the earlier is its own history."""
    rows = [{"id": 1, "match_id": "aa" * 8, "turns": 20},
            {"id": 2, "match_id": "aa" * 8, "turns": 31},
            {"id": 3, "match_id": "bb" * 8, "turns": 5},
            {"id": 4, "match_id": "", "turns": 99}]
    best = verify_scores.best_logs(rows)
    assert best["aa" * 8]["id"] == 2
    assert best["bb" * 8]["id"] == 3
    assert "" not in best


# --------------------------------------------------------------------------- #
# Which upload a score is judged on
# --------------------------------------------------------------------------- #
POSTED_AT = "2026-10-14T10:00:00+00:00"


def _upload(i, blob, turns, at, match):
    return {"id": i, "match_id": match, "turns": turns, "submitted_at": at, "log": blob}


def test_a_longer_upload_after_the_score_cannot_displace_its_replay(posted):
    """Anyone can upload under a match_id once a score makes it public, and the
    longest upload used to be the one judged. Now the score is judged on the
    upload that verifies, and the verdict names it."""
    score, blob, setup = posted
    score = {**score, "submitted_at": POSTED_AT}
    uploads = [_upload(10, blob, score["turns"], "2026-10-14T09:59:58Z", score["match_id"]),
               _upload(11, "bogus", 99999, "2026-10-14T11:00:00Z", score["match_id"])]
    with _preserve_config():
        check = verify_scores.judge(score, uploads, setup)
    assert (check.verdict, check.log_id) == ("verified", 10)


def test_an_upload_resent_after_the_score_still_backs_it(posted):
    """A player whose first upload failed resends it by posting again, after
    the score: it is tried, even behind somebody else's longer one."""
    score, blob, setup = posted
    score = {**score, "submitted_at": POSTED_AT}
    uploads = [_upload(11, blob, score["turns"], "2026-10-14T10:05:00Z", score["match_id"]),
               _upload(12, "bogus", 99999, "2026-10-14T11:00:00Z", score["match_id"])]
    with _preserve_config():
        check = verify_scores.judge(score, uploads, setup)
    assert (check.verdict, check.log_id) == ("verified", 11)


def test_with_nothing_that_verifies_the_first_candidate_is_the_verdict(posted):
    score, _, setup = posted
    score = {**score, "submitted_at": POSTED_AT}
    uploads = [_upload(10, "bogus", 5, "2026-10-14T09:59:58Z", score["match_id"])]
    with _preserve_config():
        check = verify_scores.judge(score, uploads, setup)
    assert (check.verdict, check.log_id) == ("unreadable", 10)
    assert verify_scores.judge(score, [], setup).verdict == "missing"


def test_a_flood_of_later_uploads_cannot_crowd_out_the_players_own():
    match = "aa" * 8
    score = {"id": 1, "match_id": match, "submitted_at": POSTED_AT}
    flood = [_upload(100 + i, "x", 1000 + i, "2026-10-14T11:00:00Z", match) for i in range(50)]
    own = _upload(7, "x", 30, "2026-10-14T09:59:00Z", match)
    other = _upload(8, "x", 40, "2026-10-14T09:00:00Z", "bb" * 8)
    tried = verify_scores.candidates(score, flood + [other, own])
    assert tried[0]["id"] == 7
    assert len(tried) == verify_scores.MAX_TRIES
    assert all(row["match_id"] == match for row in tried)


def test_a_game_reposted_under_another_match_id_digests_the_same(posted):
    """counted_scores counts a game once by its digest, so a public replay
    uploaded again under a fresh match_id has to digest as the original does,
    and a game that went differently must not."""
    score, blob, setup = posted
    copy = replay.GameLog.decode(blob)
    copy.match_id = "ab" * 8
    cut = replay.GameLog.decode(blob)
    cut.truncate(cut.turn_count - 1)
    with _preserve_config():
        first = verify_scores.verify(score, blob, setup)
        again = verify_scores.verify({**score, "match_id": copy.match_id}, copy.encoded(), setup)
        short = verify_scores.verify(score, cut.encoded(), setup)
    assert first.verdict == again.verdict == "verified"
    assert first.game_digest and first.game_digest == again.game_digest
    assert short.verdict == "mismatch" and short.game_digest not in ("", first.game_digest)
    assert verify_scores.verify(score, "bogus", setup).game_digest == ""


def test_a_verified_row_without_a_digest_is_decided_again():
    done = {1: {"verdict": "verified", "engine_rev": "abc", "log_id": 5, "game_digest": ""},
            2: {"verdict": "verified", "engine_rev": "abc", "log_id": 6, "game_digest": "ff"},
            3: {"verdict": "unreadable", "engine_rev": "abc", "log_id": 7, "game_digest": ""}}
    assert verify_scores.pending(_scores(1, 2, 3), done, "abc") == [{"id": 1}]


def test_a_verified_score_stays_verified_and_becomes_outdated():
    """It reproduced under the code it was played under. If the engine has moved
    since and it no longer does, that says nothing about the score."""
    later = verify_scores.Check(1, "mismatch", "replay gives 30", log_id=11)
    kept = verify_scores.settle(later, {"verdict": "verified", "log_id": 10})
    assert (kept.verdict, kept.outdated, kept.log_id) == ("verified", True, 10)
    assert verify_scores.settle(later, {"verdict": "verified", "log_id": None}).log_id == 11
    again = verify_scores.Check(1, "verified", log_id=10)
    assert verify_scores.settle(again, {"verdict": "verified", "log_id": 10}) is again
    assert verify_scores.settle(later, {"verdict": "missing"}) is later
    assert verify_scores.settle(later, None) is later


def test_the_prune_keeps_every_log_a_verdict_names():
    a, b, c = "aa" * 8, "bb" * 8, "cc" * 8
    uploads = [
        {"id": 1, "match_id": a, "turns": 30},   # verified for score 1
        {"id": 2, "match_id": a, "turns": 99},   # somebody's longer upload
        {"id": 3, "match_id": a, "turns": 10},   # a checkpoint: goes
        {"id": 4, "match_id": b, "turns": 10},   # score 2 has no named log yet
        {"id": 5, "match_id": b, "turns": 20},
        {"id": 6, "match_id": c, "turns": 25},   # no score: an unposted game
        {"id": 7, "match_id": c, "turns": 50},
    ]
    scores = [{"id": 1, "match_id": a}, {"id": 2, "match_id": b}]
    checks = {1: {"verdict": "verified", "log_id": 1},
              2: {"verdict": "verified", "log_id": None}}
    assert verify_scores.keepers(uploads, scores, checks) == {1, 2, 4, 5, 7}
