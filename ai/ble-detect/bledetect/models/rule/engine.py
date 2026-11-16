"""광고 지문 규칙 엔진. 규칙은 외부 YAML(`configs/rules/*.yaml`)에 두고, 이 모듈은 읽기·검증·평가만 한다.

규칙 = 이름 붙은 조건들의 논리곱(AND) + `target_class` + `weight` + 필수 `provenance`(근거 자료).
조건은 두 종류다.

- 관측 조건(`obs`): 창 안의 원 관측(raw_obs) 한 줄마다 참/거짓/모름을 정하고, 창 안에서 모은다(`agg`: all|any|min_frac).
  "모름(unknown)" 관측은 분모에서 빠지며, 창 안에 아는 관측이 하나도 없으면 조건 상태는 `missing` 이다.
  missing 은 불일치(mismatch)와 구분해 근거(evidence)에 남기고, 조건은 만족하지 않은 것으로 본다.
- 창 통계 조건(`window`): 공통 특징기의 집계 특징(batch.tabular, 예 obs_gap_min_ms)을 범위로 검사한다.
  값이 NaN 이거나 짝 결측 표시(obs_gap_missing 등)가 1 이면 missing.

필드 결측의 뜻은 필드마다 다르다(FIELDS). company_id·service_uuids·tx_power_dbm·name_pattern_id 는 수신기가
늘 보고하는 항목이라 null = "광고에 그 항목이 없음"(아는 값)이고, DETAIL 필드(addr_kind, adv_len, ad_types …)는
ESP32-C5 수신기만 채우므로 `detail` 이 거짓인 줄의 null = "모름" 이다. 열 자체가 없으면 언제나 모름.

안전 규칙(읽을 때 강제):
- company_id 조건만으로 된 규칙은 대상 클래스와 상관없이 거부한다(제조사 ID 하나로 안경 판정 금지).
- provenance 가 없거나 source 별 필수 항목이 비면 거부한다.
- name_pattern_id(정답 근거 필드)를 쓰는 규칙은 `label_source` 규칙이며 `use_name_pattern=False` 이면 아예 싣지 않는다.
  엔진은 실린 규칙이 참조하는 열만 원 관측에서 꺼내므로, 이름 패턴을 쓰지 않는 설정은 그 열을 읽지 않는다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from bledetect.schema import GLASSES, OTHER

# ---------------------------------------------------------------- 필드 정의

#: 관측 필드 → 결측 의미. "absent": null 도 아는 값(항목 없음). "detail": detail 열이 참일 때만 앎(null=없음).
#: "unknown": null 이면 모름. "derived": 다른 열에서 만든 값.
OBS_FIELDS: dict[str, str] = {
    "pdu_type": "unknown",
    "company_id": "absent",
    "service_uuids": "absent",
    "tx_power_dbm": "absent",
    "name_pattern_id": "absent",
    "addr_kind": "detail",
    "adv_props": "detail",
    "adv_len": "detail",
    "ad_types": "detail",
    "flags": "detail",
    "mfg_len": "detail",
    "primary_phy": "detail",
    "secondary_phy": "detail",
    "adv_signature": "derived",
}
#: 정답 근거 필드(이 필드를 쓰는 규칙 = label_source 규칙, CIRCULAR).
LABEL_SOURCE_FIELDS = frozenset({"name_pattern_id"})
#: 파생 필드가 읽는 원 열.
DERIVED_INPUTS = {"adv_signature": ("pdu_type", "company_id", "service_uuids", "tx_power_dbm")}

#: 창 통계 필드(batch.tabular 열) → 짝 결측 표시 열(1 이면 missing).
WINDOW_FIELDS: dict[str, str | None] = {
    "obs_gap_min_ms": "obs_gap_missing", "obs_gap_max_ms": "obs_gap_missing",
    "obs_gap_mean_ms": "obs_gap_missing", "obs_gap_std_ms": "obs_gap_missing",
    "obs_gap_long_frac": "obs_gap_missing",
    "content_change_rate": "content_change_missing",
    "n_obs_max_rx": None, "n_obs_median_rx": None, "n_receivers_seen": None, "obs_rate_max_rx_hz": None,
    "window_span_ms": None, "time_since_last_obs_ms": None, "pdu_switch_count": None,
}

OBS_OPS = ("in", "not_in", "present", "absent", "range", "contains_any")
AGGS = ("all", "any", "min_frac")
PROVENANCE_SOURCES = {
    "train_split": ("split", "subset", "counts"),   # 학습 분할에서 센 값
    "public_reference": ("reference",),             # 공개 자료(출처 URL/문서 경로)
    "label_definition": ("note",),                  # 정답 정의 자체(순환)
}
CLASSES = (GLASSES, OTHER)


class RuleError(ValueError):
    """규칙 파일이 계약을 어김(읽기 거부)."""


def _norm(v) -> str:
    return str(v).strip().upper()


# ---------------------------------------------------------------- 조건·규칙

@dataclass(frozen=True)
class Condition:
    """조건 하나. kind='obs' 면 관측 조건, 'window' 면 창 통계 조건. tune 은 창 통계 범위의 조정 변수 이름."""
    kind: str
    field: str
    op: str
    values: tuple = ()
    lo: float | None = None
    hi: float | None = None
    agg: str = "any"
    min_frac: float = 1.0
    tune_lo: str | None = None
    tune_hi: str | None = None

    @property
    def key(self) -> str:
        """근거 JSON·캐시에 쓰는 결정적 이름(조정 변수는 이름으로만 남는다)."""
        if self.kind == "window":
            lo = self.tune_lo and f"${self.tune_lo}" or self.lo
            hi = self.tune_hi and f"${self.tune_hi}" or self.hi
            return f"{self.field} in[{lo},{hi}]"
        v = ",".join(map(str, self.values))
        rng = f"[{self.lo},{self.hi}]" if self.op == "range" else ""
        agg = f"frac>={self.min_frac}" if self.agg == "min_frac" else self.agg
        return f"{self.field} {self.op}{('(' + v + ')') if v else ''}{rng} {agg}"

    @property
    def obs_key(self) -> str:
        """관측 단위 판정의 이름(agg 와 무관) — 같은 판정은 한 번만 계산."""
        v = ",".join(map(str, self.values))
        return f"{self.field}|{self.op}|{v}|{self.lo}|{self.hi}"

    def bounds(self, params: dict) -> tuple[float | None, float | None]:
        lo = params.get(self.tune_lo, self.lo) if self.tune_lo else self.lo
        hi = params.get(self.tune_hi, self.hi) if self.tune_hi else self.hi
        return lo, hi


@dataclass
class Rule:
    id: str
    target_class: str
    weight: float
    conditions: list[Condition]
    provenance: dict
    description: str = ""
    enabled: bool = True

    @property
    def label_source(self) -> bool:
        return any(c.field in LABEL_SOURCE_FIELDS for c in self.conditions)


@dataclass
class RuleSet:
    rules: list[Rule]
    tunables: dict = field(default_factory=dict)       # 이름 → {default, candidates, provenance}
    references: list = field(default_factory=list)      # 규칙이 아닌 참고 항목(문서용)
    sources: list = field(default_factory=list)
    skipped: list = field(default_factory=list)         # 비활성·이름 패턴 제외 규칙 id

    @property
    def obs_conditions(self) -> dict[str, Condition]:
        out: dict[str, Condition] = {}
        for r in self.rules:
            for c in r.conditions:
                if c.kind == "obs":
                    out.setdefault(c.obs_key, c)
        return out

    @property
    def obs_columns(self) -> list[str]:
        """실린 규칙이 실제로 읽는 원 관측 열(이 밖의 열은 읽지 않는다)."""
        cols = set()
        for c in self.obs_conditions.values():
            cols.update(DERIVED_INPUTS.get(c.field, (c.field,)))
            if OBS_FIELDS[c.field] == "detail":
                cols.add("detail")
        return sorted(cols)

    @property
    def uses_label_source(self) -> bool:
        return any(r.label_source for r in self.rules)

    def default_params(self) -> dict:
        return {k: v.get("default") for k, v in self.tunables.items()}


def _parse_condition(rid: str, d: dict, tunables: dict) -> Condition:
    if not isinstance(d, dict) or "field" not in d:
        raise RuleError(f"{rid}: 조건에 field 가 없습니다: {d!r}")
    f = d["field"]
    if f in WINDOW_FIELDS:
        if d.get("op", "range") != "range":
            raise RuleError(f"{rid}: 창 통계 조건({f})은 op=range 만 허용")
        tl, th = d.get("tune_min"), d.get("tune_max")
        for t in (tl, th):
            if t is not None and t not in tunables:
                raise RuleError(f"{rid}: 정의되지 않은 조정 변수 {t}")
        lo, hi = d.get("min"), d.get("max")
        if lo is None and hi is None and tl is None and th is None:
            raise RuleError(f"{rid}: {f} 범위가 비었습니다")
        return Condition("window", f, "range", (), None if lo is None else float(lo),
                         None if hi is None else float(hi), "all", 1.0, tl, th)
    if f not in OBS_FIELDS:
        raise RuleError(f"{rid}: 모르는 필드 {f} (허용: {sorted(OBS_FIELDS) + sorted(WINDOW_FIELDS)})")
    op = d.get("op")
    if op not in OBS_OPS:
        raise RuleError(f"{rid}: {f} 의 op={op!r} 는 허용되지 않음 {OBS_OPS}")
    vals = tuple(_norm(v) for v in (d.get("values") or ()))
    if op in ("in", "not_in", "contains_any") and not vals:
        raise RuleError(f"{rid}: {f} {op} 에 values 가 필요합니다")
    if op in ("present", "absent") and OBS_FIELDS[f] not in ("absent", "detail"):
        raise RuleError(f"{rid}: {f} 는 null 이 '모름'이라 present/absent 를 쓸 수 없습니다")
    lo = hi = None
    if op == "range":
        lo, hi = d.get("min"), d.get("max")
        if lo is None and hi is None:
            raise RuleError(f"{rid}: {f} range 에 min/max 가 필요합니다")
        lo = None if lo is None else float(lo)
        hi = None if hi is None else float(hi)
    agg = d.get("agg", "any")
    if agg not in AGGS:
        raise RuleError(f"{rid}: agg={agg!r} 허용되지 않음 {AGGS}")
    mf = float(d.get("min_frac", 1.0))
    if agg == "min_frac" and not (0 < mf <= 1):
        raise RuleError(f"{rid}: min_frac 는 (0,1]")
    return Condition("obs", f, op, vals, lo, hi, agg, mf)


def _check_provenance(rid: str, p) -> dict:
    if not isinstance(p, dict) or not p:
        raise RuleError(f"{rid}: provenance(근거)가 없습니다 — 규칙마다 필수")
    src = p.get("source")
    if src not in PROVENANCE_SOURCES:
        raise RuleError(f"{rid}: provenance.source 는 {sorted(PROVENANCE_SOURCES)} 중 하나")
    for k in PROVENANCE_SOURCES[src]:
        if not p.get(k):
            raise RuleError(f"{rid}: provenance.{k} 가 비었습니다(source={src})")
    if src == "train_split" and p.get("subset") != "train":
        raise RuleError(f"{rid}: 데이터 근거 규칙은 TRAIN 분할에서만 유도한다(subset=train)")
    return dict(p)


def parse_rules(doc: dict, use_name_pattern: bool = True, source: str = "<dict>") -> RuleSet:
    """YAML 문서(dict) → RuleSet. 계약 위반이면 RuleError. 비활성 규칙도 검증한다."""
    if not isinstance(doc, dict) or not isinstance(doc.get("rules"), list):
        raise RuleError(f"{source}: 최상위 'rules' 목록이 필요합니다")
    tunables = doc.get("tunables") or {}
    for k, v in tunables.items():
        if not isinstance(v, dict) or "candidates" not in v or "default" not in v:
            raise RuleError(f"{source}: 조정 변수 {k} 에 default·candidates 필요")
        _check_provenance(f"tunable {k}", v.get("provenance"))
    rules, skipped, seen = [], [], set()
    for d in doc["rules"]:
        rid = d.get("id")
        if not rid or rid in seen:
            raise RuleError(f"{source}: 규칙 id 가 없거나 중복: {rid!r}")
        seen.add(rid)
        tc = d.get("target_class")
        if tc not in CLASSES:
            raise RuleError(f"{rid}: target_class 는 {CLASSES} 중 하나")
        w = d.get("weight")
        if not isinstance(w, (int, float)) or w <= 0:
            raise RuleError(f"{rid}: weight 는 양수")
        conds = d.get("conditions")
        if not isinstance(conds, list) or not conds:
            raise RuleError(f"{rid}: conditions 가 비었습니다")
        cs = [_parse_condition(rid, c, tunables) for c in conds]
        if all(c.field == "company_id" for c in cs):
            raise RuleError(f"{rid}: company_id 조건만으로 된 규칙은 금지(제조사 ID 하나로 판정하지 않는다)")
        r = Rule(rid, tc, float(w), cs, _check_provenance(rid, d.get("provenance")), str(d.get("description", "")),
                 bool(d.get("enabled", True)))
        if not r.enabled:
            skipped.append({"id": rid, "why": "disabled"})
        elif r.label_source and not use_name_pattern:
            skipped.append({"id": rid, "why": "use_name_pattern=false"})
        else:
            rules.append(r)
    return RuleSet(rules, tunables, list(doc.get("references") or []), [source], skipped)


def load_rules(paths: list[str | Path], use_name_pattern: bool = True, root: Path | None = None) -> RuleSet:
    """규칙 파일 여러 개를 읽어 하나의 RuleSet 으로(규칙 id 는 전체에서 유일해야 함)."""
    out = RuleSet([], {}, [], [], [])
    for p in paths:
        pp = Path(p)
        if not pp.is_absolute() and root is not None:
            pp = root / pp
        doc = yaml.safe_load(pp.read_text(encoding="utf-8"))
        rs = parse_rules(doc, use_name_pattern, str(p))
        clash = {r.id for r in out.rules} & {r.id for r in rs.rules}
        if clash or set(out.tunables) & set(rs.tunables):
            raise RuleError(f"{p}: 규칙/조정 변수 이름 중복 {sorted(clash)}")
        out.rules += rs.rules
        out.tunables.update(rs.tunables)
        out.references += rs.references
        out.sources += rs.sources
        out.skipped += rs.skipped
    return out


# ---------------------------------------------------------------- 관측 단위 판정

def _signature(df: pd.DataFrame) -> pd.Series:
    """광고 내용 서명: pdu|cid 유무|서비스 UUID 유무|tx_power 유무 (값 자체는 넣지 않는다)."""
    def pres(c):
        return np.where(df[c].notna().to_numpy(), "1", "0")
    s = (df["pdu_type"].astype(str).str.upper().to_numpy().astype(object) + "|CID=" + pres("company_id") + "|SVC="
         + pres("service_uuids") + "|TX=" + pres("tx_power_dbm"))
    return pd.Series(s, index=df.index)


def obs_truth(df: pd.DataFrame, c: Condition) -> tuple[np.ndarray, np.ndarray]:
    """관측 줄마다 (만족, 앎) 불리언 배열. 모르는 줄은 만족=False, 앎=False."""
    n = len(df)
    kind = OBS_FIELDS[c.field]
    need = DERIVED_INPUTS.get(c.field, (c.field,))
    if any(col not in df.columns for col in need) or (kind == "detail" and "detail" not in df.columns):
        return np.zeros(n, bool), np.zeros(n, bool)
    if c.field == "adv_signature":
        col = _signature(df)
        known = df["pdu_type"].notna().to_numpy()
    else:
        col = df[c.field]
        if kind == "absent":
            known = np.ones(n, bool)
        elif kind == "detail":
            known = df["detail"].fillna(False).to_numpy(dtype=bool)
        else:
            known = col.notna().to_numpy()
    notna = col.notna().to_numpy()
    if c.op == "present":
        sat = notna
    elif c.op == "absent":
        sat = ~notna
    elif c.op == "range":
        v = pd.to_numeric(col, errors="coerce").to_numpy(dtype=float)
        sat = notna & ~np.isnan(v)
        if c.lo is not None:
            sat &= v >= c.lo
        if c.hi is not None:
            sat &= v <= c.hi
    else:
        s = col.astype(str).str.strip().str.upper()
        if c.op == "contains_any":
            vals = set(c.values)
            sat = notna & s.map(lambda x: bool(vals.intersection(x.split(";")))).to_numpy(dtype=bool)
        else:
            isin = notna & s.isin(c.values).to_numpy()
            sat = isin if c.op == "in" else ~isin
    return sat & known, known


# ---------------------------------------------------------------- 창 단위 집계

@dataclass
class ObsCounts:
    """창마다 관측 조건별 (만족 수, 아는 수)와 관측 수."""
    n_obs: np.ndarray
    sat: dict[str, np.ndarray]
    known: dict[str, np.ndarray]


def _prep_session(df: pd.DataFrame, conds: dict[str, Condition], cols: list[str]) -> dict:
    """세션 관측을 (토큰, 시각) 정렬 + 조건별 누적합으로 준비(빠른 경로)."""
    keep = [c for c in cols if c in df.columns]
    d = df[["src_key", "t_aligned_ms", *keep]]
    order = np.lexsort((d["t_aligned_ms"].to_numpy(), d["src_key"].astype(str).to_numpy()))
    d = d.iloc[order].reset_index(drop=True)
    src = pd.Categorical(d["src_key"].astype(str))
    code = src.codes.astype(np.int64)
    comp = (code << 41) + (d["t_aligned_ms"].to_numpy(dtype=np.int64) + (1 << 40))
    cs_sat, cs_known = {}, {}
    for k, c in conds.items():
        s, kn = obs_truth(d, c)
        cs_sat[k] = np.concatenate([[0], np.cumsum(s, dtype=np.int64)])
        cs_known[k] = np.concatenate([[0], np.cumsum(kn, dtype=np.int64)])
    return {"cats": {v: i for i, v in enumerate(src.categories)}, "comp": comp, "sat": cs_sat, "known": cs_known}


class ObsCounter:
    """WindowBatch → ObsCounts. 오프라인 창 집합(세션 파케이 접근자)이면 세션별 누적합 빠른 경로,
    그 밖(replay/live, 창 하나)은 batch.raw_obs(i) 를 하나씩 읽는 일반 경로. 두 경로 결과는 같아야 한다(테스트)."""

    def __init__(self, ruleset: RuleSet, cache_sessions: int = 2):
        self.conds = ruleset.obs_conditions
        self.cols = ruleset.obs_columns
        self.cache: dict = {}
        self.cache_sessions = cache_sessions

    def count(self, batch, force_generic: bool = False) -> ObsCounts:
        # 공개 API(WindowBatch.session_obs) 사용 — 통합 단계(2026-11-14)에서 사적 속성 접근을 대체
        fast = (not force_generic) and getattr(batch, "has_session_obs", False)
        return self._fast(batch) if fast else self._generic(batch)

    def _empty(self, n):
        return ObsCounts(np.zeros(n, np.int64), {k: np.zeros(n, np.int64) for k in self.conds},
                         {k: np.zeros(n, np.int64) for k in self.conds})

    def _generic(self, batch) -> ObsCounts:
        n = len(batch)
        out = self._empty(n)
        for i in range(n):
            df = batch.raw_obs(i)
            df = df[[c for c in self.cols if c in df.columns]]  # 실린 규칙이 참조하는 열만
            out.n_obs[i] = len(df)
            for k, c in self.conds.items():
                s, kn = obs_truth(df, c)
                out.sat[k][i] = int(s.sum())
                out.known[k][i] = int(kn.sum())
        return out

    def _session(self, batch, sid: str) -> dict:
        tok = batch.session_obs_token
        key = (id(tok), sid)
        hit = self.cache.get(key)
        if hit is None or hit[0] is not tok:   # 토큰 객체를 함께 보관해 id 재사용 오인 방지
            hit = (tok, _prep_session(batch.session_obs(sid), self.conds, self.cols))
            self.cache[key] = hit
            while len(self.cache) > self.cache_sessions:
                self.cache.pop(next(iter(self.cache)))
        return hit[1]

    def _fast(self, batch) -> ObsCounts:
        n = len(batch)
        out = self._empty(n)
        m = batch.meta
        sids = m["session_id"].astype(str).to_numpy()
        for sid in pd.unique(sids):
            idx = np.flatnonzero(sids == sid)
            p = self._session(batch, sid)
            codes = m["src_key"].astype(str).iloc[idx].map(p["cats"]).to_numpy()
            ok = ~pd.isna(codes)
            ii, cc = idx[ok], codes[ok].astype(np.int64)
            base = (cc << 41) + (1 << 40)
            a = np.searchsorted(p["comp"], base + m["window_start"].to_numpy(np.int64)[ii], side="right")
            b = np.searchsorted(p["comp"], base + m["window_end"].to_numpy(np.int64)[ii], side="right")
            out.n_obs[ii] = b - a
            for k in self.conds:
                out.sat[k][ii] = p["sat"][k][b] - p["sat"][k][a]
                out.known[k][ii] = p["known"][k][b] - p["known"][k][a]
        return out


# ---------------------------------------------------------------- 규칙 평가

OK, MISMATCH, MISSING = 1, 0, -1


def cond_status(c: Condition, counts: ObsCounts, tab: pd.DataFrame, params: dict) -> tuple[np.ndarray, np.ndarray | None]:
    """조건 상태 배열(1=만족, 0=불일치, -1=missing)과 창 통계 값(관측 조건이면 None)."""
    n = len(counts.n_obs)
    if c.kind == "window":
        if c.field not in tab.columns:
            return np.full(n, MISSING, np.int8), np.full(n, np.nan)
        v = pd.to_numeric(tab[c.field], errors="coerce").to_numpy(dtype=float)
        miss = np.isnan(v)
        flag = WINDOW_FIELDS.get(c.field)
        if flag and flag in tab.columns:
            miss |= pd.to_numeric(tab[flag], errors="coerce").fillna(0).to_numpy() >= 1
        lo, hi = c.bounds(params)
        ok = ~miss
        with np.errstate(invalid="ignore"):
            if lo is not None:
                ok &= v >= lo
            if hi is not None:
                ok &= v <= hi
        st = np.where(miss, MISSING, np.where(ok, OK, MISMATCH)).astype(np.int8)
        return st, v
    s, k = counts.sat[c.obs_key], counts.known[c.obs_key]
    if c.agg == "all":
        ok = s == k
    elif c.agg == "any":
        ok = s >= 1
    else:
        with np.errstate(invalid="ignore", divide="ignore"):
            ok = s >= c.min_frac * k
    st = np.where(k == 0, MISSING, np.where(ok & (k > 0), OK, MISMATCH)).astype(np.int8)
    return st, None


@dataclass
class RuleOutput:
    g: np.ndarray            # 맞은 GLASSES 규칙 가중치 합
    o: np.ndarray            # 맞은 OTHER 규칙 가중치 합
    matched: np.ndarray      # [N, R] bool
    status: dict             # 조건 key → 상태 배열
    values: dict             # 창 통계 조건 key → 값 배열

    @property
    def score(self) -> np.ndarray:
        """rule_match_strength = g − o (확률 아님). 안경일수록 큼."""
        return self.g - self.o


def evaluate_rules(rs: RuleSet, counts: ObsCounts, tab: pd.DataFrame, params: dict,
                   status_cache: dict | None = None) -> RuleOutput:
    n = len(counts.n_obs)
    g = np.zeros(n)
    o = np.zeros(n)
    matched = np.zeros((n, len(rs.rules)), bool)
    status, values = {}, {}
    for j, r in enumerate(rs.rules):
        m = np.ones(n, bool)
        for c in r.conditions:
            ck = c.key + (f"@{c.bounds(params)}" if c.kind == "window" else "")
            if status_cache is not None and ck in status_cache:
                st, v = status_cache[ck]
            else:
                st, v = cond_status(c, counts, tab, params)
                if status_cache is not None:
                    status_cache[ck] = (st, v)
            status[c.key] = st
            if v is not None:
                values[c.key] = v
            m &= st == OK
        matched[:, j] = m
        if r.target_class == GLASSES:
            g += m * r.weight
        else:
            o += m * r.weight
    return RuleOutput(g, o, matched, status, values)


def decide(out: RuleOutput, threshold: float, no_match: str = "ABSTAIN", below_threshold: str = "ABSTAIN"):
    """(점수, 기권 마스크, 예측 클래스 문자열 배열).

    - 맞은 규칙 없음 → no_match(기본 ABSTAIN; 'OTHER' 가능).
    - OTHER 규칙 없이 GLASSES 근거가 임계값 미만 → below_threshold(기본 ABSTAIN; 'OTHER' 가능).
    - 그 밖: score ≥ threshold → GLASSES, 아니면 OTHER.
    """
    score = out.score
    none = ~out.matched.any(axis=1)
    weak = (out.o == 0) & (out.g > 0) & (score < threshold)
    abst = np.zeros(len(score), bool)
    if no_match == "ABSTAIN":
        abst |= none
    if below_threshold == "ABSTAIN":
        abst |= weak
    pred = np.where(abst, "ABSTAIN", np.where(score >= threshold, GLASSES, OTHER))
    pred = np.where(none & ~abst, OTHER, pred)
    return score, abst, pred


def evidence_json(rs: RuleSet, counts: ObsCounts, out: RuleOutput, i: int) -> str:
    """창 i 의 근거: 맞은 규칙, 조건별 상태와 개수(만족/아는 수), missing 조건이 있는 규칙."""
    conds = {}
    for r in rs.rules:
        for c in r.conditions:
            if c.key in conds:
                continue
            st = int(out.status[c.key][i])
            tag = "ok" if st == OK else ("missing" if st == MISSING else "no")
            if c.kind == "window":
                v = out.values[c.key][i]
                conds[c.key] = f"{tag} {'' if np.isnan(v) else round(float(v), 1)}".strip()
            else:
                conds[c.key] = f"{tag} {int(counts.sat[c.obs_key][i])}/{int(counts.known[c.obs_key][i])}"
    miss = [r.id for r in rs.rules if any(out.status[c.key][i] == MISSING for c in r.conditions)]
    return json.dumps({"matched": [r.id for j, r in enumerate(rs.rules) if out.matched[i, j]],
                       "g": round(float(out.g[i]), 4), "o": round(float(out.o[i]), 4),
                       "n_obs": int(counts.n_obs[i]), "rules_with_missing": miss, "conds": conds},
                      ensure_ascii=False, separators=(",", ":"))


def describe_rules(rs: RuleSet) -> list[dict]:
    """보고용 규칙 요약(토큰 값 없음)."""
    return [{"id": r.id, "target_class": r.target_class, "weight": r.weight, "label_source": r.label_source,
             "conditions": [c.key for c in r.conditions], "provenance_source": r.provenance.get("source")}
            for r in rs.rules]
