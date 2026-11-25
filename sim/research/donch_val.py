import sys,itertools,json
A=sys.argv[0]
sys.argv=['x',sys.argv[1],sys.argv[2]]
sys.path.insert(0,sys.argv[1])
import donchlib as L
import numpy as np,pandas as pd
pd.set_option('display.width',250); pd.set_option('display.max_columns',60); pd.set_option('display.max_rows',200)
msp=L.mo*0.00006        # 今のXSの水準(価格の0.6bp=約0.26ドル)
pf=L.pf
grid=[(n,xr,sk,tk,ut,vm) for n in (12,24,48,120) for xr in (0.0,0.25) for sk in (1.0,2.0,3.0) for tk in (0.0,4.0) for ut in (0,1) for vm in (0.0,1.4,1.8,2.2) if not (xr==0 and tk==0)]
cut=pd.Timestamp('2022-01-01')
rows=[]
trs={}
for g in grid:
    d=L.run(msp,*g); trs[g]=d
    a=d[d.et<cut]; b=d[d.et>=cut]
    rows.append(dict(N=g[0],exit=g[1],stop=g[2],tp=g[3],trend=g[4],vol=g[5],n_tr=len(a),pf_tr=pf(a.R) if len(a)>=15 else np.nan,R_tr=a.R.sum(),n_te=len(b),pf_te=pf(b.R) if len(b)>=15 else np.nan,R_te=b.R.sum()))
G=pd.DataFrame(rows)
print('試した組み合わせ',len(G))
for v in (0.0,1.4,1.8,2.2):
    q=G[(G.vol==v)].dropna(subset=['pf_tr','pf_te'])
    if len(q)<8: print('vol',v,'十分な本数の組み合わせ',len(q)); continue
    ic=q.pf_tr.rank().corr(q.pf_te.rank())
    top=q.sort_values('pf_tr',ascending=False).head(10)
    print(f'ボラ下限{v}: {len(q)}通り  前半PFと後半PFの順位相関 {ic:+.2f}  前半PF上位10の後半PF中央値 {top.pf_te.median():.2f}  全体の後半PF中央値 {q.pf_te.median():.2f}  前半PF中央値 {q.pf_tr.median():.2f}  後半の平均本数 {q.n_te.mean():.0f}')
# 逆向き(後半で選んで前半で試す)も
for v in (0.0,1.8):
    q=G[(G.vol==v)].dropna(subset=['pf_tr','pf_te'])
    if len(q)<8: continue
    top=q.sort_values('pf_te',ascending=False).head(10)
    print(f'  逆向き ボラ下限{v}: 後半PF上位10の前半PF中央値 {top.pf_tr.median():.2f}')
G.to_csv('donch_split.csv',index=False)
# 固定の1本(事前に決める): N48 exit0.25 stop2 tp0 トレンドなし vol>=1.8
for name,g in (('A: N48 stop2 トレンドなし vol1.8',(48,0.25,2.0,0.0,0,1.8)),('B: N48 stop2 トレンドあり vol1.8',(48,0.25,2.0,0.0,1,1.8)),('C: N24 stop2 トレンドなし vol1.8',(24,0.25,2.0,0.0,0,1.8)),('D: N48 stop2 トレンドなし vol1.4',(48,0.25,2.0,0.0,0,1.4)),('E: N48 stop2 トレンドなし vol0(常時)',(48,0.25,2.0,0.0,0,0.0))):
    d=trs[g]; d['ym']=d.et.dt.to_period('M')
    print('\n====',name,' 本数',len(d),'PF',pf(d.R),'合計R',round(d.R.sum(),1),'売り',(d.dir<0).sum(),'PF',pf(d[d.dir<0].R),'買い',(d.dir>0).sum(),'PF',pf(d[d.dir>0].R))
    print('  年別 本数/PF/R:',{int(y):(len(x),pf(x.R) if len(x)>=3 else None,round(x.R.sum(),1)) for y,x in d.groupby('y')})
    s=d.R.sort_values(ascending=False); print('  上位5本の合計R',round(s.head(5).sum(),1),' 全体の合計R',round(d.R.sum(),1),' 上位5本を除いたPF',pf(s.iloc[5:]))
    cum=d.R.cumsum(); print('  最大ドローダウン(R)',round((cum.cummax()-cum).max(),1))
    f=d[(d.et>='2026-01-20')&(d.et<'2026-03-05')]
    print('  2026/1/20〜3/4の取引:'); print(f[['et','t','dir','ent','R']].round(2).to_string(index=False))
