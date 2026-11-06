# 실험실 당일 순서표: 보드 세팅 → 동작 확인 → 배치 → 수집

> 작성 2026-11-05. 대상: EXP-015-multi-uplink(C3 BLE 센서 여러 대, Wi-Fi UDP 업링크). C5 Wi-Fi 센서·게이트웨이를 같이 쓸 때의 명령도 적었다.
> 센서 수·위치는 결과를 보며 조정한다(사용자 결정 2026-11-05) → 조정 규칙은 `experiments/EXP-015-multi-uplink/README.md` 7.1절.
> 명령은 모두 저장소 루트(WSL)에서. 시간은 예상치다(실측 아님).

## 0. 출발 전

### 이미 해 둔 것 (2026-11-05)
| 항목 | 상태 |
|---|---|
| 펌웨어 빌드 | node_ble 0.5.6-net(C3 센서·비컨), node_wifi 0.5.2-ble(C5 센서), node_gw 0.3.1(게이트웨이) — 모두 SYNC·보드 태그 포함, 경고 없음 |
| 세팅 명령 | `make usb-attach`, `make board-setup`, `make board-id`, `make hotspot`, `make sync-check` |
| EXP-015 | 센서 이름 OBS-B01~B04, 펌웨어 0.5.6-net, SYNC 5 s(`live.sync_s`), 위치 계산 틀(`localization`, 계획 좌표), 장비 기록 틀 `devices/collectors/OBS-B0n.md`, 실험 키 `~/.config/aiglass/keys/EXP-015-multi-uplink.key`(저장소 밖) |
| 핫스팟 | 2.4 GHz, 노트북 IP **192.168.137.1**, 최대 접속 **8대**(Windows 제한, `make hotspot` 출력) → C3 센서는 8대까지 |

### 사용자가 할 것
- [ ] EXP-015 판정 기준 H1–H6 확정(README 2절 — 지금은 제안값)
- [ ] 챙길 것: C3 보드 + **외장 U.FL 안테나(보드마다)**, C5 보드(쓰면), USB-C 케이블, 벽 충전기·멀티탭(보조배터리는 저전류 자동 꺼짐 없는 것만), ID 스티커·펜, 줄자, 테이프·거치대(높이 1.2 m), 대조 BLE 기기(BLE-LOAD, 연구실 소유)
- [ ] 노트북: 전원 연결, 절전(무선 어댑터 절전·화면 꺼짐 절전) 끔, Windows 핫스팟 이름·비밀번호·2.4 GHz 설정 확인

## 1. 노트북 준비 (5분)
```bash
make hotspot                       # → hotspot=On band=TwoPointFourGigahertz clients=0/8
make check && make validate EXP=EXP-015-multi-uplink   # 원본 CSV 없음 오류 2건은 정상(이 실험은 live 기록만)
```
- Windows 창 하나: `make net-relay UDP=1` (192.168.137.1:7777 → WSL 17777). 계속 띄워 둔다.
- 장소가 G-19 범위(연구실·대상 교실, 학생 기기 없음)인지 확인하고 `collection_log.md` 에 날짜·장소·사람 없음 기록.

## 2. 보드 세팅 (보드당 약 2분, 한 대씩)
1. 보드 하나를 USB 로 꽂는다(C3 는 **안테나 먼저**).
2. `make usb-attach`
   - "공유 안 됨" 이 나오면: Windows **관리자** PowerShell 에서 안내된 `usbipd bind --busid <id>` 한 번 → 다시 `make usb-attach`. (보드마다 처음 한 번만)
   - 마지막 줄 "포트: /dev/ttyACM0" 확인.
3. 역할별 세팅 (ID 를 안 주면 자동: 대장에 있으면 그 ID, 없으면 다음 빈 번호)

| 역할 | 명령 | 결과로 보여야 할 것 |
|---|---|---|
| C3 BLE 센서 | `make board-setup EXP=EXP-015-multi-uplink PORT=/dev/ttyACM0 ROLE=c3 SSID=<핫스팟 이름> HOST=192.168.137.1` (비밀번호 입력창) | 굽기 완료 → ID 자동 OBS-B0n → 저장 확인 → "보드 상태: IP 받음" 이상 → 완료 `키 있음` |
| 기준 비컨 | `make board-setup EXP=EXP-015-multi-uplink PORT=/dev/ttyACM0 ROLE=beacon` | ID REF-BEACON → "재시작 뒤 혼자 켜짐 확인" |
| C5 Wi-Fi 센서 | `make board-setup EXP=<실험> PORT=/dev/ttyACM0 ROLE=c5` | ID 자동 OBS-W0n, 실험 키 저장 |
| 게이트웨이 | `make board-setup EXP=<실험> PORT=/dev/ttyACM0 ROLE=gw` | ID OBS-GW-1(대장에 없으면 다음 번호) |

