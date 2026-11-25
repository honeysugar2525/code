import sys,time; sys.path.insert(0,sys.argv[1])
import numpy as np,pandas as pd,warnings; warnings.filterwarnings('ignore')
from exload import *
pd.set_option('display.width',260); pd.set_option('display.max_columns',40)
M,a=load_ex(sys.argv[2],ym_from='2016_01',ym_to='2026_10')
TS=int(pd.Timestamp('2016-04-01').timestamp())
G=dict(MaxLevels=1,UseRSI=False,UseBreakout=False,MA_Fast=75,MA_Slow=225,MA_EMA=False,StopATR=3.0,TP_ATR=8.0,TrendFilter=1,TrendMAPeriod=200,SlopeBars=6,BE_ATR=3.0,TrailStart_ATR=0.0,TrailDist_ATR=0.0,CooldownHours=4.0,D1MAPeriod=60)
Q=dict(G); Q.update(MA_Fast=25,MA_Slow=75,StopATR=1.5,BE_ATR=2.0,TrailStart_ATR=4.0,TrailDist_ATR=3.0,D1VolMin=1.6)
def pf(x):
    x=np.asarray(x); gl=-x[x<=0].sum(); return round(x[x>0].sum()/gl,2) if gl>0 else (9.99 if x.sum()>0 else np.nan)
rows={}
for costlab,sp in (('実際のスプレッド',None),('今の水準(0.6bp)にそろえる',0.00006),('スプレッドなし',1e-9)):
    sav=M.msp
    if sp is not None: M.msp=None
    for lab,kw in (('遅い',G),('速い',Q)):
        P=dict(DEF); P.update(kw)
        d,RU,so=M.run(P,spreadFrac=(sp or 0.0),swapLong=SWL,swapShort=SWS,tstart=TS,maxSpreadATR=0.15 if sp is None else 0.0)
        d['tin']=pd.to_datetime(d.tin,unit='s'); d['tout']=pd.to_datetime(d.tout,unit='s'); d['y']=d.tout.dt.year; rows[(costlab,lab)]=d
    M.msp=sav
for costlab in ('実際のスプレッド','今の水準(0.6bp)にそろえる','スプレッドなし'):
    dd=pd.concat([rows[(costlab,'遅い')],rows[(costlab,'速い')]])
    print(f'\n== {costlab}: 併用 通算PF {pf(dd.R)}  遅い {pf(rows[(costlab,"遅い")].R)}  速い {pf(rows[(costlab,"速い")].R)}')
    print('   年別PF(併用):',{int(y):pf(g.R) for y,g in dd.groupby('y')})
    print('   年別PF(遅い):',{int(y):pf(g.R) for y,g in rows[(costlab,'遅い')].groupby('y')})
    print('   年別 売りだけPF(遅い):',{int(y):pf(g[g.dir<0].R) for y,g in rows[(costlab,'遅い')].groupby('y')})
