"""위치 맵 문서 만들기(학습 샘플 → `fpmap-1` dict). 오프라인 도구와 서버 보정이 같은 함수를 쓴다.

- `tools/build_fpmap.py`(수작업 보정, 녹화 → 맵)와 `glasspipe.calibrate`(서버 1세션 보정, S15P31B104-240)가
  모두 `build_doc` 을 부른다. 학습 계산은 `fit_hmm`(원 구현 `aiglass live_classify.hmm_fit` 과 수치 등가)이다.
- 토큰(device_token/src_key) 원문·관측 내용은 맵에 넣지 않는다(basis 에는 개수·출처 이름만).
"""
from __future__ import annotations

import datetime as dt

from .fpmap import FPMAP_SCHEMA, finalize_doc
from .hmm import fit_hmm

FIT_NOTE = ("glasspipe.locate.fit_hmm = aiglass live_classify.hmm_fit = seq_eval HMM.fit "
            "(자리·센서별 RSSI 평균, 센서별 잔차 표준편차 max(2, std), 정렬 시각 시행 안 관측)")


def build_doc(*, fpmap_id, room_id, layout_version, data_status, seats, sensors, samples, seat_map, hmm, basis,
              created_at: str | None = None) -> dict:
    """학습 샘플 `[(자리 번호, 센서 번호, rssi)]` → 검증·해시까지 마친 맵 문서.

    seats: fp_seat_id 목록(맵 행 순서), sensors: node_uid 목록(맵 열 순서),
    seat_map: `{fp_seat_id: {"layout_seat_id": …, "label": …}}`(없는 자리는 layout_seat_id None·label = fp_seat_id).
    basis 에 학습 근거(fit, 관측 수, 빈 칸, 자리별 관측 수)를 더한다.
    """
    mu, sig, n_obs = fit_hmm(samples, len(seats), len(sensors))
    seat_objs = []
    for s in seats:
        m = seat_map.get(s, {})
        seat_objs.append({"fp_seat_id": s, "layout_seat_id": m.get("layout_seat_id"), "label": m.get("label", s)})
    per = [[0] * len(sensors) for _ in seats]
    for si, k, _ in samples:
        per[si][k] += 1
    empty = [f"{seats[a]}/{sensors[b]}" for a in range(len(seats)) for b in range(len(sensors)) if per[a][b] == 0]
    basis = dict(basis, fit=FIT_NOTE, n_obs=n_obs, empty_cells_filled=empty,
                 n_obs_per_seat=[sum(r) for r in per])
    doc = {"schema": FPMAP_SCHEMA, "fpmap_id": fpmap_id, "room_id": room_id, "layout_version": layout_version,
           "data_status": data_status,
           "created_at": created_at or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
           .replace("+00:00", "Z"),
           "seats": seat_objs, "sensors": list(sensors), "mu": mu.tolist(), "sigma": sig.tolist(), "hmm": hmm,
           "basis": basis}
    return finalize_doc(doc)
