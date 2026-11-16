"""V1 통합 시험 픽스처(가짜 MQTT 브로커, 가짜 서비스 콜백 서버, 합성 up 묶음, 실측 재생 변환기).

제품 코드에 결합하지 않는다. 공개 계약(`glasspipe.contract`)과 외부 경계(MQTT up 형식, 사건 PUT 본문)만 쓴다.
합성 데이터는 모두 `data_status=synthetic` 이며 정확도 근거로 쓰지 않는다.
"""
