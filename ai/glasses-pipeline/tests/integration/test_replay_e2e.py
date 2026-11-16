"""실측 녹화 재생 end-to-end(기능 확인만): raw JSONL(읽기 전용) → up 묶음(REPLAY) → 실제 수집·lab-v0 번들·트랙·위치·sink.

- 원본·번들이 없으면 skip. 토큰은 메모리에서만 다룬다.
- 운영처럼 SYNC 줄을 빼고(포락선 시계) 재생한다. backlog 판정은 끈다(REPLAY 는 원래 t_host 유지).
- 결과 수치(트랙·사건·상태 분포)는 보고용으로 GP_IT_REPORT(경로)에 JSON 으로 남길 수 있다(저장소 밖).
- **정확도 검증이 아니다.** 연구실 녹화·연구실 모델·연구실 맵이며 시험장 성능을 뜻하지 않는다.
"""
from __future__ import annotations

import collections
import json
import os
import shutil
import time
from pathlib import Path

import pytest

pytest.importorskip("glasspipe.app", reason="구현 모듈 없음: glasspipe.app")

from fixtures import replay_raw  # noqa: E402
from fixtures.backend_dto import backend_reject_field, check_contract_48  # noqa: E402
from fixtures.fake_service import FakeService  # noqa: E402
from inproc import Rig, room, wait_sink_drained  # noqa: E402
from procutil import LAB_BUNDLE, PKG_ROOT, sha256_file  # noqa: E402

REC_NAME = os.environ.get("GP_IT_REPLAY_FILE", "20261113T030943Z.jsonl")
LIMIT_S = float(os.environ.get("GP_IT_REPLAY_LIMIT_S", "200"))
FILES = [p for p in replay_raw.available() if p.name == REC_NAME]

pytestmark = [
    pytest.mark.skipif(not FILES, reason=f"실측 원본 없음: {replay_raw.RAW_ROOT}/{replay_raw.LAB_MAP_DAY_GLOB} {REC_NAME}"),
    pytest.mark.skipif(not (LAB_BUNDLE / "bundle_manifest.json").exists(), reason="lab-v0 번들 없음"),
]


def _lab_map(sensors):
    d = PKG_ROOT / "bundles/fpmap"
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if sorted(doc.get("sensors", [])) == sorted(sensors):
            return p, doc
    return None, None


@pytest.mark.parametrize("remap", [False, True], ids=["lab_map_as_is", "lab_map_remapped_for_test"])
def test_replay_lab_recording_end_to_end(tmp_path, remap):
    """remap=True: 연구실 맵을 시험 안에서만 고사실 27·가짜 seatId 로 옮겨(sha 재계산) 위치 경로까지 실측 재생으로 돌린다.
    (dev 확인용 변형. 자리 정답 대조가 아니므로 정확도 근거 아님)"""
    if remap and _lab_map(replay_raw.summarize(FILES[0], drop_sync=True, limit_s=5)["receivers"])[1] is None:
        pytest.skip("연구실 맵 없음")
    path = FILES[0]
    summ = replay_raw.summarize(path, drop_sync=True, limit_s=LIMIT_S)
    sensors = summ["receivers"]
    map_path, doc = _lab_map(sensors)
    root = tmp_path / "bundles"
    (root / "detect").mkdir(parents=True)
    (root / "fpmap").mkdir()
    shutil.copytree(LAB_BUNDLE, root / "detect/lab-v0")
    sha = sha256_file(root / "detect/lab-v0/bundle_manifest.json")
    rm = room(sensors=sensors, gateways=("GW-REPLAY",), fpmap_id=None, layout_version=None)
    if doc is not None:
        shutil.copy(map_path, root / "fpmap" / map_path.name)
        # 서비스 고사실 ID 는 숫자(백엔드 규칙)라 연구실 맵 room_id(예: lab-room2)와 맞지 않는다 →
        # 위치는 UNAVAILABLE 이 정상(F11). 연구실 맵 자리에는 서비스 seatId(layout_seat_id)도 없다.
        rm = room(sensors=sensors, gateways=("GW-REPLAY",), fpmap_id=doc["fpmap_id"],
                  layout_version=doc["layout_version"])
        if remap:
            from fixtures.synth import fpmap_sha256
            doc = dict(doc, room_id="27", seats=[dict(st, layout_seat_id=f"seat-{st['fp_seat_id'].lower()}")
                                                 for st in doc["seats"]])
            doc["sha256"] = fpmap_sha256(doc)
            (root / "fpmap" / map_path.name).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    with FakeService(sessions={"101": {"room_id": rm["room_id"]}}) as svc:
        rig = Rig(tmp_path, svc.base_url, [rm], bundle_root=root, bundle_id="lab-v0", sha=sha)
        t0 = time.monotonic()
        try:
            assert rig.engine.readiness()[0], rig.engine.readiness()
            by_sec = collections.OrderedDict()
            for _, p in replay_raw.iter_batches(path, "GW-REPLAY", drop_sync=True, limit_s=LIMIT_S):
                by_sec.setdefault(p["t_publish_ms"] // 1000, []).append(("signull/local/v1/gw/GW-REPLAY/up", p))
            for sec, items in by_sec.items():
                rig.step(items)
            wait_sink_drained(rig, svc, timeout=30)
            st = rig.engine.status()
        finally:
            rig.close()
        wall = time.monotonic() - t0
        p = st["processing"]
        states = collections.Counter(r.body["analysis"]["location"]["state"] for r in svc.ok_requests())
        report = {
            "data": "실측 연구실 녹화 재생(REPLAY, SYNC 제외)", "file": path.name, "limit_s": LIMIT_S,
            "recording": summ, "map": None if doc is None else {"fpmap_id": doc["fpmap_id"],
                                                                "data_status": doc.get("data_status")},
            "bundle": st["detector"].get("bundle_id"), "obs_accepted": st["ingest"]["obs_accepted"],
            "late_obs": st["ingest"]["late_obs"], "ingest_counts": st["ingest"]["counts"],
            "ticks": p["ticks"], "skipped": p["ticks_skipped_catchup"], "detections": p["detections"],
            "inference_ms": p["inference_ms"], "inference_errors": p["inference_errors"],
            "track_events": p["track_events"], "events_put_ok": len(svc.ok_requests()),
            "tracks_reported": len(svc.events_by_source()), "location_states": dict(states),
            "remap": remap, "http_400": sum(1 for r in svc.requests if r.status == 400), "wall_s": round(wall, 1),
            "note": "기능 확인. 정확도·오경보율 주장 아님",
        }
        print(json.dumps(report, ensure_ascii=False))
        out = os.environ.get("GP_IT_REPORT")
        if out:
            out = out.replace(".json", f"-{int(remap)}.json")
            Path(out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        assert p["inference_errors"] == 0, p["last_inference_error"]
        assert st["ingest"]["obs_accepted"] > 0.9 * summ["n_obs"] * 0.5
        assert report["http_400"] == 0
        for r in svc.ok_requests():
            assert check_contract_48(r.session_id, r.source_event_id, r.body) == []
            assert backend_reject_field(r.session_id, r.source_event_id, r.body) is None
            assert r.body["analysis"]["dataKind"] == "REPLAY"
            if not remap:
                assert r.body["seatCandidates"] is None  # 맵 없음 또는 연구실 맵(고사실 불일치)
