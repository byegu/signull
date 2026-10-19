// node test.js
import assert from "node:assert";
import { render } from "./index.js";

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
