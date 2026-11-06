"""식별자 비식별화: 원본 MAC/BD_ADDR → 실험별 비밀 키 기반 HMAC 토큰.

사용 목적은 '한 시행 안에서 같은 송신원에서 온 관측값을 묶는 것'까지다.
- 키는 실험마다 새로 만들고 저장소 밖(기본: ~/.config/aiglass/keys/)에 둔다.
  → 실험 간 토큰이 달라져 장기·교차 추적을 막는다.
- 단순 SHA-256(MAC)은 쓰지 않는다. MAC 공간(48비트, OUI가 알려지면 24비트)은
  전수 대입으로 쉽게 되돌릴 수 있기 때문이다.
한계는 knowledge/data_handling.md 참고.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import os
import re
import secrets
import sys
from pathlib import Path

from .common import rel, resolve

TOKEN_HEX_LEN = 16
DEFAULT_KEY_DIR = Path(os.environ.get("AIGLASS_KEY_DIR", Path.home() / ".config" / "aiglass" / "keys"))


def normalize_address(addr: str) -> str:
    return re.sub(r"[^0-9a-f]", "", addr.strip().lower())


def load_or_create_key(experiment_id: str, key_file: str | None = None) -> tuple[bytes, Path]:
    path = Path(key_file) if key_file else DEFAULT_KEY_DIR / f"{experiment_id}.key"
    if path.exists():
        return bytes.fromhex(path.read_text().strip()), path
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(key.hex() + "\n")
    print(f"새 키를 만들었습니다: {path} (저장소에 커밋하지 마세요)", file=sys.stderr)
    return key, path


def token(key: bytes, addr: str) -> str:
    return hmac.new(key, normalize_address(addr).encode(), hashlib.sha256).hexdigest()[:TOKEN_HEX_LEN]


def anonymize_csv(src: str, dst: str, column: str, experiment_id: str,
                  key_file: str | None = None, drop: list[str] | None = None) -> None:
    key, key_path = load_or_create_key(experiment_id, key_file)
    src_p, dst_p = resolve(src), resolve(dst)
    if src_p == dst_p:
        raise SystemExit("입력과 출력 파일이 같습니다. 원본은 별도 경로에 두세요.")
    drop = set(drop or [])
    with src_p.open(newline="", encoding="utf-8") as fi:
        reader = csv.DictReader(fi)
        if column not in (reader.fieldnames or []):
            raise SystemExit(f"컬럼 '{column}' 이 없습니다: {reader.fieldnames}")
        fields = [f for f in reader.fieldnames if f != column and f not in drop]
        if "device_token" not in fields:
            fields.insert(0, "device_token")
        dst_p.parent.mkdir(parents=True, exist_ok=True)
        n = 0
        with dst_p.open("w", newline="", encoding="utf-8") as fo:
            w = csv.DictWriter(fo, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            for row in reader:
                row["device_token"] = token(key, row[column])
                w.writerow(row)
                n += 1
    print(f"{n}행 비식별화: {rel(src_p)} → {rel(dst_p)} (컬럼 '{column}' 제거, 키: {key_path})")
