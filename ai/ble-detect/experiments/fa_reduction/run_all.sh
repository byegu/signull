#!/usr/bin/env bash
# FA 줄이기 실험 전체 재현(docs/FA_EXPERIMENTS.md). 출력 runs/fa/ (gitignore). 먼저 ingest·split 이 돼 있어야 한다.
# 병렬: 특징 생성 최대 FEAT_PAR 개(기본 1 — w10full 2 개 동시는 RAM 약 11 GB 라 순차), 학습 최대 2 개(실험 전용
# 세마포어 runs/fa/.train_slot{0,1}, 각 8 스레드). 결정적 학습이라 병렬 여부와 결과가 같다.
set -euo pipefail
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
export PYTHONPATH=.
FOLDS="lodo_2026-10-29 lodo_2026-11-05 lodo_2026-11-06 lodo_2026-11-09 lodo_2026-11-11 lodo_2026-11-13"
FEAT_PAR=${FEAT_PAR:-1}
TRAIN_PAR=${TRAIN_PAR:-2}
mkdir -p runs/fa/logs

feat() {  # variant split
  [ -f runs/fa/windows/$1/$2/manifest.json ] && return 0
  /usr/bin/time -f "feat $1 $2 wall %e s maxrss %M kB" $PY -m experiments.fa_reduction.featurize_fold \
    --variant $1 --split $2 > runs/fa/logs/feat_$1_$2.log 2>&1
}
train() {  # exp split
  [ -f runs/fa/scores/$1/$2_model.json ] && return 0
  /usr/bin/time -f "train $1 $2 wall %e s maxrss %M kB" $PY -m experiments.fa_reduction.train_eval \
    --exp $1 --split $2 > runs/fa/logs/train_$1_$2.log 2>&1
}
export -f feat train; export PY

# 1) 특징(창 10 s + 실험 플래그 열, 창 20/30 s)
for v in w10full w20 w30; do echo $FOLDS | tr ' ' '\n' | xargs -P $FEAT_PAR -I{} bash -c "feat $v {}"; done
# 2) B0 가 공통 파이프라인 캐시와 같은지(있는 폴드만)
[ -d data/windows/lodo_2026-11-13 ] && $PY -m experiments.fa_reduction.verify_b0_identity lodo_2026-11-13
# 3) 학습(고정 하이퍼파라미터) — 실험·폴드 조합
for e in B0 E2_w20 E2_w30 E3a_bare E3b_mined E4_history E5_rssi; do
  for s in $FOLDS; do echo "$e $s"; done
done | xargs -P $TRAIN_PAR -L 1 bash -c 'train $0 $1'
# 4) 분석: B0 → 진단 → 재학습 실험 → E1(재학습 없음)
$PY -m experiments.fa_reduction.analyze exp --exp B0
$PY -m experiments.fa_reduction.analyze diag
for e in E2_w20 E2_w30 E3a_bare E3b_mined E4_history E5_rssi; do $PY -m experiments.fa_reduction.analyze exp --exp $e; done
$PY -m experiments.fa_reduction.analyze e1 --procs 6
# 5) 조합 C(문서 §3.5: 개선 증거가 있는 E2 30 s + E4) — 특징 w30hist(순차, RAM 5.7 GB/프로세스) → 학습 → 분석
for s in $FOLDS; do feat w30hist $s; train C_w30_history $s; done
$PY -m experiments.fa_reduction.analyze exp --exp C_w30_history
$PY -m experiments.fa_reduction.report
# 6) 짧은 노출 평가(문서 §9) — 안경 토큰만 [t0, t0+N] 으로 잘라 다시 특징·점수·경보
$PY -m experiments.fa_reduction.short_exposure --exp B0 --kn-sens
for e in E2_w20 E2_w30 E4_history C_w30_history; do $PY -m experiments.fa_reduction.short_exposure --exp $e; done
$PY -m experiments.fa_reduction.short_report
