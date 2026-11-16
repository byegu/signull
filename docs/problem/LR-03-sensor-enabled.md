# LR-03 센서가 enabled 가 아니면 관측이 고사실에 안 붙음

- 심각도: 높음 · 확정(조건) · 해결: 현장 작업(웹 배치) + 점검 도구
- 증상: 분석기 요약 `rejected.unknown_receiver` 증가, `obs_accepted` 0. 노트북 창 "이 고사실에 사용하는 센서가 없어요".
- 근거: 분석기는 `enabled is True` 센서만 라우팅(`glasspipe/context/service.py:73`). 스냅샷 없으면 `placement_json.enabled=true` 만 사용(`ActiveRoomsService`).
  `infra/provision-lab-sensors.sql:28` 은 새 센서를 `{"enabled":false}` 로 넣고, B05 는 새로 만들지 않음(이미 있을 때만 옮김).
- 확인: `SELECT node_uid, placement_json->'enabled' en FROM sensor_node WHERE exam_room_id=21;` → B01·B02·B04·B05 만 true.
- 해결 계획
  1. (현장) 웹 "센서·구역 지정"에서 네 대 배치·켜기. 스크립트 재실행은 B03·W0x 도 21 로 옮기므로 하지 않음.
  2. (도구) `lab_check.py server` S3(사용 센서가 receivers 에 있음)·S4(unknown_receiver FAIL) 조치 문구에 "웹에서 배치·켜기" 명시 — 이미 S4 가 잡음, 문구만 보강.
