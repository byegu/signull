"""분석기 프로세스(`python -m glasspipe`) 블랙박스 시험: 가짜 MQTT 브로커 + 가짜 서비스 + /healthz /readyz /status.

입력은 합성(data_status=synthetic). 탐지 정확도와 무관하다(번들 준비·수집 지속·입력 거부·시작 거부만 본다).
paho-mqtt 가 분석기 인터프리터에 없으면 skip(GP_IT_PYTHON 으로 지정).
"""
from __future__ import annotations

import json
import time

import pytest

from fixtures import synth
from fixtures.fake_mqtt import FakeMqttBroker
from fixtures.fake_service import FakeService
from procutil import (LAB_BUNDLE, Analyzer, base_env, count_of, find_key, make_bundle_root, sha256_file,
                      write_context)

pytestmark = pytest.mark.usefixtures("need_paho")
need_bundle = pytest.mark.skipif(not (LAB_BUNDLE / "bundle_manifest.json").exists(),
                                 reason="lab-v0 번들 없음(ai/glasses-pipeline/bundles/detect/lab-v0, git 미포함)")

SENSORS = ["OBS-S1", "OBS-S2", "OBS-S3", "OBS-S4"]
SECRETS = ("dummy-mqtt-secret-v1", "test-token")


def _ctx(tmp, **room):
    r = {"session_id": "101", "room_id": "27", "sensor_uids": SENSORS, "gateway_ids": ["GW-V1"]}
    r.update(room)
    return write_context(tmp, [r])


def _synthetic_batches(seconds=30, gw=None, glasses=1, others=3, prefix="a"):
    now = int(time.time() * 1000)
    start = now - seconds * 1000 - 2000
    rxs = synth.receivers(SENSORS)
    rssi = {s: -60.0 for s in SENSORS}
    devs = [synth.glasses_like(synth.tok(prefix, i + 1), rssi) for i in range(glasses)]
    devs += [synth.phone_like(synth.tok("c", i + 1), rssi) for i in range(others)]
    lines = synth.obs_lines(devs, rxs, start, seconds)
    gw = gw or synth.Gateway("GW-V1")
    return gw, gw.batches(lines), devs


@pytest.fixture
def rig(tmp_path):
    with FakeMqttBroker() as broker, FakeService(sessions={"101": {"room_id": "27"}}) as svc:
        procs = []

        def launch(**kw):
            env = base_env(tmp_path, broker.port, kw.pop("api_url", svc.base_url), **kw)
            a = Analyzer(env, tmp_path / f"analyzer-{len(procs)}.log").start()
            procs.append(a)
            return a

        yield broker, svc, launch, tmp_path
        for a in procs:
            a.stop()


def _subscribed(broker, a):
    assert broker.wait_subscribed("signull/local/v1/gw/GW-V1/up", timeout=60), \
        "분석기가 up 토픽을 구독하지 않음\n" + a.log_text()[-3000:]


def _status(a):
    code, st = a.get("/status")
    assert code == 200, st
    return st


def _no_secrets(a, st):
    blob = json.dumps(st, ensure_ascii=False) + a.log_text()
    for s in SECRETS:
        assert s not in blob, "비밀값이 /status 또는 로그에 노출"


@need_bundle
def test_ready_with_valid_bundle(rig):
    broker, svc, launch, tmp = rig
    root = make_bundle_root(tmp)
    a = launch(bundle_root=root, sha=sha256_file(root / "detect/lab-v0/bundle_manifest.json"), context=_ctx(tmp))
    assert a.wait_http(), a.log_text()[-3000:]
    _subscribed(broker, a)
    code, body = a.wait_until("/readyz", lambda c, b: c == 200, timeout=60)
    assert code == 200, body
    assert a.get("/healthz")[0] == 200
    _no_secrets(a, _status(a))


@pytest.mark.parametrize("case", ["sha_mismatch", "file_tampered", "bundle_missing"])
def test_bundle_problem_not_ready_but_ingest_continues(rig, case):
    """F10: 번들 누락·sha 불일치 → /readyz 503 + 이유, 수집은 계속, 사건 0."""
    if case != "bundle_missing" and not (LAB_BUNDLE / "bundle_manifest.json").exists():
        pytest.skip("lab-v0 번들 없음")
    broker, svc, launch, tmp = rig
    root = make_bundle_root(tmp, tamper={"sha_mismatch": None, "file_tampered": "model",
                                         "bundle_missing": "missing"}[case])
    sha = "0" * 64 if case in ("sha_mismatch", "bundle_missing") else \
        sha256_file(root / "detect/lab-v0/bundle_manifest.json")
    a = launch(bundle_root=root, sha=sha, context=_ctx(tmp))
    assert a.wait_http(), a.log_text()[-3000:]
    _subscribed(broker, a)
    time.sleep(2)
    code, body = a.get("/readyz")
    assert code == 503, (code, body)
    assert body, "503 본문에 이유가 없음"
    before = count_of(_status(a), "obs_accepted")
    gw, batches, devs = _synthetic_batches(seconds=20)
    for p in batches:
        broker.publish(gw.topic, synth.encode(p))
    st = a.wait_until("/status", lambda c, s: count_of(s, "obs_accepted") > before, timeout=30)[1]
    assert count_of(st, "obs_accepted") > before, f"수집이 멈춤: {st}"
    time.sleep(3)
    assert a.alive() and a.get("/healthz")[0] == 200
    assert svc.ok_requests() == [], "탐지기 미준비인데 사건이 전송됨"
    _no_secrets(a, st)


