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

cp "$jar" "$dir/app.jar"
cp infra/compose.server.yml "$dir/compose.yaml"
rsync -a --delete frontend/dist/ "$dir/web/"

cd "$dir"
docker compose up -d --remove-orphans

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
