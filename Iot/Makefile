# AI 안경 식별 연구실 CLI — 처리 로직은 tools/aiglass/ 에 있고 여기서는 인자만 넘긴다.
# 사용법: make help

# 인자는 명령행으로만 받는다(:=). 같은 이름의 환경 변수(예: WSL의 NAME)가 끼어들지 않게 한다.
PY         ?= python3
EXP        := EXP-0000-example
CONFIG     :=
OBS        :=
TRIALS     :=
FIELD      :=
OP         :=
VALUE      :=
FROM       :=
SAVE_AS    :=
KEEP_EMPTY :=
SUBSET     :=
METRIC     := detection_rate
BY         :=
SCOPE      := conditional
IN         :=
OUT        :=
COL        := mac
PORT       :=
SOURCE     := serial
FILE       :=
HTTP       := 8765
ID         :=
DETAIL     := 1
RECORD     := 1
SPEED      := 1
CH         :=
TRAFFIC    :=
DSUM       :=
STATE      :=

# make 명령 원문을 실행 기록(run_manifest.json)에 남긴다.
MAKE_CMD = make $@ EXP=$(EXP)$(foreach v,CONFIG OBS TRIALS FIELD OP VALUE FROM SAVE_AS KEEP_EMPTY SUBSET BY,$(if $($(v)), $(v)=$($(v))))$(if $(filter plot,$@), METRIC=$(METRIC))
AIGLASS  = PYTHONPATH=tools AIGLASS_MAKE_CMD="$(MAKE_CMD)" $(PY) -m aiglass
EXP_ARGS = --exp $(EXP) $(if $(CONFIG),--config $(CONFIG))
IN_ARGS  = $(if $(OBS),--observations $(OBS)) $(if $(TRIALS),--trials $(TRIALS))
need     = $(if $($(1)),,$(error $(1)= 값이 필요합니다. 예: make data-filter EXP=$(EXP) FIELD=distance_m OP=le VALUE=3))

.DEFAULT_GOAL := help
.PHONY: help check data-list data-schema validate example-data preprocess data-filter metrics plot report \
        test all new anonymize live live-summary live-onset live-traffic live-dsum fw-build usb-attach board-id export-iot privacy-check setup-idf board-setup net-setup net-check net-relay hotspot ble-coex-run ble-coex sync-check locate locate-compare clean clean-outputs

help: ## 명령 목록과 인자 안내
	@echo "AI 안경 식별 연구실 CLI   (규칙: AGENTS.md, 상세: README.md)"
	@echo
	@awk 'BEGIN{FS=":.*## "} /^[a-zA-Z_-]+:.*## /{printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo
	@echo "인자 (기본값)"
	@echo "  EXP=$(EXP)   실험 ID (EXP-001 형식도 가능)   CONFIG=  설정 파일 (기본 experiments/<EXP>/config.json)"
	@echo "  FIELD= OP= VALUE=   data-filter 조건. OP: eq ne lt le gt ge in contains (필드 목록: make data-schema EXP=…)"
	@echo "  FROM=   부분집합을 다시 거름   SAVE_AS=  부분집합 이름   KEEP_EMPTY=1  필드가 빈 시행 유지(음성 시행 등)"
	@echo "  SUBSET= metrics/plot/report 를 부분집합에 적용"
	@echo "  METRIC=$(METRIC)  detection_rate precision recall f1 fpr specificity accuracy"
	@echo "          latency_mean latency_median latency_p90 class_precision class_recall class_f1"
	@echo "  BY=     plot x축 (기본: config 의 evaluation.group_by 첫 항목, all 가능)   SCOPE=$(SCOPE)  (class_* 지표: conditional | end_to_end)"
	@echo "  OBS= TRIALS=   원본 CSV 직접 지정 (validate/preprocess)"
	@echo "  live: SOURCE=$(SOURCE) (serial|replay|demo)  PORT=/dev/ttyACM0  FILE=기록.jsonl(replay·live-summary)"
	@echo "        HTTP=$(HTTP)  ID=observer_id  DETAIL=$(DETAIL)  RECORD=$(RECORD)(0=녹화 버튼 끔)  SPEED=$(SPEED)(replay 배속)"
	@echo "        CH=    node_wifi 관측 채널 (예 1 6 11 36). 비우면 노드 기본값(menuconfig, 6)"
	@echo "        DSUM=1     node_wifi 0.3.0+ 데이터 프레임 송신원(토큰)별 창 집계 → make live-dsum, live-onset"
	@echo "        TRAFFIC=1  node_wifi 0.2.0+ 데이터·제어 프레임 수 집계(주소·내용 없음) → make live-traffic"
	@echo "  locate: PHASE=단계(config localization.phases)  FILE=\"센서별 기록.jsonl …\" (따옴표로 여러 개)"
	@echo "  locate-compare: A= B= (기본 localization.compare.a/b)"
	@echo
	@echo "예시 (합성 예시 데이터)"
	@echo "  make data-list"
	@echo "  make data-filter EXP=EXP-0000-example FIELD=distance_m OP=le VALUE=3 KEEP_EMPTY=1"
	@echo "  make metrics EXP=EXP-0000-example SUBSET=distance_m-le-3"
	@echo "  make plot EXP=EXP-0000-example METRIC=detection_rate"
	@echo "  make report EXP=EXP-0000-example"

