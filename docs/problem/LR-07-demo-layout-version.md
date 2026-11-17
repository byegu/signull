# LR-07 시연 모드 세션은 layoutVersion=null → 자리 판정 안 함

- 심각도: 높음 · 확정(재확인 완료) · 해결: 저장소 MR(be-demo-layout-version)
- 근거: 활성 고사실 응답의 layoutVersion 은 READY 때 저장되는 `config_snapshot` 에서만 읽음(`ActiveRoomsService`). 시연 모드로 고른 PREPARING 세션·교시 되돌리기 후 세션은 스냅샷이 null.
  분석기는 layoutVersion None 이면 "layout_version 이 정해지지 않음"으로 위치 판정 안 함(`glasspipe/locate/fpmap.py:90`).
- 증상: 사건은 저장되나 위치 상태가 전부 UNAVAILABLE, 성능 M2 비어 있음.
- 해결 계획: 스냅샷에 layoutVersion 이 없으면 현재 `exam_room.layout_version` 을 돌려줌(센서 목록이 스냅샷 없을 때 현재 배치를 쓰는 것과 같은 규칙). 통합 테스트로 확인.
- 남는 것: LR-08(맵 자체 불일치)이 풀려야 실제 자리가 나옴.
