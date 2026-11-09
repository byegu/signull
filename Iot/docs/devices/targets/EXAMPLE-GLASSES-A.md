# 대상 기기: EXAMPLE-GLASSES-A  ⚠ 가상 예시 기기

> **실제 제품이 아니다.** EXP-0000-example 의 합성 데이터 생성과 파이프라인 시연에만 쓰는 가상 기기이며,
> 아래 특징 값은 모두 임의로 정한 가짜 값이다(0xFFFF 는 Bluetooth SIG가 테스트용으로 예약한 Company ID).
> 실제 기기는 `templates/device_target.md` 를 복사해 새로 작성한다.

| 항목 | 내용 |
|---|---|
| 레이블 | EXAMPLE-GLASSES-A |
| 제조사 / 모델 | (가상) |
| 펌웨어 | EXAMPLE |

## 작동 상태 정의 (가상)

| 상태 | 정의 |
|---|---|
| idle | 착용 대기, 동반 앱 연결 유지 |
| active | 촬영/동기화 등 활발한 무선 활동 |

## 합성 신호 특징 (가짜 값)

| 관측 방식 | 특징 |
|---|---|
| BLE | Company ID 0xFFFF, 서비스 UUID FFF0, ADV_IND |
| Wi-Fi | probe_req, OUI 문자열 EXAMPLE-OUI-A |
