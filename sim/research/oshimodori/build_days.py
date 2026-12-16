"""金の1分足(Exness XAUUSDm。sim/tick2m1.py で月ごとに作った npy)から、
サーバー時刻(XSと同じ NY時間+7)の1分足と、サーバー日ごとの表を作る。

使い方: python3 -I build_days.py <月ごとのnpyのフォルダ> <出力フォルダ>
出力:
  m1.npy   列 = サーバー時刻(秒), 始値, 高値, 安値, 終値(すべて売値), スプレッド
  days.pkl サーバー日ごと(平日のみ): 始値・高値・安値・終値、前日終値 pc、
           ATR14(前日までの14日の真の値幅の単純平均) atr、atrp(=atr÷前日終値×100)、
           移動平均 ma50/ma100/ma150/ma200(前日までの終値の単純平均)
EAの GoldOshiModori.mq5 は日足から同じ計算をしています。"""
import sys, glob
import numpy as np, pandas as pd

src, out = sys.argv[1], sys.argv[2]
fs = sorted(glob.glob(f'{src}/XAUUSDm_*.npy'))
a = np.concatenate([np.load(f) for f in fs]); a = a[np.argsort(a[:, 0])]
t = a[:, 0].astype('int64')
ny = pd.to_datetime(t, unit='s', utc=True).tz_convert('America/New_York').tz_localize(None)
st = ny.values.astype('datetime64[s]').astype('int64') + 7 * 3600          # サーバー時刻 = NY時間+7
o, h, l, c, sp = (a[:, k] for k in (1, 2, 3, 4, 5))
np.save(f'{out}/m1.npy', np.column_stack([st, o, h, l, c, sp]))

D = pd.DataFrame({'day': st // 86400, 'o': o, 'h': h, 'l': l, 'c': c}).groupby('day').agg(
    o=('o', 'first'), h=('h', 'max'), l=('l', 'min'), c=('c', 'last'))
D['date'] = pd.to_datetime(D.index * 86400, unit='s'); D['wd'] = D.date.dt.dayofweek
D = D[D.wd < 5].copy()
pc = D.c.shift(1); D['pc'] = pc
tr = np.maximum(D.h, pc) - np.minimum(D.l, pc)
D['atr'] = tr.rolling(14).mean().shift(1); D['atrp'] = D.atr / pc * 100
for n in (50, 100, 150, 200):
    D[f'ma{n}'] = D.c.rolling(n).mean().shift(1)
D['y'] = D.date.dt.year
D.to_pickle(f'{out}/days.pkl')
print(len(D), '日', D.date.min().date(), '〜', D.date.max().date())
