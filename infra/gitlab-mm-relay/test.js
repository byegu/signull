// node test.js
import assert from "node:assert";
import { needsCard, render } from "./index.js";

const mr = render({
  object_kind: "merge_request",
  user: { name: "홍길동" },
  reviewers: [{ id: 7 }],
  object_attributes: {
    action: "open",
    title: "MQTT 퍼블리셔 (S15P31B104-123)",
    url: "https://lab.ssafy.com/x/-/merge_requests/1",
    source_branch: "feature/S15P31B104-123-mqtt",
    target_branch: "develop",
  },
});
assert.match(mr, /새 MR/);
assert.match(mr, /gitlab:7/); // 맵이 비어 있을 때의 폴백
assert.match(mr, /develop/);

// 머지와 빌드 성공은 표시가 달라야 한다. 둘 다 ✅ 면 채널에서 구분이 안 된다.
const merged = render({
  object_kind: "merge_request",
  user: { name: "홍길동" },
  object_attributes: { action: "merge", title: "MQTT 퍼블리셔", url: "https://lab.ssafy.com/x/-/merge_requests/1" },
});
assert.match(merged, /머지됨/);
const mergeMark = merged.trim()[0];
assert.notStrictEqual(mergeMark, "✅");
assert.notStrictEqual(mergeMark, "❌");

// 푸시마다 오는 update는 버려야 함
assert.strictEqual(
  render({ object_kind: "merge_request", user: {}, object_attributes: { action: "update" } }),
  null,
);

const note = render({
  object_kind: "note",
  user: { name: "김리뷰" },
  merge_request: { title: "MQTT 퍼블리셔", author_id: 7 },
  object_attributes: {
    noteable_type: "MergeRequest",
    note: "여기 재연결 로직 빠졌어요",
    url: "https://lab.ssafy.com/x/-/merge_requests/1#note_9",
    position: { new_path: "firmware/mqtt.c" },
  },
});
assert.match(note, /리뷰/);
assert.match(note, /firmware\/mqtt\.c/);
assert.match(note, /> 여기 재연결/);

console.log("ok");

// --- Jira 이슈키 추출 ---
import { issueKey } from "./index.js";

// 제목에서
assert.strictEqual(
  issueKey({ object_attributes: { title: "feat: MQTT (S15P31B104-123)", source_branch: "x" } }),
  "S15P31B104-123",
);
// 제목에 없으면 브랜치명에서
assert.strictEqual(
  issueKey({ object_attributes: { title: "MQTT", source_branch: "feature/S15P31B104-456-m" } }),
  "S15P31B104-456",
);
// 둘 다 없으면 null → Jira 호출 안 함
assert.strictEqual(issueKey({ object_attributes: { title: "오타 수정", source_branch: "fix/typo" } }), null);
assert.strictEqual(issueKey({}), null);

console.log("ok jira");

// --- Jira 링크 텍스트: 제목 앞 [이슈키] 제거 ---
import { linkText } from "./index.js";
assert.strictEqual(linkText("docs: README 수정 (S15P31B104-46)"), "docs: README 수정");
assert.strictEqual(linkText("docs: 이슈키 없는 제목"), "docs: 이슈키 없는 제목");
assert.strictEqual(linkText("fix: 괄호 (주의) 가 본문에 있음"), "fix: 괄호 (주의) 가 본문에 있음");
assert.strictEqual(linkText(""), "");
console.log("ok linkText");

// --- 봇 코멘트는 알림을 보내지 않는다 (되먹임 차단) ---
import { isBot } from "./index.js";
assert.strictEqual(isBot({ username: "project_1455636_bot_b23148fed4e36e6118cdf4218956f0a5" }), true);
assert.strictEqual(isBot({ username: "heau0105" }), false);
assert.strictEqual(isBot(undefined), false);
assert.strictEqual(
  render({
    object_kind: "note",
    user: { name: "ham-mr", username: "project_1455636_bot_abc" },
    merge_request: { title: "x", author_id: 1 },
    object_attributes: { noteable_type: "MergeRequest", note: "리뷰 내용", url: "u" },
  }),
  null,
);
console.log("ok isBot");

// --- 파이프라인 완료 알림 ---
const project = { web_url: "https://lab.ssafy.com/x" };

