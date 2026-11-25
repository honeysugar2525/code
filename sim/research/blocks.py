"""同じ日の中で、前の時間帯の動きが後ろの時間帯の動きを予測するか(順張り/反転)を、全期間・年別で調べる。
時間帯(サーバー時間): AO=前日23:52→01:01, B1=01:02-04:00, B2=04:00-07:00, B3=07:00-10:00, B4=10:00-13:00, B5=13:00-16:00, B6=16:00-20:00, B7=20:00-23:52
使い方: python3 -I blocks.py <m1フォルダ> <開始YYYY_MM> <終了YYYY_MM>
"""
import sys, glob
import numpy as np, pandas as pd
pd.set_option('display.width', 250); pd.set_option('display.max_columns', 40); pd.set_option('display.max_rows', 200)
d, ym0, ym1 = sys.argv[1], sys.argv[2], sys.argv[3]
fs = [f for f in sorted(glob.glob(f'{d}/XAUUSDm_*.npy')) if ym0 <= f[-11:-4] <= ym1]
a = np.concatenate([np.load(f) for f in fs]); a = a[np.argsort(a[:, 0])]
ny = pd.to_datetime(a[:, 0].astype('int64'), unit='s', utc=True).tz_convert('America/New_York').tz_localize(None)
srv = ny + pd.Timedelta(hours=7)
m = pd.DataFrame(dict(time=srv, o=a[:, 1], sp=a[:, 5]))
m = m[m.time.dt.weekday < 5].drop_duplicates('time').sort_values('time').reset_index(drop=True)
m['date'] = m.time.dt.normalize(); m['mod'] = m.time.dt.hour * 60 + m.time.dt.minute
days = sorted(m.date.unique())
mt = m[['time', 'o']].rename(columns={'time': 'tp'})
def px(dates, hh, mm):
    q = pd.DataFrame({'q': pd.to_datetime(dates) + pd.Timedelta(hours=hh, minutes=mm)}); q['i'] = np.arange(len(q))
    r = pd.merge_asof(q.sort_values('q'), mt, left_on='q', right_on='tp', direction='backward', tolerance=pd.Timedelta(minutes=10)).sort_values('i')
    return r.o.values
dates = pd.Series(days)
cuts = [(1, 2), (4, 0), (7, 0), (10, 0), (13, 0), (16, 0), (20, 0), (23, 52)]
P = np.column_stack([px(dates, *c) for c in cuts])          # 各日の区切り時刻の価格
prev_close = np.r_[np.nan, P[:-1, -1]]
B = pd.DataFrame({'date': dates})
B['AO'] = (P[:, 0] / prev_close - 1) * 1e4                    # 前日23:52→当日01:02(ほぼ01:01)
names = ['B1', 'B2', 'B3', 'B4', 'B5', 'B6', 'B7']
for i, nme in enumerate(names):
    B[nme] = (P[:, i + 1] / P[:, i] - 1) * 1e4
B['year'] = B.date.dt.year
cols = ['AO'] + names
for c in cols:
    lo, hi = B[c].quantile([0.005, 0.995]); B[c] = B[c].clip(lo, hi)
print('日数', len(B), B.year.min(), '→', B.year.max())
print('各時間帯の平均bp(年別):'); print(B.groupby('year')[cols].mean().round(2).to_string())
# 前の時間帯(累積)→ 後ろの時間帯 の相関
rows = []
for i, c1 in enumerate(cols):
    for j in range(i + 1, len(cols)):
        c2 = cols[j]
        x = B[[c1, c2, 'year']].dropna()
        # 前の動き = c1(単独)。後ろの動き = c2
        r = x[c1].rank().corr(x[c2].rank()); n = len(x); t = r * np.sqrt((n - 2) / (1 - r * r))
        ys = [g[c1].rank().corr(g[c2].rank()) for _, g in x.groupby('year') if len(g) > 60]
        # 上位/下位20%の日の後ろの平均
        up = x[x[c1] >= x[c1].quantile(0.8)][c2].mean(); dn = x[x[c1] <= x[c1].quantile(0.2)][c2].mean()
        rows.append(dict(前=c1, 後=c2, n=n, 相関=r, t値=t, 同符号の年=f'{sum(np.sign(v) == np.sign(r) for v in ys)}/{len(ys)}', 前が上位2割の後の平均=up, 前が下位2割の後の平均=dn))
R = pd.DataFrame(rows); R['abs_t'] = R.t値.abs()
print(f'\n組み合わせ {len(R)} 個。|t|>=2: {(R.abs_t >= 2).sum()} 個(偶然なら約{len(R) * 0.0455:.1f}個)、|t|>=3: {(R.abs_t >= 3).sum()} 個')
print(R.sort_values('abs_t', ascending=False).head(12).drop(columns='abs_t').round(3).to_string(index=False))
# アジア(AO+B1+B2)の合計 → それ以降(B3..B7の合計)
B['ASIA'] = B.AO.fillna(0) + B.B1 + B.B2; B['REST'] = B[['B3', 'B4', 'B5', 'B6', 'B7']].sum(axis=1)
x = B[['ASIA', 'REST', 'year']].dropna(); r = x.ASIA.rank().corr(x.REST.rank()); n = len(x)
print(f'\nアジア(前日23:52→07:00)の動き → 07:00以降の動き: 相関 {r:.3f}  t値 {r * np.sqrt((n - 2) / (1 - r * r)):.2f}  年別', {int(y): round(g.ASIA.rank().corr(g.REST.rank()), 3) for y, g in x.groupby('year')})
for lab, mk in (('アジアが上位1割(強い上昇)', x.ASIA >= x.ASIA.quantile(0.9)), ('アジアが下位1割(強い下落)', x.ASIA <= x.ASIA.quantile(0.1)), ('アジアが+0.5%以上', x.ASIA >= 50), ('アジアが-0.5%以下', x.ASIA <= -50)):
    g = x[mk]; print(f'  {lab:20} {len(g):4}日  その後(07:00〜)の平均 {g.REST.mean():+6.1f}bp  下がった割合 {(g.REST < 0).mean() * 100:.0f}%  年別平均', {int(y): round(v, 1) for y, v in g.groupby('year').REST.mean().items()})
B.to_pickle(sys.argv[4] if len(sys.argv) > 4 else '/tmp/blocks.pkl')
