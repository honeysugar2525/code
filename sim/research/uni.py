"""特徴量1つずつ × 時間帯ごとの騰落 の相関(順位相関)。本数が多いので『偶然でも出る数』を一緒に出す。
使い方: python3 -I uni.py <dayset.pkl> [開始年]
"""
import sys
import numpy as np, pandas as pd
pd.set_option('display.width', 250); pd.set_option('display.max_columns', 40); pd.set_option('display.max_rows', 200)
Z = pd.read_pickle(sys.argv[1])
y0 = int(sys.argv[2]) if len(sys.argv) > 2 else 0
Z = Z[Z.year >= y0].copy()
TG = ['AO', 'AD', 'A2', 'BO', 'EVE', 'DAY', 'C2C']
FE = [c for c in Z.columns if c.endswith('_L1') or c.endswith('_L2')]
# 売買の対象外にする外れ値(祝日・ティック欠け)を軽く丸める
for t in TG:
    lo, hi = Z[t].quantile([0.005, 0.995]); Z[t] = Z[t].clip(lo, hi)
rows = []
for f in FE:
    for t in TG:
        x = Z[[f, t, 'year']].dropna()
        if len(x) < 300: continue
        r = x[f].rank().corr(x[t].rank())
        n = len(x); tt = r * np.sqrt((n - 2) / (1 - r * r))
        # 年ごとの符号
        ys = [x[x.year == y][f].rank().corr(x[x.year == y][t].rank()) for y in sorted(x.year.unique()) if (x.year == y).sum() > 60]
        same = int(sum(np.sign(v) == np.sign(r) for v in ys))
        rows.append(dict(特徴量=f, 時間帯=t, n=n, 相関=r, t値=tt, 符号が同じ年=f'{same}/{len(ys)}'))
R = pd.DataFrame(rows)
R['abs_t'] = R.t値.abs()
nt = len(R)
print(f'検定の数 {nt}  |t|>=2 の数 {int((R.abs_t >= 2).sum())} (偶然でも約{nt * 0.0455:.0f}個)  |t|>=3 の数 {int((R.abs_t >= 3).sum())} (偶然なら約{nt * 0.0027:.1f}個)  |t|>=4 {int((R.abs_t >= 4).sum())}')
top = R.sort_values('abs_t', ascending=False).head(25)
top['相関'] = top.相関.round(3); top['t値'] = top.t値.round(2)
print(top.drop(columns='abs_t').to_string(index=False))
# 時間帯ごとの上位だけ
print('\n時間帯ごとの最大|t|:')
print(R.groupby('時間帯').apply(lambda g: g.loc[g.abs_t.idxmax(), ['特徴量', '相関', 't値', '符号が同じ年']]).round(3).to_string())
