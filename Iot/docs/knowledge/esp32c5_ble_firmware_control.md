# ESP32-C5 펌웨어로 BLE를 얼마나 깊게 조작할 수 있나 (자료 조사)

> 작성 2026-11-03. 실험 결과(관찰)는 없다. 표기: **출처**(링크·로컬 파일, 확인 날짜) / **로컬 확인**(이 PC의 ESP-IDF 소스·라이브러리를 직접 확인) / **추정**.
> 대상 보드: 지금 `/dev/ttyACM0` 에 연결된 ESP32-C5 (esptool: "ESP32-C5 (revision v1.2)", BT 5 LE) — 2026-11-03 확인. 펌웨어는 `firmware/node_ble` (NimBLE, ESP-IDF v5.5.6).
> 목적: 위치 추정(`localization_methods.md`)에 쓸 수 있는 BLE 관측값(채널별 RSSI 등)을 펌웨어로 더 얻을 수 있는지 판단. 통신 내용 수집·연결 엿듣기는 범위 밖.

## 1. 결론 요약

| 조작 | ESP32-C5 에서 | 근거 수준 | 위치 추정 쓸모 |
|---|---|---|---|
| 스캔 간격·창(듀티 100%), 수동 스캔, 중복 보고 끄기, 1M+Coded PHY 동시 스캔 | **가능 (표준 HCI, 이미 node_ble 에 구현)** | 로컬 확인 | 기본 |
| 비컨 송신 전력 지정 (-24 ~ +20 dBm 단계) | **가능 (공개 API `esp_ble_tx_power_set_enhanced`)** | 로컬 확인 | 기준 비컨 보정 |
| 광고 보고 버림 개수 이벤트(흐름 제어), 스캔 요청 수신 이벤트 | 가능 (공개 VS 이벤트, 단 "앱에서 init 함수 호출 말라" 명시) | 출처 | 큐 손실 진단 |
| **스캔 채널을 37/38/39 중 하나로 고정** | **라이브러리에 코드 있음, 공식 미지원** (내부 시험 명령) | 로컬 확인 + 포럼 | **채널별 RSSI** 확보 → 아래 3절 |
| 광고 보고에 수신 채널 번호 붙이기 | **없음** (표준 HCI 보고에 채널 필드 없음, ESP VS 이벤트에도 없음) | 로컬 확인 | 채널 고정으로 우회 |
| 원시 PDU 수신·임의 채널/Access Address 수신 | ESP32·S3·C3 에선 연구 사례 있음, **C5 공개 사례 없음** | 출처 | 비용 큼 |
| 방향 탐지(AoA/AoD, CTE IQ 샘플) | 칩·IDF 지원(예제 있음) — **안테나 배열 필요**, 대상 안경이 CTE 를 내야 함 | 로컬 확인 | 대상 안경엔 사실상 불가(추정) |

한 줄 판단 (추정): **공개 API 범위는 이미 거의 다 쓰고 있다.** 더 얻을 가치가 있는 건 "채널별 RSSI" 하나이고, C5 에선 비공식 내부 명령으로 시도해 볼 수 있지만 동작 보장이 없다. 확실한 길은 채널 번호를 공식 보고하는 다른 칩(Nordic nRF54L/nRF5340 + SoftDevice Controller)을 기준 수신기로 두는 것이다.

## 2. 구조: 왜 컨트롤러는 손댈 수 없나

