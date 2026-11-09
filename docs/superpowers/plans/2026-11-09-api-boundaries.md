# 미구현 API 경계 구현 계획

- Jira178 / develop 5089768 기준. 사용자가 기존 구현 보존 및 라우팅·DTO·권한까지만 구현하도록 승인했습니다.
- 기존 worktree 사용, 신규 branch feature/S15P31B104-178-api-boundaries. FE179 변경은 별도 커밋/MR.
- 기존 기능을 빈 구현으로 바꾸지 않습니다. 7개 신규 경로만 기능별 Controller/Models/Service에 추가합니다.
- 센서/테스트는 PREPARATION_WRITE, 사건은 EVENT_READ 및 현재 DB 기관·시험·배정 범위 검증을 재사용합니다.
- 내부 구현 메서드는 명시적 501 FEATURE_NOT_IMPLEMENTED. 접수 이력·명령 전송·상태·버전 변경 없음.
- 요청은 JSON 타입/ID/UUID/버전/문자열 길이 검증. 응답 DTO는 인수용 초안이며 분석 결과 내부 JSON의 임의 공개 금지.

## 실행 순서

1. `ApiBoundaryIntegrationTest`에 7개 경로, 역할·자원 범위, 타입 오류, DB 무변경을 작성하고 기존 코드에서 실패를 확인합니다.
2. `common/BoundaryInput`, `sensor/SensorOperation*`, `session/DetectionTest*`, `event/EventQuery*` 추가 및 `config/SecurityConfig`의 정확한 경로만 개방합니다.
3. 동일 테스트 통과 후 전체 `gradlew.bat check bootJar javadoc`와 diff 확인.
4. `docs/api-implementation-handoff.md`에 전체 캡처 대조표·후속 메서드·계약·미정 정책/현재 501 동작을 기록합니다.
5. 독립 검토와 보완 후 Jira/개인 개발기록·develop 대상 MR 갱신. 병합/배포는 하지 않습니다.

## 검토할 실패 조건

- 타기관·타시험·미배정/배정 회수와 미정 배정 제한은 403(알 수 없는 인증 정책은 기존 401).
- 교체 대상 둘 다 권한 검사. 미설치 재고는 기존대로 기관만 접근하며 oldNode는 대상 세션 고사실 소속 확인.
- PROCTOR 사건 읽기 금지, HALLWAY 센서/테스트 변경 금지, 시험 진행 중 PROCTOR 준비 권한 금지.
- 숫자 ID/문자열 버전/비표준 UUID/누락/null/잘못된 목록 조건은 400.
- 권한과 입력 통과가 실제 성공·DB 변경으로 이어지지 않음. 기존 ACK·기준선·교시 제어는 기존 테스트로 회귀 확인.
