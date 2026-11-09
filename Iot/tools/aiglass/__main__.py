"""명령줄 진입점: PYTHONPATH=tools python3 -m aiglass <명령> [옵션]  (보통은 make 로 실행)"""

from __future__ import annotations

import argparse
import importlib.util
import sys

from . import (anonymize, datasets, evaluate, example_data, live, live_onset, live_dsum, live_summary, live_traffic,
               locate, new_experiment, plot,
               preprocess, report)
from .common import ROOT, ConfigError, load_config, resolve
from .datasets import DataError, require_experiment
from .schema import Report, validate_config, validate_inputs

MIN_PYTHON = (3, 10)
DEFAULT_EXP = "EXP-0000-example"


def cmd_check(args) -> int:
    ok = True
    v = sys.version_info
    print(f"Python {v.major}.{v.minor}.{v.micro} (필요: {MIN_PYTHON[0]}.{MIN_PYTHON[1]} 이상)",
          "✓" if v >= MIN_PYTHON else "✗")
    ok &= v >= MIN_PYTHON
    print("필수 외부 패키지: 없음 (표준 라이브러리만 사용)")
    for mod in ("matplotlib", "pandas"):
        state = "설치됨(사용 안 함)" if importlib.util.find_spec(mod) else "없음(필요 없음)"
        print(f"  선택 패키지 {mod}: {state}")
    for d in ("knowledge", "devices", "experiments", "data/raw", "data/processed", "tools", "results", "reports", "templates"):
        if d in ("data/raw", "data/processed", "results", "reports"):  # 산출물 폴더는 없으면 만든다(팀 저장소에서는 git 제외)
            resolve(d).mkdir(parents=True, exist_ok=True)
        exists = resolve(d).is_dir()
        ok &= exists
        print(f"  {d + '/':<18}", "✓" if exists else "✗ 없음")
    print(f"실험 설정 {len(datasets.experiments())}개: {', '.join(datasets.experiments()) or '(없음)'}")
    hw_tools()
    return 0 if ok else 1


def hw_tools() -> None:
    """보드 작업에 필요한 도구(없어도 분석은 됨 → 실패로 치지 않음)."""
    import os
    import shutil
    import subprocess
    from pathlib import Path
    print("보드·수집 도구 (분석만 하면 필요 없음):")
    idf = Path(os.environ.get("IDF_PATH") or Path.home() / "esp" / "esp-idf")
    ver = (idf / "version.txt").read_text().strip() if (idf / "version.txt").exists() else ("있음" if (idf / "export.sh").exists() else "")
    print(f"  ESP-IDF        {ver + ' ✓' if ver else '✗ 없음 → make setup-idf'}" + (" (실험실 기준 v5.5.6)" if ver and ver != "v5.5.6" else ""))
    print(f"  gcc            {'✓' if shutil.which('gcc') else '✗ 없음(펌웨어 C 테스트 건너뜀)'}")
    usbipd = Path("/mnt/c/Program Files/usbipd-win/usbipd.exe")
    print(f"  usbipd-win     {'✓' if usbipd.exists() else '✗ 없음 → Windows 에서 winget install usbipd'}")
    ps = shutil.which("powershell.exe")
    print(f"  PowerShell     {'✓' if ps else '✗ 없음(WSL 아님?) — make hotspot·net-relay 불가'}")
    if ps:
        try:
            r = subprocess.run([ps, "-NoProfile", "-Command", "py --version"], capture_output=True, text=True, timeout=20)
            pv = (r.stdout or r.stderr).strip()
            print(f"  Windows Python {pv + ' ✓' if r.returncode == 0 and pv.startswith('Python') else '✗ 없음 → make net-relay 에 필요(python.org 설치, py 런처)'}")
        except (OSError, subprocess.TimeoutExpired):
            print("  Windows Python ? 확인 실패")
    keys = Path.home() / ".config" / "aiglass" / "keys"
    n = len(list(keys.glob("*.key"))) if keys.exists() else 0
    print(f"  실험 키        {n}개 ({keys}) — 없으면 처음 쓸 때 만들어짐, 같은 실험을 여러 노트북에서 하면 직접 옮김")


