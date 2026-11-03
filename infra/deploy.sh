#!/bin/sh -eu
# CD. 러너가 배포 대상 EC2 안에서 shell executor 로 돌기 때문에
# scp 도, 이미지 레지스트리도, 새 sudo 권한도 필요 없습니다.
#
#   infra/deploy.sh dev|prod
#
# 산출물(bootJar, frontend/dist)은 부르는 쪽이 이미 만들어 뒀다고 봅니다.
# 비밀값·포트는 /srv/signull/<env>/.env 에 있습니다. 서버 1회 설정은 docs/infra-setup.md.
env=$1
dir=/srv/signull/$env

test -f "$dir/.env" || {
  echo "$dir/.env 가 없습니다. docs/infra-setup.md 의 '서버 1회 설정'을 먼저 하세요."
  exit 1
}

# bootJar 외에 -plain.jar 이 같이 남을 수 있어 그것만 걸러냅니다.
jar=$(ls service-api/build/libs/*.jar 2>/dev/null | grep -v -- '-plain' | head -1)
test -n "$jar" || { echo "service-api/build/libs 에 jar 이 없습니다."; exit 1; }

cp infra/compose.server.yml "$dir/compose.yaml"

# 먼저 멈춥니다. 두 가지 이유가 있습니다.
#  1. docker compose up -d 는 "설정"이 바뀌어야 컨테이너를 다시 만듭니다. jar 은
#     바인드 마운트라 파일만 바뀌고 설정은 그대로여서, 멈추지 않으면 새 jar 을
#     올려놓고도 옛 JVM 이 계속 돕니다. 파이프라인은 초록인데 서버는 옛 코드가 됩니다.
#  2. 도는 JVM 밑에서 jar 을 덮어쓰면 아직 안 읽은 클래스를 로딩할 때 깨집니다.
(cd "$dir" && docker compose stop api) || true

cp "$jar" "$dir/app.jar"
rsync -a --delete frontend/dist/ "$dir/web/"

cd "$dir"
docker compose up -d --remove-orphans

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
    echo "$env 배포 완료 ($url)"
    exit 0
  fi
  i=$((i + 1))
  sleep 2
done

echo "헬스체크가 2분 동안 응답하지 않았습니다: $url"
docker compose logs --tail=80 api
exit 1
