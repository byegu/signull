# ESP32-C5 BLE 컨트롤러 역분석·수정 방법 조사

> 작성 2026-11-03. 실기 실험(관찰) 없음. 표기: **출처**(링크, 확인 날짜) / **로컬 확인**(이 PC의 ESP-IDF v5.5.6 과 그 안의 C5 컨트롤러 라이브러리를 직접 분석) / **추정·가설**.
> 상위 문서: `esp32c5_ble_firmware_control.md` 4절.
> **목적 한정**: 광고(advertising) 수신 보고에 **수신 채널(37/38/39)** 을 붙여 채널별 RSSI 를 얻는 것. 연결 PDU 수신, 송신 동작 변경, 주소·페이로드 원문 출력은 하지 않는다(`firmware/AGENTS.md`, 루트 규칙).
> 분석 대상: `components/bt/controller/lib_esp32c5/esp32c5-bt-lib/libble_app.a`, 하위 저장소 커밋 `0b5cb2d` ("Update lib_esp32c5 to acd9a26e", 2026-09-04). **아래 오프셋·함수 이름은 이 버전에만 유효하다.** IDF 를 올리면 다시 확인해야 한다.

## 1. 요약

| 방법 | 난이도 | 컨트롤러 파일 수정 | 판단 |
|---|---|---|---|
| A. 링커 `--wrap` 으로 오브젝트 사이 호출 가로채기 | 낮음 | 없음 | **1순위**. ESP-IDF 공식 문서에 있는 기능 |
| B. 오브젝트 심볼 약화(`objcopy -W`) 후 함수 통째로 교체 | 중간 | `.a` 다시 묶음 | A 로 안 될 때 |
| C. 레지스터·공유 메모리 수준 역분석(Tarlogic·ESPwn32 방식) | 높음 | — | C5 에는 공개 자료가 없음. 이 목적엔 과함 |
| D. 컨트롤러 디버그 로그 이용 | 낮음(추정) | 없음 | 형식 미문서. 단서 수준 |

핵심 근거(로컬 확인): 라이브러리는 **심볼이 남아 있고**(정의된 함수 심볼 2,415개, DWARF 디버그 정보는 없음), 함수마다 별도 섹션(`.text.<함수명>`)이며, 파일 이름(`ble_ll_scan.c.o`, `ble_lll_scan.c.o` 등 154개)이 오픈소스 Apache Mynewt NimBLE 컨트롤러와 같은 구조다. 수신 채널 번호는 컨트롤러 안에서 계산돼 수신 버퍼 헤더에 저장되지만, 표준 HCI 광고 보고에는 실리지 않는다.

## 2. 근거 자료

### 2.1 라이선스·법

- **출처**: espressif/esp32c5-bt-lib README — https://github.com/espressif/esp32c5-bt-lib [확인 2026-11-03]. "These binary libraries are provided under the Apache License, Version 2.0". NimBLE 파생 코드 포함(NOTICE).
  - 해석(추정): Apache-2.0 은 목적 코드(Object) 형태를 포함한 저작물의 수정·2차 저작물을 허용하므로, 연구실 내부용 수정은 라이선스상 문제가 작다. 배포 시에는 수정 사실 고지 등 조건을 따른다.
- **출처**: 저작권법 제101조의4(프로그램코드역분석) 해설 — https://www.copyright.or.kr/information-materials/law-precedent/view.do?brdctsno=16476 (검색 요약) [확인 2026-11-03, **조문 원문 미확인**]. 호환에 필요한 정보를 얻기 위한 역분석을 허용. Apache-2.0 이 수정을 허용하므로 이 조항에 기댈 필요는 적다(추정). 기관 확인 권장.
- 전파법(추정): 수신 보고만 바꾸고 **송신 동작은 바꾸지 않는다**는 원칙을 지키면 적합성평가 받은 송신 특성에 영향이 없다. 송신 관련 함수는 건드리지 않는다.

### 2.2 다른 ESP32 칩의 역분석 사례 (C5 아님)

