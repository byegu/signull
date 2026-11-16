"""w10full(실험 플래그 켬) 의 B0 행·기본 열이 공통 파이프라인 창 캐시(data/windows/<split>)와 비트 단위로 같은지 확인."""
import sys

import numpy as np
import pandas as pd

from bledetect.config import load_config
from bledetect.windows import load_windowset

from .train_eval import BASE, WROOT


def main(split="lodo_2026-11-13"):
    cfg = load_config()
    ok = True
    for sub in ("train", "val", "test"):
        ws = load_windowset(cfg, split, sub)
        mine = pd.read_parquet(WROOT / "w10full" / split / f"{sub}.parquet")
        if sub == "train":
            mine = mine[mine["in_b0"]].reset_index(drop=True)
        same_keys = (np.array_equal(ws.meta["session_id"].astype(str).to_numpy(), mine["session_id"].astype(str).to_numpy())
                     and np.array_equal(ws.meta["src_key"].astype(str).to_numpy(), mine["src_key"].astype(str).to_numpy())
                     and np.array_equal(ws.meta["window_end"].to_numpy(), mine["window_end"].to_numpy()))
        try:
            pd.testing.assert_frame_equal(ws.tabular[BASE].reset_index(drop=True), mine[BASE].reset_index(drop=True))
            same_tab = True
        except AssertionError as e:
            same_tab, ok = False, False
            print(e)
        same_y = np.array_equal(ws.y["y_class"].to_numpy(), mine["y_class"].to_numpy())
        ok &= same_keys and same_y
        print(f"{split}/{sub}: rows {len(ws)} vs {len(mine)}, keys {same_keys}, tabular {same_tab}, y {same_y}")
    print("IDENTICAL" if ok else "DIFFERENT")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
