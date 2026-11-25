"""前日・前々日までの特徴量から、翌日の各時間帯の騰落が当てられるか。
過去の年だけで学習 → 次の年で試す(ウォークフォワード)。予測と実際の順位相関(IC)と、予測が一番弱気な日だけ売った時の成績を出す。
使い方: python3 -I wfml.py <dayset.pkl> <最初のテスト年>
"""
import sys, warnings
import numpy as np, pandas as pd
warnings.filterwarnings('ignore')
from sklearn.linear_model import Ridge
from sklearn.ensemble import HistGradientBoostingRegressor
pd.set_option('display.width', 250); pd.set_option('display.max_columns', 40); pd.set_option('display.max_rows', 200)
Z = pd.read_pickle(sys.argv[1]); y0 = int(sys.argv[2])
Z = Z[Z.year >= 2016].reset_index(drop=True)
FE = [c for c in Z.columns if c.endswith('_L1') or c.endswith('_L2')]
for k in range(5): Z[f'dow{k}'] = (Z.wd == k).astype(float)
FE += [f'dow{k}' for k in range(5)]
TG = ['AO', 'AD', 'A2', 'BO', 'EVE', 'DAY', 'C2C']
X = Z[FE].copy()
# 絶対値が年とともに変わる特徴量は、年ごとの水準に引きずられないよう「250日の中での順位」にそろえる
for c in X.columns:
    if c.startswith('dow'): continue
    X[c] = X[c].rolling(500, min_periods=120).apply(lambda v: (v[:-1] < v[-1]).mean(), raw=True) if False else X[c]
yrs = sorted(Z.year.unique()); test_years = [y for y in yrs if y >= y0]
res = {t: [] for t in TG}
for ty in test_years:
    tr = Z.index[Z.year < ty - 0]
    te = Z.index[Z.year == ty]
    if len(tr) < 500 or len(te) < 100: continue
    mu = X.loc[tr].mean(); sd = X.loc[tr].std().replace(0, 1)
    Xtr = ((X.loc[tr] - mu) / sd).fillna(0).clip(-5, 5).values; Xte = ((X.loc[te] - mu) / sd).fillna(0).clip(-5, 5).values
    for t in TG:
        ytr = Z.loc[tr, t]; ok = ytr.notna().values
        lo, hi = ytr.quantile([0.01, 0.99]); yt = ytr.clip(lo, hi).values
        out = {}
        r = Ridge(alpha=2000.0).fit(Xtr[ok], yt[ok]); out['ridge'] = r.predict(Xte)
        g = HistGradientBoostingRegressor(max_depth=2, learning_rate=0.03, max_iter=150, min_samples_leaf=40, l2_regularization=5.0, random_state=0).fit(Xtr[ok], yt[ok]); out['gbm'] = g.predict(Xte)
        ptr = {'ridge': r.predict(Xtr), 'gbm': g.predict(Xtr)}
        for mname in out:
            d = pd.DataFrame({'year': ty, 'model': mname, 'pred': out[mname], 'real': Z.loc[te, t].values, 'q10': np.quantile(ptr[mname], 0.10), 'q90': np.quantile(ptr[mname], 0.90)}, index=te)
            res[t].append(d)
rows = []
for t in TG:
    D = pd.concat(res[t]).dropna(subset=['real'])
    for mname, g in D.groupby('model'):
        ic = g.pred.rank().corr(g.real.rank()); n = len(g); tt = ic * np.sqrt((n - 2) / (1 - ic * ic))
        ics = [x.pred.rank().corr(x.real.rank()) for _, x in g.groupby('year')]
        sh = g[g.pred <= g.q10]; lg = g[g.pred >= g.q90]
        rows.append(dict(時間帯=t, モデル=mname, n=n, IC=ic, t値=tt, ICがプラスの年=f'{sum(v > 0 for v in ics)}/{len(ics)}',
                         全日の平均bp=g.real.mean(), 最も弱気な1割の平均bp=sh.real.mean(), 弱気1割の本数=len(sh), 弱気1割の勝率下落=(sh.real < 0).mean() * 100,
                         最も強気な1割の平均bp=lg.real.mean()))
R = pd.DataFrame(rows)
print('テスト年:', test_years, ' 特徴量の数:', len(FE))
print(R.round(3).to_string(index=False))
R.to_csv(sys.argv[3] if len(sys.argv) > 3 else '/dev/null', index=False)
