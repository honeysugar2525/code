"""シミュレーションのページ用に、GoldOshiModori の全取引を JSON にする。

使い方: python3 -I page_data.py <build_days.py の出力フォルダ> <このフォルダ> <出力の json>
1回ごと: [日本時間の入る時刻, 決済の時刻, 向き(1=買い/-1=売り), 入った値, 決済の値, 損切りの値,
          決済の理由(0=時刻/1=損切り), 入る時の動き(ATRの何倍), ATR(%), 損益(bp、コスト1.83bp込み),
          日本時間とMT5(サーバー)時間の差(時間、冬7/夏6),
          v1.10でも入るか(1/0), 入る前60分の動き(ATRの何倍), 前日終値の150日線からの離れ(ATRの何倍),
          v1.10で見送る理由(0=入る / 1=買いの直前60分で戻していた / 2=売りで50日線が150日線以上 / 3=売りで150日線からATRの1倍以内)]
取引は v1.00 の全取引。v1.10 の取引はその一部(買いと売りの時間は重ならないので、見送り以外は同じ結果)。
now: データの最後の日(サーバー時間)の 前日の終値・ATR・150日線・50日線 と、その日の日本時間との差
値段は Exness の売値(Bid)。決済の値は損益から逆算(窓明けで損切りを飛び越えた時はその値)。"""
import sys, json
sys.path.insert(0, sys.argv[2])
import numpy as np, pandas as pd
from oslib import load, build, COST

M, D = load(sys.argv[1]); T = build(M, D).reset_index(drop=True)
N = build(M, D, fall_l=60, trend_s=1.0).reset_index(drop=True)          # v1.10 の既定値
new = {(int(a), b): r for a, b, r in zip(N.day, N.leg, N.r)}
assert all(abs(T.r[i] - new[(int(T.day[i]), T.leg[i])]) < 1e-9 for i in range(len(T)) if (int(T.day[i]), T.leg[i]) in new) and \
       all(k in set(zip(T.day.astype(int), T.leg)) for k in new), 'v1.10 の取引が v1.00 の一部になっていない'
Dx = D.reindex(T.day)
st = M[:, 0].astype('int64'); o = M[:, 1]

def ny(sec):
    return pd.to_datetime(sec - 7 * 3600, unit='s').tz_localize('America/New_York', ambiguous=False, nonexistent='shift_forward')
def jst(sec):
    return ny(sec).tz_convert('Asia/Tokyo').strftime('%Y-%m-%d %H:%M')
def extra(n_, k):
    d = Dx.iloc[n_]; a = float(d.atr); ie = int(k.e)
    ib = int(np.searchsorted(st, st[ie] - 3600)); b60 = (o[ie] - o[ib]) / a
    dist = (float(d.pc) - float(d.ma150)) / a; keep = (int(k.day), k.leg) in new
    rs = 0 if keep else (1 if k.side > 0 else (2 if d.ma50 >= d.ma150 else 3))
    return [int(keep), round(float(b60), 2), round(float(dist), 2), rs]
def off(sec):  # サーバー時間 = NY+7、日本時間 = UTC+9 なので、差は 2 - (NYのUTCとの差)
    return int(round(2 - ny(sec).utcoffset().total_seconds() / 3600))

rows = []
for n_, k in enumerate(T.itertuples()):
    e = o[k.e]; d = int(k.side)
    ex = e * (1 + (k.r + COST) / 1e4 / d)
    slp = e - k.sl if d > 0 else e + k.sl
    rows.append([jst(st[k.e]), jst(st[k.xi]), d, round(float(e), 2), round(float(ex), 2), round(float(slp), 2),
                 int(k.why), round(float(k.mv), 2), round(float(k.atrp), 3), round(float(k.r), 2), off(st[k.e])] + extra(n_, k))
last_bar = pd.to_datetime(st[-1] - 7 * 3600, unit='s').tz_localize('America/New_York').tz_convert('Asia/Tokyo')
out = dict(src='Exness XAUUSDm の実ティック', data_from=str(D.date.min().date()), data_to=last_bar.strftime('%Y-%m-%d %H:%M'),
           cost_bp=COST, trades=rows,
           now=dict(date=str(D.date.iloc[-1].date()), pc=round(float(D.pc.iloc[-1]), 2), atr=round(float(D.atr.iloc[-1]), 2),
                    ma150=round(float(D.ma150.iloc[-1]), 2), ma50=round(float(D.ma50.iloc[-1]), 2), off=off(st[-1])))
with open(sys.argv[3], 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
print(len(rows), '回(v1.10では', sum(r[11] for r in rows), '回)', rows[0][0], '〜', rows[-1][0], ' データの最後(日本時間)', out['data_to'])