def test_prod_refuses_dev_detector(rig):
    """F15: prod 에서 개발용 탐지기 허용 → 시작 거부(비정상 종료)."""
    broker, svc, launch, tmp = rig
    a = launch(env="prod", topic_env="prod", bundle_root=make_bundle_root(tmp), sha="0" * 64,
               context=_ctx(tmp), extra={"GLASSPIPE_ALLOW_DEV_DETECTOR": "true"})
    try:
        rc = a.proc.wait(30)
    except Exception:
        pytest.fail("prod + ALLOW_DEV_DETECTOR=true 인데 프로세스가 30 s 넘게 살아 있음\n" + a.log_text()[-2000:])
    assert rc != 0
    for s in SECRETS:
        assert s not in a.log_text()


BAD_REASONS = ["bad_json", "bad_version", "topic_payload_mismatch", "bad_time", "bad_token", "forbidden_key",
               "unknown_receiver", "duplicate_batch"]


def test_bad_inputs_counted_process_survives(rig):
    """F6/F7: 잘못된 입력은 이유별로 세고 프로세스는 계속. 로그에 토큰 원문 없음."""
    broker, svc, launch, tmp = rig
    root = make_bundle_root(tmp)
    sha = sha256_file(root / "detect/lab-v0/bundle_manifest.json") if (root / "detect/lab-v0").exists() else "0" * 64
    a = launch(bundle_root=root, sha=sha, context=_ctx(tmp))
    assert a.wait_http(), a.log_text()[-3000:]
    _subscribed(broker, a)
    gw = synth.Gateway("GW-V1")
    topic = gw.topic
    now = int(time.time() * 1000)
    rx = synth.receivers(SENSORS)[0]
    secret_tok = synth.tok("e", 0xBEEF)

    def obs(**m):
        msg = {"type": "obs", "observer_id": rx.rid, "t_dev_ms": 100_000, "modality": "ble",
               "device_token": secret_tok, "rssi_dbm": -60, "channel": "", "ble_pdu_type": "ADV_IND"}
        msg.update(m)
        return {"t_host_ms": now, "src": "node", "msg": msg, "port": f"udp:7777/{rx.rid}", "boot_id": rx.boot_id}

    broker.publish(topic, b"{not json")
    p = gw.batch([obs()], now)
    p["v"] = 2
    broker.publish(topic, synth.encode(p))
    p = gw.batch([obs()], now)
    broker.publish("signull/local/v1/gw/GW-V1/up", synth.encode({**p, "gateway_id": "GW-OTHER"}))
    broker.publish(topic, synth.encode(gw.batch([obs(t_dev_ms=-1)], now)))
    broker.publish(topic, synth.encode(gw.batch([obs(device_token="XYZ")], now)))
    broker.publish(topic, synth.encode(gw.batch([obs(mac="aa:bb:cc:dd:ee:ff")], now)))
    broker.publish(topic, synth.encode(gw.batch([obs(observer_id="OBS-UNKNOWN")], now)))
    good = gw.batch([obs()], now)
    broker.publish(topic, synth.encode(good))
    broker.publish(topic, synth.encode(good))  # 같은 묶음 재전송
    broker.publish(topic, b"\xff\xfe")
    broker.publish(topic, b"[]")
    broker.publish(topic, synth.encode({"v": 1}))

    def all_counted(c, st):
        return c == 200 and all(count_of(st, r) > 0 for r in BAD_REASONS)

    code, st = a.wait_until("/status", all_counted, timeout=30)
    missing = [r for r in BAD_REASONS if count_of(st, r) == 0]
    assert not missing, f"이유별 계수 없음: {missing}\nstatus={json.dumps(st)[:3000]}"
    assert a.alive() and a.get("/healthz")[0] == 200
    assert secret_tok not in a.log_text(), "로그에 토큰 원문"


def test_broker_disconnect_not_ready_then_recovers(rig):
    broker, svc, launch, tmp = rig
    root = make_bundle_root(tmp)
    if not (root / "detect/lab-v0").exists():
        pytest.skip("lab-v0 번들 없음(readyz 200 확인 불가)")
    a = launch(bundle_root=root, sha=sha256_file(root / "detect/lab-v0/bundle_manifest.json"), context=_ctx(tmp))
    assert a.wait_http()
    _subscribed(broker, a)
    assert a.wait_until("/readyz", lambda c, b: c == 200, timeout=60)[0] == 200
    broker.reject_connect = True
    broker.kick_all()
    code, body = a.wait_until("/readyz", lambda c, b: c == 503, timeout=30)
    assert code == 503, "브로커 끊김인데 ready 유지"
    broker.reject_connect = False
    code, body = a.wait_until("/readyz", lambda c, b: c == 200, timeout=90)
    assert code == 200, f"재연결 후 ready 복구 안 됨: {body}"
    assert a.alive()


