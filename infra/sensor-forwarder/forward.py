#!/usr/bin/env python3
"""현장 노트북 센서 상태 전달기 (S15P31B104-197).

실험실 `make live` 의 GET /health 를 주기적으로 읽어 서비스 서버
PUT /api/v1/collector/sensor-heartbeats 로 보낸다. Python 표준 라이브러리만 쓴다.

- nodeUid = 실험실 observer_id (예: OBS-B01). MAC·기기 이름 원문은 보내지 않는다.
- 상태: live 의 online/stale/offline → ONLINE/DELAYED/OFFLINE. 임계값은 live 설정(live.health)이 정한다.
- /health 에 없는 센서, live 서버에 닿지 않을 때는 OFFLINE 으로 보낸다(노트북이 확인 못 함).
- 인증 키는 환경변수 CONTROL_SERVICE_TOKEN 에서만 읽고 출력하지 않는다.

예:
  CONTROL_SERVICE_TOKEN=... python3 forward.py --live http://127.0.0.1:8765 --service http://127.0.0.1:8080
  python3 forward.py --dry-run --once
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

PATH = "/api/v1/collector/sensor-heartbeats"
DEFAULT_NODES = ("OBS-B01", "OBS-B02", "OBS-B03", "OBS-B04")  # 실전 모서리 4대 (2026-11-12 핸드오프)
STATE_MAP = {"online": "ONLINE", "stale": "DELAYED", "offline": "OFFLINE"}


def iso(t: float) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def build_report(health: dict | None, nodes: list[str], now: float) -> dict:
    """/health 응답 → 서버 보고 본문. health 가 None 이면(조회 실패) 전부 OFFLINE."""
    by_id = {s.get("id"): s for s in (health or {}).get("sensors", []) if isinstance(s, dict)}
    out = []
    for uid in nodes:
        s = by_id.get(uid)
        state = STATE_MAP.get(s.get("state")) if s else None
        age = s.get("age_s") if s else None
        last = iso(now - age) if isinstance(age, (int, float)) and age >= 0 else None
        # live.health 설정이 없으면 state 가 None — 임계값을 여기서 만들지 않고 OFFLINE(확인 불가)로 둔다
        out.append({"nodeUid": uid, "status": state or "OFFLINE", "lastReceivedAt": last})
    return {"schemaVersion": 1, "reportedAt": iso(now), "nodes": out}


def fetch_health(live: str, timeout: float) -> dict | None:
    try:
        with urllib.request.urlopen(live.rstrip("/") + "/health", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"[warn] live /health 조회 실패: {e.__class__.__name__}", file=sys.stderr)
        return None


def send(service: str, token: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(service.rstrip("/") + PATH, data=json.dumps(body).encode("utf-8"), method="PUT",
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--live", default=os.environ.get("LIVE_URL", "http://127.0.0.1:8765"), help="make live 주소")
    p.add_argument("--service", default=os.environ.get("SERVICE_URL", "http://127.0.0.1:8080"), help="service-api 주소")
    p.add_argument("--nodes", default=",".join(DEFAULT_NODES), help="보낼 observer_id 목록(쉼표)")
    p.add_argument("--interval", type=float, default=1.0, help="전송 주기(초)")
    p.add_argument("--timeout", type=float, default=2.0)
    p.add_argument("--once", action="store_true", help="한 번만 보내고 끝")
    p.add_argument("--dry-run", action="store_true", help="보내지 않고 본문만 출력")
    a = p.parse_args(argv)
    nodes = [n.strip() for n in a.nodes.split(",") if n.strip()]
    token = os.environ.get("CONTROL_SERVICE_TOKEN", "")
    if not a.dry_run and len(token) < 32:
        print("CONTROL_SERVICE_TOKEN 환경변수(32자 이상)가 필요합니다", file=sys.stderr)
        return 2
    last_line = None
    while True:
        body = build_report(fetch_health(a.live, a.timeout), nodes, time.time())
        line = " ".join(f"{n['nodeUid']}={n['status']}" for n in body["nodes"])
        if a.dry_run:
            print(json.dumps(body, ensure_ascii=False))
        else:
            try:
                res = send(a.service, token, body, a.timeout).get("data", {})
                if res.get("unknown"):
                    line += f"  (서버 미등록: {','.join(res['unknown'])})"
            except urllib.error.HTTPError as e:
                line = f"[error] 서버 응답 {e.code}"
            except (urllib.error.URLError, OSError, ValueError) as e:
                line = f"[error] 서버 전송 실패: {e.__class__.__name__}"
            if line != last_line:  # 바뀔 때만 출력
                print(f"{iso(time.time())} {line}", flush=True)
                last_line = line
        if a.once:
            return 0
        time.sleep(a.interval)


if __name__ == "__main__":
    sys.exit(main())
