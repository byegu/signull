# 백엔드 develop 병합 인수 기록

> 2026-11-17 갱신: 기준선 기능은 삭제했습니다(S15P31B104-223). 아래 기준선 언급은 당시 기록입니다.

2026-10-29 · 사용자의 검증 후 병합 요청에 따라 진행했습니다. 독립 AI 코드 검토와 사용자 병합 요청을 구분하며, 별도 팀원의 승인을 받았다고 표시하지 않습니다. CI 실패나 열린 스레드 조건은 우회하지 않았습니다. 연동·배포 작업은 하지 않습니다.

## 선행 병합 결과

모든 MR의 target은 develop, squash 방식입니다. 선행 MR의 squash 후 하위 브랜치에서 원본 선행 base를 제외해 rebase했으며, 각 단계의 파일 트리가 원본 기능 HEAD와 동일함을 확인했습니다. develop/master에 직접 push하지 않았습니다.

| MR | 기능 | 원본 기능 HEAD | develop 병합 결과 |
|---|---|---|---|
| [17](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/17) | 초기 구성·Flyway·개발 데이터 | 87e9380 | 399f1925c3954b7c66da656541facd5582421e9c |
| [18](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/18) | 기관 인증·권한 | f42f562 | 93808ecfa3aca5e7c4713562186f5d820ee604bb |
| [19](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/19) | 시험·고사실 관리 | 846f154 | 2fff19b79e2d3dda94d1ad644ece9da9450f4d4b |
| [20](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/20) | 담당자 등록·배정 | c4ff19d | 3bf73e8c5141fc66ce0dac9f641942a2e81400e4 |
| [21](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/21) | 센서 조회·설치 초안 | 1c88642 | 458712a34301fa7361d6851400cd9678dd815f1a |
| [22](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/22) | 교시별 고사실 세션 생성·조회 | 3284be3 | b96fb79d6d2e443bb67460fa147ea5e834bfc191 |

[MR23](https://lab.ssafy.com/s15-final/S15P31B104/-/merge_requests/23)은 Jira101 준비 요청 검증과 후속 요구사항 점검입니다. b96fb79 위로 재정렬 후 원본845c68c와 파일 트리 동일함을 확인했고, 이후 이 인수 기록과 FE 전달 사항 검증 문서만 추가했습니다. MR23의 최종 병합 커밋은 해당 MR에서 확인합니다. 과거 기능 문서에 남은 임시 의존 브랜치 안내는 당시 병합 전 기록이며 현재 병합 상태는 이 문서와 실제 MR이 우선합니다.

## 검증 근거와 남은 경계

- 최종 누적 소스의 단위24+실제 PostgreSQL 통합147=171개, 실패/오류/건너뜀0. `backend/gradlew.bat check bootJar javadoc`.
- FE 소스 변경 없이 현재 lockfile로 설치한 테스트60개와 tsc/Vite 빌드 통과. 현재 FE가 실서버와 연동됐다는 뜻은 아닙니다.
- 준비 요청은 별도 일회용 DB/JAR에서409 차단 사유, 버전 충돌409, 타입 오류400, 무인증401과 상태 보존을 확인했습니다. 검증용 앱/DB는 종료했습니다.
- 독립 Astra 최종 리뷰는 새 준비 검증과 주변 누적 권한·잠금 코드를 확인했고 지적0건입니다. 기존 센서 label의 숫자/boolean 문자열 변환 허용은 비차단 후속 항목으로 남습니다.
- Javadoc은 UTF-8/DocLint 유지, 기존 기본 생성자 경고6개입니다. 생성 위치는 `backend/build/docs/javadoc/`이며 생성물을 커밋하지 않습니다.
- 현재 GitLab test job은 relay Node 테스트입니다. CI Passed를 Java/Docker 테스트가 원격 실행된 증거로 쓰지 않으며 실제 DB 검증은 로컬에서 별도로 수행했습니다.

**실제200 READY·불변 snapshot 생성은 미구현입니다.** 최소 센서 수/품질·기준선 통과/검토·분석 준비 증거가 미정이므로409로 차단합니다. 담당자 인증 발급, 기준선/명령/ACK/heartbeat, 사건·알림·보고서는 후속 범위입니다. 상세는 [준비 요청 계약](session-preparation-api.md), [팀원 구현 대조와 후속 요구사항](backend-requirements-audit.md)을 확인합니다.