- **로컬 확인**: C5 BLE 컨트롤러(링크 계층)는 미리 컴파일된 `components/bt/controller/lib_esp32c5/esp32c5-bt-lib/libble_app.a` 다. 소스 없음. NOTICE: "Apache Mynewt NimBLE … Modifications Copyright 2017-2024 Espressif" — NimBLE 컨트롤러를 고친 것. `soc_caps.h`: `SOC_ESP_NIMBLE_CONTROLLER 1`.
- 펌웨어(우리 코드)가 할 수 있는 건 **HCI 명령(표준 + Espressif VS)** 과 `Kconfig` 옵션까지다. 라디오 레지스터를 직접 만지는 공개 API 는 없다.
- **출처**: ESP-IDF "HCI Vendor-specific (VS) Commands" (ESP32-C5, v6.1 문서) — https://docs.espressif.com/projects/esp-idf/en/stable/esp32c5/api-reference/bluetooth/bt_vhci.html [확인 2026-11-03]. 공개 VS 명령은 "Espressif Host 전용", 앱 개발자는 init 함수를 "호출하지 말 것(should not)". 내부 디버깅 명령(`ESP_BT_VS_CFG_TEST_*`)은 `esp_ble_internalTestFeaturesEnable(true)` 를 불러야만 링크되며 "Espressif 내부용".

## 3. 채널 고정 스캔 (가장 쓸모 있는 후보)

### 3.1 있는 것 (로컬 확인, ESP-IDF v5.5.6)

- `components/bt/include/esp32c5/include/esp_bt_vs.h:308` — `ESP_BT_VS_CFG_TEST_SET_SCAN_CHAN_SUBCMD (0x16)`, OCF `0x0113` 의 하위 명령(내부 시험용).
- `libble_app.a` 에 `ble_ll_hci_vs_qa_set_scan_chan`, `esp_ble_internalTestFeaturesEnable` 심볼이 **정의(T)** 돼 있다 → 링크는 가능.
- NimBLE 호스트 `ble_gap_set_scan_chan(state, bitmap[5])` (`host/nimble/.../ble_esp_gap.h:284`) 는 **다른 OCF**(`BLE_HCI_OCF_VS_SET_SCAN_CHAN`, 오프셋+0x0119)를 보내고, 주석에 "Currently supported only for ESP32C2" → **C5 에서 이 함수는 동작 안 할 가능성 높음**(추정, 미시험).
- 같은 내부 명령 목록에 `GET_ADV_RXED_RSSI`, `SET_SCAN_AA`(스캔 Access Address), `GET_SCAN_RXED_CNT`, `SET_AGC_MAX_GAIN`, `SET_RX_SENS_THRESH` 등이 있다. 파라미터 형식은 문서에 없다.

### 3.2 다른 칩 사례

- **출처**: esp32.com "Controlling Nimble BLE Advertising Scan Channels on S3" — https://esp32.com/viewtopic.php?p=126151 (봇 차단으로 원문 미열람, 검색 요약만) [확인 2026-11-03, **원문 미확인**]. 요약: Espressif 직원이 `scan_mode_config_t`(전체/37/38/39) + `esp_ble_scan_channel_setting()` 을 안내, "독점 라이브러리 코드, 주로 내부용". 사용자가 동작 확인. S3(구형 컨트롤러)라 C5 와 API 다름.

### 3.2a ESP32-C3 (로컬 확인 2026-11-05, ESP-IDF v5.5.6)

