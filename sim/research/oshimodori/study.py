"""GoldOshiModori の検証(2016-01〜2026-11、Exnessの実ティックから作った1分足、コスト1.83bp/往復)。

使い方: python3 -I study.py <build_days.py の出力フォルダ> <このフォルダ>
出すもの:
 1. 2つの形(押し目買い・戻り売り)の年ごとの成績
 2. 先を当てられるか: 2016〜2020年だけで設定を選び、2021〜2026年に当てる
 3. 厳しめの確認: コスト2倍・3倍、時刻を数分ずらす、損切り幅、トレンドの日数
 4. 複利(損切りで資金の5〜20%)と、0.01ロット固定の円
 5. trades_2016_2026.csv(MT5のテスターと突き合わせる取引一覧)"""
import sys
sys.path.insert(0, sys.argv[2])
import numpy as np, pandas as pd
from oslib import COST, hm, load, idx_at, run, signals, build, summary

M, D = load(sys.argv[1]); y = D.y.values; d = D.index.values; nxt = np.r_[d[1:], -1]
pd.set_option('display.width', 250); pd.set_option('display.max_columns', 30)

# 1. 基本の形
T = build(M, D)
print('=== 1. 押し目買い(150日線の上、23:52に-0.5ATR以下なら買い→翌04:01) + 戻り売り(150日線の下、19:00に+0.25ATR以上なら売り→23:00)')
print('損切り0.5ATR、ポジション1つ')
print(pd.DataFrame([summary(T.r, T.y, '合計'), summary(T[T.leg == '買い'].r, T[T.leg == '買い'].y, '押し目買い'),
                    summary(T[T.leg == '売り'].r, T[T.leg == '売り'].y, '戻り売り')]).to_string(index=False))
print(T.groupby(['y', 'leg']).r.agg(['count', 'mean', 'sum']).round(1).unstack('leg').to_string())

# 2. 前半だけで選んで後半に当てる
print('\n=== 2. 2016〜2020年だけで設定を選び、2021〜2026年に当てる(損切り0.5ATR)')
rows = []
for tn in (50, 100, 150, 200):
    up = (D.pc >= D[f'ma{tn}']).values; dn = (D.pc < D[f'ma{tn}']).values
    for ent in ('22:00', '23:00', '23:30', '23:52'):
        for ex in ('02:01', '03:01', '04:01', '06:01', '08:01'):
            for X in (0, 0.25, 0.5, 0.75, 1.0):
                S = signals(M, D, 1, up, ent, ex, True, X, (D.wd <= 3).values & (nxt == d + 1), 0.5)
                rows.append(('買い', tn, ent, ex, X, S))
    for ent in ('16:00', '16:30', '17:00', '17:30', '18:00', '18:30', '19:00', '19:30', '20:00'):
        for ex in ('21:00', '22:00', '23:00', '23:50'):
            for X in (0, 0.25, 0.5, 0.75):
                S = signals(M, D, -1, dn, ent, ex, False, X, (D.wd <= 4).values, 0.5)
                rows.append(('売り', tn, ent, ex, X, S))
R = []
for f, tn, ent, ex, X, S in rows:
    n = len(S)
    r, _, _ = run(M[:, 1], M[:, 2], M[:, 3], S.e.values, S.side.values, S.sl.values, np.full(n, 1e9), S.x.values, COST)
    yy = pd.to_datetime(S.day * 86400, unit='s').dt.year.values; r = pd.Series(r)
    a = r[yy <= 2020]; b = r[yy >= 2021]
    if len(a) < 20 or len(b) < 20:
        continue
    R.append(dict(形=f, トレンド=tn, 入る=ent, 出る=ex, X=X, 前半回数=len(a), 前半平均=a.mean(), 前半効率=a.mean() / a.std() * np.sqrt(len(a) / 5),
                  後半回数=len(b), 後半平均=b.mean()))
