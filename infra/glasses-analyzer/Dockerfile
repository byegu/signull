# 안경 탐지 분석기 glasses-analyzer (S15P31B104-213). docs/glasses-pipeline/02-deploy-design.md
#
# 빌드 컨텍스트는 저장소 루트와 같은 배치입니다.
#   로컬:  docker build -f infra/glasses-analyzer/Dockerfile .
#   서버:  deploy.sh 가 필요한 파일만 /srv/signull/<env>/glasses/src/ 에 같은 경로로 복사한 뒤
#          docker compose build glasses-analyzer
# 들어가는 파일은 옆의 Dockerfile.dockerignore 가 정합니다(허용 목록). 모델·맵 번들은 이미지에
# 넣지 않고 실행할 때 /bundles 로 읽기 전용 마운트합니다.
#
# 베이스는 정확한 패치 태그로 고정합니다. 서버에서 처음 빌드한 뒤 digest 를 확인해
#   FROM python:3.10.21-slim-bookworm@sha256:<digest>
# 로 바꾸는 것을 권합니다(작성 환경에 docker 가 없어 digest 를 확인하지 못했습니다).
FROM python:3.10.21-slim-bookworm

# deploy.sh 가 이 라벨이 붙은 옛(dangling) 이미지만 정리합니다. 다른 이미지는 건드리지 않습니다.
LABEL org.signull.service=glasses-analyzer

# LightGBM 리눅스 휠은 OpenMP 런타임(libgomp1)이 필요하고 slim 이미지에는 없습니다.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/*

# OMP_NUM_THREADS: LightGBM·numpy 스레드. 컨테이너 cpus 상한(1.0)과 맞춥니다. compose 에서 바꿀 수 있습니다.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app \
    OMP_NUM_THREADS=1 \
    GLASSPIPE_HTTP_PORT=8090 \
    GLASSPIPE_BUNDLE_ROOT=/bundles \
    GLASSPIPE_STATE_DIR=/var/lib/glasspipe

WORKDIR /app

# 의존성 레이어를 코드보다 먼저 둡니다. requirements.txt 는 정확한 버전(==)만 씁니다.
# torch·pytest·scikit-learn 같은 학습·시험 전용 패키지는 넣지 않습니다.
COPY ai/glasses-pipeline/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

# bledetect 는 고치지 않고 라이브러리로만 씁니다. 패키지 디렉터리만 들어옵니다(runs/data/.venv 제외).
COPY ai/ble-detect/bledetect /app/bledetect
COPY ai/glasses-pipeline/glasspipe /app/glasspipe

# 비루트 전용 사용자. 상태 디렉터리(SQLite 송신함)는 이 사용자 소유로 만들어 둡니다.
# 이름 있는 볼륨은 처음 붙을 때 이 디렉터리의 소유자를 물려받습니다.
RUN groupadd --system --gid 10090 glasspipe \
 && useradd --system --uid 10090 --gid glasspipe --no-create-home --shell /usr/sbin/nologin glasspipe \
 && mkdir -p /var/lib/glasspipe /bundles \
 && chown glasspipe:glasspipe /var/lib/glasspipe
USER 10090:10090

# 상태 HTTP 는 컨테이너 내부 전용입니다(EXPOSE 는 문서용, 호스트 포트는 열지 않음).
EXPOSE 8090

# liveness 만 봅니다. 모델 미준비·브로커 끊김은 /readyz 가 503 으로 알리고 컨테이너는 살려 둡니다.
# curl 이 없는 이미지라 표준 라이브러리로 부릅니다.
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=3 \
  CMD ["python", "-c", "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/healthz'%os.environ.get('GLASSPIPE_HTTP_PORT','8090'),timeout=4)"]

# 앱은 SIGTERM 을 받으면 송신함을 정리하고 끝냅니다. compose 의 stop_grace_period 와 함께 씁니다.
STOPSIGNAL SIGTERM
ENTRYPOINT ["python", "-m", "glasspipe"]
