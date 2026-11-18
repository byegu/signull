#!/bin/sh -eu
# CD. 러너가 배포 대상 EC2 안에서 shell executor 로 돌기 때문에
# scp 도, 이미지 레지스트리도, 새 sudo 권한도 필요 없습니다.
#
#   infra/deploy.sh dev|prod
#
# 산출물(bootJar, frontend/dist)은 부르는 쪽이 이미 만들어 뒀다고 봅니다.
# 비밀값·포트는 /srv/signull/<env>/.env 에 있습니다. 서버 1회 설정은 docs/infra-setup.md.
env=$1
case "$env" in
  dev) dev_proctor_enabled=true ;;
  prod) dev_proctor_enabled=false ;;
  *) echo "배포 환경은 dev 또는 prod여야 합니다."; exit 1 ;;
esac
dir=/srv/signull/$env

test -f "$dir/.env" || {
  echo "$dir/.env 가 없습니다. docs/infra-setup.md 의 '서버 1회 설정'을 먼저 하세요."
  exit 1
}

# bootJar 외에 -plain.jar 이 같이 남을 수 있어 그것만 걸러냅니다.
jar=$(ls backend/build/libs/*.jar 2>/dev/null | grep -v -- '-plain' | head -1)
test -n "$jar" || { echo "backend/build/libs 에 jar 이 없습니다."; exit 1; }

# 배포 후 수동 compose up에서도 같은 환경으로 기동할 수 있도록 값을 고정합니다.
if ! grep -Fq -- '"--signull.dev-proctor.enabled=false"' infra/compose.server.yml; then
  echo "서버 Compose 템플릿에 개발 감독관 로그인 기본값(false)이 없습니다."
  exit 1
fi
compose=$(sed "s/--signull[.]dev-proctor[.]enabled=false/--signull.dev-proctor.enabled=$dev_proctor_enabled/" infra/compose.server.yml)
if ! printf '%s\n' "$compose" | grep -Fq -- "\"--signull.dev-proctor.enabled=$dev_proctor_enabled\""; then
  echo "서버 Compose의 개발 감독관 로그인 설정을 확인할 수 없습니다."
  exit 1
fi
printf '%s\n' "$compose" > "$dir/compose.yaml"

# MQTT 브로커(S15P31B104-204). compose.server.yml 의 profile "mqtt" 로 켜고 끕니다.
#   dev : 비밀번호 파일이 있으면 켭니다. 없으면 경고만 하고 브로커 없이 배포를 계속합니다.
#   prod: 기본으로 끕니다. .env 에 MQTT_ENABLED=true 를 두면 켜고, 그때는 파일이 꼭 있어야 합니다.
# 계정·인증서 준비는 docs/infra-setup.md 의 "MQTT 브로커"와 infra/mosquitto/README.md.
env_value() { sed -n "s/^$1=//p" "$dir/.env" | tail -1; }
mqtt_conf_changed=
case "$env" in
  dev) mqtt_wanted=true ;;
  prod) mqtt_wanted=$(env_value MQTT_ENABLED) ;;
esac
mqtt=
if [ "$mqtt_wanted" = true ]; then
  # Compose 와 같이 상대 경로는 /srv/signull/<env> 기준입니다.
  passwd=$(env_value MQTT_PASSWD_FILE)
  passwd=${passwd:-./mqtt/passwd}
  case "$passwd" in /*) ;; *) passwd="$dir/${passwd#./}" ;; esac
  if [ -f "$passwd" ]; then
    mqtt=mqtt
    mkdir -p "$dir/mosquitto"
    # 플러그인(S15P31B104-207)·리스너·TLS 설정은 HUP 으로 다시 읽히지 않습니다. 복사하기 전에
    # 직전 배포본과 비교해 바뀌었으면(처음이면) 아래에서 브로커를 다시 시작합니다.
    if cmp -s infra/mosquitto/mosquitto.server.conf "$dir/mosquitto/mosquitto.server.conf"; then
      mqtt_conf_changed=
    else
      mqtt_conf_changed=true
    fi
    cp infra/mosquitto/mosquitto.server.conf infra/mosquitto/acl.server "$dir/mosquitto/"
  elif [ "$env" = dev ]; then
    echo "경고: MQTT 비밀번호 파일($passwd)이 없어 브로커 없이 배포합니다. 게이트웨이 수신은 안 됩니다."
  else
    echo "MQTT_ENABLED=true 인데 MQTT 비밀번호 파일($passwd)이 없습니다."
    exit 1
  fi
else
  echo "$env: MQTT 브로커를 띄우지 않습니다(MQTT_ENABLED=true 가 아님)."
fi
# 센서 중계기(S15P31B104-205). 브로커가 켜질 때만 profile "sensor-bridge" 를 더합니다.
# .env 값이나 infra/sensor-bridge/ 파일이 없으면 경고만 하고 중계기 없이 배포를 계속합니다.
# .env 값은 있는지만 보고 출력하지 않습니다. 설명은 docs/infra-setup.md 의 "센서 중계기".
bridge=
if [ -n "$mqtt" ]; then
  bridge_missing=
  for key in SIGNULL_ENV CONTROL_SERVICE_TOKEN SENSOR_BRIDGE_MQTT_PASSWORD; do
    [ -n "$(env_value "$key")" ] || bridge_missing="$bridge_missing $key"
  done
  if [ -n "$bridge_missing" ]; then
    echo "경고: .env 에 중계기 값이 비어 있어 중계기 없이 배포합니다:$bridge_missing"
  elif [ ! -f infra/sensor-bridge/bridge.py ] || [ ! -f infra/sensor-bridge/requirements.txt ]; then
    echo "경고: infra/sensor-bridge/bridge.py·requirements.txt 가 없어 중계기 없이 배포합니다."
  elif mkdir -p "$dir/sensor-bridge" &&
    cp infra/sensor-bridge/bridge.py infra/sensor-bridge/requirements.txt "$dir/sensor-bridge/"; then
    bridge=sensor-bridge
  else
    echo "경고: $dir/sensor-bridge/ 에 복사하지 못해 중계기 없이 배포합니다. 폴더 소유자를 확인하세요."
  fi
fi

# 안경 탐지 분석기(S15P31B104-213). 브로커가 켜질 때만 profile "glasses" 를 더합니다. 기본은 꺼짐입니다.
#   .env 에 GLASSPIPE_DETECT_BUNDLE_ID 가 없으면 조용히 건너뜁니다.
#   있으면 나머지 값·번들 manifest(sha256 일치)·소스를 확인하고, 하나라도 빠지면 경고만 하고 건너뜁니다.
#   (분석기 자체는 번들이 없으면 /readyz 503 으로 대기하지만, 배포는 manifest 가 있을 때만 켭니다.)
# 이미지는 api 를 멈추기 전에 여기서 빌드합니다. 빌드가 실패해도 API 배포는 계속합니다.
# 설명은 docs/infra-setup.md 의 "안경 탐지 분석기"와 infra/glasses-analyzer/README.md.
glasses=
# 맵 매핑 파일(선택). 형식이 틀리면 분석기가 exit 2 로 재시작을 반복하므로 미리 봅니다. 없으면 통과.
gp_map_check() {
  gp_map=$(env_value GLASSPIPE_FPMAP_MAP_FILE)
  [ -z "$gp_map" ] && return 0
  case "$gp_map" in /config/*) ;; *) return 1 ;; esac
  python3 -c 'import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
sys.exit(0 if isinstance(d,dict) and all(isinstance(k,str) and k and isinstance(v,str) and v for k,v in d.items()) else 1)' \
    "$dir/glasses/config/${gp_map#/config/}" >/dev/null 2>&1
}
# 시연 모드(S15P31B104-230, 선택). 켰는데 안경 ID 가 없거나 형식·가중 값이 틀리면 분석기가 exit 2 이므로 미리 봅니다.
# 값(ID)은 출력하지 않습니다. 꺼져 있으면 통과.
gp_demo_check() {
  case "$(env_value GLASSPIPE_DEMO_MODE | tr 'A-Z' 'a-z')" in ''|0|false|no|off) return 0 ;; 1|true|yes|on) ;; *) return 1 ;; esac
  gp_demo_file=$(env_value GLASSPIPE_DEMO_TOKENS_FILE)
  case "$gp_demo_file" in '') ;; /config/*) gp_demo_file="$dir/glasses/config/${gp_demo_file#/config/}" ;; *) return 1 ;; esac
  python3 -c 'import json,re,sys
toks=re.split(r"[\s,]+",sys.argv[1])
if sys.argv[2]:
    t=open(sys.argv[2],encoding="utf-8").read()
    toks+=[str(x) for x in json.loads(t)] if t.lstrip().startswith("[") else [l.split("#",1)[0].strip() for l in t.splitlines()]
toks=[x.strip().lower() for x in toks if x.strip()]
r=float(sys.argv[3] or 2.0); b=float(sys.argv[4] or 5.0)
sys.exit(0 if toks and all(re.fullmatch("[0-9a-f]{16}",x) for x in toks) and r>=0 and b>r else 1)' \
    "$(env_value GLASSPIPE_DEMO_TOKENS)" "$gp_demo_file" "$(env_value GLASSPIPE_DEMO_THRESHOLD_RAISE)" \
    "$(env_value GLASSPIPE_DEMO_TOKEN_BONUS)" >/dev/null 2>&1
}
if [ -n "$mqtt" ]; then
  gp_bundle=$(env_value GLASSPIPE_DETECT_BUNDLE_ID)
  gp_manifest="$dir/glasses/bundles/detect/$gp_bundle/bundle_manifest.json"
  gp_src="$dir/glasses/src"
  gp_missing=
  # 분석기는 prod 에서 API 주소·토큰·MQTT 비밀번호·번들 ID·sha256 중 하나라도 없으면 시작을 거부(exit 2)하므로
  # 여기서 먼저 걸러 재시작 반복을 막습니다. API 주소는 compose 에 고정입니다. 비밀은 _FILE 변형도 인정합니다.
  for key in SIGNULL_ENV GLASSPIPE_DETECT_BUNDLE_SHA256; do
    [ -n "$(env_value "$key")" ] || gp_missing="$gp_missing $key"
  done
  [ -n "$(env_value GLASSES_ANALYZER_MQTT_PASSWORD)$(env_value GLASSPIPE_MQTT_PASSWORD_FILE)" ] ||
    gp_missing="$gp_missing GLASSES_ANALYZER_MQTT_PASSWORD"
  # API 토큰은 compose 가 넘기는 CONTROL_SERVICE_TOKEN(api 가 비교하는 값)이거나 그 값을 담은 _FILE 입니다.
  [ -n "$(env_value GLASSPIPE_API_TOKEN_FILE)$(env_value CONTROL_SERVICE_TOKEN)" ] ||
    gp_missing="$gp_missing CONTROL_SERVICE_TOKEN"
  # 예전 안내의 전용 키는 더는 쓰이지 않습니다. 남아 있으면 헷갈리지 않게 알려 줍니다(값은 출력하지 않음).
  [ -z "$(env_value GLASSES_ANALYZER_API_TOKEN)" ] ||
    echo "참고: .env 의 GLASSES_ANALYZER_API_TOKEN 은 쓰이지 않습니다(분석기는 CONTROL_SERVICE_TOKEN 을 씁니다). 줄을 지워도 됩니다."
  if [ -z "$gp_bundle" ]; then
    echo "$env: 안경 분석기를 띄우지 않습니다(.env 에 GLASSPIPE_DETECT_BUNDLE_ID 가 없음)."
  elif [ -n "$gp_missing" ]; then
    echo "경고: .env 에 안경 분석기 값이 비어 있어 분석기 없이 배포합니다:$gp_missing"
  elif printf '%s' "$gp_bundle" | grep -q '[^A-Za-z0-9._-]' || [ "${gp_bundle#.}" != "$gp_bundle" ]; then
    echo "경고: GLASSPIPE_DETECT_BUNDLE_ID 는 영문·숫자·._- 만 씁니다. 분석기 없이 배포합니다."
  elif ! case "$(env_value GLASSPIPE_CONTEXT_SOURCE | tr 'A-Z' 'a-z')" in ''|api|file) true ;; *) false ;; esac; then
    echo "경고: GLASSPIPE_CONTEXT_SOURCE 는 비우거나 api|file 이어야 합니다. 분석기 없이 배포합니다."
  elif ! gp_map_check; then
    echo "경고: GLASSPIPE_FPMAP_MAP_FILE 이 /config/ 아래 {roomId: fpmapId} JSON 파일이 아니어서 분석기 없이 배포합니다."
  elif ! gp_demo_check; then
    echo "경고: 시연 모드(GLASSPIPE_DEMO_MODE)를 켰지만 안경 ID·파일·가중 값이 올바르지 않아 분석기 없이 배포합니다."
  elif [ ! -f "$gp_manifest" ]; then
    echo "경고: 번들 manifest($gp_manifest)가 없어 분석기 없이 배포합니다."
  elif [ "$(sha256sum "$gp_manifest" | cut -d' ' -f1)" != "$(env_value GLASSPIPE_DETECT_BUNDLE_SHA256 | tr 'A-F' 'a-f')" ]; then
    echo "경고: 번들 manifest sha256 이 .env 의 GLASSPIPE_DETECT_BUNDLE_SHA256 과 달라 분석기 없이 배포합니다."
  elif [ ! -f infra/glasses-analyzer/Dockerfile ] || [ ! -f ai/glasses-pipeline/requirements.txt ] ||
    [ ! -d ai/glasses-pipeline/glasspipe ] || [ ! -d ai/ble-detect/bledetect ]; then
    echo "경고: 분석기 소스(infra/glasses-analyzer, ai/glasses-pipeline, ai/ble-detect/bledetect)가 없어 분석기 없이 배포합니다."
  elif ! { mkdir -p "$gp_src/infra/glasses-analyzer" "$gp_src/ai/glasses-pipeline" "$gp_src/ai/ble-detect" "$dir/glasses/config" &&
    cp infra/glasses-analyzer/Dockerfile infra/glasses-analyzer/Dockerfile.dockerignore "$gp_src/infra/glasses-analyzer/" &&
    cp ai/glasses-pipeline/requirements.txt "$gp_src/ai/glasses-pipeline/" &&
    rsync -a --delete --exclude=__pycache__/ ai/glasses-pipeline/glasspipe/ "$gp_src/ai/glasses-pipeline/glasspipe/" &&
    rsync -a --delete --exclude=__pycache__/ ai/ble-detect/bledetect/ "$gp_src/ai/ble-detect/bledetect/"; }; then
    echo "경고: $gp_src 에 복사하지 못해 분석기 없이 배포합니다. 폴더 소유자를 확인하세요."
  # 분석기는 mosquitto(profile mqtt)에 depends_on 이 있어 mqtt 도 켜야 Compose 가 설정을 받는다.
  # glasses 만 켜면 "depends on undefined service mosquitto: invalid compose project" 로 빌드가 실패한다
  elif ! (cd "$dir" && docker compose --profile mqtt --profile glasses build glasses-analyzer); then
    echo "경고: 안경 분석기 이미지 빌드에 실패해 분석기 없이 배포합니다."
  else
    glasses=glasses
  fi
fi

# 환경 변수가 .env 의 COMPOSE_PROFILES 보다 우선합니다. 비어 있으면 브로커는 뜨지 않습니다.
COMPOSE_PROFILES=$mqtt${bridge:+,$bridge}${glasses:+,$glasses}
export COMPOSE_PROFILES

# 먼저 멈춥니다. 두 가지 이유가 있습니다.
#  1. docker compose up -d 는 "설정"이 바뀌어야 컨테이너를 다시 만듭니다. jar 은
#     바인드 마운트라 파일만 바뀌고 설정은 그대로여서, 멈추지 않으면 새 jar 을
#     올려놓고도 옛 JVM 이 계속 돕니다. 파이프라인은 초록인데 서버는 옛 코드가 됩니다.
#  2. 도는 JVM 밑에서 jar 을 덮어쓰면 아직 안 읽은 클래스를 로딩할 때 깨집니다.
(cd "$dir" && docker compose stop api) || true

# 새 jar 이 못 뜨면 되돌릴 수 있게 직전 것을 남깁니다. 위에서 이미 멈췄으므로
# 되돌릴 때도 이 파일만 다시 덮으면 됩니다.
test -f "$dir/app.jar" && cp "$dir/app.jar" "$dir/app.jar.prev"

cp "$jar" "$dir/app.jar"
rsync -a --delete frontend/dist/ "$dir/web/"

cd "$dir"
docker compose up -d --remove-orphans

if [ -n "$mqtt" ] && [ -n "$mqtt_conf_changed" ]; then
  # 브로커 설정 파일이 바뀌었습니다. 다시 시작해야 플러그인·리스너가 반영됩니다.
  # 게이트웨이 연결이 잠깐 끊기고 재접속합니다. 실패해도 API 배포는 막지 않습니다.
  echo "MQTT 브로커 설정이 바뀌어 브로커를 다시 시작합니다."
  docker compose restart mosquitto >/dev/null 2>&1 ||
    echo "경고: MQTT 브로커를 다시 시작하지 못했습니다. 서버에서 docker compose restart mosquitto 를 확인하세요."
elif [ -n "$mqtt" ]; then
  # 계정·ACL 파일만 바뀌면 컨테이너가 다시 만들어지지 않으므로 다시 읽게 합니다(연결은 유지).
  docker compose kill -s HUP mosquitto >/dev/null 2>&1 || true
else
  # 브로커를 끈 뒤에도 예전 컨테이너가 남아 포트를 잡고 있지 않게 치웁니다. 데이터 볼륨은 남깁니다.
  docker compose rm -sf mosquitto >/dev/null 2>&1 || true
fi
if [ -n "$bridge" ]; then
  # 소스는 읽기 전용 바인드 마운트라 파일만 바뀌면 옛 코드가 계속 돕니다. 다시 시작합니다.
  docker compose restart sensor-bridge >/dev/null 2>&1 || true
else
  # 중계기를 뺀 배포에서는 브로커와 같은 방식으로 남은 컨테이너를 치웁니다.
  docker compose rm -sf sensor-bridge >/dev/null 2>&1 || true
fi
if [ -n "$glasses" ]; then
  # 새로 빌드한 이미지면 up 이 컨테이너를 다시 만듭니다. 이 라벨의 옛 이미지만 치웁니다.
  docker image prune -f --filter label=org.signull.service=glasses-analyzer >/dev/null 2>&1 || true
else
  docker compose rm -sf glasses-analyzer >/dev/null 2>&1 || true
fi

# 새 jar 보다 먼저 뜬 컨테이너면 재시작이 안 된 겁니다. 헬스체크는 이걸 못 잡습니다 —
# 옛 코드도 200 을 주기 때문입니다. 위의 stop 이 사라지면 여기서 걸립니다.
jar_at=$(stat -c %Y app.jar)
api_at=$(date -d "$(docker inspect -f '{{.State.StartedAt}}' "$(docker compose ps -q api)")" +%s)
if [ "$api_at" -lt "$jar_at" ]; then
  echo "api 컨테이너가 새 jar 보다 먼저 떴습니다. 옛 코드가 돌고 있습니다."
  exit 1
fi

# docker 는 컨테이너가 떴다는 것만 알려줍니다. 앱이 부팅에 실패해도 성공을 돌려줍니다.
# 헬스체크까지 봐야 "파이프라인은 초록인데 서버는 죽어 있음"을 막습니다.
url="http://$(docker compose port api 8080)/actuator/health"
i=0
while [ "$i" -lt 60 ]; do
  if curl -fsS "$url" >/dev/null 2>&1; then
    # 브로커는 API 헬스체크와 별개입니다. dev 배포를 막지 않고 경고만 냅니다.
    if [ -n "$mqtt" ] && [ -z "$(docker compose ps -q --status running mosquitto 2>/dev/null)" ]; then
      echo "경고: MQTT 브로커가 돌고 있지 않습니다. 인증서·비밀번호 파일 권한을 확인하세요."
      docker compose logs --tail=30 mosquitto || true
    fi
    # 분석기 readiness(모델 검증·브로커 연결·전송 준비)는 처음에는 경고만 냅니다(배포 실패 아님).
    if [ -n "$glasses" ]; then
      j=0
      until docker compose exec -T glasses-analyzer python -c \
        "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8090/readyz',timeout=4)" >/dev/null 2>&1; do
        j=$((j + 1))
        if [ "$j" -ge 30 ]; then
          echo "경고: 안경 분석기가 60초 안에 ready 가 되지 않았습니다. /readyz 이유와 로그를 확인하세요."
          docker compose logs --tail=50 glasses-analyzer || true
          break
        fi
        sleep 2
      done
    fi
    echo "$env 배포 완료 ($url)"
    exit 0
  fi
  i=$((i + 1))
  sleep 2
done

echo "헬스체크가 2분 동안 응답하지 않았습니다: $url"
docker compose logs --tail=80 api

# 여기까지 왔으면 api 는 멈춰 있거나 부팅에 실패한 상태입니다. 그대로 두면 서비스가
# 내려간 채 파이프라인만 끝납니다. 직전 jar 으로 되돌려 최소한 살려 둡니다.
#
# 한계: 스키마는 되돌아가지 않습니다. Flyway 가 이미 새 migration 을 적용했다면
# 옛 jar 은 ddl-auto: validate 에서 멈춰 이것도 못 뜹니다. 그때는 사람이 봐야 합니다.
if [ -f app.jar.prev ]; then
  echo "직전 jar 으로 되돌립니다. 스키마는 되돌아가지 않습니다."
  docker compose stop api || true
  cp app.jar.prev app.jar
  docker compose up -d
  if curl -fsS --retry 30 --retry-delay 2 --retry-all-errors "$url" >/dev/null 2>&1; then
    echo "직전 jar 으로 복구했습니다. 서비스는 살아 있지만 이번 배포는 실패입니다."
  else
    echo "직전 jar 으로도 못 떴습니다. 서버를 직접 보세요."
  fi
else
  echo "직전 jar 이 없습니다(첫 배포). api 가 내려가 있습니다."
fi

# 복구 여부와 상관없이 배포는 실패입니다. 초록으로 끝내면 아무도 안 봅니다.
exit 1
