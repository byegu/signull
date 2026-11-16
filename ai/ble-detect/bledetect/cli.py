"""명령줄: python -m bledetect <cmd>. 각 명령은 해당 모듈을 늦게 불러온다(가벼운 시작)."""

from __future__ import annotations

import argparse
import sys


def _add_common(p):
    p.add_argument("--config", default=None, help="configs/base.yaml 위에 덮어쓸 YAML")
    p.add_argument("--data-dir", default=None, help="data 디렉터리(합성은 data_synth 등 따로)")
    p.add_argument("--runs-dir", default=None)


def _cfg(a):
    from .config import load_config
    ov = {"paths": {}}
    if getattr(a, "data_dir", None):
        ov["paths"]["data_dir"] = a.data_dir
    if getattr(a, "runs_dir", None):
        ov["paths"]["runs_dir"] = a.runs_dir
    return load_config(a.config, ov)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bledetect", description="BLE AI 안경 탐지 비교 파이프라인")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("ingest", help="원본 JSONL → 정규 관측 파케이 + labels")
    _add_common(p)
    p.add_argument("--sessions", nargs="*", help="실험 ID 목록(기본: 설정 ingest.sessions)")
    p.add_argument("--workers", type=int)
    p.add_argument("--raw-root", help="원본 루트(기본: 설정 paths.raw_root)")

    p = sub.add_parser("validate", help="스키마·누설 검사")
    _add_common(p)

    p = sub.add_parser("split", help="세션 단위 분할 + LODO/LOEO 폴드")
    _add_common(p)

    p = sub.add_parser("featurize", help="분할별 WindowSet 캐시 생성")
    _add_common(p)
    p.add_argument("--split", default="default")
    p.add_argument("--workers", type=int)

    p = sub.add_parser("train", help="모델 학습(학습 잠금)")
    _add_common(p)
    p.add_argument("--model", required=True)
    p.add_argument("--split", default="default")
    p.add_argument("--model-config", default=None)
    p.add_argument("--no-wait", action="store_true", help="잠금이 잡혀 있으면 기다리지 않고 실패")

    p = sub.add_parser("evaluate", help="공통 평가")
    _add_common(p)
    p.add_argument("--model", required=True)
    p.add_argument("--split", default="default")
    p.add_argument("--subset", default="test", choices=["val", "test"])
    p.add_argument("--run", default=None, help="runs/<model>/<run> (기본: latest)")

    p = sub.add_parser("compare", help="모델 비교표")
    _add_common(p)
    p.add_argument("--models", default="rule,lgbm,gru,tcn")
    p.add_argument("--split", default="default")
    p.add_argument("--subset", default="test")

    p = sub.add_parser("replay", help="원래 시간 순서 재생(모델 동시 실행)")
    _add_common(p)
    p.add_argument("--models", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--speed", type=float, default=0.0, help="배속(0 = 최대 속도)")
    p.add_argument("--split", default="default", help="특징기(featurizer) 를 가져올 분할")
    p.add_argument("--order", default="aligned", choices=["aligned", "host"])
    p.add_argument("--max-seconds", type=float, default=None, help="세션 앞부분 N 초만")

    p = sub.add_parser("live", help="실시간 JSONL 줄 소비(make live 와 같은 형식)")
    _add_common(p)
    p.add_argument("--models", required=True)
    p.add_argument("--source", required=True, help="udp:PORT | tcp:PORT | stdin")
    p.add_argument("--split", default="default")
    p.add_argument("--max-seconds", type=float, default=None)

    p = sub.add_parser("synth", help="합성 JSONL 생성(data_status=synthetic)")
    p.add_argument("--out", required=True, help="합성 원본 루트(<out>/<EXP>/live/*.jsonl)")
    p.add_argument("--sessions", type=int, default=6)
    p.add_argument("--seconds", type=int, default=300)
    p.add_argument("--seed", type=int, default=1)

    a = ap.parse_args(argv)
    if a.cmd == "synth":
        from .synth import write_synthetic
        paths = write_synthetic(a.out, n_sessions=a.sessions, seconds=a.seconds, seed=a.seed)
        print(f"합성 세션 {len(paths)}개 → {a.out} (data_status=synthetic)")
        return 0
    cfg = _cfg(a)
    if a.cmd == "ingest":
        from .adapter import run_ingest
        if a.raw_root:
            cfg["paths"]["raw_root"] = a.raw_root
        m = run_ingest(cfg, a.sessions, a.workers)
        n = len(m["sessions"])
        att = sum(1 for s in m["sessions"].values() if s["attributed"])
        print(f"세션 {n}개 변환(귀속 {att}), {m['elapsed_s']} s, data_status={m['data_status']}")
        return 0
    if a.cmd == "validate":
        from .validate import run_validate
        return run_validate(cfg)
    if a.cmd == "split":
        from .split import run_split
        run_split(cfg)
        return 0
    if a.cmd == "featurize":
        from .windows import run_featurize
        run_featurize(cfg, a.split, a.workers)
        return 0
    if a.cmd == "train":
        from .runner import run_train
        run_train(cfg, a.model, a.split, a.model_config, wait=not a.no_wait)
        return 0
    if a.cmd == "evaluate":
        from .runner import run_evaluate
        run_evaluate(cfg, a.model, a.split, a.subset, a.run)
        return 0
    if a.cmd == "compare":
        from .compare import run_compare
        run_compare(cfg, a.models.split(","), a.split, a.subset)
        return 0
    if a.cmd == "replay":
        from .stream import run_replay
        run_replay(cfg, a.models.split(","), a.session, a.speed, a.split, a.order, a.max_seconds)
        return 0
    if a.cmd == "live":
        from .stream import run_live
        run_live(cfg, a.models.split(","), a.source, a.split, a.max_seconds)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