check: ## 환경·의존성·폴더 구조 확인
	@$(AIGLASS) check

data-list: ## 실험별 원본·전처리·부분집합·결과 목록
	@$(AIGLASS) data-list

data-schema: ## 데이터 스키마, 필터 연산자 (EXP= 를 주면 필터 가능 필드와 값 범위)
	@$(AIGLASS) data-schema $(if $(filter command line,$(origin EXP)),--exp $(EXP))

validate: ## 설정·원본 검증 (스키마, 금지 컬럼, MAC 형태 값)
	@$(AIGLASS) validate $(EXP_ARGS) $(IN_ARGS)

example-data: ## 합성 예시 데이터 재생성 (data_status=synthetic_example 실험만)
	@$(AIGLASS) example-data $(EXP_ARGS)

preprocess: ## 원본 → data/processed/<EXP>/ (검증 포함)
	@$(AIGLASS) preprocess $(EXP_ARGS) $(IN_ARGS)

data-filter: preprocess ## 조건 필터 → data/processed/<EXP>/subsets/<이름>/ (FIELD= OP= VALUE= 필수)
	$(call need,FIELD)$(call need,OP)$(call need,VALUE)
	@$(AIGLASS) data-filter --exp $(EXP) --field "$(FIELD)" --op "$(OP)" --value "$(VALUE)" \
		$(if $(FROM),--from $(FROM)) $(if $(SAVE_AS),--name $(SAVE_AS)) $(if $(KEEP_EMPTY),--keep-empty)

metrics: preprocess ## 탐지·식별 지표 → results/<EXP>/runs/<시각>[__SUBSET]/, latest[__SUBSET]/
	@$(AIGLASS) metrics $(EXP_ARGS) $(if $(SUBSET),--subset $(SUBSET))

plot: ## 저장된 지표로 그래프 → results/<EXP>/latest[__SUBSET]/plots/ (METRIC= BY=)
	@$(AIGLASS) plot --exp $(EXP) --metric $(METRIC) $(if $(BY),--by $(BY)) $(if $(SUBSET),--subset $(SUBSET)) --scope $(SCOPE)

report: ## 최신 지표·그래프로 보고서 초안 → reports/<EXP>/
	@$(AIGLASS) report $(EXP_ARGS) $(if $(SUBSET),--subset $(SUBSET))

test: ## 단위·통합 테스트 (표준 unittest). 합성 예시 데이터가 없으면(새로 받은 저장소) 먼저 만든다
	@[ -f data/raw/EXP-0000-example/observations.csv ] || $(AIGLASS) example-data --exp EXP-0000-example
	@PYTHONPATH=tools $(PY) -m unittest discover -s tests

all: check test metrics ## 확인 → 테스트 → 전처리·지표 → 그래프 → 보고서
	@$(AIGLASS) plot --exp $(EXP) --metric detection_rate
	@$(AIGLASS) report $(EXP_ARGS)

new: ## 템플릿으로 새 실험 생성 (EXP=EXP-001 등 필수)
	@if [ "$(EXP)" = "EXP-0000-example" ]; then echo "오류: EXP=EXP-001 처럼 새 실험 ID를 지정하세요"; exit 1; fi
	@$(AIGLASS) new $(EXP)

anonymize: ## 원본 주소 컬럼 → 실험별 HMAC 토큰 (IN= OUT= COL=mac)
	@if [ -z "$(IN)" ] || [ -z "$(OUT)" ]; then echo "오류: IN=원본.csv OUT=출력.csv 를 지정하세요"; exit 1; fi
	@$(AIGLASS) anonymize --exp $(EXP) --in $(IN) --out $(OUT) --column $(COL)