- **출처**: Tarlogic, "Liberating Bluetooth on the ESP32", 2025-12-29 — https://www.tarlogic.com/blog/liberating-bluetooth-on-the-esp32/ [확인 2026-11-03]. 원조 ESP32(주소 0x3ffb0000 대 기준)의 BTDM 주변장치·교환 메모리·슬롯 구조, 레지스터 40여 개 문서화. 방법: ROM+BT+RF 라이브러리를 한 ELF 로 묶은 "golden binary", 링커 스크립트로 함수명 복원(GhidraLinkerScript), SVD 로 주변장치 영역 매핑, assert 문자열로 레지스터 이름 추정, SDR·CatSniffer 로 실험 검증. 한계: 동기 워드를 모르는 패킷 수신(완전 모니터 모드)은 못 함.
  - 저장소: https://github.com/TarlogicSecurity/ESP32-Bluetooth-Reversing , https://github.com/TarlogicSecurity/esp-pacs , https://github.com/antoniovazquezblanco/GhidraLinkerScript , https://github.com/antoniovazquezblanco/GhidraSVD (블로그 글 기준, 각 저장소 직접 열람 안 함)
  - 영상: https://media.ccc.de/v/39c3-liberating-bluetooth-on-the-esp32
- **출처**: Cayre, Cauquil, Francillon, ESPwn32 (WOOT 2023) — https://www.eurecom.fr/en/node/4900822 , 발표 자료 https://s3.eurecom.fr/~rcayre/slides/thcon23/index.html (검색 요약) [확인 2026-11-03]. ESP32·S3·C3. ROM 함수가 **RAM 의 함수 포인터 표**를 거쳐 호출되므로 표 항목을 바꿔 `r_lld_pdu_rx_handler`(수신), `r_lld_pdu_data_tx_push`(송신)를 훅.
- 판단(로컬 확인 + 추정): C5 컨트롤러는 위 칩들의 `lld_*`(구형 컨트롤러) 계열이 아니라 **NimBLE 계열**(`r_ble_ll_*`, `r_ble_lll_*`)이고, `components/esp_rom/esp32c5/ld/` 에 BLE ROM 링커 파일이 없다(`esp32c5.rom.net80211.ld` 만 있음) → 컨트롤러가 ROM 이 아닌 앱 바이너리에 정적으로 링크된다. 그래서 위 사례의 포인터 표 훅은 그대로 쓸 수 없고, 대신 **링크 단계에서 바꿀 수 있다**는 이점이 있다.

### 2.3 참조할 오픈소스

- **출처**: Apache Mynewt NimBLE — https://github.com/apache/mynewt-nimble (`nimble/controller/src/ble_ll_scan.c`, `ble_ll_hci_ev.c`). C5 라이브러리의 원본 계열. 함수 의미 해석에 사용. 단 **구조체 배치는 Espressif 판에서 다르다**(아래 3.2).
- **로컬 확인**: 컨트롤러 → 호스트 HCI 이벤트 경로는 **오픈소스**다. `components/bt/porting/transport/src/hci_transport.c` 의 `hci_transport_controller_evt_tx()` 가 `r_ble_hci_trans_cfg_hs()` 로 등록돼 모든 이벤트를 받는다(158행).
- **로컬 확인**: ESP-IDF 빌드 시스템 문서 "Wrappers to Redefine or Extend Existing Functions" (`docs/en/api-guides/build-system.rst` 753행~), 예제 `examples/build_system/wrappers`. `target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=함수")` 로 "바이너리 라이브러리 안의 호출"까지 `__wrap_함수` 로 바꿀 수 있다고 명시.

## 3. 로컬 분석 결과 (ESP-IDF v5.5.6, 라이브러리 커밋 0b5cb2d)

도구: `~/.espressif/tools/riscv32-esp-elf/esp-14.2.0_20260121/` 의 `nm`, `objdump -dr`, `ar x`. 작업 사본은 저장소 밖 스크래치 폴더에 풀었다(원본 수정 안 함).

### 3.1 수신 채널이 계산되는 곳

`ble_lll_scan.c.o` 의 `r_ble_lll_scan_copy_into_mbuf`:

```
0x00  lhu  a5,26(a2)            ; 수신 기술자의 주파수 필드
0x0a  andi a0,a5,127
0x2a  call r_ble_phy_freq_to_chan
0x36  mv   s5,a0                ; s5 = 채널 번호
0x58  call r_ble_ll_rxpdu_alloc ; 수신 mbuf 할당 → s0
0x6e  call memset (36 바이트)
0x76  sb   s5,24(s0)            ; mbuf+24 에 채널 저장
0x7a  sb   zero,25(s0)
```

- 해석(가설): mbuf 헤더(16 B) + 패킷 헤더(8 B) 뒤 = **BLE 수신 헤더의 0번 바이트가 채널**. NimBLE 원본의 `ble_mbuf_hdr_rxinfo` 도 앞쪽에 `channel` 이 있으나 배치는 다르다(원본은 `flags(2) channel(1) …`).

