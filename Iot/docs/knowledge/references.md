# 참고 자료

> 서지 정보는 기억에 의존해 정리한 초안이다. **인용 전에 원문으로 저자·연도·제목·쪽을 확인**하고,
> 확인한 항목은 `[확인 YYYY-MM-DD]` 표시를 붙인다. 논문 요약은 `papers/` 에 남긴다.

## 표준·공식 자료

- Bluetooth Core Specification — https://www.bluetooth.com/specifications/specs/
- Bluetooth Assigned Numbers (Company Identifiers, UUID, AD types) — https://www.bluetooth.com/specifications/assigned-numbers/
- IEEE 802.11 (Wireless LAN) — https://standards.ieee.org/ieee/802.11/
- IEEE Registration Authority (OUI 조회) — https://regauth.standards.ieee.org/

## 논문 (무선 신호 기반 기기 구분·주소 랜덤화)

- Vanhoef, M., Matte, C., Cunche, M., Cardoso, L. S., Piessens, F. (2016). *Why MAC Address Randomization is not Enough: An Analysis of Wi-Fi Network Discovery Mechanisms.* AsiaCCS.
- Martin, J., et al. (2017). *A Study of MAC Address Randomization in Mobile Devices and When it Fails.* Proceedings on Privacy Enhancing Technologies (PoPETs).
- Becker, J. K., Li, D., Starobinski, D. (2019). *Tracking Anonymized Bluetooth Devices.* PoPETs.
- Celosia, G., Cunche, M. (2019). *Fingerprinting Bluetooth-Low-Energy Devices Based on the Generic Attribute Profile.* IoT Security & Privacy Workshop.

이 논문들은 주소 랜덤화를 우회한 **추적 가능성**도 다룬다. 우리 연구는 모델 수준 탐지·식별까지만 하고 개별 기기 추적은 하지 않는다(`research_scope.md`). 데이터 설계에서 피해야 할 위험을 파악하는 자료로 활용한다.

## 통계

- Wilson, E. B. (1927). *Probable Inference, the Law of Succession, and Statistical Inference.* Journal of the American Statistical Association.

## 대상 기기·공개 탐지 도구

- X01 Ultra 판매 표기 (BT 5.3, Wi-Fi 4, JL7018F6 + Allwinner V821) — https://www.alibaba.com/product-detail/X01-Ultra-Smart-Glasses-Adjustable-Temples_1601730391287.html [확인 2026-10-28, 판매 표기]
- Nearby Glasses (HeyCyan UUID, Jieli 0x05D6) — https://github.com/yjeanrenaud/yj_nearbyglasses [확인 2026-10-28]
- ESP-IDF BLE overview, ESP32-C5 — https://docs.espressif.com/projects/esp-idf/en/v6.0/esp32c5/api-guides/ble/overview.html [확인 2026-10-28]
- 정리: `x01_ultra_observability.md`

## ESP32-C5 BLE 펌웨어 조작 범위 (정리: `esp32c5_ble_firmware_control.md`)