- **로컬 확인**: C3 컨트롤러 라이브러리 `components/bt/controller/lib_esp32c3_family/esp32c3/libbtdm_app.a` 에 `esp_ble_scan_channel_setting`(`arch_main.o`, **정의 T**)과 `ble_ll_scan_channel_setting`(`lld_scan.o`, T), 표 `scan_chan_tab` 이 있다. **공개 헤더에는 선언이 없다**(IDF 전체 grep 0건). `esp_bt_vs.h`(C3)에도 C5 와 같은 내부 시험 하위 명령 `ESP_BT_VS_CFG_TEST_SET_SCAN_CHAN_SUBCMD (0x16)` 이 있다.
- **로컬 확인(역어셈블, riscv32-esp-elf-objdump)**: `esp_ble_scan_channel_setting(a0)` 은 `a0 > 3` 이면 거절, `a0 == 0` 이면 별도 경로(전체 채널로 추정), 그 밖에는 `a0 + 36` 을 `ble_ll_scan_channel_setting` 에 넘긴다(→ 37/38/39). `ble_ll_scan_channel_setting` 은 인자에서 37 을 빼 0..2 범위를 확인한다.
- **추정**: 원형은 `int esp_ble_scan_channel_setting(uint8_t mode)` — 0 = 37·38·39 전부, 1 = 37, 2 = 38, 3 = 39. 위 3.2 의 S3 사례(`scan_mode_config_t` 전체/37/38/39 + `esp_ble_scan_channel_setting()`)와 같은 계열(C3·S3 는 같은 컨트롤러 라이브러리 계열 `lib_esp32c3_family`). 반환값 의미·스캔 중 호출 가능 여부·NimBLE 스캔 재시작과의 관계는 **미확인**.
- 공식 문서·지원 없음 → IDF 버전에 따라 바뀔 수 있다. 쓰기 전 3.4 의 단일 채널 비컨 검증이 필요하다.

### 3.3 왜 쓸모 있나

- **출처**: J. Powar, C. Gao, R. Harle, "Assessing the impact of multi-channel BLE beacons on fingerprint-based positioning", IPIN 2017 — https://www.repository.cam.ac.uk/handle/1810/297672 [확인 2026-11-03]. 세 광고 채널의 RSS 가 실내에서 자주 다르고, 합친(composite) 분산이 개별 채널 분산과 1 dBm 이내인 경우는 10%, 40% 는 4 dBm 이상 컸다. 채널별 신호 지도로 정확도가 **최대 3 m** 개선.
- 적용(추정): 모서리 노드가 채널을 시간 분할로 37→38→39 고정 스캔하고 각 구간에 채널 태그를 붙이면 채널별 RSSI 를 얻는다. 대가: 채널당 수신 기회 1/3, 대상이 그 채널로 안 보낼 때 누락(광고 채널 맵을 줄인 기기).

### 3.4 위험

- 공식 비지원·문서 없음 → IDF 버전 올리면 깨질 수 있음. 파라미터 형식은 시행착오로 찾아야 함.
- 내부 시험 기능 전체를 링크하므로 코드 크기·동작 부작용 미확인.
- 따라서 쓰려면: 기준 비컨(0xFFFF)을 `ble_gap` 광고 채널 맵으로 **한 채널만** 송신하게 하고, 노드가 그 채널에서만 받는지(다른 채널에선 0건인지)로 **동작을 먼저 검증**한다.

## 4. 원시 라디오 접근 (컨트롤러 역공학)

- **출처**: R. Cayre, D. Cauquil, A. Francillon, "ESPwn32: Hacking with ESP32 System-on-Chips", WOOT 2023 — https://www.eurecom.fr/en/node/4900822 , 산출물 https://github.com/RCayre/woot2023_espwn32_artifacts [확인 2026-11-03]. ESP32·ESP32-S3·ESP32-C3 대상. 발표 자료(https://s3.eurecom.fr/~rcayre/slides/thcon23/index.html, 검색 요약) 기준: ROM 함수 `r_lld_pdu_rx_handler` 등을 훅, C3 에선 채널 고정·호핑 끔·sync word 설정·화이트닝/CRC 끔으로 교차 프로토콜 송수신. **C5 는 다루지 않음.**
- **출처**: 39C3 "Liberating Bluetooth on the ESP32", Antonio Vázquez Blanco (Tarlogic), 2025-12-27 — https://fahrplan.events.ccc.de/congress/2025/fahrplan/event/liberating-bluetooth-on-the-esp32 [확인 2026-11-03]. Bluetooth 주변장치 구조·메모리·인터럽트 역공학, SVD·도구 공개 예정. 칩 변형 명시 없음.
- **출처**: CVE-2025-27840 (원조 ESP32 의 미문서 HCI 명령 29개) 보도 — https://tarlogic.com/news/backdoor-esp32-chip-infect-ot-devices [확인 2026-11-03, 보도]. Espressif 는 ESP32-C/S/H 계열은 해당 없다고 밝힘(보도 인용).
- 판단(추정): C5 는 ESP32/S3/C3 와 다른 NimBLE 계열 컨트롤러라 위 훅 지점이 그대로 통하지 않는다. 공개된 C5 역공학 자료를 찾지 못했다. 이 연구의 목적(RSSI 기반 위치)에 비해 비용이 크고, 연결 PDU 수신은 "통신 내용 수집" 금지에 걸릴 수 있다 → **하지 않는 것을 권장**.

