# 전송·시간 동기화·저장 관련 확인 사항

> 작성 2026-10-18. 계획 문서 `docs/planning/ingest_server_ui.md` 의 근거 자료.
> 표기: **출처**(링크 + `[확인 날짜]`), **관찰**(실험 ID), **추정/미확인**. 이 저장소에서 측정한 값은 아직 없다(관찰 0건).

## 1. MQTT

| 항목 | 내용 | 근거 |
|---|---|---|
| QoS | 0 = 최대 1회(유실 가능), 1 = 최소 1회(중복 가능), 2 = 정확히 1회 | 출처: MQTT 5.0 초록 [확인 2026-10-18] |
| Keep Alive | 서버는 Keep Alive 의 1.5배 동안 패킷이 없으면 연결을 끊어야 한다. 0이면 기능 꺼짐 | 출처: MQTT 3.1.1 §3.1.2.10, MQTT 5.0 §3.1.2.10 [확인 2026-10-18] |
| Will(LWT) | DISCONNECT 없이 연결이 끊기면(I/O 오류, Keep Alive 초과, 서버가 끊음 등) 서버가 Will 메시지를 발행. 정상 DISCONNECT 시 삭제 | 출처: 3.1.1 §3.1.2.5, 5.0 §3.1.2.5 [확인 2026-10-18] |
| Will Delay (5.0) | 지연 시간 안에 같은 세션으로 다시 연결하면 Will 미발행. 기본 0 | 출처: 5.0 §3.1.3.2.2 [확인 2026-10-18] |
| Will Retain | Will Retain=1 이면 Will 을 retained 로 발행 | 출처: 5.0 §3.1.2.7 [확인 2026-10-18] |
| Retained | RETAIN=1 PUBLISH 는 토픽의 기존 retained 를 교체, 빈 페이로드는 삭제. 새 구독자에게 전달 여부는 Retain Handling 옵션 | 출처: 5.0 §3.3.1.3 [확인 2026-10-18] |
| Message Expiry (5.0) | 수명(초) 안에 전달이 시작되지 않으면 서버가 삭제. 전달 시 대기 시간만큼 줄여서 보냄 | 출처: 5.0 §3.3.2.3.3 [확인 2026-10-18] |
| User Property (5.0) | UTF-8 문자열 쌍, 반복 가능 | 출처: 5.0 §2.2.2.2, §3.1.2.11.8 [확인 2026-10-18] |

- 해석(추정): "센서 온라인/오프라인"은 `status` 토픽을 retained + Will(retained, 값 offline) 로 두면 브로커만으로 표현 가능하다. 단, Will 은 Keep Alive×1.5 가 지나야 나오므로 탈락 감지 지연이 Keep Alive 에 묶인다.
- MQTT 4.6(메시지 순서) 절은 원문을 끝까지 읽지 못해 **미확인**. 순서 보장에 기대지 않고 봉투의 `seq` 로 판단하는 설계를 전제로 한다.

### ESP-MQTT (ESP32 클라이언트)

- MQTT 5.0 지원, 3.1.1 은 `CONFIG_MQTT_PROTOCOL_311` 로 선택. 전송 `mqtt://`(TCP) `mqtts://`(TLS) `ws://` `wss://`. QoS 0/1/2. LWT 는 `session.last_will`(topic, msg, qos, retain). QoS 1/2 는 RAM outbox(FIFO, `outbox.limit` 바이트 한도, 가득 차면 publish 가 -2 반환), 재연결 후 DUP 로 재전송. 출처: https://docs.espressif.com/projects/esp-mqtt/en/latest/ [확인 2026-10-18]
- ESP-IDF v6.0 부터 ESP-MQTT 가 별도 컴포넌트(`idf.py add-dependency espressif/mqtt`). 출처: https://docs.espressif.com/projects/esp-idf/en/stable/esp32c3/api-reference/protocols/mqtt.html [확인 2026-10-18]. 이 저장소는 v5.5 계열 권장(`firmware/README.md`)이라 v5.5 에서의 포함 방식은 **미확인**.
- 추정: outbox 가 RAM 이므로 전원이 꺼지면 미전송분은 사라진다. 노드 재부팅 시 `seq` 끊김으로 유실을 표시해야 한다.

### 브로커·Python 클라이언트

- Mosquitto: MQTT 5.0/3.1.1/3.1 구현, EPL/EDL 라이선스, "lightweight". 출처: https://mosquitto.org/ [확인 2026-10-18]
- paho-mqtt 2.1.0(2024-04-29), MQTT 5.0/3.1.1/3.1, Python 3.7+, EPL-2.0 또는 BSD-3-Clause. 출처: https://pypi.org/project/paho-mqtt/ [확인 2026-10-18]
- 이 저장소 `tools/` 는 표준 라이브러리만 쓴다(`tools/AGENTS.md`). Python 표준 라이브러리에 MQTT 클라이언트가 없다는 것은 **미확인(기억)** — 확인 전까지 "MQTT 수신 = 외부 패키지 또는 직접 구현 필요"로 취급.