4. 보드에 출력된 ID 스티커를 붙이고 USB 를 뺀다(C3·비컨은 이제 전원만 있으면 된다).
5. 다음 보드. 다 끝나면 `devices/boards.csv` 에 보드 수만큼 줄이 있는지 본다.

- 같은 보드를 다시 꽂아 확인: `make board-id PORT=…` (태그·ID·대장 짝).
- 이미 세팅된 보드에 설정만 다시: `NOFLASH=1`. ID 를 바꿀 때만 `FORCE=1`.

## 3. 동작 확인 (가까이 모아 놓고, 10분)
```bash
make live EXP=EXP-015-multi-uplink PORT=udp:17777
# C5 센서도 쓰면 게이트웨이 USB 를 함께: PORT=/dev/ttyACM0,udp:17777 ID=-,- CH=<채널>
```
- 브라우저 http://127.0.0.1:8765/ (주소는 실행 화면에 나옴) → 센서 목록:
  - 대수·ID 가 꽂은 보드와 같은가, 펌웨어 0.5.6-net(C5 0.5.2-ble)인가, 모두 online, 재부팅 0
  - pin 패널 `cid:0xFFFF` 에서 센서마다 비컨이 보이는가
- 30 s 녹화 하나 → 시간 기준 확인:
```bash
make sync-check EXP=EXP-015-multi-uplink FILE=data/raw/EXP-015-multi-uplink/live/<기록>.jsonl
# 센서마다 sync 표본이 있고 퍼짐(p90)이 묶음 주기(1 s) 안쪽인지 본다
make net-check EXP=EXP-015-multi-uplink FILE=data/raw/EXP-015-multi-uplink/live/<기록>.jsonl
```
- 이 확인 녹화는 시행이 아니다 → `collection_log.md` 에 "점검"으로 적는다.

## 4. 배치와 수집
1. 줄자로 구역과 센서·비컨 위치를 잰다 → `config.json` 의 observers `corner_xy_m`, `localization.anchors`(x, y, z), 비컨 위치(점 C)를 실측값으로 고친다 → `make validate`.
2. EXP-015 `schedule.order` 의 블록 순서대로: 블록에 쓰는 센서만 전원, 예열 30 s → 상태 `trial` → ● 녹화 → `duration_s` 뒤 ■ → `collection_log.md` 한 줄(trial_id, 기록 파일, 전원, 이상).
3. 블록이 끝날 때마다 `make net-check …` 로 바로 보고, **센서 수·위치를 바꿀지 판단** → 바꾸면 README 7.1 규칙(블록 단위, 수집 전 config 수정, collection_log 에 이전→새 값과 이유).
4. 위치 추정도 해 보려면: 상태 버튼 C·P11~P44 로 비컨을 옮긴 구간을 표시하며 녹화 → `make locate EXP=EXP-015-multi-uplink PHASE=W-wireless FILE="…"`.

## 5. 문제가 생기면 (지난 실험에서 실제로 겪은 것)
| 증상 | 먼저 볼 것 |
|---|---|
| C3 가 핫스팟에 붙었다 끊겼다, 자리마다 전달률이 다름 | 외장 안테나(EXP-014 0-8·0-9) |
| 보조배터리에서 보드가 몇 초 뒤 꺼짐 | 저전류 자동 꺼짐 → 벽 충전기 |
| `make board-setup` 굽기 실패 "This chip is …" | ROLE 과 보드 종류가 다름(C3 ↔ C5) |
| "PING 응답 없음" | 다른 창의 `make live` 가 같은 포트를 쓰는지, `make usb-attach` |
| WSL 재시작 후 포트 없음 | `make usb-attach` 다시(bind 는 유지됨) |
| 핫스팟이 혼자 꺼짐 | `make hotspot`. 꺼진 동안은 시행 무효 → collection_log |
| 센서 목록에 같은 ID 가 재부팅을 반복 | ID 중복 — `make board-id PORT=…` 로 보드마다 확인 |
| sync 표본이 없음 | 펌웨어 버전(0.5.6-net 미만이면 SYNC 모름) |

## 6. 끝날 때
- `make hotspot OFF=1`, 보드 전원 끔.
- `collection_log.md` 마무리(시행 수, 빠진 시행과 이유, 실측 좌표).
- 결과 분석은 README 9절. 기록(`data/raw/…`)은 고치지 않는다.
