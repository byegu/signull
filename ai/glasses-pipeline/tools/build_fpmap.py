"""위치 맵 보정 도구: 자리별 착용 녹화 → `fpmap-1` JSON (01 문서 §6.2, 소유 I3).

학습 = 원 구현 `aiglass.live_classify.hmm_fit`(= seq_eval HMM.fit) 과 같은 계산(`glasspipe.locate.fit_hmm`):
자리별 착용 시행 안(정렬 시각) 안경 관측으로 μ[자리][센서] = RSSI 평균, σ[센서] = max(2, 잔차 표준편차).
τ·α·임계값은 이 도구가 고르지 않는다(인자로 받고 근거를 basis 에 적는다). 원 구현의 τ·α 선택(녹화 하나 빼기 로그 손실)은
`~/aiglass/results/EXP-020-wknn-map/hmm_threshold/hmm_threshold.py` 에서 했고 `--params-from-report` 로 그 결과를 읽는다.

입력 두 가지
1. `--source aiglass`: ~/aiglass 녹화(읽기 전용). 원 구현의 녹화 읽기(`live_classify._load_units` → 시행 구간·정렬 시각·
   settle 제외)를 그대로 불러 쓴다. 예(연구실 dev 맵):
     python tools/build_fpmap.py --source aiglass --aiglass-root ~/aiglass --experiment EXP-020-wknn-map \
       --layout grid4_20261113_room2 --recordings 20261113T032820Z 20261113T041433Z 20261113T043538Z 20261113T075418Z \
       --params-from-report ~/aiglass/results/EXP-020-wknn-map/hmm_threshold/report.json --threshold 0.85 \
       --fpmap-id lab-grid4-20261113 --room-id lab-room2 --layout-version 1 --data-status lab_experiment
2. `--source csv --calib <file.csv>`: 열 `seat_id,receiver_id,rssi_dbm`(그 밖의 열은 읽지 않음). 행은 이미 자리별 착용
   시행 구간(정렬 시각, 시작 직후 지연 구간 제외)으로 골라 둔 것이어야 한다. `--seats`·`--sensors` 로 순서를 준다.

토큰(device_token/src_key) 원문·관측 내용은 맵에 넣지 않는다(basis 에는 녹화 파일 이름·개수만).
출력: `<out-dir>/<fpmap_id>.json`(기본 out-dir = bundles/fpmap, Git 에 커밋하지 않음). 마지막 줄에 파일 sha256.
"""
from __future__ import annotations

import argparse
import copy
import csv
import datetime as dt
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from glasspipe.locate import FPMAP_SCHEMA, dump_doc, file_sha256, finalize_doc, fit_hmm  # noqa: E402

FIT_NOTE = ("glasspipe.locate.fit_hmm = aiglass live_classify.hmm_fit = seq_eval HMM.fit "
            "(자리·센서별 RSSI 평균, 센서별 잔차 표준편차 max(2, std), 정렬 시각 시행 안 관측)")