## 2. 시간 동기화

| 항목 | 내용 | 근거 |
|---|---|---|
| ESP-IDF SNTP | lwIP SNTP. 기본 동기화 주기 1시간(`CONFIG_LWIP_SNTP_UPDATE_DELAY`), 최소 15 s(그보다 작으면 15 s 로 올림). 즉시 모드(기본)와 smooth 모드(`adjtime`, 35분 초과 차이는 즉시 설정) | 출처: https://docs.espressif.com/projects/esp-idf/en/stable/esp32c3/api-reference/system/system_time.html [확인 2026-10-18] |
| 시계 소스 | 고해상도 타이머(APB, 1 µs, 편차 ±10 ppm 미만, 리셋 시 초기화) + RTC 타이머(기본 내부 RC 90~150 kHz, 하루 수 초 드리프트 가능) | 같은 출처 [확인 2026-10-18] |
| NTP 오프셋·지연 | θ = ½[(T2−T1)+(T3−T4)], δ = (T4−T1)−(T3−T2) | 출처: RFC 5905 §8, https://datatracker.ietf.org/doc/html/rfc5905 [확인 2026-10-18] |

- 계산(출처 수치에서 유도): ±10 ppm 이면 동기화 없이 1시간에 최대 약 ±36 ms 벌어진다. 1 s 창 기준으로는 작지만, 노드 재부팅 시 `t_dev_ms` 가 0 으로 돌아가므로 부팅 단위 오프셋 재추정이 필요하다.
- SNTP 의 실제 오차(Wi-Fi LAN, chrony 서버)는 **미측정**. 펌웨어는 현재 `t_dev_ms`(부팅 후 시간)만 보낸다(`firmware/README.md`).
- 수신 시각 방식의 오차 = 노드 내부 큐 + 배치 업로드 간격(계획 0.3~0.5 s, `devices/hardware_plan.md`) + 네트워크·릴레이 지연. 크기는 **미측정**.

## 3. 늦은·순서 뒤바뀐 데이터

- 이벤트 시각(발생 기기 기준) vs 처리 시각(처리 기계 시계). 워터마크 t = "이벤트 시각 t 이하는 더 오지 않는다"는 표지. 입력이 여럿이면 최솟값을 따른다. 워터마크가 지난 뒤 도착한 원소 = 늦은 원소, 일부를 허용 지연으로 받을 수 있다. 출처: https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/time/ [확인 2026-10-18]
- 해석(추정): "센서별 워터마크의 최솟값" 규칙을 쓰면 탈락한 센서 하나가 전체 창 확정을 멈춘다 → 탈락 판정 센서는 워터마크 계산에서 빼는 규칙이 필요하다.

## 4. 저장

- SQLite WAL: 읽기와 쓰기가 서로 막지 않음, 쓰기는 한 번에 하나, 모든 프로세스가 같은 컴퓨터여야 함(네트워크 파일시스템 불가), `-wal`·`-shm` 파일을 함께 보관. 출처: https://www.sqlite.org/wal.html [확인 2026-10-18]
- Python `sqlite3` 는 표준 라이브러리(DB-API 2.0)지만 선택 모듈이라 빌드에 따라 없을 수 있다. 출처: https://docs.python.org/3/library/sqlite3.html [확인 2026-10-18]

## 5. 대시보드 전송

- Server-Sent Events: 서버 → 브라우저 단방향, `text/event-stream`, 끊기면 자동 재연결, 재연결 시 `Last-Event-ID` 로 이어 받기, 204 응답으로 재연결 중단. 출처: https://html.spec.whatwg.org/multipage/server-sent-events.html [확인 2026-10-18]
- 추정: SSE 는 HTTP 응답 스트림이라 표준 라이브러리 `http.server` 로도 구현 가능하나 동시 접속 처리 방식은 시험 필요.

## 6. 폰 릴레이(Android)

- 포그라운드 서비스는 상태 표시줄 알림이 필수. 출처: https://developer.android.com/develop/background-work/services/fgs [확인 2026-10-18]
- `connectedDevice` 유형: `FOREGROUND_SERVICE_CONNECTED_DEVICE` 권한, 실행 조건으로 USB 는 `UsbManager.requestPermission()`, BLE 는 `BLUETOOTH_CONNECT/SCAN` 등 중 하나. 이 유형의 시간 제한은 문서에 없음. 출처: https://developer.android.com/develop/background-work/services/fgs/service-types [확인 2026-10-18]
- USB 호스트·usb-serial-for-android 는 `devices/hardware_plan.md` 출처 목록(확인 2026-10-16) 참고. XIAO USB-Serial-JTAG 와의 호환은 **미확인**.
- `devices/hardware_plan.md` 2.2: 안경과 페어링한 폰은 게이트웨이로 쓰지 않는다 → 릴레이 폰은 별도 기기여야 한다.
