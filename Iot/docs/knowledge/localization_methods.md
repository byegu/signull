# RSSI 기반 실내 위치 추정 방법과 평가 — 근거 정리

> 작성 2026-10-18. 계획 문서 [`../docs/planning/localization.md`](../docs/planning/localization.md) 의 근거다.
> 표기(`knowledge/AGENTS.md`): **[출처]** 원문을 열어 확인한 내용 / **[관찰 EXP-…]** 이 연구실 실험 / **[추정]** 판단·미확인.
> 이 연구실의 관찰은 아직 없다. 아래 수치는 모두 다른 환경의 문헌 값이며 우리 구역(4 m × 4 m, 모서리 센서 4개)의 기대 성능이 아니다.
> 추적 관련 내용은 데이터 설계·위험 이해 목적만 다룬다. 사람 위치 추적에 쓰지 않는다.

## 1. RSSI와 경로손실 모델

- RSSI는 칩 제조사가 정한 상대 지표이고 RSS와 혼동되곤 한다. 단순 경로손실 모델 `RSSI = −10 n log10(d) + A` 에서 n은 경로손실 지수(자유공간 2 ~ 실내 4), A는 기준 거리에서의 RSSI다. [출처: Zafari et al. 2019, §II-A]
- RSS 방식은 단순·저비용이지만 비가시선 감쇠와 다중경로 페이딩에 의한 큰 변동 때문에 정확도가 낮고, 필터·평균으로 완화해도 높은 정확도는 어렵다고 정리한다. [출처: Zafari et al. 2019]
- 센서(기준점)들이 대상의 RSS를 재는 구성(네트워크 기반)은 중앙 처리기나 앵커 간 통신이 필요하다 — 우리 구성(모서리 센서 → 서버)이 이 경우다. [출처: Zafari et al. 2019]

## 2. 방법별 근거

### 가중 중심(WCL)
- 추정 위치 = Σ wᵢ Lᵢ / Σ wᵢ, wᵢ = (Pᵢ − P_min) (dB 척도 선형 가중). 경로손실 지수 사전 추정이 필요 없고 항상 해를 낸다. [출처: Wang et al. 2010]
- 대상이 영역 경계에 가까우면 **중심 쪽으로 편향**된다. 차폐(shadowing)가 약 2.5 dB 미만이면 삼변측량이 더 정확하고, 그보다 크면 WCL이 더 강건하다(해당 논문의 모델·조건 기준). [출처: Wang et al. 2010]
- 4 m 구역에서 가장자리·꼭짓점 격자점의 오차가 커질 수 있다. [추정]

### Min-max(경계 상자)
- 앵커마다 [xₐ ± dₐ, yₐ ± dₐ] 상자를 만들고 교집합의 중심을 위치로 한다. 삼변측량보다 연산이 싸다. [출처: Langendoen & Reijers 2003, §2.3.2]
- 거리 편향에 둔감하고, 위치가 상자로 제한돼 큰 이상치가 생기지 않는다. 거리 추정이 정확하면 삼변측량이 낫고, 거리 오차 표준편차가 커지면(그 논문 시뮬레이션에서 10% 초과) min-max가 유리하다. [출처: Langendoen & Reijers 2003]
- 대상이 기준 노드가 둘러싼 영역 밖에 있으면 오차가 크게 늘고, 장애물에 의한 RSSI 변동이 오차를 키운다(실험실 실측). [출처: Booranawong et al. 2020]
- 위치 알고리즘 중 어느 하나가 모든 조건에서 최선은 아니다. [출처: Langendoen & Reijers 2003]

### 삼변측량
- RSSI로 추정한 거리 3개 이상과 기하 계산으로 위치를 구한다. [출처: Zafari et al. 2019]
- 일관성 없는 거리 집합에서 잔차가 작은 이상치를 낼 수 있다. [출처: Langendoen & Reijers 2003]