- 후속 조사(C5 라이브러리 직접 분석, 링크 단계 가로채기): `esp32c5_ble_controller_re.md`

## 5. 방향 탐지 (CTE)

- **로컬 확인**: `soc_caps.h` `SOC_BLE_CTE_SUPPORTED 1`, Kconfig `BT_LE_CTE_FEATURE_ENABLED`(기본 n), 예제 `examples/bluetooth/nimble/ble_cte/` (ble_periodic_adv_with_cte, ble_periodic_sync_with_cte) 지원 대상에 ESP32-C5 명시.
- **출처**: esp32.com 포럼(C61 에서 C5 의 libble_app.a 로 바꿔야 IQ 가 정상) — https://esp32.com/viewtopic.php?p=150993 [검색 요약, 원문 미확인].
- 한계(추정): AoA 수신엔 안테나 배열 + RF 스위치가 필요하고(DevKitC-1 은 PCB 안테나 1개), **송신 측이 CTE 를 붙인 주기 광고/연결을 내야** 한다. 저가 AI 안경이 CTE 를 낼 근거는 없음(미확인).

## 6. 대안 수신기 (채널 번호를 공식 보고)

- **출처**: Nordic nRF Connect SDK 샘플 "LE Advertising Report with channel index" (NCS 3.4.99 문서) — https://nrfconnectdocs.nordicsemi.com/ncs/latest/nrf/samples/bluetooth/le_adv_report_chan_idx/README.html [확인 2026-11-03]. SoftDevice Controller 독점 확장: 광고 보고의 `rssi` 뒤에 `chan_idx` 1바이트 → `bt_le_scan_recv_info.chan_idx`. 설정 `CONFIG_BT_CTLR_SDC_CHAN_IDX_IN_ADV_REPORT`, `CONFIG_BT_HCI_ADV_REPORT_CHAN_IDX`. 지원 보드: nRF54L15/L10/L05, nRF54LM20, nRF54LV10, nRF54LC10, nRF54H20, nRF5340 DK. **nRF52840 은 목록에 없음**. "아직 SDK 릴리스에 포함 안 됨".
- 참고: Sniffle(TI CC26x2/CC13x2, 오픈소스 펌웨어)은 한 광고자를 세 채널 따라가는 스니퍼 — https://github.com/nccgroup/Sniffle (검색 요약). 스니퍼 용도라 위치 노드로는 과함(추정).
- `hardware_plan.md` 의 "nRF52840 Dongle(선택)" 은 이 기능 기준으로는 **nRF5340 DK 또는 nRF54L15 DK 로 바꾸는 것을 검토**할 만하다(추정).

## 7. 다음 단계 제안 (미실행)

1. node_ble 에 `CHAN 37|38|39|ALL` 명령 시험 구현 → `esp_ble_internalTestFeaturesEnable(true)` + VS 0x0113/0x16. 기준 비컨 단일 채널 송신으로 동작 검증. 결과는 `firmware/README.md` 검증 상태 표에 기록.
2. 동작하면: 채널별 RSSI 분산 비교 실험(합친 RSSI 대비) 설계.
3. 안 되면: nRF54L15 DK 1대를 채널 번호 기준 수신기로 구매 검토.
