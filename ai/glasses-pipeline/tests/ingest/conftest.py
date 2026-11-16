"""수집부 시험용 합성 입력·가짜 문맥·가짜 MQTT 클라이언트(실측 토큰·비밀값 없음)."""
import json
from types import SimpleNamespace

import pytest

from glasspipe.contract import RoomContext
from glasspipe.ingest import IngestConfig

T_HOST0 = 1_800_000_000_000  # 합성 UTC epoch ms
TOK_A = "aaaaaaaaaaaaaaaa"
TOK_B = "bbbbbbbbbbbbbbbb"


class StaticContext:
    """observer(+gateway) → RoomContext 고정 매핑."""

    def __init__(self, rooms):
        self._rooms = list(rooms)

    def rooms(self):
        return list(self._rooms)

    def resolve(self, observer_id, gateway_id):
        for r in self._rooms:
            if observer_id in r.sensor_uids and (not r.gateway_ids or gateway_id in r.gateway_ids):
                return r
        return None


ROOM = RoomContext("101", "27", ("OBS-B01", "OBS-B02", "OBS-B03", "OBS-B04"))


def obs_item(rx="OBS-B01", tok=TOK_A, t_dev=10_000, t_host=T_HOST0, rssi=-60, boot=3405691582, **msg_extra):
    msg = {"type": "obs", "observer_id": rx, "t_dev_ms": t_dev, "modality": "ble", "device_token": tok,
           "rssi_dbm": rssi, "channel": 37, "ble_pdu_type": "ADV_IND", "ble_company_id": "0x004c"}
    msg.update(msg_extra)
    return {"t_host_ms": t_host, "src": "node", "msg": msg, "port": f"udp:7777/{rx}", "boot_id": boot}


def up(items, gw="GW1", boot="20261116T000000Z-ab12", seq=0, record_from=0, kind="LIVE", **extra):
    d = {"v": 1, "gateway_id": gw, "gw_boot_id": boot, "seq": seq, "data_kind": kind,
         "record_file": f"{boot}.jsonl", "record_from": record_from, "t_publish_ms": T_HOST0, "items": items}
    d.update(extra)
    return d


def topic(gw="GW1", env="dev", kind="up"):
    return f"signull/{env}/v1/gw/{gw}/{kind}"


def enc(d):
    return json.dumps(d).encode()


class FakeClient:
    """paho 2.x 와 같은 콜백 이름·인자를 쓰는 가짜 클라이언트. 네트워크 없음."""

    def __init__(self):
        self.on_connect = self.on_disconnect = self.on_message = self.on_subscribe = None
        self.subscribed = []
        self.connected_with = None
        self.loop_started = self.loop_stopped = self.disconnected = False

    def connect_async(self, host, port, keepalive=60, **kw):
        self.connected_with = (host, port, keepalive, kw)

    def loop_start(self):
        self.loop_started = True

    def loop_stop(self):
        self.loop_stopped = True

    def disconnect(self):
        self.disconnected = True

    def subscribe(self, topics):
        self.subscribed.extend(topics)

    # 시험 조작
    def fire_connect(self, ok=True):
        self.on_connect(self, None, SimpleNamespace(session_present=False), SimpleNamespace(is_failure=not ok), None)

    def fire_suback(self, ok=True):
        self.on_subscribe(self, None, 1, [SimpleNamespace(is_failure=not ok)], None)

    def deliver(self, t, payload):
        self.on_message(self, None, SimpleNamespace(topic=t, payload=payload, qos=1, mid=1))


@pytest.fixture
def cfg():
    return IngestConfig(env="dev")


@pytest.fixture
def ctx():
    return StaticContext([ROOM])


@pytest.fixture
def s():
    """합성 도우미 묶음(importlib 모드라 conftest 를 직접 import 하지 않고 픽스처로 넘긴다)."""
    return SimpleNamespace(obs_item=obs_item, up=up, topic=topic, enc=enc, FakeClient=FakeClient,
                           StaticContext=StaticContext, ROOM=ROOM, T_HOST0=T_HOST0, TOK_A=TOK_A, TOK_B=TOK_B)
