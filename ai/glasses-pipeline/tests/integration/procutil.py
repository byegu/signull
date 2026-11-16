"""`python -m glasspipe` 를 별도 프로세스로 띄우는 도우미(공개 진입점: 환경변수·HTTP 상태 엔드포인트만 사용).

환경변수 이름은 compose(I5)·config(I4) 문서에 적힌 GLASSPIPE_* 를 쓴다. 비밀값은 시험용 더미이며 셸 환경에서만 넘긴다.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import sys

PKG_ROOT = Path(__file__).resolve().parents[2]
BLE_DETECT = PKG_ROOT.parent / "ble-detect"


def analyzer_python() -> str:
    return os.environ.get("GP_IT_PYTHON") or sys.executable

LAB_BUNDLE = PKG_ROOT / "bundles/detect/lab-v0"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def make_bundle_root(tmp: Path, bundle_id: str = "lab-v0", tamper: str | None = None,
                     fpmaps: dict[str, dict] | None = None) -> Path:
    """tmp/bundles/{detect/<id>, fpmap/}. tamper: None|'model'(model.txt 1바이트 변경)|'missing'(번들 없음)."""
    root = tmp / "bundles"
    (root / "detect").mkdir(parents=True, exist_ok=True)
    (root / "fpmap").mkdir(exist_ok=True)
    if tamper != "missing" and LAB_BUNDLE.is_dir():
        dst = root / "detect" / bundle_id
        shutil.copytree(LAB_BUNDLE, dst)
        if tamper == "model":
            p = dst / "model.txt"
            b = bytearray(p.read_bytes())
            b[-2] = (b[-2] + 1) % 256
            p.write_bytes(bytes(b))
    for fid, doc in (fpmaps or {}).items():
        (root / "fpmap" / f"{fid}.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return root


def write_context(tmp: Path, rooms: list[dict]) -> Path:
    p = tmp / "context.json"
    p.write_text(json.dumps({"version": 1, "rooms": rooms}), encoding="utf-8")
    return p


class Analyzer:
    def __init__(self, env: dict[str, str], log_path: Path):
        self.env = env
        self.http_port = int(env["GLASSPIPE_HTTP_PORT"])
        self.log_path = log_path
        self.proc: subprocess.Popen | None = None

    def start(self) -> "Analyzer":
        full = {k: v for k, v in os.environ.items() if not k.startswith("GLASSPIPE_")}
        full.update(self.env)
        full["PYTHONPATH"] = os.pathsep.join([str(PKG_ROOT), str(BLE_DETECT)])
        self._log = open(self.log_path, "ab")
        self.proc = subprocess.Popen([analyzer_python(), "-m", "glasspipe"], cwd=str(PKG_ROOT), env=full,
                                     stdout=self._log, stderr=subprocess.STDOUT)
        return self

    def stop(self, sig_timeout: float = 20.0) -> int | None:
        if self.proc is None:
            return None
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(sig_timeout)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(5)
        self._log.close()
        return self.proc.returncode

    def kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(5)
        self._log.close()

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def log_text(self) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def get(self, path: str, timeout: float = 3.0) -> tuple[int, object]:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.http_port}{path}", timeout=timeout) as r:
                raw = r.read().decode()
                code = r.status
        except urllib.error.HTTPError as e:
            raw, code = e.read().decode(errors="replace"), e.code
        try:
            return code, json.loads(raw)
        except ValueError:
            return code, raw

    def wait_http(self, timeout: float = 90.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if not self.alive():
                return False
            try:
                self.get("/healthz", timeout=1.0)
                return True
            except OSError:
                time.sleep(0.3)
        return False

    def wait_until(self, path: str, pred, timeout: float = 60.0, interval: float = 0.5):
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            try:
                last = self.get(path)
                if pred(*last):
                    return last
            except OSError:
                pass
            time.sleep(interval)
        return last


def base_env(tmp: Path, broker_port: int, api_url: str | None, *, env: str = "dev", topic_env: str = "local",
             bundle_root: Path | None = None, bundle_id: str | None = "lab-v0", sha: str | None = None,
             context: Path | None = None, extra: dict | None = None) -> dict[str, str]:
    state = tmp / "state"
    state.mkdir(exist_ok=True)
    e = {
        "GLASSPIPE_ENV": env,
        "GLASSPIPE_MQTT_HOST": "127.0.0.1",
        "GLASSPIPE_MQTT_PORT": str(broker_port),
        "GLASSPIPE_MQTT_USERNAME": "glasses-analyzer",
        "GLASSPIPE_MQTT_PASSWORD": "dummy-mqtt-secret-v1",
        "GLASSPIPE_MQTT_TOPIC": f"signull/{topic_env}/v1/gw/+/up",
        "GLASSPIPE_API_TOKEN": "test-token",
        "GLASSPIPE_STATE_DIR": str(state),
        "GLASSPIPE_HTTP_PORT": str(free_port()),
        "GLASSPIPE_LOG_LEVEL": "INFO",
    }
    if api_url:
        e["GLASSPIPE_API_BASE_URL"] = api_url
    if bundle_root:
        e["GLASSPIPE_BUNDLE_ROOT"] = str(bundle_root)
    if bundle_id:
        e["GLASSPIPE_DETECT_BUNDLE_ID"] = bundle_id
    if sha:
        e["GLASSPIPE_DETECT_BUNDLE_SHA256"] = sha
    if context:
        e["GLASSPIPE_CONTEXT_FILE"] = str(context)
    e.update(extra or {})
    return e


def find_key(obj, name: str):
    """중첩 dict/list 에서 키 `name` 의 값들을 모두 찾는다(/status 모양에 결합하지 않으려는 용도)."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == name:
                out.append(v)
            out.extend(find_key(v, name))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(find_key(v, name))
    return out


def count_of(status, name: str) -> int:
    """`name` 키 값 중 정수의 합(없으면 0)."""
    return sum(v for v in find_key(status, name) if isinstance(v, int) and not isinstance(v, bool))
