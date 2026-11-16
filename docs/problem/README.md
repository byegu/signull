# 실측 전 문제 목록과 해결 계획 (2026-11-17, S15P31B104-213)

2026-11-17 실측 준비 점검(코드·설정 읽기 4갈래, 서버 `.env`·DB 미확인)에서 찾은 문제입니다.
각 문서는 **증상 · 근거 · 확인 방법 · 해결 계획 · 담당/상태**를 담습니다. "저장소 MR" 은 코드로 고치는 것, "서버 작업" 은
서버 담당이 `.env`·방화벽·DB 에서 해야 하는 것, "팀 결정" 은 정책 결정이 먼저인 것입니다.

| ID | 문제 | 심각도 | 해결 방식 | MR |
|---|---|---|---|---|
| [LR-01](LR-01-broker-firewall.md) | 브로커 8883 방화벽이 14.50.47.0/24 밖을 DROP | 높음 | 서버 작업 + 점검 도구 | lab-readiness |
| [LR-02](LR-02-demo-mode.md) | 시연 모드 꺼지면 활성 고사실 0(준비 증거 보내는 쪽 없음) | 높음 | 서버 작업 + 점검 도구, 근본 해결은 팀 결정 | lab-readiness |
| [LR-03](LR-03-sensor-enabled.md) | 센서 `enabled=true` 아니면 관측이 고사실에 안 붙음 | 높음 | 현장 작업(웹 배치) + 점검 도구 | lab-readiness |
| [LR-04](LR-04-analyzer-token.md) | 분석기 전용 토큰을 두면 401, 사건 영구 버림 | 중간 | 저장소 MR(compose·문서) | infra-mqtt-acl-token |
| [LR-05](LR-05-bundles-deploy.md) | 탐지 번들·맵은 배포가 복사하지 않음 | 중간 | 서버 작업(확인) | — |
| [LR-06](LR-06-dynsec-2-1.md) | 자동 발급 계정 발행이 브로커 2.1.2 에서 미검증 | 높음(의심) | 서버 검증 절차 | — |
| [LR-07](LR-07-demo-layout-version.md) | 시연 모드 세션은 layoutVersion=null → 자리 판정 안 함 | 높음 | 저장소 MR(백엔드) | be-demo-layout-version |
| [LR-08](LR-08-lab-fpmap.md) | 연구실 맵 room_id·seatId 불일치(D-01) | 높음 | 서버 데이터 기반 맵 파생 + 팀 결정 | — |
| [LR-09](LR-09-sensor-read-during-exam.md) | 교시 중 감독관 센서 조회 권한 빠짐 | 높음 | 시연 모드로 회피, 권한 변경은 팀 결정 | — |
| [LR-10](LR-10-detect-test-mock.md) | 탐지 시험 화면이 dev 에서 목업(무작위 좌석) | 높음 | 저장소 MR(프론트) | fe-live-sensors-mock-label |
| [LR-11](LR-11-heartbeat-expiry.md) | 센서 ONLINE 이 만료되지 않음 | 중간 | 저장소 MR(백엔드) | be-heartbeat-expiry |
| [LR-12](LR-12-live-sensor-refresh.md) | `/live` 센서 상태가 처음 값에서 멈춤 | 중간 | 저장소 MR(프론트) | fe-live-sensors-mock-label |
| [LR-13](LR-13-session-pick.md) | 분석기·화면의 세션 고르는 순서가 다름 | 중간 | 현장 작업(세션 하나) + 후속 MR | — |
| [LR-14](LR-14-clock.md) | 노트북 시계 차이(+5 s 400, −120 s 전부 버림) | 중간 | 현장 작업 + 점검 도구 | lab-readiness |
| [LR-15](LR-15-status-acl.md) | 분석기가 status 토픽을 구독하지만 ACL 읽기 권한 없음 | 낮음 | 저장소 MR(브로커 ACL) | infra-mqtt-acl-token |

이상 없음 확인: 사건 PUT 계약·인증 경로, SSE 경로·nginx·커밋 후 발행, MQTT 토픽·본문 스키마·크기, Flyway V1–V7, dev 빌드 `VITE_SERVICE_API=true`.
자격 증명 갱신 때 잠깐 끊김은 설계 동작(재전송·중복 제거로 손실 없음)이라 목록에서 뺐습니다.

## 측정 당일 서버 담당 요청(한 번에)

```bash
cd /srv/signull/dev
grep -c '^SIGNULL_DEMO_OPEN=true$' .env            # 1 (LR-02)
grep -c '^GLASSES_ANALYZER_API_TOKEN=.' .env       # 0 (LR-04, MR 병합 전)
grep -c SPRING_PROFILES_ACTIVE .env                # 0
sudo iptables -S DOCKER-USER | grep 8883           # 실험실 공인 IP 대역 허용 (LR-01)
ls glasses/bundles/detect/*/bundle_manifest.json glasses/bundles/fpmap glasses/config   # LR-05
docker compose ps glasses-analyzer
```
```sql
SELECT version, success FROM flyway_schema_history ORDER BY installed_rank;                        -- 7까지 true
SELECT node_uid, placement_json->'enabled' en, last_seen_at FROM sensor_node WHERE exam_room_id=21 ORDER BY node_uid;  -- LR-03
SELECT session_id, state, config_snapshot->'layoutVersion' lv FROM exam_room_session WHERE exam_room_id=21;          -- LR-07·13
SELECT layout_version, jsonb_path_query_array(layout_json,'$.seats[*].id') FROM exam_room WHERE exam_room_id=21;     -- LR-08
```
