"""ポジション1つだけのEAを調べるための共通部品(GoldOshiModori の検証用)。

1分足(サーバー時刻・売値)で、入る足・向き・損切り幅・利確幅・時間で決済する足を渡すと、
1回ずつの損益(bp、コスト込み)を返す。
- 同じ1分足の中で損切りと利確の両方に届いた時は、損切りが先と考える(不利な側)。
- 足の始値が損切りを飛び越えていたら、その始値で決済(窓明けの不利も入る)。
- ポジションを持っている間に来た合図は無視する(ポジションは常に1つ)。
コスト 1.83bp/往復 = XSのスプレッド0.20ドル(約0.53bp) + 約定のずれ約1.3bp(実績から)。"""
import numpy as np, pandas as pd, numba as nb

COST = 1.83


def hm(s):
    h, m = s.split(':')
    return int(h) * 3600 + int(m) * 60


def load(d):
    return np.load(f'{d}/m1.npy'), pd.read_pickle(f'{d}/days.pkl')


def idx_at(M, ts, tol=600):
    """ts(サーバー時刻の秒)以降で最初の1分足の番号。tol秒以内に足がなければ -1(休場など)"""
    k = M[:, 0]
    i = np.minimum(np.searchsorted(k, ts), len(k) - 1)
    ok = (k[i] >= ts) & (k[i] - ts <= tol)
    return np.where(ok, i, -1)


@nb.njit(cache=True)
def run(o, h, l, ent, dirn, sl, tp, xmax, cost):
    n = len(ent); res = np.full(n, np.nan); xi = np.full(n, -1); why = np.zeros(n, np.int8); busy = -1
    for k in range(n):
        i = ent[k]; xm = xmax[k]
        if i < 0 or xm <= i or i <= busy:
            continue
        e = o[i]; d = dirn[k]; s = sl[k]; t = tp[k]; ex = np.nan; j = i; w = 0
        while j < xm:
            if d > 0:
                if j > i and o[j] <= e - s: ex = o[j]; w = 1; break
                if j > i and o[j] >= e + t: ex = o[j]; w = 2; break
                if l[j] <= e - s: ex = e - s; w = 1; break
                if h[j] >= e + t: ex = e + t; w = 2; break
            else:
                if j > i and o[j] >= e + s: ex = o[j]; w = 1; break
                if j > i and o[j] <= e - t: ex = o[j]; w = 2; break
                if h[j] >= e + s: ex = e + s; w = 1; break
                if l[j] <= e - t: ex = e - t; w = 2; break
            j += 1
        if w == 0:
            ex = o[xm]; j = xm
        res[k] = d * (ex / e - 1) * 1e4 - cost; xi[k] = j; why[k] = w; busy = j
    return res, xi, why


def signals(M, D, side, trend, ent, ex, ex_next, X, days, slk, fall=0, fall_thr=0.0):
    """その日の ent 時点で、前日終値からの動きが ATRの X倍以上(売り)/ -X倍以下(買い)なら入る候補。
    fall>0 なら、入る前 fall 分の動きが ATRの fall_thr倍以下(買い)/ -fall_thr倍以上(売り)の時だけ入る"""
    d = D.index.values; o = M[:, 1]; atr = D.atr.values; k = M[:, 0]
    ie = idx_at(M, d * 86400 + hm(ent)); pe = np.where(ie >= 0, o[np.maximum(ie, 0)], np.nan)
    mv = (pe - D.pc.values) / atr
    xi = idx_at(M, d * 86400 + (86400 if ex_next else 0) + hm(ex))
    c = (mv <= -X) if side > 0 else (mv >= X)
    if fall > 0:
        ib = np.minimum(np.searchsorted(k, k[np.maximum(ie, 0)] - fall * 60), len(k) - 1)
        b = (pe - o[ib]) / atr
        c = c & ((b <= fall_thr) if side > 0 else (b >= -fall_thr))
    sel = days & trend & c & (ie >= 0) & (xi > ie) & ~np.isnan(atr)
    return pd.DataFrame(dict(day=d[sel], e=ie[sel], x=xi[sel], side=float(side), sl=atr[sel] * slk,
                             atrp=D.atrp.values[sel], mv=mv[sel]))


def build(M, D, Xl=0.5, Xs=0.25, slk=0.5, tn=150, ent_l='23:52', ex_l='04:01', ent_s='19:00', ex_s='23:00',
          use_l=True, use_s=True, cost=COST, fall_l=0, fall_thr=0.0, trend_s=0.0):
    """GoldOshiModori の2つの形をまとめて、ポジション1つで回す。
    改善案(v1.10): fall_l>0 なら買いは「入る前 fall_l 分も下げている(ATRの fall_thr倍以下)」時だけ。
    trend_s>0 なら売りは「50日線が150日線より下で、前日終値が150日線より ATRの trend_s倍以上下」の時だけ。"""
    d = D.index.values; nxt = np.r_[d[1:], -1]
    up = (D.pc >= D[f'ma{tn}']).values; dn = (D.pc < D[f'ma{tn}']).values
    if trend_s > 0:
        dn = dn & (D.ma50 < D[f'ma{tn}']).values & (D.pc <= D[f'ma{tn}'] - trend_s * D.atr).values
    P = []
    if use_l:   # 押し目買い: 月〜木の夜、翌日が営業日
        P.append(signals(M, D, 1, up, ent_l, ex_l, True, Xl, (D.wd <= 3).values & (nxt == d + 1), slk, fall_l, fall_thr).assign(leg='買い'))
    if use_s:   # 戻り売り: 月〜金、23:00に値がある日(早仕舞いの日は除く)
        P.append(signals(M, D, -1, dn, ent_s, ex_s, False, Xs, (D.wd <= 4).values, slk).assign(leg='売り'))
    T = pd.concat(P).sort_values('e').reset_index(drop=True); n = len(T)
    r, xi, why = run(M[:, 1], M[:, 2], M[:, 3], T.e.values, T.side.values, T.sl.values, np.full(n, 1e9), T.x.values, cost)
    T['r'] = r; T['xi'] = xi; T['why'] = why
    T = T[T.r.notna()].copy()
    T['date'] = pd.to_datetime(T.day * 86400, unit='s'); T['y'] = T.date.dt.year
    return T


def summary(r, yrs, lab=''):
    r = pd.Series(np.asarray(r, float)); y = np.asarray(yrs); ok = r.notna().values; r = r[ok].reset_index(drop=True); y = y[ok]
    if len(r) == 0:
        return dict(案=lab, 回数=0)
    g = r[r > 0].sum(); ls = -r[r < 0].sum(); yy = r.groupby(y).sum(); cum = r.cumsum()
    return dict(案=lab, 回数=len(r), 平均=round(r.mean(), 2), PF=round(g / ls, 2) if ls > 0 else 99, 勝率=round((r > 0).mean() * 100),
                前半=round(r[y <= 2020].mean(), 2), 後半=round(r[y >= 2021].mean(), 2), プラス年=f'{int((yy > 0).sum())}/{len(yy)}',
                合計=round(r.sum()), 最大DD=round((cum.cummax() - cum).max()), 効率=round(r.mean() / r.std(), 3))
