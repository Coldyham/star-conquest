"""The worker host: Python does no I/O, it queues effects and takes replies.

Drives the bridges the way the HTML build's page does (`hostio.boot`, then a
command, then `hostio.drain` and `hostio.reply`), with nothing but dicts.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from starconquest import hostio, pbp, share, webstore
from starconquest.paths import WEB_ANIMATE_TURNS_KEY, WEB_LOG_OUTBOX_KEY, WEB_LOG_SENT_KEY

PAGE = {"origin": "https://deploy-preview-9--star-conquest.netlify.app",
        "hostname": "deploy-preview-9--star-conquest.netlify.app",
        "pathname": "/next/", "hash": "#abc"}


@pytest.fixture(autouse=True)
def page():
    hostio.boot(PAGE, {WEB_ANIMATE_TURNS_KEY: "0"})
    yield
    hostio.reset()


def test_storage_reads_the_mirror_and_writes_through_as_an_effect():
    assert webstore.get(WEB_ANIMATE_TURNS_KEY) == "0"
    assert webstore.animate_turns() is False
    assert webstore.set_animate_turns(True)
    assert webstore.get(WEB_ANIMATE_TURNS_KEY) == "1"
    assert hostio.drain() == [{"t": "store.set", "key": WEB_ANIMATE_TURNS_KEY, "value": "1"}]


def test_another_tabs_write_reaches_the_mirror():
    hostio.store_changed(WEB_ANIMATE_TURNS_KEY, "1")
    assert webstore.animate_turns() is True
    hostio.store_changed(WEB_ANIMATE_TURNS_KEY, None)
    assert webstore.get(WEB_ANIMATE_TURNS_KEY) == ""


def test_the_page_address_comes_from_boot():
    assert webstore.leaderboard_origin() == "https://" + PAGE["hostname"]
    assert webstore.link_url("tok") == PAGE["origin"] + "/next/#tok"
    assert webstore.url_token() == "abc"
    hostio.set_hash("#def")
    assert webstore.url_token() == "def"


def test_a_challenge_link_goes_to_the_clipboard_and_nowhere_else():
    assert webstore.copy_link("tok")
    assert hostio.drain() == [{"t": "clipboard", "text": PAGE["origin"] + "/next/#tok"}]


def test_fragment_and_navigation_are_effects():
    assert webstore.set_url_fragment("xyz")
    assert webstore.open_url("https://example.invalid/board/")
    assert hostio.drain() == [{"t": "fragment", "token": "xyz"},
                              {"t": "navigate", "url": "https://example.invalid/board/"}]
    assert webstore.url_token() == "xyz"


def test_closing_the_window_is_the_pages_to_try():
    assert webstore.close_window() is True
    assert hostio.drain() == [{"t": "close"}]


def test_a_request_waits_for_its_reply():
    req = pbp.request("https://x.invalid/api/pbp?action=state", '{"a":1}', signed=True)
    assert req is not None and req.poll() == (pbp.PENDING, "")
    [effect] = hostio.drain()
    assert effect == {"t": "http", "req": effect["req"], "url": "https://x.invalid/api/pbp?action=state",
                      "body": '{"a":1}', "signed": True}
    assert hostio.reply(effect["req"], pbp.REFUSED, "not your seat")
    assert req.poll() == (pbp.REFUSED, "not your seat")
    assert not hostio.reply(effect["req"], pbp.OK, "again")


def test_requests_answered_out_of_order_reach_their_own_callers():
    a = pbp.request("https://x.invalid/a")
    b = pbp.request("https://x.invalid/b")
    ea, eb = hostio.drain()
    hostio.reply(eb["req"], pbp.OK, "B")
    hostio.reply(ea["req"], pbp.OK, "A")
    assert a is not None and b is not None
    assert (a.poll(), b.poll()) == ((pbp.OK, "A"), (pbp.OK, "B"))


def test_a_replay_download_keeps_its_three_answers():
    match_id = "0123456789abcdef"
    for state, want in ((pbp.OK, (share.OK, "{}")), (pbp.MISSING, (share.MISSING, "")),
                        (pbp.REFUSED, (share.ERROR, "")), (pbp.ERROR, (share.ERROR, ""))):
        dl = share.fetch_log(match_id)
        assert dl is not None
        [effect] = hostio.drain()
        assert effect["t"] == "http" and effect["url"].endswith(f"?id={match_id}")
        hostio.reply(effect["req"], state, "{}")
        assert dl.poll() == want


def test_quick_post_and_the_signed_in_name_go_through_the_bridge():
    asked = share.signed_in_name()
    posted = share.quick_post("tok", "Ada")
    assert asked is not None and posted is not None
    ask, post = hostio.drain()
    module = "https://" + PAGE["hostname"] + "/board/js/post.mjs"
    assert (ask["t"], ask["module"], ask["fn"], ask["args"]) == ("bridge", module, "ownName", [])
    assert (post["fn"], post["args"]) == ("quickPost", ["tok", "Ada"])
    hostio.reply(ask["req"], pbp.OK, "Ada")
    assert asked.poll() == (pbp.OK, "Ada")


def _upload(monkeypatch, turns: int = 5, match: str = "00112233445566ff"):
    """Post a stand-in log of ``turns`` turns; answer the upload requests it made."""
    monkeypatch.setattr(share, "worth_sending", lambda log: True)
    monkeypatch.setattr(share, "row_for", lambda log, key: {"match_id": log.match_id,
                                                            "turns": log.turn_count, "key": key})
    assert share.post_log(SimpleNamespace(match_id=match, turn_count=turns), "k")  # pyright: ignore[reportArgumentType]
    return [e for e in hostio.drain() if e["t"] == "http"]


def test_a_replay_upload_is_asked_of_the_page_and_its_answer_read(monkeypatch):
    [ask] = _upload(monkeypatch)
    assert ask["url"] == share.log_url() and not ask["signed"]
    assert '"key": "k"' in ask["body"]
    assert share.upload_state("00112233445566ff") == share.SENDING
    hostio.reply(ask["req"], "ok", '{"stored": "00112233445566ff"}')
    assert share.upload_state("00112233445566ff") == share.SENT


def test_a_log_that_landed_is_not_sent_again(monkeypatch):
    """The decided game's checkpoint, then Post: one upload, not two against
    the endpoint's hourly cap."""
    [ask] = _upload(monkeypatch)
    hostio.reply(ask["req"], "ok", "{}")
    assert _upload(monkeypatch) == []
    assert len(_upload(monkeypatch, turns=6)) == 1   # a longer log still goes


