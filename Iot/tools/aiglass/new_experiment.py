"""새 실험 폴더 생성: templates/ → experiments/<EXP>/, data/raw/<EXP>/ (기존 파일은 덮어쓰지 않음)."""

from __future__ import annotations

import sys
from datetime import date

from .common import EXPERIMENT_ID_RE, EXPERIMENTS, rel, resolve

FILES = {
    "templates/experiment_plan.md": "experiments/{exp}/README.md",
    "templates/experiment_config.json": "experiments/{exp}/config.json",
    "templates/collection_log.md": "experiments/{exp}/collection_log.md",
    "templates/data_provenance.md": "data/raw/{exp}/PROVENANCE.md",
}


def create(exp_id: str) -> None:
    if not EXPERIMENT_ID_RE.match(exp_id):
        sys.exit(f"실험 ID 형식: EXP-<3~4자리 번호>[-<소문자-설명>] (예: EXP-001, EXP-0002-ble-baseline), 입력: {exp_id}")
    if (EXPERIMENTS / exp_id).exists():
        sys.exit(f"이미 존재합니다: {rel(EXPERIMENTS / exp_id)}/ — 덮어쓰지 않습니다.")
    today = date.today().isoformat()
    for src, dst in FILES.items():
        text = resolve(src).read_text(encoding="utf-8")
        text = text.replace("{{experiment_id}}", exp_id).replace("{{date}}", today)
        out = resolve(dst.format(exp=exp_id))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"생성: {rel(out)}")
    print(f"\n다음 단계: {rel(EXPERIMENTS / exp_id)}/README.md(계획서)와 config.json 을 채운 뒤 "
          f"'make validate EXP={exp_id}'")
