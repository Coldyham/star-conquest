"""A bot without its swing floor, against itself or a rival (`tools/jitter_floor.py`).

The reading rests on the unfloored copy changing only its own floors, only for
its own call, and looking like the bot to anything that asks; and on the run
resuming rather than repeating a game.
"""

from __future__ import annotations

import sys

import pytest

from starconquest import ai, combat, mapgen
from tests.test_replay import _preserve_config
from tools import jitter_floor as jf


@pytest.fixture
def loaded():
    if "thinker" not in ai.STRATEGIES:
        ai.load_models()
    with _preserve_config():
        yield
    for name in [n for n in ai.STRATEGIES if n.endswith("_nofloor")]:
        ai.STRATEGIES.pop(name)


def test_the_copy_drops_every_floor_for_its_own_call_only(loaded, monkeypatch):
    module = sys.modules[ai.STRATEGIES["thinker"].__module__]
    assert jf.floor_names(module) == ["CB_TUNED_SWING", "TUNED_SWING"]
    seen = {}

    def spy(state, pid):
        seen.update({n: getattr(module, n) for n in jf.floor_names(module)})
        return []

    spy.__module__ = module.__name__
    monkeypatch.setitem(ai.STRATEGIES, "thinker", spy)
    copy = jf.unfloored("thinker")
    state = mapgen.generate(3, "random", 12, 2)
    copy(state, 1)
    assert seen == {"CB_TUNED_SWING": 1.0, "TUNED_SWING": 1.0}
    assert module.TUNED_SWING == module.CB_TUNED_SWING == 1.1 / 0.9
    assert copy.__module__ == module.__name__, "an oracle must see the bot's own module"


def test_below_the_default_jitter_the_copy_prices_thinner(loaded, monkeypatch):
    """At jitter 0 the floored bot still prices the 0.10 swing; the copy prices
    none, so its defence margin is the advantage half and the pad alone."""
    module = sys.modules[ai.STRATEGIES["thinker"].__module__]
    jf.config.COMBAT_JITTER = 0.0
    margins = []

    def spy(state, pid):
        margins.append(module._defend_margin())
        return []

    spy.__module__ = module.__name__
    monkeypatch.setitem(ai.STRATEGIES, "thinker", spy)
    jf.unfloored("thinker")(mapgen.generate(3, "random", 12, 2), 1)
    assert margins == [pytest.approx(combat.edge_defending(1.0) + module.DEFEND_PAD)]
    assert module._defend_margin() == pytest.approx(
        combat.edge_defending(1.1 / 0.9) + module.DEFEND_PAD)
    assert margins[0] < module._defend_margin()


def test_a_bot_with_no_floor_is_refused(loaded):
    with pytest.raises(SystemExit, match="no floor"):
        jf.unfloored("rusherplus")


def test_a_paired_run_records_each_game_once_and_reports(loaded, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(jf, "OUT", tmp_path / "games.jsonl")
    argv = ["--bot", "marshal", "--vs", "rusherplus", "--nodes", "10", "--seeds", "1",
            "--workers", "1"]
    assert jf.main(argv) == 0
    rows = (tmp_path / "games.jsonl").read_text().splitlines()
    assert len(rows) == 4, "two arms, two seatings"
    assert jf.main(argv) == 0
    assert len((tmp_path / "games.jsonl").read_text().splitlines()) == 4, "a rerun resumes"
    out = capsys.readouterr().out
    assert "0 to play" in out and "marshal vs rusherplus, jitter 0" in out and "paired over 2" in out


def test_the_bot_cannot_be_its_own_opponent(loaded):
    with pytest.raises(SystemExit):
        jf.main(["--bot", "actuary", "--vs", "actuary"])