def load(args) -> dict:
    if args.config:
        return load_config(args.config)
    return require_experiment(args.exp)


def cmd_validate(args) -> int:
    cfg = load(args)
    rep = Report()
    validate_config(cfg, rep)
    if rep.ok:
        validate_inputs(cfg, rep, args.observations, args.trials)
    rep.print(f"검증 {cfg.get('experiment_id')}")
    return 0 if rep.ok else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="aiglass", description="AI 안경 무선 신호 탐지·식별 실험 도구")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def exp_args(p, config=True):
        p.add_argument("--exp", default=DEFAULT_EXP, help=f"실험 ID (기본 {DEFAULT_EXP})")
        if config:
            p.add_argument("--config", help="설정 파일 (기본: experiments/<EXP>/config.json)")
        return p

    sub.add_parser("check", help="환경·의존성·폴더 확인")
    sub.add_parser("data-list", help="실험별 원본·전처리·부분집합·결과 목록")
    p = sub.add_parser("data-schema", help="스키마, 필터 필드·연산자")
    p.add_argument("--exp", help="지정하면 해당 실험의 필터 가능 필드와 값 범위도 출력")
    for name in ("validate", "preprocess"):
        p = exp_args(sub.add_parser(name))
        p.add_argument("--observations", help="원본 관측 CSV (설정의 inputs.observations 대신)")
        p.add_argument("--trials", help="시행 CSV (설정의 inputs.trials 대신)")
    p = exp_args(sub.add_parser("data-filter", help="조건으로 거른 부분집합 저장"), config=False)
    p.add_argument("--field", required=True)
    p.add_argument("--op", required=True, help=", ".join(datasets.OPS))
    p.add_argument("--value", required=True)
    p.add_argument("--from", dest="source", help="이미 만든 부분집합을 다시 거름")
    p.add_argument("--name", help="부분집합 이름 (기본: <field>-<op>-<value>)")
    p.add_argument("--keep-empty", action="store_true", help="필드가 빈 행도 유지 (예: 음성 시행의 거리)")
    for name in ("metrics", "report"):
        p = exp_args(sub.add_parser(name))
        p.add_argument("--subset", help="부분집합 이름 (data-filter 결과)")
    p = exp_args(sub.add_parser("plot", help="저장된 지표로 그래프 생성"), config=False)
    p.add_argument("--metric", default="detection_rate", help=", ".join(plot.METRICS))
    p.add_argument("--by", help="x축 그룹 (기본: evaluation.group_by 첫 항목, all 가능)")
    p.add_argument("--subset")
    p.add_argument("--scope", default="conditional", help="기종 식별 지표 범위: conditional | end_to_end")
    exp_args(sub.add_parser("example-data", help="합성 예시 데이터 생성"))
    p = sub.add_parser("new", help="새 실험 폴더 생성")
    p.add_argument("exp")
    p = sub.add_parser("anonymize", help="원본 주소 컬럼을 HMAC 토큰으로 바꿔 새 CSV 작성")
    p.add_argument("--exp", required=True)
    p.add_argument("--in", dest="src", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--column", default="mac")
    p.add_argument("--key-file")
    p.add_argument("--drop", nargs="*", default=[], help="함께 삭제할 컬럼 (예: ssid local_name)")
    p = exp_args(sub.add_parser("live", help="실시간 관측 화면 (노드 시리얼 → 기록 → 브라우저)"))
    p.add_argument("--source", default="serial", help="serial | replay | demo(합성, 기록 안 함)")
    p.add_argument("--port", help="시리얼 포트 (예: /dev/ttyACM0)")
    p.add_argument("--file", help="replay 할 기록 (data/raw/<EXP>/live/*.jsonl)")
    p.add_argument("--http", type=int, default=8765, help="화면 포트 (기본 8765)")
    p.add_argument("--host", default="127.0.0.1", help="화면 바인드 주소 (기본 로컬 전용)")
    p.add_argument("--id", dest="observer_id", help="노드에 설정할 observer_id (config observers[].id)")
    p.add_argument("--no-detail", action="store_true", help="펌웨어 DETAIL 메타데이터 끄기")
    p.add_argument("--no-record", action="store_true", help="기록하지 않고 화면만")
    p.add_argument("--speed", type=float, default=1.0, help="replay 배속")
    p.add_argument("--channel", type=int, help="node_wifi 관측 채널 (START 전에 CH 명령으로 설정)")
    p.add_argument("--dsum", action="store_true",
                   help="node_wifi 0.3.0+ DSUM ON: 데이터 프레임 송신원(토큰)별 창 집계 (창 길이 config live.dsum.window_ms)")
    p.add_argument("--traffic", action="store_true",
                   help="node_wifi 0.2.0+ TRAFFIC ON: 데이터·제어 프레임 수를 주소·내용 없이 집계(5 s traffic 줄)")
    p = exp_args(sub.add_parser("live-onset", help="실시간 기록 → 상태 표시 뒤 새로 나타난 송신원(귀속 후보)·반복 k/N"))
    p.add_argument("--file", nargs="+", required=True, help="data/raw/<EXP>/live/<run_id>.jsonl (여러 개 가능)")
    p.add_argument("--state", help="대상 상태 (기본: config live.onset.state)")
    p = exp_args(sub.add_parser("live-summary", help="실시간 기록 → 상태 구간별 신호 요약"))
    p.add_argument("--file", required=True, help="data/raw/<EXP>/live/<run_id>.jsonl")
    p = exp_args(sub.add_parser("live-dsum", help="실시간 기록의 dsum(송신원별 데이터 프레임 창 집계) → 상태×송신원 요약"))
    p.add_argument("--file", required=True, help="data/raw/<EXP>/live/<run_id>.jsonl (DSUM=1 로 기록)")
    p = exp_args(sub.add_parser("net-check", help="다중 센서 수신 검증 지표(전달률·유실·가용률·지연·동시 관측) ← 실시간 기록"))
    p.add_argument("--file", nargs="+", required=True, help="data/raw/<EXP>/live/<run_id>.jsonl (여러 개면 센서 수별 비교도)")
    p = exp_args(sub.add_parser("ble-coex-run", help="C5 엿듣기 + BLE 업링크 공존 실험 수집(센서·게이트웨이 USB 조작, config ble_coex)"))
    p.add_argument("--sensor", required=True, help="센서(node_wifi BLE 업링크) USB 포트")
    p.add_argument("--gw", default=None, help="게이트웨이(node_gw) USB 포트 (BT 끈 기준 블록이면 생략)")
    p.add_argument("--block", required=True, help="config ble_coex.blocks 의 블록 이름")
    p = exp_args(sub.add_parser("ble-coex", help="공존 실험 기록 → 창별 놓침 비율·엿듣기 멈춤·업링크 지표"))
    p.add_argument("--file", nargs="+", required=True, help="data/raw/<EXP>/ble_coex/*.jsonl")
    p = exp_args(sub.add_parser("sync-check", help="기록의 sync 줄 → 보드별 시각 오프셋·퍼짐·드리프트, 게이트웨이 경유 연결"))
    p.add_argument("--file", nargs="+", required=True, help="data/raw/<EXP>/live/*.jsonl 등")
    p = exp_args(sub.add_parser("live-traffic", help="실시간 기록의 node_wifi traffic 집계 → 상태별 채널 트래픽"))
    p.add_argument("--file", required=True, help="data/raw/<EXP>/live/<run_id>.jsonl (TRAFFIC=1 로 기록)")
    sub.add_parser("usb-attach", help="ESP32 보드(303a:1001)를 WSL 에 붙임(usbipd), 공유 안 된 보드는 bind 명령 안내")
    p = sub.add_parser("board-id", help="보드 식별: 태그·현재 ID 확인, ID 저장(NVS)·재시작 확인·대장 devices/boards.csv")
    p.add_argument("--port", required=True)
    p.add_argument("--id", dest="observer_id", default="")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("fw-build", help="펌웨어 빌드(역할별 빌드 폴더): c3 c5 gw 또는 all")
    p.add_argument("--role", default="all", choices=["c3", "c5", "gw", "all"])
    sub.add_parser("privacy-check", help="공유 대상 파일에 설정에 없는 기기 토큰(제3자)이 있는지 점검 — 커밋 전에")
    p = sub.add_parser("export-iot", help="팀 저장소 Iot/ 로 내보내기(실험실을 다시 세울 수 있게, 실측 원본·제3자 토큰 제외)")
    p.add_argument("--dest", required=True)
    p.add_argument("--dry", action="store_true")
    p = exp_args(sub.add_parser("board-setup", help="보드 한 대 한 번에: 굽기 → ID → 실험 키 → (C3) Wi-Fi 업링크"), config=False)
    p.add_argument("--port", required=True)
    p.add_argument("--role", required=True, choices=["c3", "c5", "gw", "beacon"])
    p.add_argument("--id", dest="observer_id", default="")
    p.add_argument("--ssid", default="")
    p.add_argument("--host", default="")
    p.add_argument("--net-port", type=int, default=7777)
    p.add_argument("--proto", default="UDP", choices=["UDP", "TCP"])
    p.add_argument("--fmt", default="BIN", choices=["BIN", "SHORT", "FULL"])
    p.add_argument("--batch-ms", type=int, default=1000)
    p.add_argument("--z", default="OFF", choices=["ON", "OFF"])
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-flash", action="store_true")
    p = exp_args(sub.add_parser("net-setup", help="node_ble Wi-Fi 전송 보드 단독 동작 설정 (USB, 한 번)"), config=False)
    p.add_argument("--port", required=True, help="보드 USB 포트 (예 /dev/ttyACM0)")
    p.add_argument("--ssid", required=True, help="보드가 붙을 2.4 GHz Wi-Fi 이름")
    p.add_argument("--host", required=True, help="make live 를 돌릴 PC 의 IP")
    p.add_argument("--net-port", type=int, default=7777, help="서버 포트 (UDP: make net-relay UDP=1 의 LISTEN 포트 / TCP: make live PORT=tcp:<포트>)")
    p.add_argument("--id", required=True, dest="observer_id", help="보드 ID (config observers[].id, 예 OBS-C1-BLE) — 보드에 저장")
    p.add_argument("--proto", default="UDP", choices=["UDP", "TCP"], help="전송 방식 (G-27 결정: UDP)")
    p.add_argument("--fmt", default="BIN", choices=["BIN", "SHORT", "FULL"], help="전송 형식 (G-27 결정: BIN, UDP 만)")
    p.add_argument("--batch-ms", type=int, default=1000, help="묶음 주기 ms (G-27 결정: 1000)")
    p.add_argument("--z", default="OFF", choices=["ON", "OFF"], help="압축 (G-27 결정: OFF)")
    p = exp_args(sub.add_parser("locate", help="실시간 기록(노드별 여러 개) → 위치 추정·오차 (config localization)"))
    p.add_argument("--phase", required=True, help="단계 이름 (config localization.phases, 예 A-baseline)")
    p.add_argument("--file", nargs="+", required=True, help="data/raw/<EXP>/live/<run_id>.jsonl (센서별 기록 모두)")
    p = exp_args(sub.add_parser("locate-compare", help="두 단계의 최신 위치 결과 비교 (수정 전 vs 후)"))
    p.add_argument("--a", help="기준 단계 (기본 localization.compare.a)")
    p.add_argument("--b", help="비교 단계 (기본 localization.compare.b)")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "check":
            return cmd_check(args)
        if args.cmd == "data-list":
            datasets.data_list()
            return 0
        if args.cmd == "data-schema":
            datasets.data_schema(args.exp or None)
            return 0
        if args.cmd == "validate":
            return cmd_validate(args)
        if args.cmd == "new":
            new_experiment.create(args.exp)
            return 0
        if args.cmd == "anonymize":
            anonymize.anonymize_csv(args.src, args.out, args.column, args.exp, args.key_file, args.drop)
            return 0
        if args.cmd == "data-filter":
            datasets.data_filter(args.exp, args.field, args.op, args.value, args.source or None,
                                 args.name or None, args.keep_empty)
            return 0
        if args.cmd == "usb-attach":
            from . import usb_attach
            usb_attach.run()
            return 0
        if args.cmd == "board-id":
            from . import board_id
            board_id.run(args.port, args.observer_id or None, args.force)
            return 0
        if args.cmd == "fw-build":
            from . import board_setup
            for r in (["c3", "c5", "gw"] if args.role == "all" else [args.role]):
                board_setup.build(r)
            return 0
        if args.cmd == "privacy-check":
            from . import export_iot
            return 1 if export_iot.privacy_check() else 0
        if args.cmd == "export-iot":
            from . import export_iot
            export_iot.run(args.dest, args.dry)
            return 0
        if args.cmd == "board-setup":
            from . import board_setup
            board_setup.run(args.exp, args.port, args.role, args.observer_id or None, args.ssid, args.host, args.net_port,
                            uplink={"proto": args.proto, "fmt": args.fmt, "batch_ms": args.batch_ms, "z": args.z},
                            force=args.force, no_flash=args.no_flash)
            return 0
        if args.cmd == "net-setup":
            from . import net_setup
            net_setup.run(args.exp, args.port, args.ssid, args.host, args.net_port, args.observer_id,
                          uplink={"proto": args.proto, "fmt": args.fmt, "batch_ms": args.batch_ms, "z": args.z})
            return 0
        if args.cmd == "plot":
            plot.plot(args.exp, args.metric, args.by or None, args.subset or None, args.scope)
            return 0
        cfg = load(args)
        if args.cmd == "example-data":
            example_data.generate(cfg)
        elif args.cmd == "preprocess":
            preprocess.run(cfg, args.observations, args.trials)
        elif args.cmd == "metrics":
            evaluate.run(cfg, args.subset or None)
        elif args.cmd == "report":
            report.run(cfg, args.subset or None)
        elif args.cmd == "live":
            live.run(cfg, args.source, args.port, args.file, args.http, args.observer_id,
                     not args.no_detail, args.speed, args.host, not args.no_record, channel=args.channel,
                     traffic=args.traffic, dsum=args.dsum)
        elif args.cmd == "live-onset":
            live_onset.run(cfg, args.file, args.state)
        elif args.cmd == "live-summary":
            live_summary.run(cfg, args.file)
        elif args.cmd == "live-dsum":
            live_dsum.run(cfg, args.file)
        elif args.cmd == "net-check":
            from . import net_check
            net_check.run(cfg, args.file)
        elif args.cmd == "ble-coex-run":
            from . import ble_coex
            ble_coex.collect(cfg, args.sensor, args.gw, args.block)
        elif args.cmd == "ble-coex":
            from . import ble_coex
            ble_coex.analyze(cfg, args.file)
        elif args.cmd == "sync-check":
            from . import timesync
            timesync.run(cfg, args.file)
        elif args.cmd == "live-traffic":
            live_traffic.run(cfg, args.file)
        elif args.cmd == "locate":
            locate.run(cfg, args.phase, args.file)
        elif args.cmd == "locate-compare":
            locate.compare(cfg, args.a, args.b)
        return 0
    except (ConfigError, DataError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
