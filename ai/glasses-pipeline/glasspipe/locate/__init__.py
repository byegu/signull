"""glasspipe.locate — 위치 맵(fpmap-1)과 HMM 자리 추정기(소유: I3, docs/glasses-pipeline/00-decisions.md).

- `HmmLocator.load(fpmap_path, room, expected_sha256=…, config=LocatorConfig(…))` → 계약 `Locator`.
- `load_fpmap`/`parse_fpmap` → `Fpmap`(형식·해시 오류는 `FpmapValidationError`).
- `seat_posterior`/`fit_hmm` → 원 구현(aiglass hmm_probs·hmm_fit)과 수치 등가인 필터·학습.
"""
from .fpmap import (DATA_STATUSES, FPMAP_SCHEMA, Fpmap, HmmParams, canonical_sha256, dump_doc, file_sha256,
                    finalize_doc, load_fpmap, parse_fpmap)
from .hmm import fit_hmm, seat_posterior
from .locator import HmmLocator, LocatorConfig

__all__ = ["DATA_STATUSES", "FPMAP_SCHEMA", "Fpmap", "HmmParams", "HmmLocator", "LocatorConfig", "canonical_sha256",
           "dump_doc", "file_sha256", "finalize_doc", "fit_hmm", "load_fpmap", "parse_fpmap", "seat_posterior"]