### 3.2 LL 계층 진입점과 수신 헤더

`ble_ll_scan.c.o` 의 `r_ble_ll_scan_rx_pkt_in(a0=ptype, a1=rxbuf, a2=hdr)` (0x5e 바이트):
- `lw s2,24(a2)` → 보조(aux) 데이터 포인터로 레거시/확장 분기, 끝에서 `lw a0,16(s0)` 을 `r_os_mbuf_free_chain` 으로 해제 → 헤더에 mbuf 포인터가 들어 있음. **NimBLE 원본과 배치 다름.**
- `r_ble_ll_scan_rx_pkt_in_on_legacy` 안에서 `lb a3,3(s1)`(부호 있는 바이트, RSSI 로 추정), `lhu a4,6(a2)`(플래그로 추정).
- 가설: `hdr[0]` = 채널, `hdr[3]` = RSSI. **실기 검증 전에는 사실로 쓰지 않는다.**

### 3.3 가로챌 수 있는 지점 (`--wrap` 은 "다른 오브젝트에서 오는 호출"에만 걸림)

| 함수 | 정의된 곳 | 호출하는 곳 | `--wrap` |
|---|---|---|---|
| `r_ble_ll_scan_rx_pkt_in` | ble_ll_scan.c.o | **ble_lll_scan.c.o** (R_RISCV_CALL @0x12a), ble_ll_scan.c.o | 가능 (lll → ll 호출) |
| `r_ble_ll_hci_event_send` | ble_ll_hci.c.o | **ble_ll_scan.c.o** (9곳) | 가능 |
| `r_ble_ll_hci_send_adv_report`, `r_ble_ll_scan_send_adv_report`, `..._on_legacy` | ble_ll_scan.c.o | 같은 오브젝트 안 | 불가 → 방법 B |
| `hci_transport_controller_evt_tx` | 오픈소스(static) | — | IDF 소스 수정 필요(컴포넌트 복사) |

## 4. 방법별 구현 방향 (A 는 4.5 절에서 구현, 나머지는 설계안)

### A. `--wrap` 두 개로 채널 태그 붙이기

1. `__wrap_r_ble_ll_scan_rx_pkt_in(ptype, rxbuf, hdr)`: `s_rx_chan = hdr[0]` 저장 → `__real_…` 호출 → `s_rx_chan = 0xFF`.
2. `__wrap_r_ble_ll_hci_event_send(ev)`: LE Meta(0x3E) 광고 보고(서브이벤트 0x02 / 0x0D)이고 `s_rx_chan` 이 유효하면 그 채널을 **곁 FIFO** 에 넣고 `__real_…` 호출.
3. NimBLE GAP 콜백(`node_ble` 의 `gap_cb`)에서 보고 1건마다 FIFO 에서 1개를 꺼내 `channel` 필드에 쓴다(현재 BLE `channel` 은 빈 값).
- HCI 이벤트 길이를 늘리는 방식(Nordic 처럼 RSSI 뒤에 1바이트 덧붙임)은 NimBLE 호스트 파서가 길이 검사로 거부할 수 있어 피한다(추정).
- 전제(검증 필요): ① 이벤트가 `rx_pkt_in` 호출 **안에서 동기적으로** 보내진다. ② 보고 순서가 호스트까지 보존된다. ③ 두 함수가 같은 태스크 문맥에서 돈다(ISR 이면 잠금 없는 단일 생산자 구조 필요). 불일치·누락은 hb 에 `n_chan_miss` 로 집계.
- 확장 광고: 1차 채널(37–39)의 `ADV_EXT_IND` 와 2차 채널(0–36)의 `AUX_ADV_IND` 가 따로 들어오므로, 어떤 채널 값이 보고에 대응하는지 별도 확인이 필요하다.

### B. 같은 오브젝트 안 함수 교체

`ar x` → `objcopy -W <함수> ble_ll_scan.c.o`(약한 심볼로) → 우리 코드에 같은 이름의 강한 정의 → `ar rcs` 로 다시 묶어 bt 컴포넌트 사본이 그 `.a` 를 쓰게 한다. 오브젝트 내부 호출도 심볼 재배치(R_RISCV_CALL <심볼>)로 돼 있어 교체가 적용될 것으로 본다(추정). 원 함수 동작을 처음부터 다시 써야 하므로 A 보다 위험하다.