R = pd.DataFrame(R).round(2)
for f in ('買い', '売り'):
    t = R[R.形 == f]; top = t[t.前半効率 >= t.前半効率.quantile(0.8)]; bot = t[t.前半効率 <= t.前半効率.quantile(0.2)]
    print(f'{f}: {len(t)}通り。後半がプラスだった割合 {(t.後半平均 > 0).mean():.0%}。前半の上位2割 → 後半の平均(中央) {top.後半平均.median():+.2f}bp、'
          f'前半の下位2割 → {bot.後半平均.median():+.2f}bp')

# 3. 厳しめの確認
print('\n=== 3. 厳しめの確認')
def line(lab, T):
    s = summary(T.r, T.y, lab); return {k: s[k] for k in ('案', '回数', '平均', 'PF', '勝率', '前半', '後半', 'プラス年', '最大DD')}
L = [line('基本', T)]
for c in (3.66, 5.49): L.append(line(f'コスト{c}bp', build(M, D, cost=c)))
for el, xl, es, xs in (('23:51', '04:00', '18:59', '22:59'), ('23:53', '04:02', '19:01', '23:01'), ('23:45', '03:55', '18:55', '22:55')):
    L.append(line(f'時刻ずらし 買い{el}→{xl} 売り{es}→{xs}', build(M, D, ent_l=el, ex_l=xl, ent_s=es, ex_s=xs)))
for k in (0.3, 0.75, 1.0): L.append(line(f'損切り{k}ATR', build(M, D, slk=k)))
for tn in (100, 200): L.append(line(f'トレンドを{tn}日線で', build(M, D, tn=tn)))
print(pd.DataFrame(L).to_string(index=False))

# 4. 複利と0.01ロット固定
print('\n=== 4. 損切りで資金のR%を賭ける複利(ロットに上限なし・最小ロットなしの理論値)')
for R_ in (5, 10, 15, 20):
    lev = R_ / (0.5 * T.atrp.values); eq = np.cumprod(1 + T.r.values * lev / 1e4)
    E = pd.Series(eq, index=T.date); yr = E.groupby(E.index.year).last(); g = yr / yr.shift(1).fillna(1.0)
    print(f'{R_:>2}%: 10年で{eq[-1]:,.1f}倍 最大の落ち込み{(1 - eq / np.maximum.accumulate(eq)).max() * 100:.0f}% 一番悪い年 {g.min():.2f}倍({g.idxmin()})')
yen = T.r * 3650 / 1e4 * 160; c = yen.cumsum()
print('\n0.01ロット固定(今の値段3,650ドル・1ドル160円で換算)の年ごとの円:')
print(yen.groupby(T.y).sum().round(-2).astype(int).to_string())
lose = (T.r < 0).astype(int).values; mx = cur = 0
for v in lose:
    cur = cur + 1 if v else 0; mx = max(mx, cur)
print(f'最大の落ち込み {(c.cummax() - c).max():,.0f}円  一番大きな負け {yen.min():,.0f}円  1回の平均 {yen.mean():,.0f}円  最長の連敗 {mx}回')

# 5. 取引一覧
st = M[:, 0].astype('int64'); ts = lambda i: pd.to_datetime(st[i], unit='s').strftime('%Y-%m-%d %H:%M')
out = pd.DataFrame({'日付': T.date.dt.strftime('%Y-%m-%d'), '向き': np.where(T.side > 0, '買い', '売り'),
                    '入った時刻(サーバー)': [ts(i) for i in T.e], '決済(サーバー)': [ts(i) for i in T.xi],
                    '入った値(Exness売値)': M[T.e.values, 1].round(2), '前日比(ATR)': T.mv.round(3), 'ATR(ドル)': (T.sl / 0.5).round(2),
                    '結果(bp,コスト込み)': T.r.round(2), '決済の理由': np.where(T.why == 1, '損切り', np.where(T.why == 2, '利確', '時間')),
                    '0.01ロットの円(3650ドル・160円で換算)': yen.round(0).astype(int)})
out.to_csv(f'{sys.argv[2]}/trades_2016_2026.csv', index=False, encoding='utf-8-sig')
print(f'\n取引一覧を書きました: {len(out)}回')