### 지문(fingerprinting)과 확률적 방법
- 오프라인 단계에서 위치별 RSSI를 수집하고 온라인 측정과 비교한다. 확률적 방법은 P(O|L)을 히스토그램·커널·가우시안으로 모델링하고 기준점 독립을 가정하면 우도를 곱한다. kNN은 신호 공간 거리로 k개 최근접 위치를 평균하며 가중/비가중이 있다. [출처: Zafari et al. 2019]
- BLE 비컨 지문: 약 600 m²에 비컨 19개, 조밀 배치(30 m²당 1개)에서 95% 오차 < 2.6 m, 낮은 밀도(100 m²당 1개)에서 < 4.8 m, 같은 장소 Wi-Fi는 < 8.5 m. BLE는 빠른 페이딩에 취약. [출처: Faragher & Harle 2015 초록]
- 우리 구성은 송신기가 대상(안경)이고 수신기가 모서리에 있는 반대 구조라 위 수치를 옮길 수 없다. 비컨으로 만든 지문 지도가 다른 송신기(안경)에 맞는지 **미확인**. [추정]

### 시간 필터(칼만, 입자 필터)
- BLE 태그를 수신기들로 추적하는 시스템에서 칼만 필터로 RSSI를 평활한 뒤 입자 필터로 위치를 추정, 기존 방식 대비 정확도 24.1% 개선과 중앙값 1.16 m를 보고(COTS 시험대; 공간 크기·수신기 수는 초록에 없음). [출처: Shen et al. 2020 초록]
- 필터 비교 연구들은 조건이 달라 결과가 엇갈린다(검색 요약 수준, 원문 미확인). [추정]

## 3. BLE RSSI 변동 요인

