import dataclasses
from pathlib import Path

import pytest
from conftest import T0, account

from jevtrader.broker import BrokerError, PaperBroker
from jevtrader.config import ConfigError, load_risk_limits
from jevtrader.risk import ApprovedOrder, KillSwitch, Rejection, RiskLayer
from jevtrader.state_engine import Snapshot
from jevtrader.types import OrderRequest, Position, RiskState


def snap(symbol="BTCUSDT", mid=60_000.0, book_ms=T0):
    return Snapshot(symbol, "BTC", T0, T0, book_ms, mid, 1.0, 0.45, 0.0, (), {}, 300)


@pytest.fixture
def armed(tmp_path, limits):
    ks = KillSwitch(tmp_path)
    ks.arm("op", "test")
    return RiskLayer(limits, ks)


def order(qty=0.1, symbol="BTCUSDT", reduce_only=False, price=60_000.0):
    return OrderRequest(symbol, qty, reduce_only, price, "test")


def test_config_cannot_loosen_code_ceilings(tmp_path):
    src = (Path(__file__).resolve().parents[1] / "config/risk.toml").read_text()
    for old, new in [("max_drawdown_pct = 15.0", "max_drawdown_pct = 20.0"),
                     ("max_daily_loss_pct = 3.0", "max_daily_loss_pct = 9.0"),
                     ("max_gross_notional_pct = 150.0", "max_gross_notional_pct = 500.0")]:
        p = tmp_path / "risk.toml"
        p.write_text(src.replace(old, new))
        with pytest.raises(ConfigError):
            load_risk_limits(p)


def test_unarmed_switch_blocks_new_risk(tmp_path, limits):
    r = RiskLayer(limits, KillSwitch(tmp_path))
    assert isinstance(r.check(order(), account(), snap(), {}, T0), Rejection)


def test_approved_order_passes(armed):
    assert isinstance(armed.check(order(), account(), snap(), {}, T0), ApprovedOrder)


def test_kill_file_trips_and_latches(tmp_path, armed):
    (tmp_path / "KILL").write_text("stop")
    assert isinstance(armed.check(order(), account(), snap(), {}, T0), Rejection)
    (tmp_path / "KILL").unlink()
    assert armed.kill.status["tripped"]
    assert isinstance(armed.check(order(), account(), snap(), {}, T0), Rejection)
    armed.kill.arm("op", "reviewed")
    assert isinstance(armed.check(order(), account(), snap(), {}, T0), ApprovedOrder)


def test_max_drawdown_trips_kill_switch(armed):
    acct = account(equity=85_000, hwm=100_000)
    events = armed.update(acct)
    assert "kill_switch_tripped:max_drawdown" in events
    assert armed.kill.status["tripped"]
    assert isinstance(armed.check(order(), acct, snap(), {}, T0), Rejection)


def test_reduce_only_allowed_when_tripped_but_must_reduce(armed):
    armed.kill.trip("test")
    acct = account(positions={"BTCUSDT": Position("BTCUSDT", 0.5, 60_000)})
    assert isinstance(armed.check(order(-0.5, reduce_only=True), acct, None, {}, T0), ApprovedOrder)
    assert isinstance(armed.check(order(-0.6, reduce_only=True), acct, None, {}, T0), Rejection)
    assert isinstance(armed.check(order(0.1, reduce_only=True), acct, None, {}, T0), Rejection)


def test_daily_loss_halts_new_risk(armed):
    acct = account(equity=96_900, hwm=100_000, day_start=100_000)
    assert isinstance(armed.check(order(), acct, snap(), {}, T0), Rejection)
    assert armed.deterministic_state(acct, {}) is RiskState.REDUCE


@pytest.mark.parametrize("o,s,why", [
    (order(qty=0.5), snap(), "order notional"),
    (order(symbol="DOGEUSDT"), snap("DOGEUSDT"), "not allowed"),
    (order(), snap(book_ms=T0 - 10_000), "stale"),
    (order(price=61_000), snap(), "bps from mid"),
])
def test_per_order_checks(armed, o, s, why):
    v = armed.check(o, account(), s, {}, T0)
    assert isinstance(v, Rejection) and why in v.reason


def test_position_and_gross_caps(armed):
    acct = account(positions={"BTCUSDT": Position("BTCUSDT", 0.7, 60_000)})
    v = armed.check(order(0.2), acct, snap(), {"BTCUSDT": 60_000}, T0)
    assert isinstance(v, Rejection) and "position would be" in v.reason
    acct = account(positions={"ETHUSDT": Position("ETHUSDT", 40.0, 1_650), "HYPEUSDT": Position("HYPEUSDT", 500, 66)})
    big = dataclasses.replace(armed.limits, max_gross_notional_pct=100.0)
    r = RiskLayer(big, armed.kill)
    v = r.check(order(0.3), acct, snap(), {"ETHUSDT": 1_650, "HYPEUSDT": 66}, T0)
    assert isinstance(v, Rejection) and "gross" in v.reason


def test_symbol_cap_zero_blocks_scoring_only_symbol(armed):
    v = armed.check(order(100.0, symbol="ENAUSDT", price=0.1), account(), snap("ENAUSDT", 0.1), {}, T0)
    assert isinstance(v, Rejection)


def test_rate_limit(armed):
    ok = [armed.check(order(0.01), account(), snap(), {}, T0 + i) for i in range(6)]
    assert all(isinstance(v, ApprovedOrder) for v in ok)
    assert isinstance(armed.check(order(0.01), account(), snap(), {}, T0 + 10), Rejection)
    assert isinstance(armed.check(order(0.01), account(), snap(book_ms=T0 + 61_000), {}, T0 + 61_000), ApprovedOrder)


def test_broker_rejects_orders_not_sealed_by_risk_layer(armed):
    b = PaperBroker(100_000)
    forged = ApprovedOrder(order(), T0, "0" * 64)
    with pytest.raises(BrokerError):
        b.submit(forged, snap())
    good = armed.check(order(), account(), snap(), {}, T0)
    tampered = ApprovedOrder(dataclasses.replace(good.order, qty=10.0), good.approved_ms, good.seal)
    with pytest.raises(BrokerError):
        b.submit(tampered, snap())
    fill = b.submit(good, snap())
    assert fill.price > 60_000 and fill.fee > 0


def test_consecutive_broker_errors_trip(armed):
    for _ in range(3):
        armed.record_broker_result(False)
    assert armed.kill.status["tripped"]


def test_paper_broker_pnl():
    from jevtrader.risk import RiskLayer as _R  # noqa: F401
    b = PaperBroker(100_000, taker_fee_bps=0, slippage_bps=0)
    ks_dir = Path(__import__("tempfile").mkdtemp())
    ks = KillSwitch(ks_dir)
    ks.arm("op", "t")
    r = RiskLayer(load_risk_limits(), ks)
    s = snap(mid=100.0)
    a = r.check(OrderRequest("BTCUSDT", 100, False, 100.0, "t"), account(), s, {}, T0)
    b.submit(a, Snapshot("BTCUSDT", "BTC", T0, T0, T0, 100.0, 0.0, 0.4, 0, (), {}, 1))
    assert b.equity({"BTCUSDT": 110.0}) == pytest.approx(101_000)
    acct = account(positions=b.positions())
    c = r.check(OrderRequest("BTCUSDT", -100, True, 110.0, "t"), acct, None, {}, T0)
    b.submit(c, Snapshot("BTCUSDT", "BTC", T0, T0, T0, 110.0, 0.0, 0.4, 0, (), {}, 1))
    assert b.positions() == {}
    assert b.collateral == pytest.approx(101_000)
