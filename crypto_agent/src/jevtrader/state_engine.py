from __future__ import annotations

import json
import math
import re
import statistics
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .types import Account, BookUpdate, Funding, Trade

TOKEN_BUDGET = 400
MINUTE_MS = 60_000
DAY_MINUTES = 1440
ANNUALIZE = math.sqrt(365 * DAY_MINUTES)
BOOK_LEVELS = 10
DEPTH_BAND_BPS = 25.0
CRASH_24H_PCT = -15.0
SPREAD_BLOWOUT_BPS = 50.0


class LookaheadError(RuntimeError):
    pass


class SnapshotTooLarge(RuntimeError):
    pass


_TOKEN_RE = re.compile(r"[A-Za-z]+|\d+|[^\sA-Za-z\d]")


def estimate_tokens(text: str) -> int:
    """Upper-bound token estimate: every punctuation mark is a token, digits in groups of 3, letters in groups of 4."""
    n = 0
    for m in _TOKEN_RE.finditer(text):
        s = m.group()
        if s[0].isalpha():
            n += -(-len(s) // 4)
        elif s[0].isdigit():
            n += -(-len(s) // 3)
        else:
            n += 1
    return n


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_day(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%d")


def _r(x: float | None, nd: int) -> float | None:
    if x is None or not math.isfinite(x):
        return None
    return round(x, nd)


def _sig(x: float | None, digits: int = 6) -> float | None:
    if x is None or not math.isfinite(x) or x == 0:
        return x
    return round(x, max(0, digits - 1 - int(math.floor(math.log10(abs(x))))))


def label_trend(z: float | None) -> str:
    if z is None:
        return "unknown"
    if z <= -1.5:
        return "strong_down"
    if z <= -0.5:
        return "down"
    if z < 0.5:
        return "flat"
    if z < 1.5:
        return "up"
    return "strong_up"


def label_imbalance(x: float | None, names: tuple[str, str] = ("ask", "bid")) -> str:
    if x is None:
        return "unknown"
    lo, hi = names
    if x <= -0.5:
        return f"strong_{lo}"
    if x <= -0.2:
        return lo
    if x < 0.2:
        return "balanced"
    if x < 0.5:
        return hi
    return f"strong_{hi}"


def label_vol(ratio: float | None) -> str:
    if ratio is None:
        return "unknown"
    if ratio < 0.7:
        return "low"
    if ratio < 1.5:
        return "normal"
    if ratio < 3.0:
        return "high"
    return "extreme"


def label_drawdown(dd_pct: float, max_dd_pct: float) -> str:
    frac = dd_pct / max_dd_pct if max_dd_pct > 0 else 1.0
    if frac < 2 / 15:
        return "none"
    if frac < 7 / 15:
        return "moderate"
    if frac < 12 / 15:
        return "deep"
    return "critical"


@dataclass(frozen=True)
class Snapshot:
    symbol: str
    state_key: str
    as_of_ms: int
    data_ms: int
    book_ms: int | None
    mid: float | None
    spread_bps: float | None
    rv1h_ann: float | None
    ret_24h_pct: float | None
    crisis: tuple[str, ...]
    payload: dict
    tokens: int

    @property
    def half_spread_bps(self) -> float | None:
        return None if self.spread_bps is None else self.spread_bps / 2

    def age_ms(self, now_ms: int) -> int:
        ref = self.book_ms if self.book_ms is not None else self.data_ms
        return now_ms - ref


@dataclass
class _Minute:
    start_ms: int
    mid: float | None = None
    spread_bps: float | None = None
    depth_usd: float | None = None
    buy_quote: float = 0.0
    sell_quote: float = 0.0


@dataclass
class StateEngine:
    symbol: str
    state_key: str
    max_snapshot_age_ms: int = 5000
    max_drawdown_pct: float = 15.0
    _minutes: deque = field(default_factory=lambda: deque(maxlen=DAY_MINUTES + 5))
    _book: BookUpdate | None = None
    _last_mid_ms: int | None = None
    _funding: Funding | None = None
    _frontier_ms: int = 0
    _daily_close: dict = field(default_factory=dict)
    _cur_day: str | None = None
    _cur_day_last_mid: float | None = None

    # ingestion -----------------------------------------------------------------
    def _advance(self, recv_ms: int) -> None:
        if recv_ms < self._frontier_ms:
            raise LookaheadError(f"{self.symbol}: event at {recv_ms} arrived after frontier {self._frontier_ms}")
        self._frontier_ms = recv_ms

    def _minute(self, ms: int) -> _Minute:
        start = ms - ms % MINUTE_MS
        if not self._minutes or self._minutes[-1].start_ms != start:
            self._minutes.append(_Minute(start))
        return self._minutes[-1]

    def _record_mid(self, ms: int, mid: float) -> None:
        day = utc_day(ms)
        if self._cur_day is not None and day != self._cur_day and self._cur_day_last_mid is not None:
            self._daily_close[self._cur_day] = self._cur_day_last_mid
        self._cur_day = day
        self._cur_day_last_mid = mid
        self._minute(ms).mid = mid
        self._last_mid_ms = ms

    def on_book(self, u: BookUpdate) -> None:
        if u.symbol != self.symbol or not u.bids or not u.asks:
            return
        self._advance(u.recv_ms)
        bid, ask = u.bids[0][0], u.asks[0][0]
        if not 0 < bid < ask:
            return
        mid = (bid + ask) / 2
        self._book = u
        self._record_mid(u.recv_ms, mid)
        m = self._minute(u.recv_ms)
        m.spread_bps = (ask - bid) / mid * 1e4
        m.depth_usd = self._depth_usd(u, mid)

    def on_mid(self, symbol: str, recv_ms: int, mid: float) -> None:
        """Mid-only update for replays without an order book (spread and depth stay unknown)."""
        if symbol != self.symbol or not mid > 0:
            return
        self._advance(recv_ms)
        self._record_mid(recv_ms, mid)

    def on_trade(self, t: Trade) -> None:
        if t.symbol != self.symbol:
            return
        self._advance(t.recv_ms)
        m = self._minute(t.recv_ms)
        if t.taker_buy:
            m.buy_quote += t.price * t.qty
        else:
            m.sell_quote += t.price * t.qty

    def on_flow(self, symbol: str, recv_ms: int, buy_quote: float, sell_quote: float) -> None:
        """Aggregated taker flow (e.g. from 1m klines' taker-buy volume)."""
        if symbol != self.symbol:
            return
        self._advance(recv_ms)
        m = self._minute(recv_ms)
        m.buy_quote += buy_quote
        m.sell_quote += sell_quote

    def on_funding(self, f: Funding) -> None:
        if f.symbol != self.symbol:
            return
        self._advance(f.recv_ms)
        self._funding = f

    # derived -------------------------------------------------------------------
    @staticmethod
    def _depth_usd(u: BookUpdate, mid: float) -> float:
        band = mid * DEPTH_BAND_BPS / 1e4
        bid_d = sum(p * q for p, q in u.bids if p >= mid - band)
        ask_d = sum(p * q for p, q in u.asks if p <= mid + band)
        return bid_d + ask_d

    def _mids(self, as_of_ms: int) -> list[tuple[int, float]]:
        return [(m.start_ms, m.mid) for m in self._minutes if m.mid is not None and m.start_ms <= as_of_ms]

    @staticmethod
    def _mid_at(mids: list[tuple[int, float]], t_ms: int) -> float | None:
        best = None
        for start, mid in mids:
            if start <= t_ms:
                best = mid
            else:
                break
        return best

    @staticmethod
    def _rv(mids: list[tuple[int, float]], n: int) -> float | None:
        closes = [m for _, m in mids[-(n + 1):]]
        if len(closes) < min(21, n + 1):
            return None
        rets = [math.log(b / a) for a, b in zip(closes, closes[1:])]
        if len(rets) < 2:
            return None
        return statistics.pstdev(rets) * ANNUALIZE

    def _flow(self, end_ms: int, minutes: int) -> tuple[float, float]:
        lo = end_ms - minutes * MINUTE_MS
        b = s = 0.0
        for m in reversed(self._minutes):
            if m.start_ms < lo:
                break
            if m.start_ms <= end_ms:
                b += m.buy_quote
                s += m.sell_quote
        return b, s

    def _vpin(self, as_of_ms: int) -> float | None:
        vals = []
        for k in range(12):
            b, s = self._flow(as_of_ms - k * 5 * MINUTE_MS - 1, 5)
            if b + s > 0:
                vals.append(abs(b - s) / (b + s))
        return sum(vals) / len(vals) if len(vals) >= 3 else None

    @property
    def frontier_ms(self) -> int:
        return self._frontier_ms

    @property
    def last_mid(self) -> float | None:
        for m in reversed(self._minutes):
            if m.mid is not None:
                return m.mid
        return None

    def last_daily_close(self, before_day: str | None = None) -> tuple[str, float] | None:
        days = sorted(d for d in self._daily_close if before_day is None or d < before_day)
        return (days[-1], self._daily_close[days[-1]]) if days else None

    def seed_daily_close(self, day: str, close: float) -> None:
        self._daily_close[day] = close

    # snapshot ------------------------------------------------------------------
    def snapshot(
        self,
        as_of_ms: int,
        account: Account,
        ctx: dict,
        extra_crisis: tuple[str, ...] = (),
        all_mids: dict[str, float] | None = None,
    ) -> Snapshot:
        if self._frontier_ms > as_of_ms:
            raise LookaheadError(
                f"{self.symbol}: snapshot at {as_of_ms} requested after ingesting data up to {self._frontier_ms}"
            )
        mids = self._mids(as_of_ms)
        mid = mids[-1][1] if mids else None
        rv1h = self._rv(mids, 60)
        rv24 = self._rv(mids, DAY_MINUTES)

        def ret(minutes: int) -> float | None:
            past = self._mid_at(mids, as_of_ms - minutes * MINUTE_MS)
            return None if (mid is None or not past) else mid / past - 1

        r5, r1h, r4h, r24 = ret(5), ret(60), ret(240), ret(DAY_MINUTES)
        sigma_1h = rv1h / math.sqrt(365 * 24) if rv1h else None
        trend_z = (r1h / sigma_1h) if (r1h is not None and sigma_1h) else None
        vol_ratio = (rv1h / rv24) if (rv1h and rv24) else None

        book = self._book if (self._book and self._book.recv_ms <= as_of_ms) else None
        spread_bps = imb = depth = None
        spread_lbl = book_lbl = "unknown"
        if book:
            bid, ask = book.bids[0][0], book.asks[0][0]
            bmid = (bid + ask) / 2
            spread_bps = (ask - bid) / bmid * 1e4
            bq = sum(q for _, q in book.bids[:BOOK_LEVELS])
            aq = sum(q for _, q in book.asks[:BOOK_LEVELS])
            imb = (bq - aq) / (bq + aq) if bq + aq > 0 else None
            depth = self._depth_usd(book, bmid)
            spreads = [m.spread_bps for m in self._minutes if m.spread_bps is not None]
            depths = [m.depth_usd for m in self._minutes if m.depth_usd]
            med_s = statistics.median(spreads) if spreads else spread_bps
            med_d = statistics.median(depths) if depths else depth
            spread_lbl = "wide" if (spread_bps > 3 * med_s or spread_bps > 10) else ("tight" if spread_bps <= med_s else "normal")
            book_lbl = label_imbalance(imb) + ("_thin" if med_d and depth < 0.5 * med_d else "")

        b5, s5 = self._flow(as_of_ms, 5)
        flow_imb = (b5 - s5) / (b5 + s5) if b5 + s5 > 0 else None
        b24, s24 = self._flow(as_of_ms, DAY_MINUTES)
        span_min = max(5, min(DAY_MINUTES, len(self._minutes)))
        avg5 = (b24 + s24) / span_min * 5
        intensity = (b5 + s5) / avg5 if avg5 > 0 else None
        vpin = self._vpin(as_of_ms)

        pos = account.position(self.symbol)
        notional = abs(pos.qty) * (mid or pos.avg_price)
        upnl_bps = ((mid / pos.avg_price - 1) * 1e4 * pos.side.sign) if (pos.qty and mid and pos.avg_price) else 0.0
        held_min = int((as_of_ms - pos.opened_ms) / MINUTE_MS) if pos.qty else 0
        mids_now = dict(all_mids or {})
        if mid:
            mids_now[self.symbol] = mid
        gross = account.gross_notional(mids_now)

        crisis = list(extra_crisis)
        if r24 is not None and r24 * 100 <= CRASH_24H_PCT:
            crisis.append("crash_24h")
        if spread_bps is not None and spread_bps > SPREAD_BLOWOUT_BPS:
            crisis.append("spread_blowout")
        ref_ms = book.recv_ms if book else self._last_mid_ms
        if ref_ms is None or as_of_ms - ref_ms > self.max_snapshot_age_ms:
            crisis.append("stale_data")

        funding_bps = None
        if self._funding and self._funding.recv_ms <= as_of_ms:
            funding_bps = self._funding.rate_8h * 1e4

        payload = {
            "px": {"mid": _sig(mid), "spr_bps": _r(spread_bps, 2), "spread": spread_lbl},
            "book": {"imb": _r(imb, 2), "label": book_lbl},
            "ret": {"5m_bps": _r(r5 and r5 * 1e4, 1), "1h_bps": _r(r1h and r1h * 1e4, 1),
                    "4h_bps": _r(r4h and r4h * 1e4, 1), "24h_pct": _r(r24 and r24 * 100, 2)},
            "trend": label_trend(trend_z),
            "vol": {"rv1h_pct": _r(rv1h and rv1h * 100, 1), "label": label_vol(vol_ratio)},
            "flow": {"imb5m": _r(flow_imb, 2), "label": label_imbalance(flow_imb, ("sell", "buy")),
                     "intensity": _r(intensity, 1), "vpin": _r(vpin, 2)},
            "fund_bps": _r(funding_bps, 2),
            "inv": {"side": pos.side.value, "pct": _r(notional / account.equity * 100 if account.equity else 0, 1),
                    "upnl_bps": _r(upnl_bps, 1), "held_min": held_min},
            "acct": {"dd_pct": _r(account.drawdown_pct, 2), "dd": label_drawdown(account.drawdown_pct, self.max_drawdown_pct),
                     "day_pct": _r(account.day_pnl_pct, 2)},
            "crisis": crisis,
            "ctx": ctx,
        }
        text = json.dumps(payload, separators=(",", ":"))
        tokens = estimate_tokens(text)
        if tokens > TOKEN_BUDGET:
            raise SnapshotTooLarge(f"{self.symbol}: snapshot is ~{tokens} tokens (budget {TOKEN_BUDGET})")
        return Snapshot(
            symbol=self.symbol,
            state_key=self.state_key,
            as_of_ms=as_of_ms,
            data_ms=self._frontier_ms,
            book_ms=book.recv_ms if book else None,
            mid=mid,
            spread_bps=spread_bps,
            rv1h_ann=rv1h,
            ret_24h_pct=r24 * 100 if r24 is not None else None,
            crisis=tuple(crisis),
            payload=payload,
            tokens=tokens,
        )