- 광고 채널별로 RSS가 다르고, 소비자 장치는 채널을 합쳐 보고해 분산이 커진다. 합성 분산이 단일 채널 분산과 1 dBm 이내인 경우는 10%뿐이었고, 채널별 신호 지도를 쓰면 정확도가 최대 3 m 개선되었다. [출처: Powar et al. 2017 초록]
- 채널 37/38/39(2402/2426/2480 MHz)는 채널 이득·다중경로 차이로 수신 전력이 다르다. 사람 몸 차폐는 세 채널을 **함께** 떨어뜨리고, 다중경로 페이딩은 한 채널만 떨어뜨릴 수 있다. 차폐 영향은 장애물이 수신기에서 멀수록 작다. 6 m × 11 m 빈 방, 벽마다 송신기 1개(4개), 20 ms 광고. [출처: Naghdi & O'Keefe 2020]
- 위 논문은 차폐 감쇠량을 dB 수치로 제시하지 않는다. [출처: Naghdi & O'Keefe 2020]
- 사용자의 방향(몸이 향하는 쪽)에 따른 RSS 차이를 다룬 1차 자료는 이번에 확인하지 못했다(2차 인용만 봄) → **미확인**.
- ESP32-C3 스캔 결과가 수신 채널을 알려주는지 **미확인** — 채널별 처리 가능 여부를 정한다.
- 안경은 착용자 머리에 있으므로 몸 차폐·방향 영향을 받을 것이다. [추정]

## 4. 보정

- 경로손실 모델은 기준 거리 RSSI(A)와 지수(n)를 알아야 거리로 바꿀 수 있다. [출처: Zafari et al. 2019]
- 알려진 위치의 참조 태그로 보정하는 방식의 선행 사례로 LANDMARC가 알려져 있다. 서지만 확인했고 방법 세부는 **미확인**. [출처: Ni et al. 2004 서지]
- 비컨과 안경의 송신 출력·안테나 차이로 A가 달라질 수 있어, 비컨 보정을 안경에 그대로 적용할 수 있는지는 실측으로 확인해야 한다. [추정]

## 5. BLE와 Wi-Fi 결합

- 이번 조사에서 동료 심사를 거친 RSSI 결합 실측 근거를 확인하지 못했다. 검색에 나온 결합 이득 수치는 시뮬레이션이나 프리프린트였고 원문을 열지 않았다 → **미확인**.

## 6. 평가 표준과 지표

- ISO/IEC 18305:2016 "Real time locating systems — Test and evaluation of localization and tracking systems": 위치·추적 시스템의 성능 지표와 시험 시나리오를 정하고 결과 제시 방법을 안내하며 주로 실내를 대상으로 한다(1판, 2016-11-01, 76쪽). 본문은 유료라 **미확인**. [출처: IEC webstore]
- 표준 편집자(Moayeri)의 설명: 표준 지표는 시험점(정답)에 대한 **점 오차의 통계**다. 오차 벡터 평균(시스템 편향)·공분산 같은 개발자용 지표가 있고, 많은 연구가 수평·수직·3D 오차 크기의 평균을 쓰며, PNT 분야는 RMS와 CDF의 x% 지점을 쓴다. 정확도 외에 갱신률, 동시 추적 수, 지연, 구역·층 정답 확률 등이 논의된다. 경로 기반 지표(Fréchet 거리)는 표준에 없다. [출처: Moayeri 2021]
- 같은 글에서 비평자(Potortì et al. 2018)는 지표를 소수(분위수 중심)로 줄이자고 했고 편집자는 하나로 줄이는 데 반대했다 — 지표 선택이 정해진 합의는 아니다. [출처: Moayeri 2021, 비평 원문은 미확인]
- 이 연구실 적용: 오차 중앙값·p90과 함께 가용률을 반드시 보고(미산출 단위 제외에 따른 낙관 편향 방지) — `knowledge/metrics.md` 의 지연 지표 원칙과 같다. [추정]

## 출처

- Zafari, F., Gkelias, A., Leung, K. K. (2019). A Survey of Indoor Localization Systems and Technologies. *IEEE Communications Surveys & Tutorials* 21(3), 2568–2599. DOI 10.1109/COMST.2019.2911558; arXiv:1709.01015 [확인 2026-10-18]
- Faragher, R., Harle, R. (2015). Location Fingerprinting With Bluetooth Low Energy Beacons. *IEEE JSAC* 33(11), 2418–2428. DOI 10.1109/JSAC.2015.2430281. https://www.cl.cam.ac.uk/~rkh23/site/publication/pub42 [확인 2026-10-18]
- Powar, J., Gao, C., Harle, R. (2017). Assessing the impact of multi-channel BLE beacons on fingerprint-based positioning. IPIN 2017, 1–8. DOI 10.1109/IPIN.2017.8115871. https://www.repository.cam.ac.uk/handle/1810/297672 [확인 2026-10-18]
- Naghdi, S., O'Keefe, K. (2020). Detecting and Correcting for Human Obstacles in BLE Trilateration Using Artificial Intelligence. *Sensors* 20(5), 1350. DOI 10.3390/s20051350. https://pmc.ncbi.nlm.nih.gov/articles/PMC7085643/ [확인 2026-10-18]
- Wang, J., Urriza, P., Han, Y., Čabrić, D. (2010). Weighted Centroid Localization Algorithm: Theoretical Analysis and Distributed Implementation. arXiv:1011.2313 [확인 2026-10-18]
- Langendoen, K., Reijers, N. (2003). Distributed localization in wireless sensor networks: a quantitative comparison. *Computer Networks* 43(4), 499–518. DOI 10.1016/S1389-1286(03)00356-6 [확인 2026-10-18]
- Booranawong, A., Sengchuai, K., Jindapetch, N., Saito, H. (2020). An investigation of min-max method problems for RSSI-based indoor localization: Theoretical and experimental studies. *Engineering and Applied Science Research* 47(3), 313–325. https://ph01.tci-thaijo.org/index.php/easr/article/view/234566 [확인 2026-10-18]
- Shen, Y., Hwang, B., Jeong, J. P. (2020). Particle Filtering-Based Indoor Positioning System for Beacon Tag Tracking. *IEEE Access* 8, 226445–226460. DOI 10.1109/ACCESS.2020.3045610 [확인 2026-10-18]
- Moayeri, N. (2021). Response to "Evaluation of Indoor Localisation Systems: Comments on the ISO/IEC 18305 Standard". IPIN 2021 WiP Proceedings (CEUR-WS). https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=932486 [확인 2026-10-18]
- ISO/IEC 18305:2016. https://webstore.iec.ch/publication/26165 [확인 2026-10-18, 서지·범위만]
- Ni, L. M., Liu, Y., Lau, Y. C., Patil, A. P. (2004). LANDMARC: Indoor Location Sensing Using Active RFID. *Wireless Networks* 10(6), 701–710. DOI 10.1023/B:WINE.0000044029.06344.dd [확인 2026-10-18, 서지만]
