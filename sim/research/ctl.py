import sys
sys.argv=['x',sys.argv[1],sys.argv[2]]
sys.path.insert(0,sys.argv[1])
import donchlib as L
import numpy as np,pandas as pd
msp=L.mo*0.00006; pf=L.pf
# 対照: チャネル条件なしで「常に買い(または常に売り)で入る」。出口(2ATR損切り+12本安値/高値割れ)はブレイクと同じ
def ctl(dirn,stopk=2.0,xr=0.25,n=48):
    hh,ll=L.get(n); xn=max(3,int(n*xr)); xh,xl=L.get(xn)
    if dirn>0: h2=L.mo-0.01; l2=np.zeros_like(L.mo)
    else: h2=np.zeros_like(L.mo)+1e-9; l2=L.mo+0.01       # 売りは ml<=ll が常に真
    hr=(L.mt%3600==0)
    h2=np.where((hh>0)&hr,h2,0.0); l2=np.where((ll>0)&hr,l2,0.0)
    o=L.donch(L.mt,L.mo,L.mh,L.ml,L.mc,msp,L.atrH,L.trendD,L.volD,h2,l2,xh,xl,L.TH,stopk,0.0,0,0.0,1,L.SW[0],L.SW[1],L.dayid,False)
    d=pd.DataFrame(o,columns=['t','dir','R','ent','et']); d['t']=pd.to_datetime(d.t.astype('int64'),unit='s'); d['et']=pd.to_datetime(d.et.astype('int64'),unit='s'); d['y']=d.et.dt.year; return d
def show(name,d):
    print(f'{name:28} 本数{len(d):5} PF{pf(d.R):5} 合計R{d.R.sum():7.1f}  年別PF',{int(y)%100:pf(x.R) for y,x in d.groupby('y')})
L_=ctl(1); S_=ctl(-1)
show('常に買い(対照)',L_); show('常に売り(対照)',S_)
B=L.run(msp,48,0.25,2.0,0.0,0,0.0)
show('ブレイク 買いのみ',B[B.dir>0]); show('ブレイク 売りのみ',B[B.dir<0])
# 価格の上昇そのもの
D=L.M.bD; c=D.c.values; yrs=pd.to_datetime(D.t.values,unit='s').year
print('金の年間騰落(日足終値):',{int(y)%100:round((c[yrs==y][-1]/c[yrs==y][0]-1)*100) for y in sorted(set(yrs))})
