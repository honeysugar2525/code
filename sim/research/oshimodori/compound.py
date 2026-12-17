"""GoldOshiModori を複利で動かしたら(3万円から、522回の取引を順番どおりに)。

使い方: python3 -I compound.py <build_days.py の出力フォルダ> <このフォルダ>
1回ごとの損益(bp=価格に対する割合)は、今の値段3,650ドル・1ドル160円で円に直す
(=同じ割合の値動きが今の相場で起きたら)。0.01ロットで1bp=58.4円。
ロットはEAと同じ決め方: 資金○円ごとに0.01 / 損切りで資金のR%。0.01刻みで最小0.01、上限は MaxLot(既定1ロット)。
出すもの:
 1. 決め方ごとの2025年末・2026年11月末の資金、月平均の増え方、最大の落ち込み
 2. 年末の資金の移り変わり
 3. 好きな月から3万円で1年動かした場合(120通り)
 4. 実際の稼ぎが検証より少なかったら(1回ごとに一律で差し引く)
 5. 1回で資金を一番減らした取引"""
import sys
sys.path.insert(0, sys.argv[2])
import numpy as np, pandas as pd
from oslib import load, build

M, D = load(sys.argv[1]); T = build(M, D).reset_index(drop=True)
YPB = 3650.0 * 1e-4 * 160.0                         # 0.01ロット・1bpあたりの円
R = T.r.values; SL = 0.5 * T.atrp.values * 100      # 損切り幅(bp)
Y = T.y.values; DT = pd.to_datetime(T.date.values); MON = DT.to_period('M')
pd.set_option('display.width', 250)

def lots(mode, k, E, i):
    if mode == 'fix': return k
    if mode == 'money': return max(1, int(E // k))
    return max(1, int(E * k / 100 / (SL[i] * YPB)))

def sim(mode, k, idx=None, r=R, cap=100, start=30000.0):
    """idx の取引を順番に。戻り値: 資金の列, 各回の資金に対する損益"""
    idx = np.arange(len(r)) if idx is None else idx
    E = start; eq = []; pl = []
    for i in idx:
        p = min(lots(mode, k, E, i), cap) * r[i] * YPB
        pl.append(p / E); E = max(E + p, 0.0); eq.append(E)
        if E == 0: break
    return np.array(eq), np.array(pl)

def mdd(eq, start=30000.0):
    s = np.r_[start, eq]; return (1 - s / np.maximum.accumulate(s)).max()

MODES = [('0.01ロット固定(複利なし)', 'fix', 1), ('6万円ごとに0.01', 'money', 60000), ('3万円ごとに0.01(初期値)', 'money', 30000),
         ('2万円ごとに0.01', 'money', 20000), ('1万円ごとに0.01', 'money', 10000),
         ('損切りで資金の10%', 'risk', 10), ('損切りで資金の15%', 'risk', 15), ('損切りで資金の20%', 'risk', 20)]
i25 = np.where(Y <= 2025)[0]
print(f'最初の取引 {DT.min().date()}(150日線ができるまで取引なし)  最後 {DT.max().date()}  {len(R)}回  平均 {R.mean():+.2f}bp')

print('\n=== 1. 3万円から(ロットの上限1ロット)')
rows = []
for lab, m, k in MODES:
    a, _ = sim(m, k); b, _ = sim(m, k, i25); _, plu = sim(m, k, cap=10**12)
    rows.append({'決め方': lab, '2025年末': f'{b[-1]:,.0f}円', '2026年11月末': f'{a[-1]:,.0f}円',
                 '月平均(2016年8月〜2025年)': f'{((b[-1] / 30000) ** (1 / 113) - 1) * 100:+.1f}%',
                 '最大の落ち込み': f'{mdd(a) * 100:.0f}%', '一番低い資金': f'{min(30000, a.min()):,.0f}円',
                 '1回の最大の負け(上限なし)': f'{plu.min() * 100:.0f}%'})
print(pd.DataFrame(rows).to_string(index=False))

print('\n=== 2. 年末の資金(上限1ロット)')
yr = {}
for lab, m, k in MODES[:3] + MODES[5:6]:
    eq, _ = sim(m, k); yr[lab] = pd.Series(eq, index=Y).groupby(level=0).last()
print(pd.DataFrame(yr).map(lambda v: f'{v / 1e4:,.1f}万').to_string())

print('\n=== 3. 好きな月の初めに3万円で始めて12か月(2016年1月〜2025年12月の120通り)')
for lab, m, k in MODES[:3] + MODES[5:7]:
    ends, lows = [], []
    for p in pd.period_range('2016-01', '2025-12', freq='M'):
        eq, _ = sim(m, k, np.where((MON >= p) & (MON < p + 12))[0])
        ends.append(eq[-1] if len(eq) else 30000.0); lows.append(min(30000.0, eq.min()) if len(eq) else 30000.0)
    ends, lows = np.array(ends), np.array(lows)
    print(f'{lab}: 1年後 真ん中{np.median(ends) / 1e4:.1f}万 一番悪い{ends.min() / 1e4:.1f}万 一番良い{ends.max() / 1e4:.1f}万'
          f'  3万円を割って終わった{(ends < 30000).mean() * 100:.0f}%  途中で一度でも割った{(lows < 30000).mean() * 100:.0f}%  一番低い資金{lows.min() / 1e4:.1f}万')

print('\n=== 4. 実際の稼ぎが検証より少なかったら(2026年11月末の資金と最大の落ち込み、上限1ロット)')
for cut, lab in ((0, '検証どおり'), (1.83, 'コスト2倍(1回あと1.83bp)'), (R.mean() / 2, '稼ぎが半分'), (R.mean() * 3 / 4, '稼ぎが4分の1')):
    out = []
    for name, m, k in MODES[:4] + MODES[5:7]:
        eq, _ = sim(m, k, r=R - cut); out.append(f'{name.split("(")[0]} {eq[-1] / 1e4:,.1f}万({mdd(eq) * 100:.0f}%)')
    print(f'{lab}: ' + ' / '.join(out))
eq, _ = sim('fix', 1, r=R - R.mean() * 3 / 4); j = int(np.argmin(eq))
print(f'  稼ぎが4分の1・0.01固定: 一番低い資金 {eq.min():,.0f}円 ({DT[j].date()})')

print('\n=== 5. 1回で資金を一番減らした取引(3万円ごと)')
_, pl = sim('money', 30000)
for i in np.argsort(pl)[:3]:
    print(f"{DT[i].date()} {T.leg.values[i]} {R[i]:+.0f}bp 資金の{pl[i] * 100:.0f}% (ATR {T.atrp.values[i]:.2f}%)")
print(f'今のATR3.0%なら損切り幅150bp: 0.01ロットで{150 * YPB:,.0f}円(3万円の{150 * YPB / 300:.0f}%)')
