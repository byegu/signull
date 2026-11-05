# 하드웨어 추상화·관측 데이터 모델·기록/재생 선행 사례

> 작성 2026-10-18. 목적: 센서 없이도 개발·시험할 수 있는 구조(`docs/planning/architecture.md`)의 근거를 정리한다.
> 표기: **출처**(링크, 원문을 열어 확인한 날짜) / **추정**(우리 판단, 확인 안 됨). 이 문서에는 **관찰**(실험 결과)이 없다.
> 인용은 짧게 줄이고 요지는 우리 말로 옮겼다. 원문 쪽수가 없는 웹 문서라 절 이름으로 위치를 적었다.

## 1. 포트와 어댑터 (Hexagonal Architecture)

- **출처**: A. Cockburn, "Hexagonal architecture" — https://alistair.cockburn.us/hexagonal-architecture/ [확인 2026-10-18]
  - 포트는 "목적이 있는 대화(purposeful conversation)"를 정의하는 경계이고, 기술별 어댑터가 외부 신호를 이 포트의 호출이나 메시지로 바꾼다. 포트 하나에 어댑터를 여러 개 꽂을 수 있다.
  - **구동하는 쪽(primary)**: GUI, 테스트 하네스, 배치 실행기. **구동되는 쪽(secondary)**: DB, 알림 서비스. 구동되는 쪽은 메모리 내 대역(mock)으로 바꿀 수 있다.
  - 목적: UI나 DB 없이도 애플리케이션을 회귀 시험할 수 있게 하는 것. 예제에서는 실제 DB 대신 메모리 저장소를 쓴다.
- **우리에게 적용 (추정)**: 센서 입력은 "관측 이벤트를 넘겨주는" 포트로 둔다. 실제 ESP32(시리얼·MQTT), 기록 재생, 시뮬레이터는 모두 그 포트의 어댑터가 된다. 저장소, 시계, 출력(UI)은 구동되는 쪽 포트로 둔다.

## 2. Kismet 데이터소스 (수집 장비 추상화)

- **출처**: Kismet 개발 문서 "Datasources" — https://www.kismetwireless.net/docs/dev/datasources/ [확인 2026-10-18]
  - 새 수집 장비는 `KisDatasource` 인터페이스로 붙인다. 수집 코드는 **별도 프로세스**로 돌고 어떤 언어로든 쓸 수 있다.
  - 서버와 수집 프로세스는 로컬에서는 파이프, 원격에서는 TCP로 통신한다. 메시지는 Protocol Buffers 기반이고 `KDSOPENSOURCE`, `KDSPROBESOURCE`, `KDSCONFIGURE`, `KDSDATAREPORT` 같은 명령을 쓴다. 원격 수집은 TCP 포트 하나로 모은다.
  - 분리하는 이유: 수집 코드만 높은 권한으로 돌릴 수 있고, 느린 작업이 본 처리 루프를 막지 않는다.
  - 문서 스스로 "네트워크 프로토콜은 이후 판에서 더 정의한다"고 밝혀 원격 프로토콜 세부는 미완이다.
- **출처**: Kismet "Pcapfile" 데이터소스 — https://www.kismetwireless.net/docs/readme/datasources/pcapfile/ [확인 2026-10-18]
  - 저장된 pcap/pcap-ng 파일을 **같은 데이터소스 계층에서** 재생한다. `realtime=true`는 원래 패킷 간격대로 재생하고, `pps`는 초당 패킷 수 상한이다. 상한이 없으면 최대 속도로 흘러 처리 큐가 넘칠 수 있다.
  - 재생된 패킷은 원래 인터페이스가 아니라 pcapfile 소스 하나에서 온 것으로 보인다.
- **우리에게 적용 (추정)**:
  - 소스 어댑터는 열기 → 설정 → 데이터 보고의 수명주기를 갖고, 실장비와 재생이 같은 인터페이스를 쓴다.
  - 재생 속도는 "실시간 / 배속 / 최대 속도"를 고를 수 있어야 한다.
  - 재생할 때 **원래 observer_id를 보존해야 한다.** Kismet pcapfile처럼 소스 하나로 합치면 위치 계산이 불가능하다.

## 3. ROS 2 메시지·하드웨어 추상화

- **출처**: `std_msgs/Header.msg` — https://github.com/ros2/common_interfaces/blob/rolling/std_msgs/msg/Header.msg [확인 2026-10-18]
  - 시각이 붙는 데이터의 공통 머리말은 `stamp`(초·나노초)와 `frame_id`(좌표계) 두 필드다.
- **출처**: `sensor_msgs` README — https://github.com/ros2/common_interfaces/blob/rolling/sensor_msgs/README.md [확인 2026-10-18]
  - 센서 종류별 표준 메시지(Imu, LaserScan, NavSatFix 등)를 두어, 드라이버가 달라도 소비하는 쪽은 같은 형식을 받는다.
- **출처**: ros2_control mock components — https://github.com/ros-controls/ros2_control/blob/master/hardware_interface/doc/mock_components_userdoc.rst [확인 2026-10-18]
  - 하드웨어 인터페이스 자리에 "아주 단순한 시뮬레이션"인 mock을 꽂아 실물 없이 전체 경로를 시험한다. `disable_commands`로 연결 끊김 같은 고장을 흉내 낼 수 있다.
