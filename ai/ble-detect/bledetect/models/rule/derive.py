"""TRAIN 분할에서 안경 광고 지문 집계를 다시 만든다(규칙 파일 provenance 재현용).

`.venv/bin/python -m bledetect.models.rule.derive [--split default]`
→ `runs/rule/derive/train_fingerprint.json`(gitignore). 토큰 값은 쓰지 않고 개수·값 분포만 남긴다.
TRAIN 세션만 읽는다(val/test 는 열지 않음).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from bledetect.config import load_config
from bledetect.schema import GLASSES, OTHER
from bledetect.split import load_split
from bledetect.windows import load_session_obs, load_windowset

FIELDS = ["pdu_type", "company_id", "service_uuids", "tx_power_dbm", "addr_kind", "adv_props", "adv_len", "ad_types",
          "flags", "mfg_len", "primary_phy", "secondary_phy"]
BARE = "ADV_IND|CID=0|SVC=0|TX=0"


def derive(cfg: dict, split: str = "default") -> dict:
    sp = load_split(cfg, split)
    lab = pd.read_parquet(Path(cfg["paths"]["data_dir"]) / "labels" / "src_labels.parquet")
    lab = lab[lab["label"].isin([GLASSES, OTHER])][["session_id", "src_key", "label"]]
    frames = []
    for s in sp["train"]:
        d = load_session_obs(cfg, s, columns=["session_id", "src_key", "receiver_id", "t_aligned_ms", "is_exact_dup",
                                              "detail", *FIELDS])
        frames.append(d[~d["is_exact_dup"]])
    d = pd.concat(frames, ignore_index=True).merge(lab, on=["session_id", "src_key"], how="inner")
    d["exp"] = d["session_id"].str.split("/").str[0]
    d["sig"] = (d["pdu_type"].astype(str).str.upper() + "|CID=" + d["company_id"].notna().astype(int).astype(str)
                + "|SVC=" + d["service_uuids"].notna().astype(int).astype(str)
                + "|TX=" + d["tx_power_dbm"].notna().astype(int).astype(str))
    g, o = d[d["label"] == GLASSES], d[d["label"] == OTHER]
    rep: dict = {"split": split, "subset": "train", "data_version": sp["data_version"],
                 "n_sessions": len(sp["train"]), "glasses_obs": int(len(g)), "other_obs": int(len(o)),
                 "glasses_tokens": int(g.groupby(["session_id", "src_key"]).ngroups),
                 "other_tokens": int(o.groupby(["session_id", "src_key"]).ngroups),
                 "glasses_obs_by_exp": g["exp"].value_counts().to_dict(), "fields": {}}
    for c in FIELDS:
        gg = g[g["detail"]] if c in ("addr_kind", "adv_props", "adv_len", "ad_types", "flags", "mfg_len",
                                      "primary_phy", "secondary_phy") else g
        rep["fields"][c] = {"glasses": gg[c].astype(str).value_counts(dropna=False).head(10).to_dict(),
                            "other_top": o[c].astype(str).value_counts(dropna=False).head(10).to_dict()}
    tok = d.assign(b=d["sig"] == BARE).groupby(["session_id", "src_key", "label"])["b"].agg(["mean", "size"])
    tok = tok.reset_index()
    ot = tok[tok["label"] == OTHER]
    rep["bare_signature"] = {"glasses_obs_frac": float((g["sig"] == BARE).mean()),
                             "other_tokens_all_bare": int((ot["mean"] == 1).sum()),
                             "other_tokens_any_bare": int((ot["mean"] > 0).sum()),
                             "other_obs_bare": int((o["sig"] == BARE).sum())}
    d = d.sort_values(["session_id", "src_key", "receiver_id", "t_aligned_ms"])
    gap = d.groupby(["session_id", "src_key", "receiver_id"])["t_aligned_ms"].diff()
    q = [0.01, 0.05, 0.25, 0.5, 0.75, 0.9]
    rep["rx_gap_ms_quantiles"] = {"glasses": gap[d["label"] == GLASSES].quantile(q).round(1).to_dict(),
                                  "other_bare": gap[(d["label"] == OTHER) & (d["sig"] == BARE)].quantile(q).round(1)
                                  .to_dict()}
    # 창 수준(TRAIN 표본 창, 공통 특징기 값)
    tr = load_windowset(cfg, split, "train")
    t, y = tr.tabular, tr.y_binary.astype(bool)
    bare = ((t["pdu_frac_ADV_IND"] == 1) & (t["company_id_present_frac"] == 0) & (t["service_uuid_present_frac"] == 0)
            & (t["tx_power_present_frac"] == 0)).to_numpy()
    has_gap = (t["obs_gap_missing"] == 0).to_numpy()
    gm = t["obs_gap_min_ms"].to_numpy()
    rep["windows"] = {
        "glasses": int(y.sum()), "other": int((~y).sum()), "glasses_bare": int((bare & y).sum()),
        "other_bare": int((bare & ~y).sum()), "glasses_gap_missing": int((y & ~has_gap).sum()),
        "glasses_gap_min_quantiles": pd.Series(gm[y & has_gap]).quantile([0.0, 0.01, 0.5, 1.0]).to_dict(),
        "glasses_gap_min_lt300": int((y & has_gap & (gm < 300)).sum()),
        "other_bare_gap_min_le300": int((~y & bare & has_gap & (gm <= 300)).sum()),
        "other_bare_gap_ge": {str(th): int((~y & bare & has_gap & (gm >= th)).sum()) for th in (500, 900, 980)},
        "glasses_n_obs_max_rx_quantiles": t.loc[y, "n_obs_max_rx"].quantile([0.01, 0.05, 0.1, 0.5]).to_dict(),
    }
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--split", default="default")
    a = ap.parse_args(argv)
    cfg = load_config()
    rep = derive(cfg, a.split)
    out = Path(cfg["paths"]["runs_dir"]) / "rule" / "derive" / "train_fingerprint.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=lambda x: x.item()
                              if isinstance(x, np.generic) else str(x)), encoding="utf-8")
    print(f"[derive] {out}")


if __name__ == "__main__":
    main()
