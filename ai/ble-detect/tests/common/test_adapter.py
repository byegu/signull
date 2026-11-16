import pandas as pd

from bledetect.adapter import SessionContext, ingest_file, resolve_name_pattern
from bledetect.schema import ALWAYS_NULL, GLASSES, OBS_SCHEMA, OTHER
import pyarrow.parquet as pq

from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_resolve_name_pattern():
    assert resolve_name_pattern("P2", ["heycyan", "x01"]) == "x01"
    assert resolve_name_pattern("", ["x01"]) is None
    assert resolve_name_pattern("P9", ["x01"]) == "?P9"


def test_ingest_tiny_fixture(tmp_path):
    out = tmp_path / "obs.parquet"
    r = ingest_file(str(FIXTURES / "tiny_session.jsonl"), str(out), "FIX-001/tiny", "x01", 2, {}, {}, 20)
    assert pq.ParquetFile(out).schema_arrow.equals(OBS_SCHEMA, check_metadata=False)
    df = pd.read_parquet(out)
    assert r["n_obs"] == 4 and len(df) == 4          # wifi 줄 제외, 정확한 반복 1건은 남기되 표시
    assert r["n_nonble_obs"] == 1 and r["n_bad_lines"] == 1
    assert int(df["is_exact_dup"].sum()) == 1 and r["n_exact_dup"] == 1
    for c in ALWAYS_NULL:
        assert df[c].isna().all()
    assert set(df["name_pattern_id"].dropna()) == {"x01"}
    # 시계: R1 은 sync(min d = -995000) → t_aligned 1000, 지연 500; R2 는 sync 없음 → obs_envelope
    r1 = df[(df.receiver_id == "FIX-R1") & (df.src_key == "00000000aaaa0001")].iloc[0]
    assert r1["clock_source"] == "sync" and r1["t_aligned_ms"] == 1000 and r1["uplink_delay_ms"] == 500
    r2 = df[df.receiver_id == "FIX-R2"].iloc[0]
    assert r2["clock_source"] == "obs_envelope" and r2["t_aligned_ms"] == 1700
    lab = {x["src_key"]: x["label"] for x in r["labels"]}
    assert lab["00000000aaaa0001"] == GLASSES and lab["00000000bbbb0002"] == OTHER
    assert r["attributed"]
    hb = {h["receiver_id"]: h for h in r["heartbeat"]}
    assert hb["FIX-R1"]["d_n_drop"] == 2
    kinds = {i["kind"] for i in r["intervals"]}
    assert {"marker_device_state", "trial"} <= kinds
    off = [i for i in r["intervals"] if i["kind"] == "marker_device_state" and i["state"] == "off"][0]
    assert off["glasses_powered"] is False
    assert all(i["indoor_outdoor"] is None for i in r["intervals"])


def test_unattributed_session_is_unlabeled(tmp_path):
    src = (FIXTURES / "tiny_session.jsonl").read_text().replace('"P2"', '""')
    p = tmp_path / "noattr.jsonl"
    p.write_text(src)
    r = ingest_file(str(p), str(tmp_path / "o.parquet"), "FIX-001/noattr", "x01", 100, {}, {}, 20)
    assert not r["attributed"]
    assert {x["label"] for x in r["labels"]} == {"UNLABELED"}


def test_session_context_never_stores_raw_name():
    ctx = SessionContext("E/s", {"watch": {"name_patterns": ["x01"]}, "t_host_ms": 0})
    row = ctx.obs_row({"src": "node", "t_host_ms": 1, "msg": {"type": "obs", "observer_id": "R", "t_dev_ms": 1,
                                                               "device_token": "00000000aaaa0009", "ble_name_pattern": "P1"}})
    assert row["local_name"] is None and row["adv_raw_hex"] is None and row["name_pattern_id"] == "x01"
