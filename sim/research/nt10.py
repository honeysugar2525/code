import sys,time; sys.path.insert(0,sys.argv[1])
import numpy as np,pandas as pd,warnings; warnings.filterwarnings('ignore')
from exload import *
pd.set_option('display.width',260); pd.set_option('display.max_columns',40); pd.set_option('display.max_rows',200)
t0=time.time(); M,a=load_ex(sys.argv[2],ym_from='2016_01',ym_to='2026_10'); print('load',round(time.time()-t0),'s  minutes',len(M.mt),flush=True)
TS=int(pd.Timestamp('2016-04-01').timestamp())
G=dict(MaxLevels=1,UseRSI=False,UseBreakout=False,MA_Fast=75,MA_Slow=225,MA_EMA=False,StopATR=3.0,TP_ATR=8.0,TrendFilter=1,TrendMAPeriod=200,SlopeBars=6,BE_ATR=3.0,TrailStart_ATR=0.0,TrailDist_ATR=0.0,CooldownHours=4.0,D1MAPeriod=60)
Q=dict(G); Q.update(MA_Fast=25,MA_Slow=75,StopATR=1.5,BE_ATR=2.0,TrailStart_ATR=4.0,TrailDist_ATR=3.0,D1VolMin=1.6)
def pf(x):
    x=np.asarray(x); gl=-x[x<=0].sum(); return round(x[x>0].sum()/gl,2) if gl>0 else (9.99 if x.sum()>0 else np.nan)
out={}
for lab,kw in (('遅い',G),('速い',Q)):
    t0=time.time(); d=runp(M,kw,t0=TS); d['y']=d.tout.dt.year; d['m']=d.tout.dt.to_period('M'); out[lab]=d
    d.to_pickle(f"{sys.argv[3]}_{lab}.pkl"); print(lab,'run',round(time.time()-t0),'s',len(d),'回',flush=True)
    rows=[]
    for y,g in d.groupby('y'):
        L=g[g.dir>0]; Sh=g[g.dir<0]
        rows.append(dict(年=int(y),回数=len(g),PF=pf(g.R),買い回数=len(L),買いPF=pf(L.R),買い合計R=round(L.R.sum(),1),売り回数=len(Sh),売りPF=pf(Sh.R),売り合計R=round(Sh.R.sum(),1)))
    print(pd.DataFrame(rows).to_string(index=False))
    L=d[d.dir>0]; Sh=d[d.dir<0]
    print(f'  通算: PF {pf(d.R)}  買い {len(L)}回 PF {pf(L.R)}  売り {len(Sh)}回 PF {pf(Sh.R)} 合計R {Sh.R.sum():.1f}')
dd=pd.concat(out.values()).sort_values('tout')
print('\n併用(遅い+速い) 年別PF:',{int(y):pf(g.R) for y,g in dd.groupby('y')},' 通算',pf(dd.R))
f=dd[(dd.tin>='2026-01-15')&(dd.tin<='2026-03-15')][['tin','tout','dir','tag','n','exit','R']]
print('\n2026/1/15〜3/15 の取引:'); print(f.round(2).to_string(index=False))
