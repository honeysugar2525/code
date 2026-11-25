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
    N=len(mt); out=np.zeros((400000,5)); et=0.0; n=0; state=0; ent=0.0; stp=0.0; tp=0.0; sd=0.0; dr=0; swp=0.0; pd_=dayid[0]
    for k in range(N):
        sp=msp[k]
        if dayid[k]!=pd_:
            if state!=0: swp+=(swL if dr>0 else swS)*mo[k]*(3.0 if (dayid[k]+3)%7==3 else 1.0)
            pd_=dayid[k]
        if state==0:
            if hh[k]>0 and atrH[k]>0 and mt[k]>=tstart and (volMin<=0 or volD[k]>=volMin) and stopk*atrH[k]>4*sp:
                if (not onlyShort) and mh[k]+sp>=hh[k] and mo[k]+sp<hh[k]+0.5*atrH[k] and (useTrend==0 or trendD[k]>0):
                    ent=max(hh[k],mo[k]+sp); dr=1; sd=stopk*atrH[k]; stp=ent-sd; tp=ent+tpk*sd if tpk>0 else 1e18; state=1; swp=0.0; et=mt[k]
                elif ml[k]<=ll[k] and mo[k]>ll[k]-0.5*atrH[k] and (useTrend==0 or trendD[k]<0):
                    ent=min(ll[k],mo[k]); dr=-1; sd=stopk*atrH[k]; stp=ent+sd; tp=ent-tpk*sd if tpk>0 else -1e18; state=1; swp=0.0; et=mt[k]
        else:
            if dr>0:
                if ml[k]<=stp: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(min(stp,mo[k])-ent-swp)/sd; out[n,3]=ent; out[n,4]=et; n+=1; state=0
                elif mh[k]>=tp: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(tp-ent-swp)/sd; out[n,3]=ent; out[n,4]=et; n+=1; state=0
                elif useExit==1 and ml[k]<=xl[k]: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(min(xl[k],mo[k])-ent-swp)/sd; out[n,3]=ent; out[n,4]=et; n+=1; state=0
            else:
                if mh[k]+sp>=stp: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(ent-max(stp,mo[k]+sp)-swp)/sd; out[n,3]=ent; out[n,4]=et; n+=1; state=0
                elif ml[k]+sp<=tp: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(ent-tp-swp)/sd; out[n,3]=ent; out[n,4]=et; n+=1; state=0
                elif useExit==1 and mh[k]+sp>=xh[k]: out[n,0]=mt[k]; out[n,1]=dr; out[n,2]=(ent-max(xh[k],mo[k]+sp)-swp)/sd; out[n,3]=ent; out[n,4]=et; n+=1; state=0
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
    d=pd.DataFrame(o,columns=['t','dir','R','ent','et']); d['t']=pd.to_datetime(d.t.astype('int64'),unit='s'); d['et']=pd.to_datetime(d.et.astype('int64'),unit='s'); d['y']=d.et.dt.year; return d
