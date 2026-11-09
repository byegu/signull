# 수집 장비: OBS-BLE-1 (EXAMPLE-BLE-SCANNER)  ⚠ 가상 예시 장비

> 합성 데이터용 가상 장비. 실제 장비는 `templates/device_collector.md` 를 복사해 작성한다.

| 항목 | 내용 |
|---|---|
| ID | OBS-BLE-1 |
| 관측 방식 | ble |
| 스캔 설정 | passive, scan window 100 ms / interval 100 ms (가정값) |
| 저장 필드 | 광고 메타데이터만 (schema.py OBSERVATION_COLUMNS), 페이로드·원본 주소 저장 안 함 |
