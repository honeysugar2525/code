"""金の1分足(サーバー時間=NY+7h)から、日ごとの「前日までの特徴量」と「各時間帯の騰落(bp)」を作る。
使い方: python3 -I dayfeat.py <m1のフォルダ> <出力pkl> [開始YYYY_MM] [終了YYYY_MM]
特徴量は『その日より前に確定した情報』だけ。目的変数は買った場合の騰落(bp、スプレッドを引く前)。
"""
import sys, glob
import numpy as np, pandas as pd

d, out = sys.argv[1], sys.argv[2]
ym0 = sys.argv[3] if len(sys.argv) > 3 else '2000_01'
ym1 = sys.argv[4] if len(sys.argv) > 4 else '2999_12'
fs = [f for f in sorted(glob.glob(f'{d}/XAUUSDm_*.npy')) if ym0 <= f[-11:-4] <= ym1]
a = np.concatenate([np.load(f) for f in fs]); a = a[np.argsort(a[:, 0])]
t = a[:, 0].astype('int64')
ny = pd.to_datetime(t, unit='s', utc=True).tz_convert('America/New_York').tz_localize(None)
srv = ny + pd.Timedelta(hours=7)
m = pd.DataFrame(dict(time=srv, o=a[:, 1], h=a[:, 2], l=a[:, 3], c=a[:, 4], sp=a[:, 5], n=a[:, 9]))
m = m[m.time.dt.weekday < 5].drop_duplicates('time').sort_values('time').reset_index(drop=True)
print('分足', len(m), m.time.iloc[0], '→', m.time.iloc[-1], ' 月数', len(fs))

# ---- 日足(サーバー日)
m['date'] = m.time.dt.normalize()
g = m.groupby('date')
D = pd.DataFrame(dict(o=g.o.first(), h=g.h.max(), l=g.l.min(), c=g.c.last(), sp=g.sp.mean(), n=g.n.sum(), nb=g.size()))
D = D[D.nb >= 600]                      # 取引が極端に少ない日(祝日など)は除く
D = D.reset_index()
D['wd'] = D.date.dt.weekday

# ---- 時間帯の騰落: その日の hh:mm の始値 → hh:mm の始値
mt = m[['time', 'o', 'sp']].rename(columns={'time': 'time_p'}).sort_values('time_p')
def px(dates, hh, mm, offset_days=0):
    q = pd.DataFrame({'q': dates + pd.Timedelta(days=offset_days) + pd.Timedelta(hours=hh, minutes=mm)})
    q['i'] = np.arange(len(q))
    r = pd.merge_asof(q.sort_values('q'), mt, left_on='q', right_on='time_p', direction='backward', tolerance=pd.Timedelta(minutes=10))
    r = r.sort_values('i')
    return r.o.values, r.sp.values

dates = D.date
nxt = D.date.shift(-1)                # 次の取引日(週末をまたぐ)
def win(name, h0, m0, h1, m1, prev=False):
    """prev=True: 前の取引日の h0:m0 から当日の h1:m1 まで(夜の持ち越し)。"""
    if prev:
        prev_dates = D.date.shift(1)
        e, _ = px(prev_dates.fillna(pd.Timestamp('1990-01-01')), h0, m0)
        x, _ = px(dates, h1, m1)
    else:
        e, _ = px(dates, h0, m0); x, _ = px(dates, h1, m1)
    D[name] = (x / e - 1) * 1e4
win('AO', 23, 52, 1, 1, prev=True)     # 前日23:52→当日01:01
win('AD', 1, 2, 4, 2)                   # 01:02→04:02
win('A2', 4, 2, 7, 0)
win('BO', 7, 0, 20, 0)
win('EVE', 20, 0, 23, 52)
win('DAY', 1, 2, 23, 52)
D['C2C'] = D.AO.fillna(0) + D.DAY if False else np.nan
e0, _ = px(D.date.shift(1).fillna(pd.Timestamp('1990-01-01')), 23, 52); x0, _ = px(dates, 23, 52)
D['C2C'] = (x0 / e0 - 1) * 1e4
# GoldFix: ロンドン10:27→10:32(サーバー時間に直す)は分足でそろえにくいので、サーバー12:27→12:32(夏時間基準)を近似に使う
win('FIX', 12, 27, 12, 32)

