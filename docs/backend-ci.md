# 백엔드 CI와 조정 가능한 운영 설정

Jira S15P31B104-132. 기존 INFRA 작업115/MR32가 Java21·Docker·`check bootJar`를 구성했고, 이번 후속은 환경 진단·새 결과 생성·리포트 및 운영 설정 문서를 보완합니다. 담당자115의 완료 상태와 기여를 유지합니다.

## 실행 범위와 명령

`.gitlab-ci.yml`의 `backend-test`는 MR·develop·master에서 필수로 실행됩니다. 경로별 생략이나 자동 재시도는 없습니다. `check`는 `backend/build.gradle`의 `integrationTest`를 포함하며, 테스트가 띄운 PostgreSQL16 컨테이너에서 Flyway·HTTP·권한·동시성을 검증합니다. 로컬 Compose/운영 DB·H2를 사용하지 않습니다.

```bash
java -version
javac -version
docker version --format 'Docker client={{.Client.Version}} server={{.Server.Version}}'
cd backend
./gradlew --no-daemon --console=plain clean check bootJar javadoc
```

shell executor는 호스트의 JDK·Docker를 사용하므로 Docker 이미지의 `image:`만 추가해 환경을 바꿀 수 없습니다. Gradle toolchain은 Java21이며, JDK/Docker daemon 접근이 실패하면 해당 명령이 실패합니다. CI는 패키지를 설치하거나 sudo/러너 권한을 변경하지 않습니다. 환경변수 전체·인증값을 출력하지 않습니다.

`clean`으로 이전 리포트/컴파일 산출물을 지우고 검증합니다. Gradle Wrapper와 의존성·Docker 이미지는 기존 shell runner 캐시를 재사용합니다. Testcontainers 재사용/정리 비활성화 옵션은 추가하지 않습니다. Windows 전용 IPv6 테스트 설정은 Linux 러너에 적용되지 않습니다.

## 결과와 배포의 경계

- JUnit: `backend/build/test-results/test/TEST-*.xml`, `integrationTest/TEST-*.xml`. 실패/오류/건너뜀을 실제 결과로 확인합니다. JUnit 업로드 자체가 성공/실패를 판정하는 것은 아니며 Gradle의 종료 코드가 job을 결정합니다.
- HTML: `backend/build/reports/tests/test/index.html`, `integrationTest/index.html`. XML 원본과 함께 실패한 job에서도 artifact로 보관합니다. 테스트 전 기동 오류라면 리포트가 없을 수 있으므로 job 로그의 환경 진단·실패 task도 확인합니다.
- JAR: `backend/build/libs/*.jar` 경로와 deploy의 `needs: [backend-test]`를 유지합니다. 검증 실패 시 필수 job은 실패하며 배포에 성공 산출물로 넘기지 않습니다.
- Javadoc: UTF-8·DocLint를 유지하고 `backend/build/docs/javadoc/`에 생성합니다. 생성물을 Git에 올리지 않습니다. 경고와 오류를 구분하고 경고 개수를 숨기지 않습니다.
- MR의 `deploy-dev`는 별도 수동 job입니다. CI 점검 목적으로 실행하지 않습니다. develop/master 병합 뒤 배포는 기존 CD 계약을 따릅니다.

GitLab은 이름이 중복된 테스트를 UI에서 한 번만 표시할 수 있습니다. 화면의 개수를 원본 XML 합계와 동일하다고 가정하거나 고정 숫자에 맞추지 않습니다. [GitLab JUnit 문서](https://docs.gitlab.com/ci/testing/unit_test_reports/). 현재 `@Testcontainers` 통합 테스트는 Docker가 없을 때 실패하며, skip 또는 H2로 대체하는 구성을 추가하지 않습니다.

## 임시 운영값과 수정 조건

아래 값은 도메인 정책이나 성능 보장이 아닙니다. 기존 CI 값을 유지한 초기 운영 설정이며, 변경할 때 Jira와 이 표에 근거를 남깁니다.

| 설정 | 현재 값/판단 | 선택 이유 | 다시 검토할 조건 |
|---|---|---|---|
| job timeout | 30분 유지 | 배포판·의존성·이미지 첫 다운로드 여유. 기존 warm 실행 약2분 | 최근 실행 시간·대기/네트워크 실패를 모아 조정. timeout을 늘려 반복 실패를 숨기지 않음 |
| artifact 보관 | 1일 유지 | 기존 JAR→deploy 전달 수명을 바꾸지 않음 | 휴일/지연 리뷰·재배포에 만료가 문제면 저장 용량과 함께 기간 합의 |
| 실행 대상 | 모든 MR·develop·master | 문서/FE 변경에도 통합 회귀 확인, 배포 전 동일 검증 | runner 대기열이 실제 병목이면 Gradle/CI/DB 관련 변경을 빠뜨리지 않는 changes 규칙 검토 |
| fresh 실행 | 매 job clean | shell 작업 폴더의 이전 빌드/리포트 영향 제거 | 비용이 커지면 캐시/증분 빌드와 결과 신선도 검증을 함께 설계 |
| 캐시·병렬성 | runner 동시 2 유지, `backend-test` 는 `resource_group: backend-test` 로 한 번에 하나 | 같은 4코어 서버의 개발 DB·분석기가 Gradle·Testcontainers postgres 와 CPU 를 다툼(LR-16 측정 때 테스트용 postgres 각 76~89%). fork·worker 수는 바꾸지 않음 | MR 대기가 길어지면 다시 검토. 전체 Docker prune 금지 |
| runner CPU 우선순위 | 서버 `gitlab-runner.service` `CPUWeight=20`(앱 컨테이너 기본 100), 분석기 테스트 `docker run --cpu-shares 256` | 서버가 바쁠 때만 개발·운영 컨테이너에 양보, 한가하면 CI 가 CPU 를 다 씀. 한도(cpus)가 아니라 가중치라 평소 CI 시간은 그대로 | 서버를 바꾸거나 러너를 옮기면 다시 설정. 확인: `systemctl show gitlab-runner -p CPUWeight` (S15P31B104-231) |
| Javadoc 경고 | 기존 경고는 기록, DocLint 오류는 실패 | 경고를 숨기기 위한 검증 해제 방지 | 새 경고가 늘면 원인 검토. 경고0 강제 여부는 별도 품질 기준으로 결정 |

READY 통과·최소 센서 수·명령/ACK/재시도 등 제품 정책은 이번 CI에 필요하지 않아 바꾸지 않았습니다. 사용자 임시값 선택 허용을 미구현 제품 기능이 동작한다는 근거로 쓰지 않습니다.

## 확인 근거

2026-11-04 점검: project runner2215 `ec2-shell` online. 기존 develop258d2dc pipeline264529의 backend-test804981 성공(약127초), Gradle `test`/`integrationTest`/`bootJar`/`check` 실행과 GitLab JUnit 표시356개·실패/오류/건너뜀0을 확인했습니다. JDK21.0.12·Docker29.1.3 최초 설치는 Jira115 담당자의 기록이며 이번 후속의 직접 설치 작업이 아닙니다. 후속 최종 커밋의 버전·JUnit/HTML artifact·실행 결과는 해당 MR/CI에서 확인합니다. 로컬 검증·원격 CI 성공·병합·배포는 별도 상태입니다.
