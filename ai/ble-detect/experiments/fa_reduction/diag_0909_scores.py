import sys, numpy as np, pandas as pd
sys.path.insert(0,'.')
from experiments.fa_reduction import analyze as A
p=A.alert_params()
FOLDS=A.FOLDS
thrP2={'lodo_2026-10-29':0.9526,'lodo_2026-11-05':0.9991,'lodo_2026-11-06':0.9889,'lodo_2026-11-09':0.8067,'lodo_2026-11-11':0.9772,'lodo_2026-11-13':0.9890}
def fire_thr(d, s):
    out={}
    for tk,g in d.groupby('tok',sort=False):
        sel=g.index.to_numpy()
        if s[sel].max()<0.5: continue
        out[tk]=A.token_max_alert_threshold(s[sel], d['window_end'].to_numpy()[sel], p)
    return pd.Series(out,dtype=float)
print("== 1. 날짜별(자기 폴드 모델) OTHER 토큰과 점수 ==")
res={}
for f in FOLDS:
    d=A.load_scores('B0','test',[f]); s=d['score'].to_numpy()
    hrs=sum(A.HOURS[x] for x in d.session_id.astype(str).unique())
    tt=d.groupby('tok').agg(is_gl=('is_gl','first'),mx=('score','max'))
    oth=tt[~tt.is_gl]
    ft=fire_thr(d,s); gl_ft=ft[ft.index.isin(tt.index[tt.is_gl])]; ot_ft=ft[ft.index.isin(oth.index)]
    gmin=gl_ft[np.isfinite(gl_ft)].min()
    res[f]=(d,s)
    print(f, f"h={hrs:.2f} OTHER토큰={len(oth)} ({len(oth)/hrs:.0f}/h)",
          "창점수최대≥0.8/0.95/0.99:", [(oth.mx>=t).sum() for t in (0.8,0.95,0.99)],
          "| 경보가능 OTHER @0.81/0.95/0.99:", [int((ot_ft>=t).sum()) for t in (0.8067,0.95,0.99)],
          f"| 안경 경보가능 최저임계={gmin:.3f}, 그 임계에서 OTHER 경보토큰={int((ot_ft>=gmin).sum())}")
print("\n== 2. 11-09 에 다른 임계값을 쓰면 ==")
d,s=res['lodo_2026-11-09']; tt=A.token_table(d)
for thr in (0.8067,0.9,0.95,0.97,0.99,0.995):
    ev=A.events_at(d,s,thr,p); ss=A.session_stats(d,tt,ev,s,thr); sm=A.summarize(ss)
    print(f"thr={thr}: FA={sm['fa_events']} ({sm['fa_per_h']:.1f}/h) 탐지={sm['detected']}/{sm['n_glasses_sessions']}")
print("\n== 3. 폴드별 VAL 안경 토큰의 경보가능 최고 임계값(낮을수록 임계값을 끌어내림) ==")
for f in FOLDS:
    dv=A.load_scores('B0','val',[f]); sv=dv['score'].to_numpy()
    tt=dv.groupby('tok').agg(is_gl=('is_gl','first'),sid=('session_id','first'))
    vals=[]
    for tk in tt.index[tt.is_gl]:
        sel=dv.index[dv.tok==tk].to_numpy()
        vals.append((str(tt.loc[tk,'sid'])[-16:-8], round(A.token_max_alert_threshold(sv[sel],dv['window_end'].to_numpy()[sel],p),3)))
    print(f, sorted(vals,key=lambda x:x[1]))