def test_replay_old_recording_counted_as_stale_without_lag_override(rig):
    """기록 재생(REPLAY, 원래 t_host 유지)은 backlog 상한(120 s)을 넘어 stale_backlog 로 세진다(탐지 입력 아님).

    분석기 env 에 backlog 상한을 바꾸는 이름이 없으면 프로세스 경로로는 기록 재생 시연(D-6)을 할 수 없다 — 보고 대상.
    """
    broker, svc, launch, tmp = rig
    a = launch(bundle_root=make_bundle_root(tmp, tamper="missing"), sha="0" * 64, context=_ctx(tmp))
    assert a.wait_http()
    _subscribed(broker, a)
    gw = synth.Gateway("GW-V1", data_kind="REPLAY")
    old = int(time.time() * 1000) - 3600_000
    rxs = synth.receivers(SENSORS)
    lines = synth.obs_lines([synth.phone_like(synth.tok("c", 1), {s: -60.0 for s in SENSORS})], rxs, old, 5)
    for p in gw.batches(lines):
        broker.publish(gw.topic, synth.encode(p))
    code, st = a.wait_until("/status", lambda c, s: count_of(s, "stale_backlog") > 0, timeout=20)
    assert count_of(st, "stale_backlog") > 0, json.dumps(st)[:2000]


# ----------------------------------------------------------------------------- 실측 녹화 재생(프로세스 경로)

from fixtures import replay_raw  # noqa: E402

_REC = [p for p in replay_raw.available() if p.name == "20261113T030943Z.jsonl"]


@need_bundle
@pytest.mark.skipif(not _REC, reason=f"실측 원본 없음: {replay_raw.RAW_ROOT}")
def test_process_replay_real_recording_with_max_lag_off(rig):
    """GLASSPIPE_MAX_LAG_S=0 으로 REPLAY 녹화(원래 t_host)를 배포 경로(python -m glasspipe)로 재생. 기능 확인만.

    거의 실시간(1 s 묶음을 약 1 s 간격)으로 넣어 catch-up 건너뜀을 피한다. 정확도 주장 없음.
    """
    import os
    broker, svc, launch, tmp = rig
    limit = float(os.environ.get("GP_IT_PROC_REPLAY_S", "75"))
    summ = replay_raw.summarize(_REC[0], drop_sync=True, limit_s=limit)
    ctx = write_context(tmp, [{"session_id": "101", "room_id": "27", "sensor_uids": summ["receivers"],
                               "gateway_ids": ["GW-REPLAY"]}])
    root = make_bundle_root(tmp)
    a = launch(bundle_root=root, sha=sha256_file(root / "detect/lab-v0/bundle_manifest.json"), context=ctx,
               extra={"GLASSPIPE_MAX_LAG_S": "0"})
    assert a.wait_http(), a.log_text()[-3000:]
    assert broker.wait_subscribed("signull/local/v1/gw/GW-REPLAY/up", timeout=60)
    assert a.wait_until("/readyz", lambda c, b: c == 200, timeout=60)[0] == 200
    t_next = time.monotonic()
    for _, p in replay_raw.iter_batches(_REC[0], "GW-REPLAY", drop_sync=True, limit_s=limit):
        broker.publish("signull/local/v1/gw/GW-REPLAY/up", json.dumps(p, separators=(",", ":")))
        t_next += 0.95
        time.sleep(max(0.0, t_next - time.monotonic()))
    time.sleep(5)
    code, st = a.get("/status")
    report = {"obs_recording": summ["n_obs"], "obs_accepted": st["ingest"]["obs_accepted"],
              "stale_backlog": count_of(st, "stale_backlog"), "ticks": st["processing"]["ticks"],
              "skipped": st["processing"]["ticks_skipped_catchup"], "detections": st["processing"]["detections"],
              "inference_ms": st["processing"]["inference_ms"], "inference_errors": st["processing"]["inference_errors"],
              "track_events": st["processing"]["track_events"], "put_200": len(svc.ok_requests()),
              "put_400": sum(1 for r in svc.requests if r.status == 400)}
    print(json.dumps(report, ensure_ascii=False))
    if os.environ.get("GP_IT_REPORT"):
        open(os.environ["GP_IT_REPORT"].replace(".json", "-proc.json"), "w").write(json.dumps(report))
    assert a.alive() and a.get("/healthz")[0] == 200
    assert report["stale_backlog"] == 0
    assert report["obs_accepted"] == summ["n_obs"]
    assert report["detections"] > 0 and report["inference_errors"] == 0
    assert report["put_400"] == 0
