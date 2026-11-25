import sys
import numpy as np, pandas as pd
pd.set_option('display.width', 250); pd.set_option('display.max_columns', 40); pd.set_option('display.max_rows', 200)
Z = pd.read_pickle(sys.argv[1]); Z = Z[Z.year >= int(sys.argv[2])].reset_index(drop=True)
for t in ('AO', 'AD', 'DAY'):
    lo, hi = Z[t].quantile([0.005, 0.995]); x = Z[t].clip(lo, hi)
    print(f'\n== {t}: 直近N日の平均 → 次の日  (全体平均 {x.mean():.2f}bp, 標準偏差 {x.std():.1f})')
    for N in (5, 10, 20, 40, 60):
        m = x.rolling(N, min_periods=int(N * 0.7)).mean().shift(1)
        k = pd.DataFrame({'m': m, 'y': x, 'year': Z.year}).dropna()
        r = k.m.rank().corr(k.y.rank()); n = len(k); tt = r * np.sqrt((n - 2) / (1 - r * r))
        neg = k[k.m <= k.m.quantile(0.2)]; pos = k[k.m >= k.m.quantile(0.8)]
        mneg = k[k.m < 0]
        print(f'  N={N:2}: 相関 {r:+.3f} (t={tt:+.2f})  直近が弱い下位2割→次の平均 {neg.y.mean():+.2f}  強い上位2割→次の平均 {pos.y.mean():+.2f}  直近平均<0の日({len(mneg)}日)→次の平均 {mneg.y.mean():+.2f}')
