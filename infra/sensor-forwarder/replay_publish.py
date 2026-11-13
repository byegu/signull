#!/usr/bin/env python3
"""저장된 게이트웨이 JSONL 을 고치지 않고 MQTT `up` 으로 다시 발행 (S15P31B104-77 실측 로그 재생).

계약: docs/sensor-mqtt-contract.md(108) §3·§6·§7, 서버 저장: docs/sensor-ingest-api.md(23).

`make live SOURCE=replay` 는 화면 점검용이라 줄을 현재 시각으로 다시 찍고 새 기록 번호를 붙인다.
이 도구는 원본 로그 → 서버 저장 데이터를 줄 단위로 추적하려고 원본 줄을 그대로 싣는다.
- record_file = 원본 파일 이름, record_from = 원본 파일 안 줄 번호(0부터), items = 원본 줄 텍스트 그대로
  → 서버의 sensor_ingest_message (gateway_id, record_file, record_line) 이 원본 파일의 몇 번째 줄인지 가리킨다.
- data_kind 는 항상 REPLAY. 서버는 REPLAY 묶음으로 센서를 살아 있는 것으로 만들지 않는다.
- 원본 t_host_ms(게이트웨이 수신 시각)·t_dev_ms(측정 시각)는 바꾸지 않는다. 발행 시각 t_publish_ms 만 지금이다.
- gw_boot_id 는 실행마다 새 값이라 seq 는 0 부터. 같은 파일을 다시 재생하면 서버가 같은 줄을 겹침(overlapped)으로 버려
  한 번만 저장된다. 그래서 실패하면 처음부터 다시 실행하면 된다(이어 보내기 상태를 따로 두지 않는다).
- gateway_id 는 실장비 게이트웨이와 다른 값을 쓴다. 같은 값이면 실장비가 이미 올린 같은 파일 줄과 겹쳐 버려진다.
  원래 게이트웨이마다 따로(REPLAY-<원래 게이트웨이 ID>) 쓴다. 겹침 키가 (gateway_id, 파일, 줄)이라 서로 다른 게이트웨이의
  같은 이름 파일을 한 ID 로 재생하면 뒤 파일이 겹침으로 버려진다. 재생은 local·dev 에만 넣는다.
- JSON 객체가 아닌 줄(UTF-8 이 아닌 줄, NaN·Infinity 포함)·개인정보 의심 줄(gateway_publish 와 같은 기준)은 보내지 않고 센다.
  묶음은 연속한 줄만 담으므로 건너뛴 줄과 빈 줄 앞에서 묶음을 끊는다.

예:
  python3 replay_publish.py data/raw/EXP-020/live/20261113T010203Z.jsonl --broker 127.0.0.1:1884 --env local --gateway-id REPLAY-OBS-GW-1
  MQTT_PASS=… python3 replay_publish.py 기록.jsonl --broker 서버:8883 --tls --env dev --gateway-id REPLAY-OBS-GW-1 --username REPLAY-OBS-GW-1
표준 라이브러리만 쓴다(mqtt_lite).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

import mqtt_lite
from gateway_publish import GATEWAY_ID_RE, MAX_ITEMS, MAX_PAYLOAD, has_private, topic

# 서버 recordFile 규칙(docs/sensor-ingest-api.md)과 같다
RECORD_FILE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$")


def new_boot_id(now: float | None = None) -> str:
    t = time.gmtime(time.time() if now is None else now)
    return "replay-" + time.strftime("%Y%m%dT%H%M%SZ", t) + "-" + secrets.token_hex(2)


def _no_constant(name: str):
    # NaN·Infinity 는 표준 JSON 이 아니라 서버가 묶음 전체를 거부한다
    raise ValueError(name)


def batches(lines, skipped: dict, max_items: int = MAX_ITEMS):
    """(줄 번호, 원본 텍스트) 들 → (record_from, [텍스트…]) 연속 묶음. 건너뛴 줄 수는 skipped 에 이유별로 더한다.

    yield 하는 묶음은 원본 파일에서 연속한 줄이다. 보내지 않는 줄(빈 줄 포함)을 만나면 거기서 묶음을 끊는다.
    텍스트가 None 이면 UTF-8 로 읽을 수 없는 줄이다.
    """
    cur_from, cur = None, []
    for no, text in lines:
        ok, why = True, None
        if text is None:
            ok, why = False, "not_json"
        elif not text.strip():
            ok = False                      # 빈 줄: 세지 않고 묶음만 끊는다
        else:
            try:
                obj = json.loads(text, parse_constant=_no_constant)
                if not isinstance(obj, dict):
                    ok, why = False, "not_json"
                elif has_private(obj):
                    ok, why = False, "private"
            except ValueError:              # JSONDecodeError 포함
                ok, why = False, "not_json"
        if not ok:
            if why:
                skipped[why] = skipped.get(why, 0) + 1
            if cur:
                yield cur_from, cur
            cur_from, cur = None, []
            continue
        if cur_from is None:
            cur_from = no
        cur.append(text)
        if len(cur) >= max_items:
            yield cur_from, cur
            cur_from, cur = None, []
    if cur:
        yield cur_from, cur


def payload(gateway_id: str, gw_boot_id: str, seq: int, record_file: str, record_from: int, items: list[str],
            now_ms: int | None = None) -> bytes:
    head = json.dumps({"v": 1, "gateway_id": gateway_id, "gw_boot_id": gw_boot_id, "seq": seq, "data_kind": "REPLAY",
                       "record_file": record_file, "record_from": record_from,
                       "t_publish_ms": int(time.time() * 1000) if now_ms is None else now_ms},
                      ensure_ascii=False, separators=(",", ":"))
    return (head[:-1] + ',"items":[' + ",".join(items) + "]}").encode("utf-8")


def read_lines(path: Path):
    """(줄 번호, 텍스트) 를 원본 파일의 모든 줄에 대해 낸다. 줄 번호는 '\\n' 기준(게이트웨이 기록과 같음).

    바이트로 읽어 줄마다 해석한다: UTF-8 이 아닌 줄은 텍스트 None(파일 전체를 실패시키지 않음),
    줄 안의 단독 '\\r' 은 줄바꿈으로 보지 않는다, 첫 줄 BOM 은 뗀다.
    """
    with path.open("rb") as f:
        for no, raw in enumerate(f):
            raw = raw.rstrip(b"\n")
            if raw.endswith(b"\r"):
                raw = raw[:-1]
            if no == 0 and raw.startswith(b"\xef\xbb\xbf"):
                raw = raw[3:]
            try:
                yield no, raw.decode("utf-8")
            except UnicodeDecodeError:
                yield no, None


def replay(path: Path, client, env: str, gateway_id: str, *, gw_boot_id: str | None = None,
           max_items: int = MAX_ITEMS, max_bytes: int = MAX_PAYLOAD, log=print) -> dict:
    """파일 하나를 끝까지 발행한다. 각 묶음은 PUBACK 을 받은 뒤 다음으로 간다. 실패하면 MqttError·OSError 를 그대로 올린다."""
    record_file = path.name
    if not RECORD_FILE_RE.match(record_file):
        raise ValueError("파일 이름은 영문·숫자·_·.·- 128자 이하여야 해요(서버 recordFile 규칙)")
    if not GATEWAY_ID_RE.match(gateway_id or ""):
        raise ValueError("gateway_id 는 영문·숫자·_·- 1~32자")
    up = topic(env, gateway_id, "up")
    boot = gw_boot_id or new_boot_id()
    seq, n_items = 0, 0
    skipped = {"not_json": 0, "private": 0, "too_big": 0}
    first = last = None
    for record_from, items in batches(read_lines(path), skipped, max_items):
        # 브로커 한도를 넘으면 반씩 줄여 보낸다. 줄은 연속이므로 나머지는 다음 묶음의 record_from 이 된다
        while items:
            take = items
            data = payload(gateway_id, boot, seq, record_file, record_from, take)
            while len(data) > max_bytes and len(take) > 1:
                take = take[:len(take) // 2]
                data = payload(gateway_id, boot, seq, record_file, record_from, take)
            if len(data) > max_bytes:   # 줄 하나가 한도를 넘음: 보내지 않고 센다
                skipped["too_big"] += 1
                items, record_from = items[1:], record_from + 1
                continue
            client.publish(up, data, qos=1)
            first = record_from if first is None else first
            last = record_from + len(take) - 1
            seq += 1
            n_items += len(take)
            items, record_from = items[len(take):], record_from + len(take)
    result = {"gateway_id": gateway_id, "gw_boot_id": boot, "record_file": record_file, "batches": seq, "items": n_items,
              "first_line": first, "last_line": last, "skipped": skipped}
    log(f"재생 발행 끝: {seq}묶음 {n_items}줄 (줄 {first}~{last}), 건너뜀 {result['skipped']}. "
        f"발행은 브로커 수신까지만 확인해요. 서버 저장·거부 수는 sensor_ingest_batch(gateway_id={gateway_id}, gw_boot_id={boot})에서 보세요")
    return result


def parse_broker(s: str) -> tuple[str, int]:
    host, _, port = s.rpartition(":")
    if not host or not port.isdigit():
        raise ValueError("--broker 는 host:port")
    return host, int(port)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="저장된 게이트웨이 JSONL 을 고치지 않고 MQTT up(REPLAY)으로 다시 발행")
    ap.add_argument("file", type=Path)
    ap.add_argument("--broker", required=True, help="host:port (로컬 개발 127.0.0.1:1884)")
    ap.add_argument("--env", required=True, choices=("local", "dev"), help="재생은 운영(prod)에 넣지 않는다")
    ap.add_argument("--gateway-id", required=True, help="실장비와 다른 값, 예 REPLAY-OBS-GW-1(REPLAY-<원래 게이트웨이 ID>)")
    ap.add_argument("--username", default=None, help="브로커 계정(개발 서버는 게이트웨이 ID 와 같게). 비밀번호는 MQTT_PASS")
    ap.add_argument("--tls", action="store_true")
    ap.add_argument("--allow-non-replay-id", action="store_true", help="REPLAY 로 시작하지 않는 --gateway-id 를 일부러 쓸 때만")
    a = ap.parse_args(argv)
    if not a.gateway_id.upper().startswith("REPLAY") and not a.allow_non_replay_id:
        print(f"재생 거부: --gateway-id {a.gateway_id} 가 REPLAY 로 시작하지 않아요. 실장비 ID 면 이미 올라간 줄과 겹쳐 버려지고, "
              "아니면 실장비 기록과 섞여 저장돼요. 일부러라면 --allow-non-replay-id 를 붙이세요.", file=sys.stderr)
        return 2
    try:
        host, port = parse_broker(a.broker)
        boot = new_boot_id()
        c = mqtt_lite.Client(host, port, f"{a.gateway_id}-{boot}", keepalive=30, clean_start=True,
                             username=a.username, password=os.environ.get("MQTT_PASS") or None, tls=a.tls)
        c.connect()
        try:
            replay(a.file, c, a.env, a.gateway_id, gw_boot_id=boot)
        finally:
            c.disconnect()
    except (OSError, ValueError, mqtt_lite.MqttError) as e:
        # 비밀번호는 예외 메시지에 들어가지 않는다(mqtt_lite). 다시 실행하면 서버가 이미 받은 줄을 겹침으로 버린다
        print(f"재생 실패: {e.__class__.__name__}: {e}. 처음부터 다시 실행해도 같은 줄은 한 번만 저장돼요.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
