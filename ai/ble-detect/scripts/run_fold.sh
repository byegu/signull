#!/usr/bin/env bash
# 폴드 실행(기본 lodo_2026-11-13, 인자로 분할 이름): 다섯 모델 같은 설정으로 학습(잠금) → test/val 평가 → compare. 결과는 runs/ 아래(gitignore). 먼저 featurize --split <S>.
set -u
cd "$(dirname "$0")/.."
S=${1:-lodo_2026-11-13}
for m in rule_noname rule lgbm gru tcn; do
  /usr/bin/time -f "$m train wall %e s maxrss %M kB" .venv/bin/python -m bledetect train --model $m --split $S || echo "FAIL train $m"
  for sub in test val; do
    /usr/bin/time -f "$m eval-$sub wall %e s maxrss %M kB" .venv/bin/python -m bledetect evaluate --model $m --split $S --subset $sub || echo "FAIL eval $m $sub"
  done
done
.venv/bin/python -m bledetect compare --models rule_noname,lgbm,gru,tcn,rule --split $S
echo FOLD_DONE
