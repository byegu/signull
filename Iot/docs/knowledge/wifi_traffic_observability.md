# 연결된 센서(ESP32-C5)로 Wi-Fi "통신"(데이터 프레임)을 볼 수 있는가

> 작성 2026-11-03. 표기: **[출처]** 원문 확인(`[확인 날짜]`) / **[기능 점검]** 연구실 보드로 직접 본 값(실험 아님, 기록 미보관, 집계만 열람) / **[추정]** / **미확인**.
> 대상 실험: `EXP-011-wifi-traffic`(계획). 펌웨어: `firmware/node_wifi` 0.2.0 `TRAFFIC ON`. 분석: `make live-traffic`.

## 0. 결론 요약

| 질문 | 답 | 근거 |
|---|---|---|
| 센서가 남의(자기에게 오지 않은) 데이터 프레임을 받는가 | **예** — 2.4 GHz(1·6·11)와 5 GHz(36·44·149)에서 ToDS/FromDS 데이터 프레임이 수신됨 | [기능 점검] 2026-11-03, §3 |
| 모든 통신이 보이는가 | **아니오** — PC 의 802.11ac 업로드(약 52 Mbit/s, ch 44)가 진행되는 동안 데이터 프레임 수가 늘지 않았다. VHT 형식 프레임은 0건, MISC(디코드 실패 보고)도 0건 | [기능 점검] §3.2 |
| 보이는 것 | 11b/11g(레거시) 데이터 프레임이 대부분, HT 소수. Null/QoS-Null, 제어 프레임(ACK/BA/RTS/CTS) 다수 | [기능 점검] |
| 내용을 읽는가 | **아니오** — 펌웨어가 Frame Control 2바이트와 RSSI·길이·PHY 형식만 보고 카운터를 올린다. 주소·내용은 읽지 않고 복사하지 않는다 | `firmware/node_wifi/main/main.c` `count_nonmgmt` |
| 안경 위치 추정에 쓸 수 있나 | `TRAFFIC` 집계만으로는 아님(송신원 구분 불가). G-19 결정(2026-11-03)으로 node_wifi 0.3.0 `DSUM` 이 송신원 토큰별 창 집계를 내고, 안경 토큰을 구분 표시한다. 실기 수신 확인은 연구실에서 할 예정 | §5 |

## 1. 공식 자료로 확인한 ESP32-C5 스니퍼 능력

- Sniffer 모드는 앱에 다음 프레임을 넘긴다: 관리 프레임, 데이터 프레임(MPDU·AMPDU·AMSDU 포함), MIMO 프레임(**길이만**), 제어 프레임, CRC 오류 프레임. 그 밖의 802.11 오류 프레임은 넘기지 않는다. 스니퍼 모드는 연결 throughput 에 큰 영향을 주고, 콜백은 Wi-Fi 드라이버 태스크에서 실행된다. [출처] ESP-IDF v5.5 ESP32-C5 Wi-Fi Driver 가이드, Sniffer Mode — https://docs.espressif.com/projects/esp-idf/en/release-v5.5/esp32c5/api-guides/wifi.html [확인 2026-11-03]
- 필터 마스크는 MGMT·CTRL·DATA·MISC·DATA_MPDU·DATA_AMPDU·FCSFAIL 이 있다. 제어 프레임은 `esp_wifi_set_promiscuous_ctrl_filter` 로 따로 고른다(`WIFI_PROMIS_CTRL_FILTER_MASK_*`). `WIFI_PKT_MISC` 는 "MIMO 등, payload 길이 0" 이다. [출처] `components/esp_wifi/include/esp_wifi_types_generic.h` (release/v5.5) — https://raw.githubusercontent.com/espressif/esp-idf/release/v5.5/components/esp_wifi/include/esp_wifi_types_generic.h [확인 2026-11-03]
- C5 의 `rx_ctrl`(`esp_wifi_rxctrl_t`, MAC v3)에는 다음 필드가 있다: `rssi`, `rate`(L-SIG rate), `noise_floor`, `timestamp`(µs), `channel`, `second`, `sig_len`, `cur_bb_format`(0 11B, 1 11G, 2 HT, 3 VHT, 4 HE_SU, 5 HE_MU, 6 HE_ERSU, 7 HE_TB), `he_siga1`(HE-SIGA1 또는 HT-SIG) 등. 구형 칩의 `mcs`·`cwb`·`sig_mode` 는 없다. [출처] `components/esp_wifi/include/esp_wifi_he_types.h` (release/v5.5) — https://raw.githubusercontent.com/espressif/esp-idf/release/v5.5/components/esp_wifi/include/esp_wifi_he_types.h [확인 2026-11-03]
- C5 는 HT20 또는 HT40 을 지원하지만 20/40 공존은 지원하지 않는다. `esp_wifi_set_channel(primary, second)` 로 HT40 보조 채널을 지정한다. [출처] 위 가이드·API 문서 — https://docs.espressif.com/projects/esp-idf/en/release-v5.5/esp32c5/api-reference/network/esp_wifi.html [확인 2026-11-03]
- 20 MHz 수신기가 40/80 MHz PPDU 를 디코드하지 못한다는 Espressif 공식 문장은 **미확인**이다. 원리상 수신 대역폭이 맞아야 하고 [추정], §3.2 의 기능 점검 결과와도 맞는다.
- CSI: C5 는 LLTF·HT-LTF·HE-LTF 기반 CSI 를 지원하고, 스니퍼 모드를 켜면 더 많은 CSI 를 얻는다고 안내한다. [출처] 위 가이드 CSI 절. https://github.com/espressif/esp-csi [확인 2026-11-03]. 위치 추정에 쓴다면 별도 기획이 필요하다.

