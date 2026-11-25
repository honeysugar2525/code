import sys
import numpy as np, pandas as pd
pd.set_option('display.width', 250); pd.set_option('display.max_columns', 40); pd.set_option('display.max_rows', 300)
Z = pd.read_pickle(sys.argv[1]).reset_index(drop=True)
# 対象日 i の「始値」で売り、i+k日目の終値で買い戻した時の損益(bp、売りなので下がれば+)
for k in (1, 2, 3, 5, 10):
    Z[f'S{k}'] = -(Z.c.shift(-(k - 1)) / Z.o - 1) * 1e4
# その日の値幅を使った損切り(日足の高値を使うため、ここでは終値ベースの単純な成績だけ見る)
base = {k: Z[f'S{k}'].mean() for k in (1, 2, 3, 5, 10)}
print('全日の平均(売った場合,bp):', {k: round(v, 1) for k, v in base.items()}, ' ※買い持ち優位の期間なのでマイナスが普通')
def study(name, m, quiet=False):
    x = Z[m]
    # 連続した日はひとまとまりの出来事として数える(前の出来事から10営業日以上あいたら別)
    idx = x.index.values; ep = []; last = -99
    for i in idx:
        if i - last > 10: ep.append(i)
        last = i
    xe = Z.loc[ep]
    print(f'\n--- {name}: {len(x)}日 / 出来事 {len(ep)}回')
    print('  全日ベース  ', {f'{k}日': round(x[f"S{k}"].mean(), 1) for k in (1, 2, 3, 5, 10)}, ' 勝率(1日)', f'{(x.S1 > 0).mean() * 100:.0f}%')
    print('  出来事の最初の日だけ', {f'{k}日': round(xe[f"S{k}"].mean(), 1) for k in (1, 2, 3, 5, 10)}, ' 勝率(1日)', f'{(xe.S1 > 0).mean() * 100:.0f}%  (5日)', f'{(xe.S5 > 0).mean() * 100:.0f}%')
    if not quiet:
        t = xe[['date', 'ret1_L1', 'rsi14_L1', 'ext20_L1', 'rng1_L1', 'cloc1_L1', 'S1', 'S3', 'S5']].copy(); t['date'] = t.date.dt.strftime('%Y-%m-%d'); print(t.round(1).to_string(index=False))
study('買われすぎの頂点(RSI14≥75, 20日平均から+2.5ATR以上, 前日の値幅が大きく(1.5ATR以上)終値が下半分)', (Z.rsi14_L1 >= 75) & (Z.ext20_L1 >= 2.5) & (Z.rng1_L1 >= 1.5) & (Z.cloc1_L1 <= 0.5))
study('買われすぎの後の反転日(RSI14≥75, +2.5ATR以上, 前日が陰線)', (Z.rsi14_L1 >= 75) & (Z.ext20_L1 >= 2.5) & (Z.body1_L1 < 0))
study('緩い定義(RSI14≥70, +2ATR以上, 前日が陰線)', (Z.rsi14_L1 >= 70) & (Z.ext20_L1 >= 2.0) & (Z.body1_L1 < 0), quiet=True)
study('前日が-3%以上の暴落', (Z.ret1_L1 <= -3), quiet=False)
study('前日が+3%以上の急騰', (Z.ret1_L1 >= 3), quiet=True)
