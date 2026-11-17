"""정적 세션 문맥 제공자와 분석기 설정 검증."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from glasspipe.config import GlasspipeConfig
from glasspipe.context import EmptyContextProvider, StaticContextProvider, load_context_file
from glasspipe.contract import ConfigError, ContextError, ContextProvider, DataKind

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def write(p: Path, doc) -> Path:
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


ROOM = {"session_id": "101", "room_id": "27", "sensor_uids": ["OBS-B01", "OBS-B02"], "gateway_ids": ["gw-1"],
        "layout_version": 3, "fpmap_id": "fp-1", "data_kind": "REPLAY"}


# ------------------------------------------------------------------ 문맥

def test_examples_load():
    for name in ("context.example.json", "context.example.yaml"):
        rooms = load_context_file(EXAMPLES / name)
        assert rooms[0].room_session_id == "101/27" and len(rooms[0].sensor_uids) == 4


def test_static_provider_resolve_and_protocol(tmp_path):
    p = StaticContextProvider(write(tmp_path / "c.json", {"version": 1, "rooms": [ROOM]}))
    assert isinstance(p, ContextProvider)
    [r] = p.rooms()
    assert r.layout_version == 3 and r.fpmap_id == "fp-1" and r.data_kind is DataKind.REPLAY
    assert p.resolve("OBS-B01", "gw-1") == r
    assert p.resolve("OBS-B01", "gw-other") is None   # 다른 노트북에서 온 같은 수신기 ID
    assert p.resolve("OBS-XX", "gw-1") is None
    assert p.status()["rooms"] == 1 and p.status()["error"] is None


def test_missing_or_unset_file_means_zero_rooms_not_error(tmp_path):
    p = StaticContextProvider(tmp_path / "nope.json")
    assert p.rooms() == [] and p.status()["error"] == "context_file_missing"
    e = EmptyContextProvider()
    assert e.rooms() == [] and e.status()["source"] == "none" and e.status()["error"] is None


@pytest.mark.parametrize("doc,msg", [
    ({"rooms": [{**ROOM, "sensor_uids": []}]}, "sensor_uids"),
    ({"rooms": [{**ROOM, "extra": 1}]}, "모르는 키"),
    ({"rooms": [{**ROOM, "data_kind": "X"}]}, "data_kind"),
    ({"rooms": [ROOM, {**ROOM, "room_id": "28"}]}, "겹쳐"),             # 같은 수신기·같은 게이트웨이
    ({"rooms": [ROOM, ROOM]}, "중복"),
    ({"version": 2, "rooms": []}, "version"),
])
def test_invalid_context_rejected(tmp_path, doc, msg):
    with pytest.raises(ContextError, match=msg):
        load_context_file(write(tmp_path / "c.json", doc))
    p = StaticContextProvider(tmp_path / "c.json")
    assert p.rooms() == [] and p.status()["error"]


def test_same_sensor_different_gateways_allowed(tmp_path):
    doc = {"rooms": [ROOM, {**ROOM, "room_id": "28", "gateway_ids": ["gw-2"]}]}
    p = StaticContextProvider(write(tmp_path / "c.json", doc))
    assert p.resolve("OBS-B01", "gw-2").room_id == "28"


def test_reload_on_change_keeps_last_good(tmp_path):
    f = write(tmp_path / "c.json", {"rooms": [ROOM]})
    p = StaticContextProvider(f)
    f.write_text("{broken", encoding="utf-8")
    os.utime(f, (1, 1))
    assert p.maybe_reload() is False
    assert len(p.rooms()) == 1 and p.status()["error"]          # 형식 오류 → 마지막 정상 문맥 유지
    write(f, {"rooms": [ROOM, {**ROOM, "room_id": "28", "gateway_ids": ["gw-2"]}]})
    os.utime(f, (2, 2))
    assert p.maybe_reload() is True and len(p.rooms()) == 2
    f.unlink()
    p.maybe_reload()
    assert p.rooms() == []


# ------------------------------------------------------------------ 설정

BASE = {"GLASSPIPE_ENV": "dev"}
PROD = {"GLASSPIPE_ENV": "prod", "GLASSPIPE_API_BASE_URL": "http://api:8080", "GLASSPIPE_API_TOKEN": "tok-secret",
        "GLASSPIPE_MQTT_PASSWORD": "mq-secret", "GLASSPIPE_DETECT_BUNDLE_ID": "lab-v0",
        "GLASSPIPE_DETECT_BUNDLE_SHA256": "a" * 64}


def test_defaults_and_empty_strings_are_unset():
    c = GlasspipeConfig.from_env({**BASE, "GLASSPIPE_FPMAP_ID": "", "GLASSPIPE_CONTEXT_FILE": "",
                                  "GLASSPIPE_QUEUE_MAX": "", "GLASSPIPE_BUFFER_SECONDS": " "})
    assert c.fpmap_id is None and c.context_file is None and c.queue_max is None and c.buffer_seconds == 120.0
    assert c.mqtt_topic == "signull/dev/v1/gw/+/up" and c.http_port == 8090 and c.mqtt_username == "glasses-analyzer"
    assert c.detect_bundle_dir is None and c.state_dir == Path("/var/lib/glasspipe")


def test_prod_rejects_dev_detector_and_missing_values():
    GlasspipeConfig.from_env(PROD)
    with pytest.raises(ConfigError, match="DEV_DETECTOR"):
        GlasspipeConfig.from_env({**PROD, "GLASSPIPE_ALLOW_DEV_DETECTOR": "true"})
    with pytest.raises(ConfigError, match="GLASSPIPE_API_TOKEN"):
        GlasspipeConfig.from_env({**PROD, "GLASSPIPE_API_TOKEN": ""})
    with pytest.raises(ConfigError, match="dev\\|prod"):
        GlasspipeConfig.from_env({})
    with pytest.raises(ConfigError):
        GlasspipeConfig.from_env({**BASE, "GLASSPIPE_HTTP_PORT": "abc"})
    with pytest.raises(ConfigError):
        GlasspipeConfig.from_env({**BASE, "GLASSPIPE_DETECT_BUNDLE_SHA256": "xyz"})
    with pytest.raises(ConfigError):
        GlasspipeConfig.from_env({**BASE, "GLASSPIPE_MQTT_TOPIC": "signull/dev/#"})


def test_secrets_masked():
    c = GlasspipeConfig.from_env(PROD)
    for text in (repr(c), str(c), json.dumps(c.redacted())):
        assert "tok-secret" not in text and "mq-secret" not in text
    assert c.redacted()["api_token"] == "***"


def test_secret_file_variant(tmp_path):
    f = tmp_path / "pw"
    f.write_text("from-file\n")
    c = GlasspipeConfig.from_env({**BASE, "GLASSPIPE_MQTT_PASSWORD_FILE": str(f)})
    assert c.mqtt_password == "from-file"


def test_ingest_config_mapping_uses_topic_env_and_passthrough():
    c = GlasspipeConfig.from_env({**BASE, "GLASSPIPE_MQTT_TOPIC": "signull/local/v1/gw/+/up",
                                  "GLASSPIPE_QUEUE_MAX": "77", "GLASSPIPE_BUFFER_SECONDS": "90",
                                  "GLASSPIPE_MAX_LAG_S": "0", "GLASSPIPE_LATENESS_S": "2",
                                  "GLASSPIPE_MQTT_CLIENT_ID": "cid", "GLASSPIPE_MQTT_CLEAN_START": "false",
                                  "GLASSPIPE_MAX_TOTAL_OBS": "1234", "GLASSPIPE_MQTT_PASSWORD": "pw"})
    ic = c.ingest_config()
    assert ic.env == "local" and ic.queue_max == 77 and ic.buffer_s == 90.0
    assert ic.max_lag_ms is None and ic.lateness_s == 2.0 and ic.mqtt_client_id == "cid"
    assert ic.clean_start is False and ic.max_total_obs == 1234 and ic.mqtt_username == "glasses-analyzer"
    assert "pw" not in repr(ic)
    d = GlasspipeConfig.from_env(BASE).ingest_config()
    assert d.max_lag_s == 120.0 and d.clean_start is True


def test_fpmap_path_prefers_room_value():
    c = GlasspipeConfig.from_env({**BASE, "GLASSPIPE_FPMAP_ID": "default-map", "GLASSPIPE_BUNDLE_ROOT": "/b"})
    assert c.fpmap_path("room-map") == Path("/b/fpmap/room-map.json")
    assert c.fpmap_path(None) == Path("/b/fpmap/default-map.json")
    assert c.fpmap_path("../evil") is None