live: ## 실시간 관측 화면 (SOURCE=serial PORT=…[,…] ID=…[,…] 여러 보드 가능, PORT=tcp:<포트>|udp:<포트> 는 Wi-Fi 보드들(ID 자리 -) | replay FILE=… | demo) → http://127.0.0.1:$(HTTP)/, 녹화 버튼 → data/raw/<EXP>/live/
	@$(AIGLASS) live $(EXP_ARGS) --source $(SOURCE) $(if $(PORT),--port $(PORT)) $(if $(FILE),--file $(FILE)) \
		--http $(HTTP) $(if $(ID),--id $(ID)) $(if $(filter 0,$(DETAIL)),--no-detail) $(if $(filter 0,$(RECORD)),--no-record) --speed $(SPEED) $(if $(CH),--channel $(CH)) $(if $(filter 1,$(TRAFFIC)),--traffic) $(if $(filter 1,$(DSUM)),--dsum)

fw-build: ## 펌웨어 빌드(ESP-IDF v5.5, 역할별 빌드 폴더 분리): ROLE=c3|c5|gw|all (기본 all). board-setup 전에 한 번
	@$(AIGLASS) fw-build --role $(or $(ROLE),all)

usb-attach: ## ESP32 보드를 WSL 에 붙임(usbipd attach, 관리자 불필요). 공유 안 된 보드는 관리자 bind 명령을 안내
	@$(AIGLASS) usb-attach

board-id: ## 보드 식별(C3·C5·게이트웨이): PORT= 만 주면 태그·현재 ID·대장 확인과 다음 ID 제안, ID= 를 주면 중복 검사 → 저장(NVS) → 재시작 확인 → devices/boards.csv·장비 기록 갱신 [FORCE=1]
	$(call need,PORT)
	@$(AIGLASS) board-id --port $(PORT) $(if $(ID),--id $(ID)) $(if $(FORCE),--force)

board-setup: ## 보드 한 대 한 번에(실험실용): 굽기 → ID(대장 중복 검사·저장·재시작 확인) → 실험 키 → C3 는 Wi-Fi 업링크. PORT= ROLE=c3|c5|gw|beacon [ID= (없으면 자동)] C3 는 SSID= HOST= [NETPORT=7777] [NOFLASH=1 FORCE=1]
	$(call need,PORT)$(call need,ROLE)
	@$(AIGLASS) board-setup --exp $(EXP) --port $(PORT) --role $(ROLE) $(if $(ID),--id $(ID)) $(if $(SSID),--ssid "$(SSID)") $(if $(HOST),--host $(HOST)) --net-port $(or $(NETPORT),7777) $(if $(NOFLASH),--no-flash) $(if $(FORCE),--force)

net-setup: ## Wi-Fi 전송 보드(node_ble NET_UPLINK, XIAO C3) 단독 설정: USB 로 SSID·서버·실험 키 저장 (PORT= ID= SSID= HOST= [NETPORT=7777 PROTO=UDP FMT=BIN BATCH=1000 Z=OFF — G-27]), 비밀번호는 입력창. 보드 여러 대는 같은 NETPORT, ID 만 다르게
	$(call need,PORT)$(call need,ID)$(call need,SSID)$(call need,HOST)
	@$(AIGLASS) net-setup --exp $(EXP) --port $(PORT) --id $(ID) --ssid "$(SSID)" --host $(HOST) --net-port $(or $(NETPORT),7777) --proto $(or $(PROTO),UDP) --fmt $(or $(FMT),BIN) --batch-ms $(or $(BATCH),1000) --z $(or $(Z),OFF)

net-relay: ## Windows 핫스팟(192.168.137.1) → WSL 수신기 TCP 중계(UDP=1 이면 UDP)를 Windows Python 으로 실행 (LISTEN=192.168.137.1:7777 TO=127.0.0.1:17777). 그다음 다른 창에서 make live PORT=udp:17777 (UDP=1) 또는 PORT=tcp:17777
	@powershell.exe -NoProfile -Command "py '$$(wslpath -w tools/aiglass/win_relay.py)' --listen $(or $(LISTEN),192.168.137.1:7777) --to $(or $(TO),127.0.0.1:17777) $(if $(filter 1,$(UDP)),--udp)"

hotspot: ## Windows 모바일 핫스팟 켜기·상태(대역·접속 수) [OFF=1 끄기]. 이름·비밀번호·2.4 GHz 는 Windows 설정에서 한 번
	@powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$$(wslpath -w tools/win/hotspot.ps1)" $(if $(filter 1,$(OFF)),-Off)

live-summary: ## 실시간 기록 → 상태 구간별·송신원별 요약 → results/<EXP>/live/<기록>/ (FILE= 필수)
	$(call need,FILE)
	@$(AIGLASS) live-summary $(EXP_ARGS) --file $(FILE)

