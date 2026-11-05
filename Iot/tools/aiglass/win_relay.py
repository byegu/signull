"""Windows 쪽 TCP 중계 (make net-relay) — 노트북 핫스팟 ↔ WSL2 수신기.

WSL2 mirrored 모드에서도 Windows 모바일 핫스팟 어댑터(192.168.137.1)는 WSL 로 미러링되지 않아서,
NET_UPLINK 보드가 핫스팟 주소로 붙으면 WSL 의 `make live PORT=tcp:<포트>` 까지 오지 않는다.
`netsh interface portproxy` 로 넘기면 연결은 되지만 데이터가 멈추는 현상을 봤다
(EXP-014 사전 점검 0-8, 2026-11-04: Windows 쪽 Established·FinWait2 연결이 쌓이고 WSL 에 바이트가 오지 않음).
→ 이 파일을 **Windows Python** 으로 돌려 핫스팟 주소에서 받고 127.0.0.1(WSL mirrored localhost)로 넘긴다.

- 표준 라이브러리만 쓰고, 이 패키지의 다른 모듈을 import 하지 않는다(Windows 에서 파일 하나로 실행).
- 내용은 읽지 않고 바이트만 넘긴다. 로그에는 연결 수·바이트 수만 남긴다(주소·내용 없음 — 원격 IP 는 핫스팟 내부 주소).
- 연결 하나당 WSL 쪽 연결 하나. 한쪽이 끊기면 양쪽을 닫는다(보드가 2 s 뒤 다시 붙는다).

실행 예 (WSL 에서): make net-relay  (기본 LISTEN=192.168.137.1:7777 → TO=127.0.0.1:17777)
"""

from __future__ import annotations

import argparse
import socket
import threading
import time

_lock = threading.Lock()
_stats = {"conn": 0, "open": 0, "up": 0, "down": 0, "fail_to": 0}


def _add(key: str, n: int = 1) -> None:
    with _lock:
        _stats[key] += n


def _pipe(src: socket.socket, dst: socket.socket, key: str) -> None:
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
            _add(key, len(data))
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()


def _handle(client: socket.socket, to: tuple[str, int]) -> None:
    try:
        upstream = socket.create_connection(to, timeout=5)
    except OSError as e:
        _add("fail_to")
        print(f"[relay] WSL 수신기({to[0]}:{to[1]})에 못 붙음: {e} — make live PORT=tcp:{to[1]} 가 떠 있는지 확인", flush=True)
        client.close()
        return
    upstream.settimeout(None)
    for s in (client, upstream):
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    _add("open")
    t = threading.Thread(target=_pipe, args=(upstream, client, "down"), daemon=True)
    t.start()
    _pipe(client, upstream, "up")
    t.join()
    _add("open", -1)


def udp_main(lh: str, lp: int, th: str, tp: int, report_s: float) -> int:
    """UDP 중계: 보드(핫스팟) → WSL 수신기. 보드 주소마다 WSL 쪽 소켓을 하나씩 두어
    WSL 이 보낸 응답(START 등 명령)을 그 보드로 되돌린다. portproxy 는 UDP 를 넘기지 못한다."""
    import select
    srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        srv.bind((lh, lp))
    except OSError as e:
        print(f"[relay-udp] {lh}:{lp} 를 열 수 없음: {e} — 핫스팟이 켜져 있는지 확인", flush=True)
        return 2
    peers: dict[tuple, socket.socket] = {}   # 보드 주소 → WSL 쪽 소켓
    back: dict[socket.socket, tuple] = {}
    st = {"dg_up": 0, "b_up": 0, "dg_down": 0, "b_down": 0}
    last = dict(st)
    t_last = time.time()
    print(f"[relay-udp] {lh}:{lp} → {th}:{tp} UDP 중계 시작 (Ctrl+C 로 종료)", flush=True)
    try:
        while True:
            r, _, _ = select.select([srv, *back], [], [], 0.5)
            for s in r:
                if s is srv:
                    data, addr = srv.recvfrom(65535)
                    up = peers.get(addr)
                    if up is None:
                        up = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                        up.connect((th, tp))
                        peers[addr] = up
                        back[up] = addr
                    try:
                        up.send(data)
                        st["dg_up"] += 1
                        st["b_up"] += len(data)
                    except OSError:
                        pass  # WSL 수신기가 아직 없으면 버려진다(보드 쪽 seq 로 유실이 보인다)
                else:
                    try:
                        data = s.recv(65535)
                    except OSError:
                        continue
                    srv.sendto(data, back[s])
                    st["dg_down"] += 1
                    st["b_down"] += len(data)
            if time.time() - t_last >= report_s:
                print(f"[relay-udp] 보드 {len(peers)} · 보드→WSL {st['dg_up'] - last['dg_up']} 개 {st['b_up'] - last['b_up']} B"
                      f" · WSL→보드 {st['dg_down'] - last['dg_down']} 개 (최근 {report_s:.0f} s)", flush=True)
                last, t_last = dict(st), time.time()
    except KeyboardInterrupt:
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--listen", default="192.168.137.1:7777", help="받을 주소:포트 (핫스팟 쪽)")
    ap.add_argument("--to", default="127.0.0.1:17777", help="넘길 주소:포트 (WSL 수신기)")
    ap.add_argument("--report-s", type=float, default=10.0, help="통계 출력 주기(초)")
    ap.add_argument("--udp", action="store_true", help="TCP 대신 UDP 중계 (node_ble NETPROTO UDP)")
    a = ap.parse_args()
    lh, lp = a.listen.rsplit(":", 1)
    th, tp = a.to.rsplit(":", 1)
    if a.udp:
        return udp_main(lh, int(lp), th, int(tp), a.report_s)
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        srv.bind((lh, int(lp)))
    except OSError as e:
        print(f"[relay] {lh}:{lp} 를 열 수 없음: {e}\n"
              f"  - 핫스팟이 켜져 있는지(주소 {lh}),\n"
              f"  - 같은 포트의 portproxy 규칙이 남아 있지 않은지 확인 (관리자: netsh interface portproxy delete v4tov4 "
              f"listenaddress={lh} listenport={lp})", flush=True)
        return 2
    srv.listen(8)
    print(f"[relay] {lh}:{lp} → {th}:{tp} 중계 시작 (Ctrl+C 로 종료)", flush=True)

    def report() -> None:
        last = dict(_stats)
        while True:
            time.sleep(a.report_s)
            with _lock:
                cur = dict(_stats)
            print(f"[relay] 연결 누적 {cur['conn']} · 열린 {cur['open']} · 보드→WSL {cur['up'] - last['up']} B"
                  f" · WSL→보드 {cur['down'] - last['down']} B (최근 {a.report_s:.0f} s) · WSL 연결 실패 {cur['fail_to']}",
                  flush=True)
            last = cur

    threading.Thread(target=report, daemon=True).start()
    try:
        while True:
            c, _ = srv.accept()
            _add("conn")
            threading.Thread(target=_handle, args=(c, (th, int(tp))), daemon=True).start()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