## 2. 대상 안경 쪽 (관측 가능성을 좌우)

- X01 Ultra 판매 표기 "Wi-Fi 4", 보조 칩 Allwinner V821 → `x01_ultra_observability.md`.
- V821: "built-in 2.4 GHz WiFi 4". [출처, 2차] CNX Software 2025-04-17 — https://www.cnx-software.com/2025/04/17/avaota-f1-a-tiny-camera-board-based-on-allwinner-v821-risc-v-soc-with-built-in-wifi-and-64mb-ddr2/ [확인 2026-11-03]. 1T1R·SoftAP 지원은 포럼 미러 브리프 검색 요약으로만 봤다(**미확인**). HT40 사용 여부도 **미확인**.
- **[추정]** 1T1R 802.11n 송신기라면 단일 스트림이다. 20 MHz(HT20)로 보내면 C5 가 디코드할 수 있는 형식(HT)이고, HT40 이면 20 MHz 수신으로는 데이터 프레임이 빠질 수 있다. 반대 방향(폰 → 안경)은 폰이 안경 능력에 맞춰 1 스트림으로 보내므로 같은 조건이다. → **EXP-011 의 핵심 확인 항목**.
- Wi-Fi Direct: P2P 장치는 Listen 채널을 social 채널 1/6/11 중에서 고르고, GO 는 AP 처럼 비컨을 낸다. 운영 채널은 협상으로 정하며 5 GHz 일 수도 있다. [출처, 2차 사본] Camps-Mur et al., IEEE Wireless Commun. 2013 — https://www.readkong.com/page/device-to-device-communications-with-wifi-direct-overview-8171300 [확인 2026-11-03, IEEE 원문 미열람]. WFA OUI `50-6F-9A`, P2P OUI type `09` — Linux `include/linux/ieee80211.h` https://raw.githubusercontent.com/torvalds/linux/master/include/linux/ieee80211.h [확인 2026-11-03]. node_wifi 는 이미 `action:public:vendor:506F9A:09` 형태로 기록한다.

## 3. 기능 점검 (2026-11-03, 보드 ESP32-C5-DevKitC-1-N8R8, node_wifi 0.2.0 `TRAFFIC ON`)

방법: 채널마다 START 후 traffic 누적값의 처음·끝 차이를 시간으로 나눴다. obs 줄(토큰)은 열람하지 않고 버렸다. 키는 매번 무작위로 만든 일회용이고, 아무것도 저장하지 않았다. 장소는 사무실(주변 AP·단말 다수)이며 통제 환경이 아니다. **실험 데이터가 아니므로 성능 근거로 인용하지 않는다.**

### 3.1 채널별 주변 트래픽 (10–15 s, 초당)

| 채널 | 데이터 | 그중 Null | 제어 | 데이터 kB/s | RSSI ≥ -55 dBm 데이터 |
|---|---|---|---|---|---|
| 1 | 1.9 | 0.3 | 2.2 | 0.1 | 0.2 |
| 6 | 8.7 | 8.5 | 37.5 | 0.2 | 0.3 |
| 11 | 2.9 | 2.8 | 11.4 | 0.1 | 0.0 |
| 36 | 0.0 | 0.0 | 34.3 | 0.0 | 0.0 |
| 149 | 13.3 | 7.3 | 45.9 | 0.7 | 0.0 |

데이터 프레임은 대부분 ToDS(단말 → AP)였다. 큐 버림(`n_drop`)은 0이었다.