def test_a_refused_upload_is_tried_again_after_its_backoff(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(share.time, "time", lambda: clock[0])
    [ask] = _upload(monkeypatch)
    hostio.reply(ask["req"], "error", '{"error": "slow down"}')
    assert share.upload_state("00112233445566ff") == share.RETRYING
    share.pump()
    assert [e for e in hostio.drain() if e["t"] == "http"] == []
    clock[0] += share.BACKOFF_S[0]
    share.pump()
    [again] = [e for e in hostio.drain() if e["t"] == "http"]
    assert again["body"] == ask["body"]
    hostio.reply(again["req"], "ok", "{}")
    assert share.upload_state("00112233445566ff") == share.SENT


def test_a_dropped_connection_is_retried_and_a_bad_row_is_not(monkeypatch):
    [ask] = _upload(monkeypatch, match="00000000000000aa")
    hostio.reply(ask["req"], "error", "")
    assert share.upload_state("00000000000000aa") == share.RETRYING
    [ask] = _upload(monkeypatch, match="00000000000000bb")
    hostio.reply(ask["req"], "error", '{"error": "bad log"}')
    assert share.upload_state("00000000000000bb") == share.FAILED
    assert share.take_given_up() == ["00000000000000bb"]
    assert share.take_given_up() == []


def test_an_upload_is_given_up_only_after_days(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(share.time, "time", lambda: clock[0])
    [ask] = _upload(monkeypatch)
    clock[0] += share.GIVE_UP_S - 1
    hostio.reply(ask["req"], "error", '{"error": "slow down"}')
    assert share.upload_state("00112233445566ff") == share.RETRYING
    clock[0] += 3600
    share.pump()
    [again] = [e for e in hostio.drain() if e["t"] == "http"]
    hostio.reply(again["req"], "error", '{"error": "slow down"}')
    assert share.upload_state("00112233445566ff") == share.FAILED
    share.take_given_up()


def test_the_outbox_outlives_a_reload(monkeypatch):
    """A refused upload is kept in the page's storage, and a fresh worker (a
    reload, the game opened again) sends it once its try is due."""
    clock = [1000.0]
    monkeypatch.setattr(share.time, "time", lambda: clock[0])
    _upload(monkeypatch)                         # in flight when the tab closed
    stored = {k: hostio.store_get(k) for k in (WEB_LOG_OUTBOX_KEY, WEB_LOG_SENT_KEY)}
    hostio.reset()
    hostio.boot(PAGE, stored)
    share.pump()
    assert [e for e in hostio.drain() if e["t"] == "http"] == []   # its try may still land
    clock[0] += share.LEASE_S
    share.pump()
    assert len([e for e in hostio.drain() if e["t"] == "http"]) == 1


def test_checkpoints_queued_behind_a_refusal_send_as_one(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(share.time, "time", lambda: clock[0])
    [ask] = _upload(monkeypatch, turns=25)
    hostio.reply(ask["req"], "error", '{"error": "slow down"}')
    [longer] = _upload(monkeypatch, turns=50)    # the next checkpoint replaces it
    assert '"turns": 50' in longer["body"]
    hostio.reply(longer["req"], "error", '{"error": "slow down"}')
    clock[0] += share.BACKOFF_S[0]
    share.pump()
    [only] = [e for e in hostio.drain() if e["t"] == "http"]
    assert '"turns": 50' in only["body"]


def test_nothing_unknown_is_ever_emitted():
    with pytest.raises(AssertionError):
        hostio.emit("eval", js="alert(1)")


def test_off_the_worker_nothing_is_queued():
    hostio.reset()
    assert not hostio.in_worker()
    assert pbp.bridge("m", "ownName", []) is None
    assert hostio.drain() == []
