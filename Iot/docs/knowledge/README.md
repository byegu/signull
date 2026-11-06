# knowledge/ — 배경 지식과 참고 자료

| 파일 | 내용 |
|---|---|
| `research_scope.md` | 연구 범위, 하지 않는 것, 승인 관리 위치 — **실험 전에 먼저 읽기** |
| `background_signals.md` | BLE 광고, Wi-Fi 관리 프레임, 주소 랜덤화 등 관측 대상 신호 기초 |
| `metrics.md` | 탐지·식별 지표 정의와 선택 이유 |
| `data_handling.md` | 저장 필드 설계, 비식별화 방법과 한계, 보존·파기 |
| `glossary.md` | 용어집 |
| `references.md` | 표준·논문·도구 링크 |
| `x01_ultra_observability.md` | X01 Ultra 상태별 예상 신호와 ESP32-C5 가 잴 수 있는/없는 값 (EXP-010 실측 전) |
| `esp32c5_ble_firmware_control.md` | ESP32-C5 펌웨어로 가능한 BLE 조작 범위(채널 고정 스캔·송신 전력·CTE·역공학 사례·대안 수신기) |
| `esp32c5_ble_controller_re.md` | C5 BLE 컨트롤러 라이브러리 역분석: 수신 채널 위치, `--wrap` 가로채기 지점, 검증 계획 |
| `wifi_traffic_observability.md` | ESP32-C5 로 Wi-Fi 데이터 프레임(통신)을 볼 수 있는가: 공식 근거, 기능 점검(2026-11-03), 선행 연구, 위치 추정 선택지 |
| `uplink_data_loss.md` | 센서 업링크 데이터 유실: 4개 층(수신·보드·링크·노트북), 원인과 조치, 업링크가 자기 수신을 깎는 정도(C3·C5), 위치 추정 영향, 남은 위험 (EXP-014·016·017) |
| `papers/` | 논문 요약 노트 (PDF 원문은 저작권 확인 후 저장소 밖에 보관 권장) |

작업 규칙: `AGENTS.md`. 작성 원칙: 출처가 있는 사실, 직접 관찰한 사실(실험 ID 표기), 추정·미확인을 구분해 적는다.
특정 제품의 신호 특징은 공개 자료나 연구실 실험으로 확인하기 전까지 "미확인"으로 둔다.