def load_aiglass_samples(root: Path, experiment: str, layout: str, stems: list[str], settle_s: float | None = None):
    """~/aiglass 원 구현으로 학습 시행을 읽어 (자리 목록, 센서 목록, samples, 정보). ~/aiglass 에 아무것도 쓰지 않는다.

    `settle_s` 를 주면 시행 시작 뒤 버리는 구간(설정 charz grid4 settle_s, 기본 5 s)을 이 값으로 바꾼다. 0 = 시행 전체.
    1세션 지도는 0 이 15 s 안 확정 정확도가 높았다(판정이 시행 시작부터라 분포가 맞음, S15P31B104-237).
    """
    sys.dont_write_bytecode = True
    tools = str(Path(root).expanduser().resolve() / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from aiglass.common import default_config_path, load_config  # type: ignore
    from aiglass import fp_eval as E, live_classify as L  # type: ignore

    cfg = copy.deepcopy(load_config(default_config_path(experiment)))
    rl = cfg["models"]["eval"]["recording_layout"]
    for st in stems:
        rl.setdefault(st, layout)
    s = E.settings(cfg)
    if settle_s is not None:
        if settle_s < 0:
            raise SystemExit("--settle-s 는 0 이상")
        s["g"]["settle_s"] = float(settle_s)
    obs = s["g"]["observers"]
    if layout not in s["layouts"]:
        raise SystemExit(f"배치 {layout} 가 설정에 없습니다")
    seats = sorted(s["layouts"][layout]["positions"])
    units, _notes = L._load_units(cfg, s, stems)
    layouts = sorted({u["layout"] for u in units})
    if layouts != [layout]:
        raise SystemExit(f"녹화 배치가 {layout} 하나가 아닙니다: {layouts}")
    live = E.live_sensors(units, len(obs))
    sensors = [obs[j] for j in live]
    samples = []
    for u in units:
        if u["position"] not in seats:
            raise SystemExit(f"시행 자리 {u['position']} 가 배치에 없습니다")
        si = seats.index(u["position"])
        for _t, k, r in sorted((t, live.index(j), r) for j in live for t, r in u["pkts"][j]):
            samples.append((si, k, r))
    per_rec = {st: sum(1 for u in units if u["rec"] == st) for st in stems}
    per_seat = {p: sum(1 for u in units if u["position"] == p) for p in seats}
    info = {"source": "aiglass", "experiment": experiment, "layout": layout,
            "recordings": [f"{st}.jsonl" for st in stems], "n_trials": len(units), "trials_per_recording": per_rec,
            "trials_per_seat": per_seat,
            "time_base": f"aligned (fp_eval.load_units 정렬 시각, 시행 시작 뒤 {s['g']['settle_s']:g} s 제외)",
            "loader": "aiglass.live_classify._load_units (읽기 전용 import)"}
    return seats, sensors, samples, info


def load_csv_samples(path: Path, seats: list[str], sensors: list[str]):
    si = {s: i for i, s in enumerate(seats)}
    ki = {s: i for i, s in enumerate(sensors)}
    samples = []
    with open(path, encoding="utf-8", newline="") as f:
        rd = csv.DictReader(f)
        need = {"seat_id", "receiver_id", "rssi_dbm"}
        if not need <= set(rd.fieldnames or ()):
            raise SystemExit(f"CSV 에 열 {sorted(need)} 가 필요합니다")
        for n, row in enumerate(rd, 2):
            if row["seat_id"] not in si:
                raise SystemExit(f"{n}행: 모르는 자리 {row['seat_id']!r}")
            if row["receiver_id"] not in ki:
                raise SystemExit(f"{n}행: --sensors 에 없는 수신기 {row['receiver_id']!r}")
            samples.append((si[row["seat_id"]], ki[row["receiver_id"]], float(row["rssi_dbm"])))
    info = {"source": "csv", "recordings": [Path(path).name], "n_rows": len(samples)}
    return samples, info


def build_doc(*, fpmap_id, room_id, layout_version, data_status, seats, sensors, samples, seat_map, hmm, basis):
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
           "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
           "seats": seat_objs, "sensors": list(sensors), "mu": mu.tolist(), "sigma": sig.tolist(), "hmm": hmm,
           "basis": basis}
    return finalize_doc(doc)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", choices=("aiglass", "csv"), required=True)
    ap.add_argument("--aiglass-root", type=Path, default=Path("~/aiglass"))
    ap.add_argument("--experiment", default="EXP-020-wknn-map")
    ap.add_argument("--layout")
    ap.add_argument("--recordings", nargs="+", default=[])
    ap.add_argument("--settle-s", type=float, default=None,
                    help="aiglass: 시행 시작 뒤 버릴 초(기본 = 설정값 5). 0 = 시행 전체(1세션 지도 권장)")
    ap.add_argument("--calib", type=Path)
    ap.add_argument("--seats", help="csv: 자리 ID 쉼표 목록(맵 순서)")
    ap.add_argument("--sensors", help="csv: 수신기 node_uid 쉼표 목록(맵 순서)")
    ap.add_argument("--seat-map", type=Path, help='{"P1": {"layout_seat_id": "...", "label": "1"}, ...}')
    ap.add_argument("--fpmap-id", required=True)
    ap.add_argument("--room-id", required=True)
    ap.add_argument("--layout-version", type=int, required=True)
    ap.add_argument("--data-status", choices=("real", "lab_experiment", "synthetic"), required=True)
    ap.add_argument("--params-from-report", type=Path, help="hmm_threshold report.json: selected τ·α·lookback 를 읽는다")
    ap.add_argument("--tau-s", type=float, default=20.0)
    ap.add_argument("--alpha", type=float, default=1.0)
    ap.add_argument("--lookback-s", type=float, default=120.0)
    ap.add_argument("--threshold", type=float, default=0.85)
    ap.add_argument("--threshold-basis", default=None)
    ap.add_argument("--horizon-s", type=float, default=20.0)
    ap.add_argument("--min-sensors", type=int, default=2)
    ap.add_argument("--out-dir", type=Path, default=_ROOT / "bundles" / "fpmap")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)

    if a.source == "aiglass":
        if not (a.layout and a.recordings):
            ap.error("--source aiglass 는 --layout, --recordings 가 필요합니다")
        seats, sensors, samples, info = load_aiglass_samples(a.aiglass_root, a.experiment, a.layout, a.recordings,
                                                             settle_s=a.settle_s)
    else:
        if not (a.calib and a.seats and a.sensors):
            ap.error("--source csv 는 --calib, --seats, --sensors 가 필요합니다")
        seats, sensors = a.seats.split(","), a.sensors.split(",")
        samples, info = load_csv_samples(a.calib, seats, sensors)

    tau, alpha, lookback = a.tau_s, a.alpha, a.lookback_s
    params_basis = "명령행 인자"
    if a.params_from_report:
        sel = json.loads(a.params_from_report.read_text(encoding="utf-8"))["selected"]
        tau, alpha, lookback = float(sel["tau_s"]), float(sel["alpha"]), float(sel["lookback_s"])
        params_basis = (f"{a.params_from_report.parent.name}/report.json selected(τ·α = 학습 녹화 안 녹화 하나 빼기 "
                        f"로그 손실, 원 구현 선택값)")
    thr_basis = a.threshold_basis or (
        "EXP-020 hmm_threshold 2026-11-15 후속: 책임 연구자 사후 완화 기준(정밀 ≥ 0.90·하한 ≥ 0.85)으로 dev_table 에서 0.85 선택. "
        "사후 선택이며 다음 수집 녹화로 확인 필요. 시험장 성능 아님" if abs(a.threshold - 0.85) < 1e-12
        and a.source == "aiglass" else "명령행 인자(근거 별도 기록 필요)")
    seat_map = json.loads(a.seat_map.read_text(encoding="utf-8")) if a.seat_map else {}
    hmm = {"tau_s": tau, "alpha": alpha, "lookback_s": lookback, "threshold": a.threshold, "horizon_s": a.horizon_s,
           "min_sensors": a.min_sensors}
    basis = dict(info, params_basis=params_basis, threshold_basis=thr_basis,
                 hold_rule=f"최근 {a.horizon_s:g} s 관측 센서 < min_sensors → 보류",
                 note="연구실 실험 맵(착용자 1명·하루). 시험장 성능·운영 근거로 쓰지 않는다"
                 if a.data_status == "lab_experiment" else None)
    doc = build_doc(fpmap_id=a.fpmap_id, room_id=a.room_id, layout_version=a.layout_version,
                    data_status=a.data_status, seats=seats, sensors=sensors, samples=samples, seat_map=seat_map,
                    hmm=hmm, basis={k: v for k, v in basis.items() if v is not None})
    a.out_dir.mkdir(parents=True, exist_ok=True)
    out = a.out_dir / f"{a.fpmap_id}.json"
    if out.exists() and not a.force:
        raise SystemExit(f"{out} 가 이미 있습니다(--force 로 덮어쓰기)")
    out.write_text(dump_doc(doc), encoding="utf-8")
    print(f"wrote {out} seats={len(seats)} sensors={sensors} n_obs={doc['basis']['n_obs']}")
    print(f"content_sha256={doc['sha256']}")
    print(f"file_sha256={file_sha256(out)}")
    return out


if __name__ == "__main__":
    main()