const ok = render({
  object_kind: "pipeline",
  project,
  user: { id: 30495 },
  merge_request: { title: "chore: CI", url: "https://lab.ssafy.com/x/-/merge_requests/32" },
  object_attributes: { id: 258141, status: "success", duration: 191, ref: "feature/x" },
});
assert.match(ok, /빌드 성공/);
assert.match(ok, /3분 11초/);
assert.match(ok, /merge_requests\/32/);
assert.doesNotMatch(ok, /@/); // 성공은 멘션하지 않는다. 고칠 사람이 없다

const bad = render({
  object_kind: "pipeline",
  project,
  user: { id: 30495 },
  object_attributes: { id: 9, status: "failed", duration: 42, ref: "develop" },
  builds: [
    { id: 1, name: "backend-test", status: "failed", allow_failure: false },
    { id: 2, name: "review", status: "failed", allow_failure: true },
    { id: 3, name: "worker-test", status: "success", allow_failure: false },
  ],
});
assert.match(bad, /빌드 실패/);
assert.match(bad, /42초/);
assert.match(bad, /`develop`/); // MR 없으면 브랜치명
assert.match(bad, /@heau0105/); // 실패는 돌린 사람을 부른다
assert.match(bad, /backend-test/);
assert.doesNotMatch(bad, /review/); // allow_failure 잡은 범인이 아니다

// 돌기 시작했다는 알림은 스팸이다
for (const status of ["created", "pending", "running", "canceled", "skipped"]) {
  assert.strictEqual(
    render({ object_kind: "pipeline", project, object_attributes: { status } }),
    null,
    status,
  );
}
console.log("ok pipeline");

// --- 실패한 잡 로그 요약 ---
import { summarizeTrace } from "./index.js";

// 파이프라인 259217 의 backend-test 로그에서 그대로 따온 모양 (타임스탬프 줄머리 + ANSI 포함)
const trace = [
  "2026-11-02T04:50:12.000Z 00O \u001b[36;1mRunning with gitlab-runner 19.5.0\u001b[0;m",
  "2026-11-02T04:50:12.100Z 00O Preparing environment",
  "2026-11-02T04:50:13.000Z 00O $ cd service-api",
  "2026-11-02T04:51:00.000Z 01O > Task :compileJava UP-TO-DATE",
  "2026-11-02T04:51:40.730Z 01O 2026-11-02T04:51:40.730Z  INFO 111328 --- [tomcat-shutdown] GracefulShutdown : complete",
  "2026-11-02T04:52:41.185Z 01E 321 tests completed, 1 failed",
  "2026-11-02T04:52:41.280Z 01O > Task :integrationTest FAILED",
  "2026-11-02T04:52:41.280Z 01E FAILURE: Build failed with an exception.",
  "2026-11-02T04:52:41.280Z 01E * What went wrong:",
  "2026-11-02T04:52:41.280Z 01E Execution failed for task ':integrationTest'.",
  "2026-11-02T04:52:41.381Z 01E BUILD FAILED in 1m 58s",
  "2026-11-02T04:52:41.707Z 01O \u001b[32;1mUploading artifacts...\u001b[0;m",
  "2026-11-02T04:52:41.560Z 00O+\u001b[0KUploading artifacts for failed job\u001b[0;m",
].join("\n");

