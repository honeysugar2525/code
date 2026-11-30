import io
import json
import urllib.error
from types import SimpleNamespace

import pytest

from jevtrader.brain import ESCALATION_SCHEMA, REWRITE_SCHEMA, BrainError, ClaudeBrain, EscalationRequest
from jevtrader.jev_client import JevError, TypeSafeJev


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, headers=None):
    return urllib.error.HTTPError("u", code, "x", headers or {}, io.BytesIO(b'{"detail":"x"}'))


def test_typesafe_request_shape_and_auth():
    seen = {}

    def opener(req, timeout):
        seen["url"], seen["auth"], seen["body"] = req.full_url, req.headers["Authorization"], json.loads(req.data)
        return Resp(json.dumps({"model": "jev-1.14.0", "answers": {}, "usage": {"input_tokens": 1, "output_tokens": 0}}).encode())

    jev = TypeSafeJev(api_key="k", opener=opener)
    res = jev.evaluate({"t": "x"}, {"q": {"type": "noul", "instructions": "?"}})
    assert seen["url"] == "https://api.typesafe.ai/v1/systemone"
    assert seen["auth"] == "Bearer k"
    assert seen["body"] == {"model": "jev-1.14.0", "state": {"t": "x"}, "questions": {"q": {"type": "noul", "instructions": "?"}}}
    assert res.attempts == 1


def test_typesafe_retries_429_then_succeeds():
    calls = []

    def opener(req, timeout):
        calls.append(1)
        if len(calls) == 1:
            raise http_error(429, {"retry-after": "0"})
        return Resp(b'{"model":"m","answers":{},"usage":{"input_tokens":1,"output_tokens":0}}')

    res = TypeSafeJev(api_key="k", opener=opener, sleep=lambda s: None).evaluate({}, {})
    assert res.attempts == 2


def test_typesafe_does_not_retry_auth_errors():
    def opener(req, timeout):
        raise http_error(401)

    with pytest.raises(JevError, match="401"):
        TypeSafeJev(api_key="k", opener=opener, sleep=lambda s: None).evaluate({}, {})


def test_typesafe_requires_key(monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    with pytest.raises(JevError):
        TypeSafeJev()


class FakeMessages:
    def __init__(self, text, stop_reason="end_turn"):
        self.kwargs = None
        self._text, self._stop = text, stop_reason

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(stop_reason=self._stop, stop_details=None,
                               content=[SimpleNamespace(type="thinking", thinking=""),
                                        SimpleNamespace(type="text", text=self._text)])


def fake_client(text, stop="end_turn"):
    msgs = FakeMessages(text, stop)
    return SimpleNamespace(beta=SimpleNamespace(messages=msgs)), msgs


REQ = EscalationRequest("F1_BTC", "BTCUSDT", "regime_flipped_to_crisis", 0, {"px": {}}, {}, {"qty": 1.0}, "thesis")


def test_claude_brain_request_uses_opus_structured_output_and_fallback():
    client, msgs = fake_client(json.dumps({"action": "reduce", "reduce_fraction": 0.5, "regime_read": "crisis",
                                           "rationale": "book is thin"}))
    v = ClaudeBrain(client=client).escalate(REQ)
    k = msgs.kwargs
    assert k["model"] == "claude-opus-5-5"
    assert k["fallbacks"] == "default" and k["betas"] == ["server-side-fallback-2026-07-01"]
    assert k["thinking"] == {"type": "adaptive"}
    assert k["output_config"]["format"] == {"type": "json_schema", "schema": ESCALATION_SCHEMA}
    assert "temperature" not in k and "budget_tokens" not in json.dumps(k)
    assert (v.action, v.reduce_fraction) == ("reduce", 0.5)


def test_claude_brain_refusal_raises():
    client, _ = fake_client("", stop="refusal")
    with pytest.raises(BrainError):
        ClaudeBrain(client=client).escalate(REQ)


def test_rewrite_schema_keeps_option_names_fixed():
    q = REWRITE_SCHEMA["properties"]["questions"]["properties"]
    assert set(q["direction"]["properties"]["criteria"]["required"]) == {"long", "short", "neutral"}
    assert set(q["regime"]["properties"]["criteria"]["required"]) == {"trending", "mean_reverting", "high_vol", "crisis"}
    assert set(q["risk_state"]["properties"]["criteria"]["required"]) == {"safe", "near_limit", "reduce"}


class FakeExchange:
    def __init__(self, total=100_000.0, upnl=-2_000.0):
        self.orders = []
        self._total, self._upnl = total, upnl

    def fetch_balance(self):
        return {"total": {"USDT": self._total}}

    def fetch_positions(self):
        return [{"symbol": "BTC/USDT:USDT", "contracts": 0.5, "contractSize": 1, "side": "short", "entryPrice": 60_000,
                 "unrealizedPnl": self._upnl}]

    def create_order(self, symbol, type_, side, amount, price, params):
        self.orders.append((symbol, type_, side, amount, params))
        return {"filled": amount, "average": 60_010.0, "fee": {"cost": 1.5}, "status": "closed"}


def test_ccxt_broker_is_conservative_and_honours_reduce_only(tmp_path):
    from conftest import T0, account

    from jevtrader.broker import BrokerError, CcxtBroker
    from jevtrader.config import load_risk_limits
    from jevtrader.risk import ApprovedOrder, KillSwitch, RiskLayer
    from jevtrader.types import OrderRequest, Position

    ex = FakeExchange(upnl=-2_000.0)
    b = CcxtBroker(ex)
    assert b.equity({}) == 98_000.0
    assert CcxtBroker(FakeExchange(upnl=3_000.0)).equity({}) == 100_000.0
    assert b.positions()["BTCUSDT"].qty == -0.5
    ks = KillSwitch(tmp_path)
    ks.arm("op", "t")
    r = RiskLayer(load_risk_limits(), ks)
    acct = account(positions={"BTCUSDT": Position("BTCUSDT", -0.5, 60_000)})
    a = r.check(OrderRequest("BTCUSDT", 0.5, True, 60_000.0, "stop_loss"), acct, None, {}, T0)
    fill = b.submit(a, None)
    assert ex.orders == [("BTC/USDT:USDT", "market", "buy", 0.5, {"reduceOnly": True})]
    assert fill.qty == 0.5 and fill.fee == 1.5
    with pytest.raises(BrokerError):
        b.submit(ApprovedOrder(a.order, a.approved_ms, "f" * 64), None)