# ---- 特徴量(その日の終わりに分かること)
c, o, h, l = D.c, D.o, D.h, D.l
pc = c.shift(1)
tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
atr14 = tr.rolling(14).mean(); atr5 = tr.rolling(5).mean(); atr20 = tr.rolling(20).mean(); atr60 = tr.rolling(60).mean()
F = pd.DataFrame(index=D.index)
F['ret1'] = (c / pc - 1) * 100
for k in (2, 3, 5, 10, 20):
    F[f'ret{k}'] = (c / c.shift(k) - 1) * 100
F['atrp'] = atr14 / c * 100
F['atr_r5_20'] = atr5 / atr20
F['atr_r20_60'] = atr20 / atr60
F['rng1'] = (h - l) / atr14.shift(1)
F['body1'] = (c - o) / atr14.shift(1)
hl = (h - l).replace(0, np.nan)
F['cloc1'] = (c - l) / hl
F['upwick1'] = (h - np.maximum(o, c)) / hl
F['lowwick1'] = (np.minimum(o, c) - l) / hl
F['gap1'] = (o - pc) / atr14.shift(1)
for k in (20, 50, 200):
    F[f'ext{k}'] = (c - c.rolling(k).mean()) / atr14
F['slope20'] = (c.rolling(20).mean() - c.rolling(20).mean().shift(5)) / atr14
F['slope50'] = (c.rolling(50).mean() - c.rolling(50).mean().shift(10)) / atr14
def rsi(x, n):
    dlt = x.diff(); up = dlt.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean(); dn = (-dlt.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))
F['rsi14'] = rsi(c, 14); F['rsi3'] = rsi(c, 3)
F['dd20'] = (h.rolling(20).max() - c) / atr14
F['hh20'] = (c >= c.rolling(20).max()).astype(float)
F['ll20'] = (c <= c.rolling(20).min()).astype(float)
up = (c > pc).astype(int); dn = (c < pc).astype(int)
def run(x):
    r = np.zeros(len(x)); s = 0
    for i, v in enumerate(x.values):
        s = s + 1 if v else 0; r[i] = s
    return pd.Series(r, index=x.index)
F['updays'] = run(up); F['dndays'] = run(dn)
F['ao_prev'] = D.AO; F['ad_prev'] = D.AD; F['day_prev'] = D.DAY
F['act'] = D.n / D.n.rolling(20).mean()
F['spr_bp'] = D.sp / c * 1e4
F['jump2'] = (F.ret1.abs() + F.ret1.shift(1).abs())      # 2日間の動きの大きさ
F['absret1'] = F.ret1.abs()
F['range_pct1'] = (h - l) / c * 100

# 特徴量は「前日の終わり」の値を、次の取引日の予測に使う
FS = F.shift(1)
FS.columns = [x + '_L1' for x in F.columns]
FS2 = F[['ret1', 'rng1', 'body1', 'cloc1', 'ao_prev', 'ad_prev', 'day_prev']].shift(2); FS2.columns = [x + '_L2' for x in FS2.columns]
Z = pd.concat([D[['date', 'wd', 'o', 'c', 'sp', 'AO', 'AD', 'A2', 'BO', 'EVE', 'DAY', 'C2C', 'FIX']], FS, FS2], axis=1)
Z['year'] = Z.date.dt.year
Z.to_pickle(out)
print('日数', len(Z), ' 年ごと:', Z.groupby('year').size().to_dict())
print('平均の騰落(bp, 買い, スプレッド前):')
print(Z.groupby('year')[['AO', 'AD', 'A2', 'BO', 'EVE', 'DAY', 'C2C', 'FIX']].mean().round(2).to_string())
print('スプレッド(bp)の年別:', (Z.groupby('year').sp.mean() / Z.groupby('year').c.mean() * 1e4).round(2).to_dict())