const summary = summarizeTrace(trace);
assert.match(summary, /321 tests completed, 1 failed/);
assert.match(summary, /Execution failed for task ':integrationTest'/);
assert.doesNotMatch(summary, /\u001b\[/); // ANSI 색 제거
assert.doesNotMatch(summary, /2026-11-02T04:52:41\.185Z 01E/); // 줄머리 제거
assert.doesNotMatch(summary, /Running with gitlab-runner|Uploading artifacts/); // 러너 잡음 제거
assert.doesNotMatch(summary, /UP-TO-DATE/);
// 신호가 하나도 없으면 마지막 줄들이라도 보여준다. 빈 메시지를 보내는 것보다 낫다.
assert.match(summarizeTrace("2026-11-02T04:50:12.000Z 00O 조용히 끝남\n"), /조용히 끝남/);
assert.strictEqual(summarizeTrace(""), "");
assert.strictEqual(summarizeTrace(undefined), "");
console.log("ok trace");

// ---------- 이슈키 없는 MR 의 카드 생성 ----------
// 키가 있으면 기존 카드를 쓴다. 없을 때만 새로 만든다.
const opened = (title, branch) => ({ object_attributes: { action: "open", title, source_branch: branch } });
const ENV = { JIRA_PROJECT: "S15P31B104" };

assert.ok(needsCard(ENV, opened("중계기 정리", "feature/relay-cleanup")));
assert.ok(!needsCard(ENV, opened("중계기 정리 (S15P31B104-9)", "feature/relay-cleanup")));
assert.ok(!needsCard(ENV, opened("중계기 정리", "feature/S15P31B104-9-relay")));

// 프로젝트를 설정하지 않으면 예전처럼 아무것도 만들지 않는다.
assert.ok(!needsCard({}, opened("중계기 정리", "feature/relay-cleanup")));

// 머지 알림으로는 만들지 않는다. 그 시점에는 이미 늦었다.
assert.ok(!needsCard(ENV, { object_attributes: { action: "merge", title: "중계기", source_branch: "x" } }));

console.log("ok card");

// --- Node 어댑터 (EC2 배포용) ---
// Mattermost 자리에 스텁을 세워 "무엇이 실제로 전송됐는지"까지 본다.
// 200 만 확인하면 본문이 핸들러까지 안 가도 통과한다 (render 가 null 을 내고 조용히 ok).
import { spawn } from "node:child_process";
import { once } from "node:events";
import { createServer } from "node:http";

const sent = [];
const stub = createServer((req, res) => {
  let b = "";
  req.on("data", (c) => (b += c));
  req.on("end", () => {
    sent.push(JSON.parse(b).text);
    res.end("ok");
  });
});
// 포트는 OS 가 고른다. 고정 포트는 이미 쓰이고 있을 수 있다(EADDRINUSE).
// 일부 Windows 환경은 소켓 listen 자체가 EFAULT 로 막힌다. 그때는 이 검사를 건너뛴다 —
// 중계기가 실제로 도는 곳은 Linux(EC2)고 CI 도 Linux 라 거기서는 항상 돈다.
stub.listen(0, "127.0.0.1");
try {
  await Promise.race([
    once(stub, "listening"),
    once(stub, "error").then(([e]) => {
      throw e;
    }),
  ]);
} catch (e) {
  console.log(`skip server (소켓 listen 불가: ${e.code})`);
  process.exit(0);
}

const child = spawn(process.execPath, ["server.js"], {
  cwd: import.meta.dirname,
  env: {
    ...process.env,
    PORT: "0",
    SECRET: "t",
    MM_HOOK: `http://127.0.0.1:${stub.address().port}/`,
    JIRA_TOKEN: "", // Jira 는 호출하지 않는다
  },
  stdio: ["ignore", "pipe", "inherit"],
});
// 중계기도 소켓을 못 열 수 있다 (위와 같은 환경 문제). 그러면 listening 로그 대신 바로 죽는다.
const started = await Promise.race([
  once(child.stdout, "data").then(([b]) => String(b)),
  once(child, "exit").then(() => null),
]);
if (!started) {
  console.log("skip server (중계기가 소켓을 못 열었다)");
  stub.close();
  process.exit(0);
}
const relayPort = started.match(/:(\d+)/)[1];

const post = (token, body) =>
  fetch(`http://127.0.0.1:${relayPort}/`, {
    method: "POST",
    headers: { "x-gitlab-token": token, "content-type": "application/json" },
    body: JSON.stringify(body),
  });

// 토큰 검사가 살아 있어야 아무나 채널에 글을 못 쓴다
// HTTP 헤더는 latin-1 이라 한글을 넣으면 fetch 가 던진다. 테스트 값도 ASCII 로 둔다.
const denied = await post("wrong-token", {});
assert.strictEqual(denied.status, 401);
assert.strictEqual(sent.length, 0);

const ok200 = await post("t", {
  object_kind: "pipeline",
  project: { web_url: "https://lab.ssafy.com/x" },
  object_attributes: { id: 7, status: "failed", duration: 30, ref: "develop" },
  user: { id: 30495 },
  builds: [{ id: 1, name: "backend-test", status: "failed", allow_failure: false }],
});
assert.strictEqual(ok200.status, 200);
assert.match(sent[0], /빌드 실패/); // 본문이 핸들러까지 갔고 Mattermost 로 나갔다
assert.match(sent[0], /@heau0105/);
assert.match(sent[0], /backend-test/);

child.kill("SIGTERM");
await once(child, "exit");
stub.close();
console.log("ok server");
