import sys,time,itertools; sys.path.insert(0,sys.argv[1])
import numpy as np,pandas as pd,warnings; warnings.filterwarnings('ignore')
from numba import njit
from exload import *
pd.set_option('display.width',260); pd.set_option('display.max_columns',60); pd.set_option('display.max_rows',300)
M,a=load_ex(sys.argv[2],ym_from='2016_01',ym_to='2026_10'); TH=int(pd.Timestamp('2016-06-01').timestamp())
mt,mo,mh,ml,mc,msp0=M.mt,M.mo,M.mh,M.ml,M.mc,M.msp
D=M.bD; dt_=D.t.values; datr=atr_sma(D.h.values,D.l.values,D.c.values,14); dema=ema(D.c.values,60)
di=np.searchsorted(dt_+86400,mt,side='right')-1; ok=di>=60; dic=np.clip(di,0,None)
trendD=np.where(ok,np.sign(D.c.values[dic]-dema[dic]),0.0); volD=np.where(ok,datr[dic]/D.c.values[dic]*100,0.0)
H=M.b60; hatr=atr_sma(H.h.values,H.l.values,H.c.values,14); hi_=np.searchsorted(H.t.values+3600,mt,side='right')-1; hic=np.clip(hi_,0,None); atrH=np.where(hi_>=20,hatr[hic],0.0)
dayid=(mt//86400).astype(np.int64)
@njit(cache=False)
def donch(mt,mo,mh,ml,mc,msp,atrH,trendD,volD,hh,ll,xh,xl,tstart,stopk,tpk,useTrend,volMin,useExit,swL,swS,dayid,onlyShort):
    N=len(mt); out=np.zeros((60000,4)); n=0; state=0; ent=0.0; stp=0.0; tp=0.0; sd=0.0; dr=0; swp=0.0; pd_=dayid[0]
    for k in range(N):
        sp=msp[k]
        if dayid[k]!=pd_:
            if state!=0: swp+=(swL if dr>0 else swS)*mo[k]*(3.0 if (dayid[k]+3)%7==3 else 1.0)
            pd_=dayid[k]
        if state==0:
            if hh[k]>0 and atrH[k]>0 and mt[k]>=tstart and (volMin<=0 or volD[k]>=volMin) and stopk*atrH[k]>4*sp:
                if (not onlyShort) and mh[k]+sp>=hh[k] and mo[k]+sp<hh[k]+0.5*atrH[k] and (useTrend==0 or trendD[k]>0):
                    ent=max(hh[k],mo[k]+sp); dr=1; sd=stopk*atrH[k]; stp=ent-sd; tp=ent+tpk*sd if tpk>0 else 1e18; state=1; swp=0.0
                elif ml[k]<=ll[k] and mo[k]>ll[k]-0.5*atrH[k] and (useTrend==0 or trendD[k]<0):
                    ent=min(ll[k],mo[k]); dr=-1; sd=stopk*atrH[k]; stp=ent+sd; tp=ent-tpk*sd if tpk>0 else -1e18; state=1; swp=0.0
        else:
            if dr>0:
                if ml[k]<=stp: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(min(stp,mo[k])-ent-swp)/sd; out[n,3]=ent; n+=1; state=0
                elif mh[k]>=tp: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(tp-ent-swp)/sd; out[n,3]=ent; n+=1; state=0
                elif useExit==1 and ml[k]<=xl[k]: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(min(xl[k],mo[k])-ent-swp)/sd; out[n,3]=ent; n+=1; state=0
            else:
                if mh[k]+sp>=stp: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(ent-max(stp,mo[k]+sp)-swp)/sd; out[n,3]=ent; n+=1; state=0
                elif ml[k]+sp<=tp: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(ent-tp-swp)/sd; out[n,3]=ent; n+=1; state=0
                elif useExit==1 and mh[k]+sp>=xh[k]: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(ent-max(xh[k],mo[k]+sp)-swp)/sd; out[n,3]=ent; n+=1; state=0
    return out[:n]
Hh,Hl=H.h.values,H.l.values; cache={}
def get(n):
    if n not in cache:
        hh=pd.Series(Hh).rolling(n).max().values; ll=pd.Series(Hl).rolling(n).min().values
        cache[n]=(np.where(hi_>=n,hh[hic],0.0),np.where(hi_>=n,ll[hic],0.0))
    return cache[n]
def pf(x):
    x=np.asarray(x); gl=-x[x<=0].sum(); return round(x[x>0].sum()/gl,2) if gl>0 else (9.99 if x.sum()>0 else np.nan)
SW=(SWL,SWS)
def run(msp,n,xr,stopk,tpk,ut,vm,only=False):
    hh,ll=get(n); ue=1 if xr>0 else 0
    if ue: xn=max(3,int(n*xr)); xh_,xl_=get(xn)
    else: xh_,xl_=hh,ll
    o=donch(mt,mo,mh,ml,mc,msp,atrH,trendD,volD,hh,ll,xh_,xl_,TH,stopk,tpk,ut,vm,ue,SW[0],SW[1],dayid,only)
    d=pd.DataFrame(o,columns=['t','dir','R','ent']); d['t']=pd.to_datetime(d.t.astype('int64'),unit='s'); d['y']=d.t.dt.year; return d
rows=[]; t0=time.time()
msp_modern=mo*0.00006
for cost,msp in (('実スプレッド',msp0),('今の水準',msp_modern)):
    for n,xr,stopk,tpk,ut,vm in itertools.product((12,24,48,120),(0.0,0.25),(1.0,2.0,3.0),(0.0,4.0),(0,1),(0.0,1.4,1.8,2.2)):
        if xr==0 and tpk==0: continue
        d=run(msp,n,xr,stopk,tpk,ut,vm)
        if len(d)<30: continue
        r=dict(コスト=cost,N=n,exit比=xr,損切り=stopk,利確=tpk,トレンド=ut,ボラ下限=vm,回数=len(d),PF=pf(d.R),合計R=round(d.R.sum(),1),売りPF=pf(d[d.dir<0].R),売り回数=int((d.dir<0).sum()))
        for y in range(2016,2027):
            g=d[d.y==y]; r[f'p{y%100}']=pf(g.R) if len(g)>=5 else np.nan; r[f'n{y%100}']=len(g)
        rows.append(r)
df=pd.DataFrame(rows); df.to_csv(sys.argv[3],index=False); print('試した数',len(df),round(time.time()-t0),'s')
yc=[f'p{y%100}' for y in range(2016,2027)]
for cost in ('実スプレッド','今の水準'):
    q=df[(df.コスト==cost)]
    print(f'\n=== {cost}: {len(q)}通り  PF中央値 {q.PF.median()}  PF>1 の割合 {(q.PF>1).mean()*100:.0f}%')
    for vm in (0.0,1.4,1.8,2.2):
        s=q[q.ボラ下限==vm]; print(f'  ボラ下限{vm}: {len(s)}通り PF中央値 {s.PF.median()} 回数中央値 {s.回数.median():.0f} 売りPF中央値 {s.売りPF.median()}  年別PF中央値 ',{y[1:]:round(float(s[y].median()),2) for y in yc})
# 2020と2026の両方で勝つもの(荒れた2つの年)
q=df[(df.コスト=='今の水準')&(df.p20>1.2)&(df.p26>1.2)&(df.ボラ下限>0)]
print('\n今の水準のコストで、2020年と2026年の両方でPF>1.2 かつ ボラ下限あり:',len(q),'/',len(df[(df.コスト=='今の水準')&(df.ボラ下限>0)]))
print(q.sort_values('PF',ascending=False).head(15)[['N','exit比','損切り','利確','トレンド','ボラ下限','回数','PF','売りPF','売り回数']+yc].to_string(index=False))