live-dsum: ## dsum(DSUM=1 기록) → 상태×송신원별 데이터 프레임률·바이트·RSSI, 안경 토큰(watch) 구분 → results/<EXP>/live/dsum/ (FILE= 필수)
	$(call need,FILE)
	@$(AIGLASS) live-dsum $(EXP_ARGS) --file $(FILE)

net-check: ## 다중 센서 수신 검증: 기록 → 센서별 관측 전달률·데이터그램 유실·가용률·재부팅·도착 지연·처리량·보드 손실·동시 관측률 → results/<EXP>/net/<기록>/ (FILE= 필수, 여러 개면 센서 수별 비교 compare/)
	$(call need,FILE)
	@$(AIGLASS) net-check $(EXP_ARGS) --file $(FILE)

ble-coex-run: ## C5 엿듣기 + BLE 업링크 공존 실험 수집: config ble_coex 조건·순서대로 센서·게이트웨이 조작 → data/raw/<EXP>/ble_coex/ (SENSOR= BLOCK= 필수, GW=)
	$(call need,SENSOR)$(call need,BLOCK)
	@$(AIGLASS) ble-coex-run $(EXP_ARGS) --sensor $(SENSOR) $(if $(GW),--gw $(GW)) --block $(BLOCK)

ble-coex: ## 공존 실험 기록 → 창별 기준 비컨 놓침 비율(일련번호)·엿듣기 멈춤·업링크 유실·지연 → results/<EXP>/ble_coex/<기록>/ (FILE= 필수, 여러 개 가능)
	$(call need,FILE)
	@$(AIGLASS) ble-coex $(EXP_ARGS) --file $(FILE)

sync-check: ## 기록의 sync 줄 → 보드별 시각 오프셋(min)·퍼짐·드리프트, 센서→게이트웨이→노트북 연결 → results/<EXP>/sync/<기록>/ (FILE= 필수)
	$(call need,FILE)
	@$(AIGLASS) sync-check $(EXP_ARGS) --file $(FILE)

live-traffic: ## node_wifi traffic 집계(TRAFFIC=1 기록) → 상태별 데이터 프레임률·RSSI 구간·PHY 형식 → results/<EXP>/live/traffic/ (FILE= 필수)
	$(call need,FILE)
	@$(AIGLASS) live-traffic $(EXP_ARGS) --file $(FILE)

live-onset: ## 상태 표시 뒤 새로 나타난 송신원(귀속 후보)·반복 k/N → results/<EXP>/live/onset/ (FILE= 필수, 여러 개 가능, STATE=)
	$(call need,FILE)
	@$(AIGLASS) live-onset $(EXP_ARGS) --file $(FILE) $(if $(STATE),--state $(STATE))

locate: ## 센서별 실시간 기록 → 위치 추정·오차·그래프 → results/<EXP>/locate/<PHASE>/ (PHASE= FILE= 필수)
	$(call need,PHASE)$(call need,FILE)
	@$(AIGLASS) locate $(EXP_ARGS) --phase $(PHASE) --file $(FILE)

locate-compare: ## 두 단계 위치 오차 비교(수정 전 vs 후)·그래프 → results/<EXP>/locate/compare/ (A= B= 선택)
	@$(AIGLASS) locate-compare $(EXP_ARGS) $(if $(A),--a $(A)) $(if $(B),--b $(B))

privacy-check: ## 공유 대상(results·reports·data PROVENANCE·실험 문서)에 설정에 없는 기기 토큰(제3자)이 있는지 점검 — 팀 저장소 커밋 전에
	@$(AIGLASS) privacy-check

setup-idf: ## ESP-IDF v5.5.6 설치·확인(~/esp/esp-idf, esp32c3·esp32c5). apt 패키지는 안내만(sudo)
	@bash tools/setup_idf.sh

export-iot: ## 팀 저장소로 내보내기: DEST=…/S15P31B104/Iot (펌웨어·tools·tests·Makefile, 설정·양식·장비 기록은 docs/, 데이터·키 제외, git 은 안 건드림) [DRY=1 미리보기]
	$(call need,DEST)
	@$(AIGLASS) export-iot --dest $(DEST) $(if $(filter 1,$(DRY)),--dry)

clean: ## 파이썬 캐시 삭제
	@find . -name __pycache__ -type d -prune -exec rm -rf {} +
	@echo "캐시 삭제 완료"

clean-outputs: ## 지정 실험의 파생 산출물 삭제 (data/processed/<EXP>, results/<EXP>; 원본·보고서 유지)
	rm -rf data/processed/$(EXP) results/$(EXP)