- ESP-IDF HCI VS Commands (ESP32-C5) — https://docs.espressif.com/projects/esp-idf/en/stable/esp32c5/api-reference/bluetooth/bt_vhci.html [확인 2026-11-03]
- Powar, Gao, Harle, Multi-channel BLE beacons and fingerprint positioning, IPIN 2017 — https://www.repository.cam.ac.uk/handle/1810/297672 [확인 2026-11-03]
- Cayre, Cauquil, Francillon, ESPwn32, WOOT 2023 — https://www.eurecom.fr/en/node/4900822 / https://github.com/RCayre/woot2023_espwn32_artifacts [확인 2026-11-03]
- 39C3 Liberating Bluetooth on the ESP32 — https://fahrplan.events.ccc.de/congress/2025/fahrplan/event/liberating-bluetooth-on-the-esp32 [확인 2026-11-03]
- Nordic NCS 샘플 LE Advertising Report with channel index — https://nrfconnectdocs.nordicsemi.com/ncs/latest/nrf/samples/bluetooth/le_adv_report_chan_idx/README.html [확인 2026-11-03]
- esp32.com S3 스캔 채널 제어 스레드 — https://esp32.com/viewtopic.php?p=126151 [원문 미열람, 검색 요약만]
- Tarlogic, Liberating Bluetooth on the ESP32 (2025-12-29) — https://www.tarlogic.com/blog/liberating-bluetooth-on-the-esp32/ [확인 2026-11-03]
- espressif/esp32c5-bt-lib (Apache-2.0 바이너리) — https://github.com/espressif/esp32c5-bt-lib [확인 2026-11-03]
- Apache Mynewt NimBLE (컨트롤러 원본 계열) — https://github.com/apache/mynewt-nimble
- Huang et al., BLE positioning with separate channel information, Sensors 2019 — https://pmc.ncbi.nlm.nih.gov/articles/PMC6718982 [확인 2026-11-03]
- Nikodem, Szeliński, Channel Diversity for Indoor Localization Using BLE and Extended Advertisements, IEEE Access 2021, DOI 10.1109/ACCESS.2021.3137849 [초록 검색 요약, 본문 미열람]
- Gentner, Günther, Kindt, Identifying the BLE Advertising Channel, arXiv:2006.09099 [초록 확인 2026-11-03]
- 정리: `esp32c5_ble_controller_re.md`

## Wi-Fi 스니퍼·트래픽 관측 (정리: `wifi_traffic_observability.md`)

- ESP-IDF v5.5 ESP32-C5 Wi-Fi Driver 가이드 (Sniffer Mode, CSI, HT20/40) — https://docs.espressif.com/projects/esp-idf/en/release-v5.5/esp32c5/api-guides/wifi.html [확인 2026-11-03]
- ESP-IDF v5.5 esp_wifi API (promiscuous 필터, set_channel) — https://docs.espressif.com/projects/esp-idf/en/release-v5.5/esp32c5/api-reference/network/esp_wifi.html [확인 2026-11-03]
- `esp_wifi_types_generic.h`, `esp_wifi_he_types.h` (release/v5.5) — https://github.com/espressif/esp-idf/tree/release/v5.5/components/esp_wifi/include [확인 2026-11-03]
- esp-csi — https://github.com/espressif/esp-csi [확인 2026-11-03]
- Sharma et al., Lumos, USENIX Security 2022 — https://www.usenix.org/conference/usenixsecurity22/presentation/sharma-rahul [확인 2026-11-03]
- Cheng et al., DeWiCam, AsiaCCS 2018 — https://usslab.org/projects/DeWiCam/dewicam.html [확인 2026-11-03]
- Singh et al., SnoopDog, arXiv:2005.03068 — https://arxiv.org/abs/2005.03068 [확인 2026-11-03]
- Camps-Mur et al., Device-to-device communications with Wi-Fi Direct, IEEE Wireless Commun. 2013 — 2차 사본 https://www.readkong.com/page/device-to-device-communications-with-wifi-direct-overview-8171300 [확인 2026-11-03, 원문 미열람]
- CNX Software, Allwinner V821 (2.4 GHz WiFi 4) 2025-04-17 — https://www.cnx-software.com/2025/04/17/avaota-f1-a-tiny-camera-board-based-on-allwinner-v821-risc-v-soc-with-built-in-wifi-and-64mb-ddr2/ [확인 2026-11-03]

## 도구 문서

- Wireshark 사용자 가이드 (BLE/802.11 디섹터, 표시 필터) — https://www.wireshark.org/docs/
- BlueZ (Linux Bluetooth 스택) — https://www.bluez.org/

## AI 안경 관련 자료 (추가 예정)

| 자료 | 종류 | 링크 | 확인 날짜 | 메모 |
|---|---|---|---|---|
| | 제조사 사양 / 인증 문서 / 기사 / 논문 | | | |
