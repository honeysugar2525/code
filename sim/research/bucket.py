import sys
import numpy as np, pandas as pd
pd.set_option('display.width', 250); pd.set_option('display.max_columns', 40); pd.set_option('display.max_rows', 200)
Z = pd.read_pickle(sys.argv[1]); y0 = int(sys.argv[2]) if len(sys.argv) > 2 else 0
Z = Z[Z.year >= y0].copy()
TG = ['AO', 'AD', 'DAY', 'C2C']
for t in TG:
    lo, hi = Z[t].quantile([0.005, 0.995]); Z[t + '_w'] = Z[t].clip(lo, hi)
print('全体の平均(bp):', Z[TG].mean().round(2).to_dict(), ' 標準偏差:', Z[TG].std().round(1).to_dict(), ' n=', len(Z))
def tab(f, q=5):
    x = Z.dropna(subset=[f]).copy(); x['b'] = pd.qcut(x[f], q, duplicates='drop')
    g = x.groupby('b', observed=True)
    r = pd.DataFrame({'n': g.size(), f'{f}の平均': g[f].mean().round(2), **{t: g[t + '_w'].mean().round(2) for t in TG}})
    # 年ごとにその段階のAO平均が正だった年数
    r['AOがプラスの年'] = g.apply(lambda d: f"{int((d.groupby('year').AO_w.mean() > 0).sum())}/{d.year.nunique()}", include_groups=False)
    print(f'\n== {f}'); print(r.to_string())
for f in ('ret1_L1', 'ret2_L1', 'rsi3_L1', 'ext20_L1', 'atrp_L1', 'rng1_L1', 'dd20_L1', 'updays_L1', 'cloc1_L1', 'atr_r5_20_L1'):
    tab(f)
# 極端な日: 前日が大きく上げた / 大きく下げた
print('\n=== 前日の騰落で見た極端な日')
for lab, m in (('前日 +2%以上', Z.ret1_L1 >= 2), ('前日 +1%〜2%', (Z.ret1_L1 >= 1) & (Z.ret1_L1 < 2)), ('前日 -1%〜+1%', Z.ret1_L1.abs() < 1), ('前日 -2%〜-1%', (Z.ret1_L1 <= -1) & (Z.ret1_L1 > -2)), ('前日 -2%以下', Z.ret1_L1 <= -2),
               ('前日と前々日が両方 +1%以上', (Z.ret1_L1 >= 1) & (Z.ret1_L2 >= 1)), ('前日と前々日が両方 -1%以下', (Z.ret1_L1 <= -1) & (Z.ret1_L2 <= -1))):
    x = Z[m]; print(f'{lab:22} n={len(x):4}  ' + '  '.join(f'{t} {x[t + "_w"].mean():+6.2f}' for t in TG) + f'   (AOの勝率 {(x.AO > 0).mean() * 100:.0f}%  DAYの勝率 {(x.DAY > 0).mean() * 100:.0f}%)')
