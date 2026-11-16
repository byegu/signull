import sys, numpy as np, pandas as pd
sys.path.insert(0,'.')
from experiments.fa_reduction import analyze as A
p=A.alert_params()
d=A.load_scores('B0','test',['lodo_2026-11-09']); s=d['score'].to_numpy(); tt=A.token_table(d)
print("== 11-09 매우 높은 임계값 ==")
for thr in (0.999,0.9995,0.9999):
    ev=A.events_at(d,s,thr,p); sm=A.summarize(A.session_stats(d,tt,ev,s,thr))
    print(f"thr={thr}: FA={sm['fa_events']} 탐지={sm['detected']}/{sm['n_glasses_sessions']}")
# FA tokens at P2 threshold
ev=A.events_at(d,s,0.8067,p)
fa_tok=set(ev['tok'])-set(tt.index[tt.is_gl])
fa_src=set(d.loc[d.tok.isin(fa_tok),'src_key'].astype(str))
print("\n== 모델과 무관한 '안경 닮은 창' 토큰 수(날짜별, 특징만) ==")
for f in A.FOLDS:
    w=pd.read_parquet(f'runs/fa/windows/w10full/{f}/test.parquet',columns=['session_id','src_key','window_end','pdu_frac_ADV_IND','company_id_present_frac','service_uuid_present_frac','tx_power_present_frac','obs_gap_min_ms','y_class','n_obs'])
    hrs=sum(A.HOURS[x] for x in w.session_id.unique())
    look=(w.pdu_frac_ADV_IND==1)&(w.company_id_present_frac==0)&(w.service_uuid_present_frac==0)&(w.tx_power_present_frac==0)&w.obs_gap_min_ms.between(950,1100)
    o=w[look&(w.y_class!='GLASSES-X01ULTRA')]
    c=o.groupby(['session_id','src_key']).size()
    t5=c[c>=5]
    print(f, f"h={hrs:.2f} 닮은창≥5 OTHER 토큰={len(t5)} ({len(t5)/hrs:.1f}/h), 닮은 창 수={int(c.sum())}")
    if f=='lodo_2026-11-09': w09=w
# same device across dates (EXP-020 shares key): 11-09 FA tokens on 11-11/11-13?
print("\n== 11-09 오경보 토큰이 다른 날짜(EXP-020)에도 나타났나 ==")
for f in ('lodo_2026-11-11','lodo_2026-11-13'):
    w=pd.read_parquet(f'runs/fa/windows/w10full/{f}/test.parquet',columns=['src_key','pdu_frac_ADV_IND','tx_power_present_frac','obs_gap_min_ms','company_id_present_frac'])
    seen=fa_src & set(w.src_key.astype(str))
    sub=w[w.src_key.astype(str).isin(seen)]
    bare=((sub.pdu_frac_ADV_IND==1)&(sub.tx_power_present_frac==0)&(sub.company_id_present_frac==0)).mean() if len(sub) else float('nan')
    print(f, f"FA 토큰 {len(fa_src)} 중 {len(seen)} 개 등장, 그 창들의 맨 ADV_IND 비율={bare:.2f}")
    ds=A.load_scores('B0','test',[f]); 
    m=ds[ds.src_key.astype(str).isin(seen)]
    if len(m): print("   그 날 자기 폴드 모델 점수: 토큰별 최대 중앙값", round(m.groupby('src_key',observed=True).score.max().median(),3), "≥0.99 토큰", int((m.groupby('src_key',observed=True).score.max()>=0.99).sum()))
# was FA device in 11-09 fold TRAIN?
tr=pd.read_parquet('runs/fa/windows/w10full/lodo_2026-11-09/train.parquet',columns=['src_key','session_id'])
print("11-09 폴드 학습셋에 있던 FA 토큰 수:", len(fa_src & set(tr.src_key.astype(str))))
# FA concentration by session and per-token events
e=ev[ev.tok.isin(fa_tok)].merge(tt[['session_id']],left_on='tok',right_index=True)
print("\n세션별 FA 사건:", e.groupby('session_id').size().rename(lambda x:x[-16:]).to_dict())
print("토큰당 사건 수 분포:", e.groupby('tok').size().describe()[['mean','50%','max']].round(1).to_dict())
