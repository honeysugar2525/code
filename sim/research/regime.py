import sys
import numpy as np, pandas as pd
pd.set_option('display.width',250); pd.set_option('display.max_columns',40); pd.set_option('display.max_rows',200)
Z=pd.read_pickle(sys.argv[1]).reset_index(drop=True); Z['d']=Z.date
c=Z.c; 
for k in (20,60,120):
    net=(c-c.shift(k)).abs(); path=c.diff().abs().rolling(k).sum(); Z[f'er{k}']=net/path
Z['atrp']=Z.atrp_L1
# 1日前の値をそのまま使う(取引日の前日終了時点)
R=Z[['date']+[f'er{k}' for k in (20,60,120)]].copy()
for k in (20,60,120): R[f'er{k}']=R[f'er{k}'].shift(1)
R['atrp']=Z.atrp_L1; R['slope50']=Z.slope50_L1.abs(); R['ext200']=Z.ext200_L1.abs(); R['upd']=1
T=pd.concat([pd.read_pickle(f'{sys.argv[2]}_遅い.pkl').assign(mode='遅い'),pd.read_pickle(f'{sys.argv[2]}_速い.pkl').assign(mode='速い')]).sort_values('tin').reset_index(drop=True)
T['date']=T.tin.dt.normalize().astype('datetime64[ns]'); R['date']=R['date'].astype('datetime64[ns]')
T=pd.merge_asof(T,R.sort_values('date'),on='date',direction='backward')
def pf(x):
    x=np.asarray(x); gl=-x[x<=0].sum(); return round(x[x>0].sum()/gl,2) if gl>0 else (9.99 if x.sum()>0 else np.nan)
print('取引', len(T), ' PF', pf(T.R), ' 年', T.tin.dt.year.min(),'-',T.tin.dt.year.max())
print('\n年ごとの前日時点の「トレンドの効率」(ER60=60日間の正味の動き÷動いた距離の合計。1に近いほど一方向、0に近いほど行ったり来たり) の中央値:')
print(R.assign(y=R.date.dt.year).groupby('y')[['er20','er60','er120','atrp']].median().round(3).T.to_string())
for f in ('er60','er120','er20','slope50','ext200','atrp'):
    x=T.dropna(subset=[f]).copy(); x['b']=pd.qcut(x[f],5,duplicates='drop')
    g=x.groupby('b',observed=True)
    print(f'\n== {f} の5段階: 取引数 / PF / 平均R / 合計R')
    print(pd.DataFrame({'n':g.size(),'PF':g.R.apply(pf),'平均R':g.R.mean().round(2),'合計R':g.R.sum().round(1),f'{f}':g[f].mean().round(3),'うち2016-19':g.apply(lambda d:round(d[d.tin.dt.year<=2019].R.sum(),1),include_groups=False),'うち2020-26':g.apply(lambda d:round(d[d.tin.dt.year>=2020].R.sum(),1),include_groups=False)}).to_string())
# ウォークフォワード: 各年の前までのデータで「ER60がこの値以上の時だけ」のしきい値を選び、その年に当てる
print('\n== しきい値をその年の前までで選ぶ(ER60): 年ごとのPF(フィルターなし → あり)')
res=[]
for y in range(2019,2027):
    tr=T[(T.tin.dt.year<y)&T.er60.notna()]; te=T[(T.tin.dt.year==y)&T.er60.notna()]
    if len(tr)<80 or len(te)<8: continue
    best=None
    for th in np.arange(0.05,0.40,0.025):
        s=tr[tr.er60>=th]
        if len(s)<0.5*len(tr): continue
        v=s.R.sum()/np.sqrt(len(s))      # 取引数を少し考慮した合計R
        if best is None or v>best[1]: best=(th,v)
    th=best[0]; ts=te[te.er60>=th]
    res.append((y,th,len(te),pf(te.R),len(ts),pf(ts.R),te.R.sum(),ts.R.sum()))
    print(f'  {y}: しきい値 {th:.3f}  取引 {len(te)}→{len(ts)}  PF {pf(te.R)} → {pf(ts.R)}  合計R {te.R.sum():.1f} → {ts.R.sum():.1f}')
r=pd.DataFrame(res,columns=['y','th','n0','pf0','n1','pf1','R0','R1'])
print('  全年の合計R:', round(r.R0.sum(),1),'→',round(r.R1.sum(),1))
T.to_pickle(sys.argv[3])
