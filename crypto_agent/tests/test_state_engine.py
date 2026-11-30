import json

import pytest
from conftest import MIN, T0, account, book, feed_path

from jevtrader.state_engine import (
    TOKEN_BUDGET,
    LookaheadError,
    SnapshotTooLarge,
    StateEngine,
    estimate_tokens,
    label_trend,
)
from jevtrader.types import Position, Trade

CTX = {"bias": "two_sided", "allowed": ["long", "short"], "invalid": {"long": False, "short": False},
       "event": "FOMC decision in 3-7d (confirmed)", "event_soon": False}


def warm_engine(minutes=300, **kw):
    e = StateEngine("BTCUSDT", "BTC")
    mid = feed_path(e, "BTCUSDT", T0, minutes, **kw)
    return e, T0 + (minutes - 1) * MIN + 30, mid


def test_snapshot_rejects_lookahead():
    e, t, _ = warm_engine(10)
    with pytest.raises(LookaheadError):
        e.snapshot(t - 1000, account(), CTX)


def test_out_of_order_event_rejected():
    e, t, _ = warm_engine(10)
    with pytest.raises(LookaheadError):
        e.on_trade(Trade("BTCUSDT", t - 5000, t - 5000, 60_000.0, 1.0, True))


def test_snapshot_fields_are_causal_and_under_token_budget():
    e, t, mid = warm_engine(300)
    s = e.snapshot(t, account(), CTX)
    assert s.data_ms <= s.as_of_ms
    assert s.tokens <= TOKEN_BUDGET
    text = json.dumps(s.payload, separators=(",", ":"))
    assert estimate_tokens(text) == s.tokens
    assert s.payload["px"]["mid"] == pytest.approx(mid, rel=1e-5)
    assert s.payload["px"]["spr_bps"] == pytest.approx(1.0, abs=0.01)
    assert s.payload["book"]["imb"] == 0.0
    assert s.payload["vol"]["rv1h_pct"] is not None
    assert s.crisis == ()


def test_snapshot_does_not_change_when_future_data_arrives_later():
    e, t, _ = warm_engine(200)
    s1 = e.snapshot(t, account(), CTX)
    e2, _, _ = warm_engine(200)
    s2 = e2.snapshot(t, account(), CTX)
    assert s1.payload == s2.payload
    e.on_book(book("BTCUSDT", t + MIN, 1.0))
    with pytest.raises(LookaheadError):
        e.snapshot(t, account(), CTX)


def test_flow_and_trend_labels():
    e, t, _ = warm_engine(120, drift_bps=3.0, buy_share=0.9, wiggle_bps=0.5)
    s = e.snapshot(t, account(), CTX)
    assert s.payload["flow"]["label"] in ("buy", "strong_buy")
    assert s.payload["trend"] in ("up", "strong_up")
    assert label_trend(None) == "unknown"


def test_inventory_and_drawdown_are_computed_in_code():
    e, t, mid = warm_engine(100)
    pos = Position("BTCUSDT", qty=0.5, avg_price=mid * 0.99, opened_ms=t - 30 * MIN)
    acct = account(equity=90_000, hwm=100_000, day_start=95_000, positions={"BTCUSDT": pos})
    s = e.snapshot(t, acct, CTX)
    assert s.payload["inv"]["side"] == "long"
    assert s.payload["inv"]["upnl_bps"] == pytest.approx(101.0, abs=0.5)
    assert s.payload["inv"]["held_min"] == 30
    assert s.payload["acct"]["dd_pct"] == 10.0
    assert s.payload["acct"]["dd"] == "deep"


def test_stale_data_and_crash_flags():
    e, t, _ = warm_engine(30)
    s = e.snapshot(t + 60_000, account(), CTX)
    assert "stale_data" in s.crisis


def test_oversized_context_is_refused():
    e, t, _ = warm_engine(30)
    with pytest.raises(SnapshotTooLarge):
        e.snapshot(t, account(), {"thesis": "word " * 400})


def test_daily_close_tracking():
    e = StateEngine("BTCUSDT", "BTC")
    e.on_mid("BTCUSDT", T0 - 1000, 100.0)
    e.on_mid("BTCUSDT", T0 + 1000, 101.0)
    assert e.last_daily_close() == ("2026-11-29", 100.0)


def test_token_estimator_is_conservative():
    assert estimate_tokens('{"a":1}') == 7
    assert estimate_tokens("strong_down") >= 3
