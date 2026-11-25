import sys
import numpy as np, pandas as pd
pd.set_option('display.width', 250); pd.set_option('display.max_columns', 40)
Z = pd.read_pickle(sys.argv[1]); Z = Z[Z.year >= 2021].copy()
FE = ['ret1_L1', 'ret2_L1', 'rsi3_L1', 'rsi14_L1', 'ext20_L1', 'atrp_L1', 'rng1_L1', 'dd20_L1', 'updays_L1', 'dndays_L1', 'atr_r5_20_L1', 'cloc1_L1', 'gap1_L1']
# 各特徴量が全期間の中で何%点に当たるか
P = Z[FE].rank(pct=True) * 100
w = Z[(Z.date >= '2026-01-26') & (Z.date <= '2026-03-06')][['date', 'AO', 'AD', 'DAY']].copy()
for f in FE: w[f.replace('_L1', '')] = P.loc[w.index, f].round(0)
w['date'] = w.date.dt.strftime('%m/%d')
print('2026/1/26〜3/6の日ごと。AO=夜の持ち越し(前日23:52→01:01)、AD=朝(01:02→04:02)、DAY=日中、いずれも買った場合のbp。右は前日までの特徴量の「全期間の中での順位(0〜100%)」')
print(w.round(1).to_string(index=False))
# 悪かった窓を集めて、特徴量の順位がどこに偏るか
for t in ('AO', 'AD'):
    bad = Z[Z[t] <= Z[t].quantile(0.05)]
    print(f'\n{t}が下位5%の日({len(bad)}日)の、前日までの特徴量の順位の平均(50%が中立、±10%超が偏り):')
    print((P.loc[bad.index].mean()).round(0).to_dict())
    print('  うち2026年1〜2月:', int(((bad.date >= '2026-01-01') & (bad.date < '2026-03-01')).sum()), '日')