### C. 레지스터 수준

C5 의 BLE 주변장치 레지스터·SVD 공개 자료를 찾지 못했다. Tarlogic 방법론(golden binary + Ghidra + SVD)을 C5 에 새로 적용해야 하며, 채널 번호를 얻는 목적에는 A 로 충분하다.

### D. 컨트롤러 로그

`r_ble_lll_scan_copy_into_mbuf` 안에서 채널 값을 `r_ble_log_internal_x1/x2` 로 남기는 코드가 보인다(0x33a `slli s5,s5,8` → 로그 인자). Kconfig 의 컨트롤러 로그를 켜면 채널이 나올 가능성이 있으나 로그 형식이 문서화돼 있지 않다(추정).

## 4.5 구현 상태 (2026-11-03)

- 방법 A 를 `firmware/node_ble/main/chan_probe.c` 로 구현. `CONFIG_AIGLASS_CHAN_PROBE`(기본 n, C5 전용). 라이브러리 SHA-256 이 분석한 버전과 다르면 CMake 가 빌드를 멈춘다.
- **빌드 통과**(경고 없음). ELF 확인: `ble_lll_scan` → `__wrap_r_ble_ll_scan_rx_pkt_in` 1곳, `__wrap_r_ble_ll_hci_event_send` 54곳.
- 대응 방식: 이벤트 가로채기에서 LE 확장 보고(0x3E/0x0D, 보고 1건) 마다 {hdr 앞 8바이트, HCI RSSI, 데이터 길이, 타입} 을 링에 넣고, `gap_cb` 가 RSSI·길이·타입이 맞는 항목을 앞 8개 안에서 찾아 꺼낸다(호스트 쪽 이벤트 버림에 대비). 주소·페이로드는 링에 넣지 않는다.
- **실기 미실행** (보드 사용 중). 아래 5절 순서로 진행한다.

## 5. 검증 계획 (실기)

0. **백업**: `esptool read_flash 0 ALL` 로 보드 플래시 전체 덤프(`backups/`).
1. **고정**: IDF v5.5.6, 라이브러리 커밋 0b5cb2d (SHA-256 검사는 구현됨).
1.5. **보드 1개로 가능한 검사** (비컨 없이 주변 광고로):
   - 동기성: hb `cp` 의 `ev_in_rx` ≫ `ev_out_rx` 이면 보고가 수신 처리 안에서 나온다(전제 ①). `rx_isr` = 0 이면 태스크 문맥.
   - 대응: `match / (match+nomatch)` ≈ 1, `skip` 작음.
   - 채널 순환: 스캔 간격=창=60 ms 이므로 레거시 보고의 `ble_rx_chan` 이 {37,38,39} 만 나오고 약 60 ms 마다 37→38→39 로 바뀌어야 한다(`t_dev_ms` 로 확인). 확장 광고의 2차 패킷은 0–36.
   - RSSI 가설: `ble_rx_hdr` 의 3번 바이트(부호 있음) = `rssi_dbm` 인지.
2. **오프셋 검증 (보드 2개)**: 기준 비컨(0xFFFF)의 광고 채널 맵을 37만 → 38만 → 39만으로 바꿔 송신. 각 구간에서 `hdr[0]` 이 그 값으로만 나오는지(다른 값 0건) 확인. RSSI 가설(`hdr[3]`)은 HCI 보고 RSSI 와 같은지 비교.
3. **순서 검증**: FIFO 불일치 수(`n_chan_miss`)가 0 인지, 보고 수가 wrap 전과 같은지(성능 저하 없음) 확인.
4. 결과는 `firmware/README.md` "검증 상태" 표와 이 문서에 날짜·실험 ID 와 함께 남긴다.

## 6. 위험과 한계

- 비공식 수정: Espressif 지원 밖. 라이브러리 갱신마다 오프셋·호출 구조가 바뀔 수 있음.
- 오프셋 가설이 틀리면 잘못된 채널이 조용히 기록될 수 있음 → 5절 2번 검증 전엔 데이터에 쓰지 않는다.
- 컨트롤러 타이밍(ISR·스케줄러)에 지연이 생기면 수신 누락 증가 가능 → wrapper 는 값 복사만 한다.
- 범위: 연결·데이터 채널 PDU 관련 함수(`*_conn_*`)와 송신 함수는 건드리지 않는다.

