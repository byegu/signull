# LR-08 연구실 맵이 서비스 고사실과 맞지 않음(D-01)

- 심각도: 높음 · 확정 · 해결: 서버 데이터 기반 맵 파생 + 팀 결정
- 근거: `bundles/fpmap/lab-grid4-20261113.json` room_id "lab-room2"(서비스 "21"), layout_version 1(실제는 저장마다 +1), `layout_seat_id` 전부 null → `app.py:293-304` 가 UNAVAILABLE 로 낮춤.
  `docs/glasses-pipeline/05-verification.md` D-01.
- 확인: `SELECT layout_version, jsonb_path_query_array(layout_json,'$.seats[*].id') FROM exam_room WHERE exam_room_id=21;`
- 해결 계획
  1. (팀 결정) 이번 측정에서 자리(M2)를 볼지. 안 보면 탐지만 판정하고 M2 는 참고.
  2. 볼 경우: 위 SQL 결과로 P1–P4 → seatId 대응을 정해 room_id=21·실제 layout_version 을 넣은 파생 맵을 서버 `glasses/bundles/fpmap/` 에 두고 `fpmap-map.json` 에 `{"21": "<id>"}`.
     seatId 대응은 실제 좌석 배치를 아는 사람이 정함(추측 금지). 번들은 git 밖이라 코드 MR 없음.