### 3.2 양성 대조: 이 PC 의 업로드 (ch 44, 802.11ac 연결, Windows 표시 송수신 400 Mbps, RSSI -44)

- 업로드 약 6.6 MB/s(52 Mbit/s, curl 보고) 중 5 s 구간 값: 데이터 16–30 /s, 데이터 0.5–4 kB/s. 업로드 전후 구간(데이터 21–49 /s)과 구분되지 않았다.
- 형식별로는 11g 가 대부분이었고 HT 는 일부 구간에만 11–15 /s, VHT 는 0, MISC 는 0이었다.
- 해석 [추정]: 이 PC 의 고속 데이터 PPDU(VHT, 넓은 대역폭·다중 스트림 추정)는 20 MHz 1×1 수신기에서 프레임으로도 MISC 로도 보고되지 않는다. → **넓은 대역 고속 통신은 이 센서로 셀 수 없다.** 안경(HT20 1T1R 추정)에도 같은지는 EXP-011 에서 확인한다.
- 같은 조건 2회 중 1회는 보드 카운터가 멈춘 뒤 재부팅된 흔적이 있었다(부팅 후 시간이 초기화됨). 이어진 80 s 유휴 실행과 실제 업로드 실행 2회에서는 재현되지 않았고, 원인은 미확인이다. traffic 줄의 카운터 감소로 재부팅을 감지하므로 `make live-traffic` 은 그 구간을 버린다.

## 4. 선행 연구 (방법 비교)

| 연구 | 관측 | 결과(원문 보고) | 우리와의 차이 |
|---|---|---|---|
| Lumos, Sharma et al., USENIX Security 2022 — https://www.usenix.org/conference/usenixsecurity22/presentation/sharma-rahul [확인 2026-11-03] | 숨은 IoT 기기를 무선 계층 트래픽 특징으로 식별하고 RSSI 로 위치 추정 | 식별 95%, 위치 중앙값 1.5 m (44대·6 환경, 30분) | 사용자가 공간을 걸어 다니며 측정. 고정 다중 센서 아님 |
| DeWiCam, Cheng et al., AsiaCCS 2018 — https://usslab.org/projects/DeWiCam/dewicam.html [확인 2026-11-03] | 암호화된 트래픽 패턴으로 무선 카메라 탐지 | 카메라 20대, 2.7 s 안에 99% | 스마트폰 수신, 탐지 중심 |
| SnoopDog, Singh et al., USENIX Security 2021 — https://arxiv.org/abs/2005.03068 [확인 2026-11-03] | 사용자 움직임과 트래픽의 인과성 | 인과 탐지 95.2% | 노트북 스니퍼, 위치는 정성적 |

공통점은 모두 **송신원별(주소별)** 트래픽 시계열을 썼다는 것이다. 우리 집계 모드는 송신원을 구분하지 않으므로 이 방법들을 그대로 쓸 수 없다. ESP32 데이터 프레임 RSSI 로 기기 위치 정확도를 보고한 동료심사 논문은 찾지 못했다(미확인).

## 5. 위치 추정으로 가려면 (G-19 결정 2026-11-03: 1+2 채택, 거르지 않고 구분 표시)

1. **집계만 (현행, 정책 안)**: 안경 1대만 있는 통제 공간이고 다른 단말이 없으면, 센서별 "강신호 데이터 프레임률" 차이가 위치 단서가 될 수 있다 [추정]. 주변 통신이 섞이면 쓸 수 없다.
2. **데이터 프레임 헤더 토큰 모드**: 송신 주소(A2)를 HMAC 토큰으로 바꿔 프레임별 RSSI·길이·형식만 내보낸다. 내용은 여전히 읽지 않는다. 안경 귀속(onset)과 위치 추정이 가능해진다. 다만 현행 문서의 "데이터 프레임 저장 안 함" 원칙을 바꿔야 하고, 관리 프레임 헤더를 전제로 받은 법·윤리 확인 범위도 다시 봐야 한다 → `docs/decisions.md` G-19 (미결정).
3. **CSI**: 별도 기획이 필요하다.

## 6. 남은 확인 항목 → EXP-011

- 안경이 미디어 전송에 쓰는 대역·채널·폭(HT20/HT40)과 Wi-Fi Direct 여부
- 안경 데이터 프레임의 PHY 형식이 C5 에서 디코드되는가(`fmt_ht_hz` 증가 여부, MISC 증가 여부)
- 전송 상태와 대조 상태(off·connected_idle·폰만 전송)의 강신호 데이터 프레임률 차이
- AMPDU 서브프레임마다 콜백이 오는지(프레임 수 해석에 영향) — 미확인
