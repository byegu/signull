# LR-05 탐지 번들·맵은 배포가 복사하지 않음

- 심각도: 중간 · 확정 · 해결: 서버 작업(확인)
- 근거: `ai/glasses-pipeline/bundles` 는 git 밖. `deploy.sh` 는 소스만 복사(144-148행), manifest 없으면 분석기 없이 배포(137행).
- 확인: `ls glasses/bundles/detect/*/bundle_manifest.json glasses/bundles/fpmap glasses/config`, `docker compose ps glasses-analyzer`,
  `docker compose config glasses-analyzer | grep -E 'FPMAP|CONTEXT'`(값 없는 변수가 .env 로 채워지는지).
- 해결 계획: 측정 전 서버 담당이 위 명령으로 확인, 없으면 `infra/glasses-analyzer/README.md` 절차로 번들 복사. 코드 변경 없음.
