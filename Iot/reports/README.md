# reports/

실험별 결과 보고서. 작업 규칙: `AGENTS.md`.

- `make report EXP=<ID> [SUBSET=<이름>]` → `reports/<EXP>/report_draft_<날짜>[__<SUBSET>].md`
- 결과 폴더의 그래프(`make plot`)는 `reports/<EXP>/figures/<run_id>/` 로 복사되어 보고서가 git 제외 폴더(`results/*/runs/`)에 의존하지 않는다.
- 초안의 해석·한계·다음 실험 절은 연구자가 작성하고, 확정본은 `report_final.md` 등으로 따로 저장한다(같은 날 초안은 재생성 시 덮어써짐).
