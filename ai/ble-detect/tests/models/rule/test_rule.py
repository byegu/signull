"""rule / rule_noname 탐지기 테스트(합성·작은 손 데이터). 실측 데이터 없이 돈다."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
import yaml

from bledetect.config import ROOT
from bledetect.interface import WindowBatch
from bledetect.models import create
from bledetect.models.rule.detector import Detector
from bledetect.models.rule.engine import (MISMATCH, MISSING, OK, ObsCounter, RuleError, cond_status, evaluate_rules,
                                          load_rules, parse_rules)
from bledetect.schema import ABSTAIN, GLASSES, OTHER

PROV = {"source": "train_split", "split": "default", "subset": "train", "counts": "테스트용"}


def _rule(rid="r", target=GLASSES, conds=None, prov=PROV, **kw):
    d = {"id": rid, "target_class": target, "weight": 1.0,
         "conditions": conds or [{"field": "pdu_type", "op": "in", "values": ["ADV_IND"], "agg": "all"}]}
    if prov is not None:
        d["provenance"] = prov
    d.update(kw)
    return d


def _det(rules, **cfg):
    doc = {"rules": rules}
    return Detector({"threshold": 1.0, **cfg}, rule_docs=[{"source": "test", "doc": doc}])


def _obs(n, pdu="ADV_IND", cid=None, svc=None, tx=None, name=None, detail=False, **extra):
    d = {"src_key": ["k"] * n, "t_aligned_ms": np.arange(1, n + 1) * 1000, "pdu_type": [pdu] * n,
         "company_id": [cid] * n, "service_uuids": [svc] * n, "tx_power_dbm": [tx] * n,
         "name_pattern_id": [name] * n, "detail": [detail] * n,
         "addr_kind": [None] * n, "ad_types": [None] * n, "flags": [None] * n, "adv_len": [np.nan] * n}
    for k, v in extra.items():
        d[k] = [v] * n
    return pd.DataFrame(d)


def _batch(obs_list, gap_min=1000.0, gap_missing=0, n_rx=5):
    n = len(obs_list)
    meta = pd.DataFrame({"session_id": ["S/1"] * n, "src_key": ["k"] * n, "window_start": [0] * n,
                         "window_end": [10000] * n, "n_obs": [len(o) for o in obs_list], "n_receivers": [1] * n})
    tab = pd.DataFrame({"obs_gap_min_ms": [gap_min] * n, "obs_gap_missing": [gap_missing] * n,
                        "n_obs_max_rx": [n_rx] * n})
    z = np.zeros((n, 10), np.float32)
    return WindowBatch(meta, tab, np.zeros((n, 10, 1), np.float32), z, z, z, ["f"], lambda i: obs_list[i])


# ---------------------------------------------------------------- 규칙 파일 검증

def test_company_id_only_rule_rejected():
    for target in (GLASSES, OTHER):
        with pytest.raises(RuleError, match="company_id"):
            parse_rules({"rules": [_rule(target=target, conds=[
                {"field": "company_id", "op": "in", "values": ["0x05D6"]}])]})
    # 비활성이어도 거부
    with pytest.raises(RuleError, match="company_id"):
        parse_rules({"rules": [_rule(enabled=False, conds=[{"field": "company_id", "op": "present"},
                                                           {"field": "company_id", "op": "in", "values": ["0x1"]}])]})
    # 다른 조건과 함께면 허용
    rs = parse_rules({"rules": [_rule(conds=[{"field": "company_id", "op": "absent", "agg": "all"},
                                             {"field": "pdu_type", "op": "in", "values": ["ADV_IND"]}])]})
    assert len(rs.rules) == 1


def test_provenance_required():
    with pytest.raises(RuleError, match="provenance"):
        parse_rules({"rules": [_rule(prov=None)]})
    with pytest.raises(RuleError, match="counts"):
        parse_rules({"rules": [_rule(prov={"source": "train_split", "split": "default", "subset": "train"})]})
    with pytest.raises(RuleError, match="TRAIN"):
        parse_rules({"rules": [_rule(prov={**PROV, "subset": "val"})]})
    with pytest.raises(RuleError, match="reference"):
        parse_rules({"rules": [_rule(prov={"source": "public_reference"})]})


def test_shipped_rule_file_loads_with_provenance():
    for unp in (True, False):
        rs = load_rules(["configs/rules/x01_ultra.yaml"], use_name_pattern=unp, root=ROOT)
        assert rs.rules and all(r.provenance.get("source") for r in rs.rules)
        assert any(r.target_class == OTHER for r in rs.rules)
        assert rs.uses_label_source is unp
        # 공개 참고값(HeyCyan UUID)은 비활성, 0x05D6 은 규칙이 아님
        assert "ref_heycyan_service_uuid" in {s["id"] for s in rs.skipped}
        assert not any("05D6" in c.key for r in rs.rules for c in r.conditions)
    doc = yaml.safe_load((ROOT / "configs/rules/x01_ultra.yaml").read_text(encoding="utf-8"))
    for r in doc["rules"]:
        if r["provenance"]["source"] == "train_split":
            assert r["provenance"]["subset"] == "train"


def test_unknown_field_and_bad_op_rejected():
    with pytest.raises(RuleError):
        parse_rules({"rules": [_rule(conds=[{"field": "src_key", "op": "in", "values": ["x"]}])]})
    with pytest.raises(RuleError):
        parse_rules({"rules": [_rule(conds=[{"field": "pdu_type", "op": "absent"}])]})  # null=모름 필드


# ---------------------------------------------------------------- 판정

def test_no_match_abstains_and_configurable():
    det = _det([_rule()])
    p = det.predict(_batch([_obs(3, pdu="ADV_NONCONN_IND")]))
    assert p[0].pred_class == ABSTAIN and p[0].abstained
    det2 = _det([_rule()], no_match="OTHER")
    assert det2.predict(_batch([_obs(3, pdu="ADV_NONCONN_IND")]))[0].pred_class == OTHER
    assert det.predict(_batch([_obs(3)]))[0].pred_class == GLASSES


def test_evidence_present():
    det = _det([_rule(), _rule("o", OTHER, [{"field": "tx_power_dbm", "op": "present", "agg": "any"}])])
    p = det.predict(_batch([_obs(4), _obs(4, tx=8.0)]))
    e0, e1 = json.loads(p[0].evidence), json.loads(p[1].evidence)
    assert e0["matched"] == ["r"] and e0["conds"]["pdu_type in(ADV_IND) all"] == "ok 4/4"
    assert e1["matched"] == ["r", "o"] and e1["conds"]["tx_power_dbm present any"] == "ok 4/4"
    assert p[0].score_type == "rule_match_strength" and p[0].raw_score > p[1].raw_score
    assert p[1].pred_class == OTHER  # 1.0 − 1.0 = 0 < 임계값


def test_missing_field_is_not_mismatch():
    conds = [{"field": "flags", "op": "in", "values": ["0x0A"], "agg": "all"}]
    det = _det([_rule(conds=conds)])
    # C3 자료(detail=False): DETAIL 필드는 모름 → missing
    c3 = _obs(3)
    c5_bad = _obs(3, detail=True, flags="0x1A")
    c5_ok = _obs(3, detail=True, flags="0x0A")
    no_col = _obs(3).drop(columns=["flags"])
    b = _batch([c3, c5_bad, c5_ok, no_col])
    counts = det._counter.count(b)
    c = det.rules.rules[0].conditions[0]
    st, _ = cond_status(c, counts, b.tabular, {})
    assert list(st) == [MISSING, MISMATCH, OK, MISSING]
    preds = det.predict(b)
    assert [x.pred_class for x in preds] == [ABSTAIN, ABSTAIN, GLASSES, ABSTAIN]
    ev = json.loads(preds[0].evidence)
    assert ev["rules_with_missing"] == ["r"] and ev["conds"]["flags in(0X0A) all"].startswith("missing")
    assert json.loads(preds[1].evidence)["conds"]["flags in(0X0A) all"] == "no 0/3"


def test_window_stat_missing_and_tunable():
    doc = {"tunables": {"lo": {"default": 900, "candidates": [500, 900], "provenance": PROV}},
           "rules": [_rule(conds=[{"field": "pdu_type", "op": "in", "values": ["ADV_IND"], "agg": "all"},
                                  {"field": "obs_gap_min_ms", "op": "range", "tune_min": "lo"}])]}
    det = Detector({"threshold": 1.0}, rule_docs=[{"source": "t", "doc": doc}])
    assert det.predict(_batch([_obs(3)], gap_min=950))[0].pred_class == GLASSES
    assert det.predict(_batch([_obs(3)], gap_min=600))[0].pred_class == ABSTAIN
    det.params = {"lo": 500}
    assert det.predict(_batch([_obs(3)], gap_min=600))[0].pred_class == GLASSES
    p = det.predict(_batch([_obs(1)], gap_min=np.nan, gap_missing=1))[0]
    assert p.pred_class == ABSTAIN and "missing" in json.loads(p.evidence)["conds"]["obs_gap_min_ms in[$lo,None]"]


def test_rule_noname_never_reads_name_pattern():
    noname, named = create("rule_noname"), create("rule")
    assert noname.uses_label_source is False and named.uses_label_source is True
    assert "name_pattern_id" not in noname._counter.cols
    obs = [_obs(5, name="x01"), _obs(5, pdu="ADV_NONCONN_IND", name="x01"), _obs(5, name=None)]
    pert = [o.assign(name_pattern_id="zz") for o in obs]
    dropped = [o.drop(columns=["name_pattern_id"]) for o in obs]

    def key(ps):
        return [(p.pred_class, p.raw_score, p.evidence) for p in ps]

    base = key(noname.predict(_batch(obs)))
    assert base == key(noname.predict(_batch(pert))) == key(noname.predict(_batch(dropped)))
    # 대조: 이름 패턴을 쓰는 rule 은 같은 교란에 반응한다
    assert key(named.predict(_batch(obs))) != key(named.predict(_batch(pert)))


# ---------------------------------------------------------------- 합성 파이프라인

def test_single_window_and_fast_path_equals_generic(synth_pipeline):
    from bledetect.windows import load_windowset
    cfg = synth_pipeline
    val = load_windowset(cfg, "default", "val")
    det = create("rule_noname")
    one = det.predict(val.as_batch().slice(0, 1))
    assert len(one) == 1 and one[0].evidence and one[0].window_end == int(val.meta["window_end"].iat[0])
    b = val.as_batch().slice(0, min(len(val), 200))
    fast, gen = det.predict(b), det.predict(b, force_generic=True)
    assert [(p.pred_class, p.raw_score, p.evidence) for p in fast] == [(p.pred_class, p.raw_score, p.evidence)
                                                                      for p in gen]
    counts = det._counter.count(b)
    assert (counts.n_obs == b.meta["n_obs"].to_numpy()).all()


def test_fit_reports_budget_seed_threshold(synth_pipeline, tmp_path):
    from bledetect.windows import load_windowset
    cfg = synth_pipeline
    tr, va = load_windowset(cfg, "default", "train"), load_windowset(cfg, "default", "val")
    det = create("rule_noname", {"evidence": False})
    rep = det.fit(tr, va, {"seed": 5}, tmp_path)
    assert rep["budget"]["n_candidates"] == 27 * 4 and rep["seed"] == 5
    assert rep["chosen_threshold"]["value"] in (0.5, 1.0, 1.5, 2.0)
    assert set(rep["params"]["tunables"]) == {"gap_min_lo", "gap_min_hi", "obs_min_rx"}
    det.save(tmp_path / "m")
    det2 = Detector.load(tmp_path / "m")
    assert det2.params == det.params and det2.threshold == det.threshold and det2.uses_label_source is False
    b = va.as_batch().slice(0, 50)
    assert [p.pred_class for p in det.predict(b)] == [p.pred_class for p in det2.predict(b)]
