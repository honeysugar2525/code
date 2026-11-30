import csv, sys, math, statistics as st, datetime as dt
D = sys.argv[1]
def ts(x):
    x = int(x)
    return dt.datetime.utcfromtimestamp(x / 1e6 if x > 1e14 else x / 1e3)
for sym in ["BTCUSDT", "ETHUSDT", "SOLUSDT"]:
    rows = [r for r in csv.reader(open(f"{D}/{sym}_1d.csv")) if r and r[0].isdigit()]
    rows.sort(key=lambda r: int(r[0]))
    dates = [ts(r[0]).date() for r in rows]; c = [float(r[4]) for r in rows]
    hi = [float(r[2]) for r in rows]
    last = c[-1]
    def ma(n): return sum(c[-n:]) / n
    def ret(n): return last / c[-1 - n] - 1
    ath_i = max(range(len(hi)), key=lambda i: hi[i])
    lr = [math.log(c[i] / c[i - 1]) for i in range(len(c) - 30, len(c))]
    rv30 = st.pstdev(lr) * math.sqrt(365)
    ma200_then = sum(c[-220:-20]) / 200
    print(f"{sym} last={dates[-1]} close={last:,.2f} MA50={ma(50):,.0f} MA200={ma(200):,.0f} MA200_20d_ago={ma200_then:,.0f}")
    print(f"   ret7d={ret(7):+.1%} ret30d={ret(30):+.1%} ret90d={ret(90):+.1%} ret365d={ret(365):+.1%} rv30_ann={rv30:.0%}  high_since_2024={hi[ath_i]:,.0f} on {dates[ath_i]} dd_from_high={last/hi[ath_i]-1:+.1%}")
    fr = [r for r in csv.reader(open(f"{D}/{sym}_funding.csv")) if r and r[0].isdigit()]
    fr.sort(key=lambda r: int(r[0]))
    rates = [float(r[2]) for r in fr]
    def fa(n): return sum(rates[-n:]) / n * 3 * 365
    print(f"   funding last={ts(fr[-1][0])} 8h={rates[-1]*100:.4f}%  ann_avg_7d={fa(21):+.1%} 30d={fa(90):+.1%} 90d={fa(270):+.1%}")
    m = list(csv.DictReader(open(f"{D}/{sym}_metrics.csv")))
    def oi(i): return float(m[i]["sum_open_interest_value"])
    print(f"   OI(USD) {m[-1]['create_time']}={oi(-1)/1e9:.2f}B  30d_ago={oi(-31)/1e9:.2f}B ({oi(-1)/oi(-31)-1:+.1%})  90d_ago={oi(-91)/1e9:.2f}B ({oi(-1)/oi(-91)-1:+.1%})  top_trader_LS={float(m[-1]['count_toptrader_long_short_ratio']):.2f} taker_LS={float(m[-1]['sum_taker_long_short_vol_ratio']):.2f}")
