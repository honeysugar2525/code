"""GoldOshiModori v1.10 の改善を確かめる(v1.00 と同じデータ・同じ物差しで比べる)。

使い方: python3 -I improve.py <build_days.py の出力フォルダ> <このフォルダ>
v1.10 の変更(どちらも 2016〜2020年 と 2021〜2026年 の両方で、見送る回の成績が悪かった形):
 - 買い: 入る前60分で値が戻している(23:52の値 > 22:52の値)日は見送る
 - 売り: 50日線が150日線以上の時と、前日終値が150日線から ATRの1倍以内の時は見送る
出すもの:
 1. いまの形・片方だけ・両方・見る長さや離れを変えた形の比較(1回の平均・前半/後半・複利の資金と落ち込み)
 2. 年ごとの差(脚ごと)
 3. 見送りになる取引の成績と、大きな負け
 4. trades_v110_2016_2026.csv(v1.10 の取引一覧。MT5のテスターと突き合わせる)"""
import sys
sys.path.insert(0, sys.argv[2])
import numpy as np, pandas as pd
from oslib import load, build, summary

M, D = load(sys.argv[1]); YPB = 3650 * 1e-4 * 160
pd.set_option('display.width', 250)
NEW = dict(fall_l=60, trend_s=1.0)

def comp(T, per=30000, cap=100, start=30000.0):
    """3万円から、資金 per 円ごとに0.01ロット(上限1ロット)。戻り値: 最後の資金, 最大の落ち込み, 1回の最大の負け(資金に対して)"""
    E = start; pk = start; dd = 0; worst = 0
    for r in T.r.values:
        u = min(max(1, int(E // per)), cap); p = u * r * YPB; worst = min(worst, p / E)
        E = max(E + p, 0); pk = max(pk, E); dd = max(dd, 1 - E / pk)
    return E, dd, worst

V = {'v1.00(いまのまま)': {}, '買いの改善だけ': dict(fall_l=60), '売りの改善だけ': dict(trend_s=1.0), 'v1.10(両方)': NEW,
     '両方・見る長さ30分': dict(fall_l=30, trend_s=1.0), '両方・90分': dict(fall_l=90, trend_s=1.0), '両方・120分': dict(fall_l=120, trend_s=1.0),
     '両方・売り0.5ATR': dict(fall_l=60, trend_s=0.5), '両方・売り1.5ATR': dict(fall_l=60, trend_s=1.5)}
print('=== 1. 比べた形(複利は3万円から3万円ごと、上限1ロット)')
rows = []; keep = {}
for lab, kw in V.items():
    T = build(M, D, **kw).reset_index(drop=True); keep[lab] = T
    s = summary(T.r, T.y, lab); E, dd, w = comp(T)
    s.update({'複利の資金': f'{E / 1e4:,.0f}万円', '落ち込み': f'{dd * 100:.0f}%', '1回の最大の負け': f'{w * 100:.0f}%'})
    rows.append(s)
print(pd.DataFrame(rows).to_string(index=False))

A = keep['v1.00(いまのまま)']; B = keep['v1.10(両方)']
print('\n=== 2. 年ごとの差(bp、v1.10 − v1.00)')
for leg in ['買い', '売り']:
    a = A[A.leg == leg].groupby('y').r.sum(); b = B[B.leg == leg].groupby('y').r.sum()
    print(leg, (b.reindex(a.index, fill_value=0) - a).round(0).astype(int).to_dict())
print('合計', (B.groupby('y').r.sum().reindex(A.y.unique(), fill_value=0) - A.groupby('y').r.sum()).round(0).astype(int).to_dict())

print('\n=== 3. v1.10 で見送りになる取引')
kb = set(zip(B.day, B.leg)); out = A[[(d, l) not in kb for d, l in zip(A.day, A.leg)]]
print(out.groupby('leg').r.agg(['count', 'mean', 'sum']).round(1).to_string())
print('−60bp以下の負け: v1.00', int((A.r <= -60).sum()), '回 → v1.10', int((B.r <= -60).sum()), '回')
print('2026年12月: v1.00', round(A[A.date >= '2026-12-01'].r.sum(), 1), 'bp / v1.10', round(B[B.date >= '2026-12-01'].r.sum(), 1), 'bp')

st = M[:, 0].astype('int64'); ts = lambda i: pd.to_datetime(st[i], unit='s').strftime('%Y-%m-%d %H:%M')
yen = B.r * YPB
csv = pd.DataFrame({'日付': B.date.dt.strftime('%Y-%m-%d'), '向き': np.where(B.side > 0, '買い', '売り'),
                    '入った時刻(サーバー)': [ts(i) for i in B.e], '決済(サーバー)': [ts(i) for i in B.xi],
                    '入った値(Exness売値)': M[B.e.values, 1].round(2), '前日比(ATR)': B.mv.round(3), 'ATR(ドル)': (B.sl / 0.5).round(2),
                    '結果(bp,コスト込み)': B.r.round(2), '決済の理由': np.where(B.why == 1, '損切り', np.where(B.why == 2, '利確', '時間')),
                    '0.01ロットの円(3650ドル・160円で換算)': yen.round(0).astype(int)})
csv.to_csv(f'{sys.argv[2]}/trades_v110_2016_2026.csv', index=False, encoding='utf-8-sig')
print(f'\n=== 4. v1.10 の取引一覧を書きました: {len(csv)}回({csv.日付.iloc[0]}〜{csv.日付.iloc[-1]})')