## 7. 수정으로 얻을 수 있는 이득의 범위 (문헌 + 추정)

얻는 것은 **"보고마다 수신 채널 번호"** 하나다. 수신량·감도·거리는 그대로다(스캔 동작을 바꾸지 않음).

### 7.1 문헌 수치 (모두 다른 환경·장비 — 우리 값이 아님)

| 출처 | 설정 | 채널 정보로 얻은 것 |
|---|---|---|
| Powar, Gao, Harle, IPIN 2017 — https://www.repository.cam.ac.uk/handle/1810/297672 [확인 2026-11-03] | 핑거프린팅, 채널별 신호 지도 | 합친 RSS 분산이 개별 채널과 1 dB 이내인 경우 10%, 40% 는 4 dB 이상 큼. 정확도 **최대 3 m** 개선 |
| Huang, Liu, Sun, Yang, Sensors 19(16):3487, 2019 — https://pmc.ncbi.nlm.nih.gov/articles/PMC6718982 [확인 2026-11-03] | 비컨 3개를 각각 37/38/39 고정 송신, 채널별 경로손실 모델, 5×10 m·9×12 m 방 | 초록: 위치 오차 **33–38% 감소**. 표 5: 90% 오차 8.8 m → 2.2 m (초록 수치와 불일치, 논문 설명 없음) |
| Nikodem, Szeliński, IEEE Access 2021, DOI 10.1109/ACCESS.2021.3137849 (초록, 검색 요약) [확인 2026-11-03, 본문 미열람] | 100 m² 사무실, 확장 광고로 40채널 | 40채널 vs 3채널(채널 정보 없음) **약 50%**, vs 3채널(채널 정보 있음) **약 20%** 정확도 향상 |
| Gentner, Günther, Kindt, arXiv:2006.09099, 2020 (검색 요약) [초록만 확인] | 스마트폰 거리 추정 | 채널 간 RSSI 차 **최대 15 dB** → 거리 오차 수십 m 가능. HCI 가 채널을 안 알려 줘 보정 불가라는 문제 제기 |

- 유도(추정): Nikodem 의 두 비율로 보면 3채널에서 "채널 정보 있음"이 "없음"보다 오차가 약 37.5% 작다(0.5/0.8 = 0.625). Huang 의 33–38% 와 같은 범위다.

### 7.2 우리 구성에 옮기면 (추정)

- **기대 범위: 위치 오차 0–40% 감소, 효과가 가장 큰 곳은 RSSI 흔들림(분산) 감소.** 4 m × 4 m 사분면 판정에서는 경계 근처 오판정 감소로 나타날 것이다. 0% 쪽 가능성: 방이 작아 다중경로 차이가 작거나, 안경 광고가 적어 채널별 표본이 부족한 경우.
- 쓰는 방법: ① 채널별 경로손실·보정 모델(기준 비컨으로 채널마다 따로 보정) ② 1 s 창 안에서 채널별 평균 후 결합(빠른 페이딩 완화) ③ 한 채널만 튀는 간섭(Wi-Fi 겹침) 감지·제외 ④ 데이터 품질 진단.
- 문헌과 다른 점: 문헌은 대부분 **폰이 수신**하고 비컨이 송신. 우리는 고정 노드가 **안경 송신**을 받는다 — 송신 채널 순서·간격을 우리가 못 정한다. Huang 처럼 채널 고정 송신기를 둘 수 없으므로 수신 쪽 태그가 유일한 방법이다.
- 40채널 이득(Nikodem)은 송신기가 확장 광고(2차 채널 0–36)를 써야 한다. 기준 비컨은 가능, **안경은 미확인**.
- 얻지 못하는 것: 방향(AoA), 거리 측정(Channel Sounding), 연결 중 데이터 채널 RSSI(범위 밖), 감도 향상.

### 7.3 우리 데이터로 이득을 재는 방법 (실기 검증 뒤)

1. 기준 비컨 고정 위치에서 노드별 RSSI 분산: 합친 값 vs 채널별 (Powar 지표 재현).
2. 격자 점 보정 데이터로 위치 오차·사분면 정확도: 채널 무시 모델 vs 채널별 모델 (같은 데이터, 같은 분할).
3. 결과는 실험 ID 를 붙여 `results/` 에 두고, 이 절의 "추정"을 "관찰"로 바꾼다.
4. 실험 설계·도구: `experiments/EXP-012-loc-chanprobe/` (2026-11-03), `make locate`, `make locate-compare`.