- 확인 실패: docs.ros.org의 개념 문서와 rosbag 튜토리얼은 봇 차단 페이지(Anubis)가 떠서 읽지 못했다. 아래 rosbag2 저장소 README로 대신 확인했다.
- **우리에게 적용 (추정)**:
  - 관측 이벤트에 "시각 + 어느 센서(좌표)"를 공통 머리말로 둔다.
  - 모달리티(BLE/Wi-Fi)별 필드는 확장 필드로 둔다.
  - 시뮬레이터에 고장 주입(노드 끊김, 하트비트 누락, 큐 넘침)을 넣는다.

## 4. 기록·재생: rosbag2, MCAP

- **출처**: rosbag2 README — https://github.com/ros2/rosbag2 [확인 2026-10-18]
  - `ros2 bag record/play`. 저장 형식은 플러그인 방식이고 기본값은 `mcap`이며 `sqlite3`도 있다. 직렬화 형식도 플러그인으로 바꾼다.
  - 재생 속도는 `rate`로 조절하고(2.0이면 두 배속), 재생 중에는 `/clock`을 내보내 모의 시계를 쓴다. 메시지 순서는 수신 시각과 발행 시각 중 어느 쪽 기준인지 고를 수 있다.
- **출처**: MCAP 명세 — https://mcap.dev/spec [확인 2026-10-18]
  - 시각이 붙은 pub/sub 메시지를 담는 컨테이너다. 레코드는 Schema → Channel(토픽, 인코딩) → Message 순이다.
  - Message에는 `log_time`(기록 시각)과 `publish_time`(발행 시각)이 함께 있고, 발행 시각이 없으면 기록 시각을 넣는다.
  - 메시지 인코딩은 정하지 않으며(serialization-agnostic), 시각 인덱스로 임의 접근할 수 있다.
- **우리에게 적용 (추정)**:
  - 기록 파일에는 **장치 시각(`t_dev_ms`)과 서버 수신 시각을 둘 다** 남긴다. MCAP의 publish_time/log_time 구분과 같은 이유다.
  - 시간 정렬은 이 원본을 보존한 채 나중 단계에서 한다.
  - 재생기는 모의 시계(Clock 포트)를 움직여, 창(window) 계산이 실제 시각에 의존하지 않게 한다.
  - MCAP을 그대로 쓸지는 외부 패키지 금지 규칙(`tools/AGENTS.md`)과 부딪히므로 미결정이다.

## 5. OGC SensorThings API (관측 데이터 모델)

- **출처**: OGC SensorThings API Part 1: Sensing v1.1 (18-088) — https://docs.ogc.org/is/18-088/18-088.html [확인 2026-10-18]
  - 엔티티: Thing, Location, Datastream("같은 ObservedProperty와 Sensor로 묶인 Observation 모음"), Sensor(관측 절차), ObservedProperty, Observation, FeatureOfInterest.
  - Observation의 `phenomenonTime`은 현상이 일어난 시각이고, `resultTime`은 결과가 만들어진 시각이며, `result`는 관측 속성의 추정값이다.
  - 원문 주석에 따르면 자원이 제한된 장치는 시계가 없을 수 있어서, 클라이언트가 시각을 빼고 보내면 서비스가 채울 수 있다.
- **출처**: SensorThings v1.0 (15-078r6) 4.10절 — https://docs.ogc.org/is/15-078r6/15-078r6.html [확인 2026-10-18]
  - Sensor는 "현상을 관측해 관측값을 돌려주는 개체"다.
- **우리에게 적용 (추정)**:
  - 다음처럼 대응시킬 수 있다: 센서 노드는 Thing+Location(모서리 좌표), `observer_id`는 Sensor, 관측 행은 Observation, 장치 시각은 phenomenonTime, 서버 수신 시각은 resultTime.
  - 위치 추정 결과도 같은 모양의 "파생 관측"으로 둘 수 있다.
  - 전체 API(REST, OData)를 구현할 필요는 없고 개념만 빌린다.

## 6. 공통 시사점 요약 (추정)

1. 입력 장치는 포트 하나와 어댑터 여러 개로 다룬다: 실장비, 재생, 시뮬레이터. (Cockburn, Kismet)
2. 이벤트에는 공통 머리말(시각 2종 + 센서 ID)과 모달리티별 확장 필드를 둔다. (ROS Header, MCAP, SensorThings)
3. 기록 → 재생으로 같은 입력을 결정적으로 다시 돌리고, 재생 속도와 시계를 바꿀 수 있게 한다. (rosbag2, Kismet pcapfile)
4. 시뮬레이터로 고장을 주입한다. (ros2_control mock)
5. 수집 프로세스와 분석 프로세스를 분리한다. 권한과 장애를 격리하는 효과가 있다. (Kismet)

## 윤리·개인정보 메모

- 위 사례들은 원본 패킷이나 주소를 그대로 기록하는 것을 전제로 한다(Kismet, rosbag). 우리 기록 형식은 토큰화한 메타데이터만 담는다.
- 재생 파일도 `data/README.md`의 금지 컬럼 규칙을 따른다.
