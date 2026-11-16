"""위치 맵 `fpmap-1` 형식·검증·세션 대조(01 문서 §6.2).

파일 하나(`bundles/fpmap/<fpmap_id>.json`)가 맵이자 manifest 다. 필드:

- `schema` = "fpmap-1", `fpmap_id`, `room_id`(서비스 고사실 ID), `layout_version`(정수), `data_status`
  (`real` | `lab_experiment` | `synthetic`), `created_at`(ISO 8601 UTC, 선택).
- `seats`: `[{fp_seat_id, layout_seat_id|null, label|null}]` — 순서 = `mu` 의 행 순서. 자리 수 S ≥ 2.
- `sensors`: 수신기 `node_uid` 목록 — 순서 = `mu` 의 열·`sigma` 순서. 센서 수 K ≥ 1.
- `mu`: S×K RSSI 평균(dBm), `sigma`: K 개 센서별 잔차 표준편차(> 0).
- `hmm`: `tau_s`, `alpha`, `lookback_s`, `threshold`(0, 1], `horizon_s`, `min_sensors`(1..K).
- `basis`: 근거(녹화 파일 이름만, 학습 절차, 임계값 근거 등). 토큰 원문·관측 내용을 넣지 않는다.
- `sha256`: `sha256` 필드를 뺀 나머지를 정규 JSON(키 정렬, 구분자 `,` `:`, UTF-8)으로 직렬화한 값의 해시.

맵 파일 바이트 전체의 sha256 은 배포 설정(.env)이 고정하는 값이며 `load_fpmap(expected_file_sha256=…)` 로 대조한다.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from glasspipe.contract import FpmapValidationError, RoomContext, SeatRef

FPMAP_SCHEMA = "fpmap-1"
DATA_STATUSES = ("real", "lab_experiment", "synthetic")
_TOP_REQUIRED = ("schema", "fpmap_id", "room_id", "layout_version", "data_status", "seats", "sensors", "mu", "sigma",
                 "hmm", "basis", "sha256")
_TOP_OPTIONAL = ("created_at",)
_HMM_KEYS = ("tau_s", "alpha", "lookback_s", "threshold", "horizon_s", "min_sensors")


def canonical_sha256(doc: dict) -> str:
    """`sha256` 키를 뺀 맵 문서의 정규 JSON sha256(hex)."""
    body = {k: v for k, v in doc.items() if k != "sha256"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class HmmParams:
    """HMM 필터·판정 파라미터(맵마다 보정). 시간 단위는 초."""

    tau_s: float
    alpha: float
    lookback_s: float
    threshold: float
    horizon_s: float
    min_sensors: int


@dataclass(frozen=True)
class Fpmap:
    """검증을 마친 위치 맵. `mu[s][k]`: 자리 s·센서 k 의 RSSI 평균, `sigma[k]`: 센서 k 표준편차."""

    fpmap_id: str
    room_id: str
    layout_version: int
    data_status: str
    seats: tuple[SeatRef, ...]
    sensors: tuple[str, ...]
    mu: tuple[tuple[float, ...], ...]
    sigma: tuple[float, ...]
    hmm: HmmParams
    basis: dict
    sha256: str
    created_at: str | None = None

    @property
    def n_seats(self) -> int:
        return len(self.seats)

    def sensor_index(self) -> dict[str, int]:
        return {s: i for i, s in enumerate(self.sensors)}

    def room_mismatch(self, room: RoomContext) -> str | None:
        """세션 문맥과 맞지 않으면 사람이 읽는 이유(토큰·비밀 없음), 맞으면 None.

        대조: `room_id`, `layout_version`(문맥 None = 미정 → 불일치), 센서 집합, 문맥 `fpmap_id`(None 이면 미정 → 불일치).
        자리(`layout_seat_id`)가 서비스 배치에 있는지는 RoomContext 에 자리 목록이 없어 여기서 확인하지 못한다.
        """
        if room.fpmap_id is None:
            return "세션 문맥에 fpmap_id 가 정해지지 않음"
        if room.fpmap_id != self.fpmap_id:
            return f"세션 문맥 fpmap_id({room.fpmap_id}) 와 맵 fpmap_id({self.fpmap_id}) 가 다름"
        if room.room_id != self.room_id:
            return f"고사실 불일치(문맥 {room.room_id}, 맵 {self.room_id})"
        if room.layout_version is None:
            return "세션 문맥에 layout_version 이 정해지지 않음"
        if room.layout_version != self.layout_version:
            return f"layout_version 불일치(문맥 {room.layout_version}, 맵 {self.layout_version})"
        rs, ms = set(room.sensor_uids), set(self.sensors)
        if rs != ms:
            return (f"센서 집합 불일치(맵에만 {sorted(ms - rs)}, 문맥에만 {sorted(rs - ms)})")
        return None


def _fail(msg: str):
    raise FpmapValidationError(msg)


def _num(name: str, v: Any, *, positive: bool = False) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        _fail(f"{name} 는 유한한 수여야 합니다")
    if positive and float(v) <= 0:
        _fail(f"{name} 는 양수여야 합니다")
    return float(v)


def _str(name: str, v: Any) -> str:
    if not isinstance(v, str) or not v.strip():
        _fail(f"{name} 는 비어 있지 않은 문자열이어야 합니다")
    return v


def parse_fpmap(doc: Any) -> Fpmap:
    """dict → Fpmap. 형식·값·해시 오류는 FpmapValidationError."""
    if not isinstance(doc, dict):
        _fail("맵 최상위는 JSON 객체여야 합니다")
    missing = [k for k in _TOP_REQUIRED if k not in doc]
    if missing:
        _fail(f"맵 필수 키 없음: {missing}")
    extra = sorted(set(doc) - set(_TOP_REQUIRED) - set(_TOP_OPTIONAL))
    if extra:
        _fail(f"맵에 모르는 키: {extra}")
    if doc["schema"] != FPMAP_SCHEMA:
        _fail(f"schema 는 {FPMAP_SCHEMA!r} 여야 합니다")
    sha = doc["sha256"]
    if not isinstance(sha, str) or sha != canonical_sha256(doc):
        _fail("맵 sha256 불일치(내용이 바뀌었거나 해시가 잘못됨)")
    fpmap_id = _str("fpmap_id", doc["fpmap_id"])
    room_id = _str("room_id", doc["room_id"])
    lv = doc["layout_version"]
    if isinstance(lv, bool) or not isinstance(lv, int):
        _fail("layout_version 은 정수여야 합니다")
    if doc["data_status"] not in DATA_STATUSES:
        _fail(f"data_status 는 {DATA_STATUSES} 중 하나여야 합니다")
    created = doc.get("created_at")
    if created is not None and not isinstance(created, str):
        _fail("created_at 은 문자열이어야 합니다")

    seats_raw = doc["seats"]
    if not isinstance(seats_raw, list) or len(seats_raw) < 2:
        _fail("seats 는 2개 이상인 목록이어야 합니다")
    seats = []
    for i, s in enumerate(seats_raw):
        if not isinstance(s, dict) or set(s) - {"fp_seat_id", "layout_seat_id", "label"} or "fp_seat_id" not in s:
            _fail(f"seats[{i}] 는 {{fp_seat_id, layout_seat_id, label}} 객체여야 합니다")
        fid = _str(f"seats[{i}].fp_seat_id", s["fp_seat_id"])
        lid, lab = s.get("layout_seat_id"), s.get("label")
        if lid is not None:
            _str(f"seats[{i}].layout_seat_id", lid)
        if lab is not None:
            _str(f"seats[{i}].label", lab)
        seats.append(SeatRef(fp_seat_id=fid, layout_seat_id=lid, seat_label=lab))
    if len({s.fp_seat_id for s in seats}) != len(seats):
        _fail("seats.fp_seat_id 가 중복됩니다")
    lids = [s.layout_seat_id for s in seats if s.layout_seat_id is not None]
    if len(set(lids)) != len(lids):
        _fail("seats.layout_seat_id 가 중복됩니다")

    sensors_raw = doc["sensors"]
    if not isinstance(sensors_raw, list) or not sensors_raw:
        _fail("sensors 는 비어 있지 않은 목록이어야 합니다")
    sensors = tuple(_str(f"sensors[{i}]", v) for i, v in enumerate(sensors_raw))
    if len(set(sensors)) != len(sensors):
        _fail("sensors 가 중복됩니다")
    S, K = len(seats), len(sensors)

    mu_raw = doc["mu"]
    if not isinstance(mu_raw, list) or len(mu_raw) != S:
        _fail(f"mu 는 자리 수({S}) 행이어야 합니다")
    mu = []
    for i, row in enumerate(mu_raw):
        if not isinstance(row, list) or len(row) != K:
            _fail(f"mu[{i}] 는 센서 수({K}) 열이어야 합니다")
        mu.append(tuple(_num(f"mu[{i}][{j}]", v) for j, v in enumerate(row)))
    sg = doc["sigma"]
    if not isinstance(sg, list) or len(sg) != K:
        _fail(f"sigma 는 센서 수({K}) 길이여야 합니다")
    sigma = tuple(_num(f"sigma[{j}]", v, positive=True) for j, v in enumerate(sg))

    h = doc["hmm"]
    if not isinstance(h, dict):
        _fail("hmm 은 객체여야 합니다")
    hm = [k for k in _HMM_KEYS if k not in h]
    if hm:
        _fail(f"hmm 필수 키 없음: {hm}")
    hx = sorted(set(h) - set(_HMM_KEYS))
    if hx:
        _fail(f"hmm 에 모르는 키: {hx}")
    thr = _num("hmm.threshold", h["threshold"], positive=True)
    if thr > 1.0:
        _fail("hmm.threshold 는 (0, 1] 입니다")
    ms = h["min_sensors"]
    if isinstance(ms, bool) or not isinstance(ms, int) or not (1 <= ms <= K):
        _fail(f"hmm.min_sensors 는 1..{K} 정수여야 합니다")
    hmm = HmmParams(tau_s=_num("hmm.tau_s", h["tau_s"], positive=True),
                    alpha=_num("hmm.alpha", h["alpha"], positive=True),
                    lookback_s=_num("hmm.lookback_s", h["lookback_s"], positive=True),
                    threshold=thr, horizon_s=_num("hmm.horizon_s", h["horizon_s"], positive=True), min_sensors=ms)
    if not isinstance(doc["basis"], dict):
        _fail("basis 는 객체여야 합니다")
    return Fpmap(fpmap_id=fpmap_id, room_id=room_id, layout_version=lv, data_status=doc["data_status"],
                 seats=tuple(seats), sensors=sensors, mu=tuple(mu), sigma=sigma, hmm=hmm, basis=dict(doc["basis"]),
                 sha256=sha, created_at=created)


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_fpmap(path: Path, expected_file_sha256: str | None = None) -> Fpmap:
    """맵 파일 로드·검증. 파일 없음·JSON 오류·형식·해시 불일치는 FpmapValidationError."""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise FpmapValidationError(f"맵 파일을 읽을 수 없음: {path.name} ({e.__class__.__name__})") from None
    if expected_file_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_file_sha256.lower():
        _fail(f"맵 파일 sha256 이 설정값과 다름: {path.name}")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise FpmapValidationError(f"맵 파일이 UTF-8 JSON 이 아님: {path.name}") from None
    return parse_fpmap(doc)


def finalize_doc(doc: dict) -> dict:
    """맵 문서에 `sha256` 을 채워 돌려준다(검증 포함). 보정 도구가 쓴다."""
    out = {k: v for k, v in doc.items() if k != "sha256"}
    out["sha256"] = canonical_sha256(out)
    parse_fpmap(out)
    return out


def dump_doc(doc: dict) -> str:
    """사람이 읽기 좋은 JSON 문자열(내용 해시는 정규 직렬화 기준이라 들여쓰기와 무관)."""
    return json.dumps(doc, ensure_ascii=False, indent=1, allow_nan=False) + "\n"
