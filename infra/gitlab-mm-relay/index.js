// GitLab 웹훅 → Mattermost 알림 + Jira 카드 동기화
//
// ponytail: GitLab user id → Mattermost username 수동 맵. 6명짜리 팀이라 API 조회 불필요.
// 맵에 없으면 메시지에 "(gitlab:123)"으로 찍히니, 그 숫자를 여기 채워 넣으면 됨.
const MM = {
  30464: "taengjerine",  // 김태은
  30469: "sharon_lee",   // 이가영
  30476: "jminsik",      // 장민식
  30485: "rkdqudrn07",   // 강병구
  30487: "will6867",     // 김민석
  30495: "heau0105",     // 양해미
};

const at = (id) => (MM[id] ? `@${MM[id]}` : `(gitlab:${id})`);

export const isBot = (u) => /^project_\d+_bot_/.test(u?.username || "");

const KEY_RE = /S15P31B104-\d+/;

// ---------- Mattermost ----------

export function render(p) {
  const a = p.object_attributes || {};

  // 1) MR 생성/재오픈/머지
  if (p.object_kind === "merge_request") {
    if (a.action === "merge") {
      return `✅ **머지됨** [${a.title}](${a.url}) · ${p.user.name}`;
    }
    if (a.action !== "open" && a.action !== "reopen") return null; // update는 푸시마다 와서 스팸

    const ids = a.reviewer_ids?.length
      ? a.reviewer_ids
      : p.reviewers?.length
        ? p.reviewers.map((r) => r.id)
        : a.assignee_ids || [];
    const who = ids.length ? ids.map(at).join(" ") : "_리뷰어 미지정_";

    return [
      `🔀 **새 MR** [${a.title}](${a.url})`,
      `\`${a.source_branch}\` → \`${a.target_branch}\` · 작성자 ${p.user.name}`,
      `리뷰어: ${who}`,
      `리뷰하려면: \`/mr-review ${a.iid}\``,
    ].join("\n");
  }

  // 2) MR 코멘트 (코드 리뷰)
  if (p.object_kind === "note" && a.noteable_type === "MergeRequest") {
    // 봇이 올린 리뷰는 되먹임이다. 첫 5줄 인용이 "## 🔴 위험 / 없음" 머리말이라
    // 정보가 0인 알림만 남는다. GitLab 프로젝트 토큰 계정이 project_<id>_bot_<hash>.
    if (isBot(p.user)) return null;
    const mr = p.merge_request || {};
    const file = a.position?.new_path ? ` \`${a.position.new_path}\`` : "";
    const lines = a.note.split("\n");
    const quote = lines.slice(0, 5).map((l) => `> ${l}`).join("\n");
    const more = lines.length > 5 ? "\n> …" : "";

    return [
      `💬 **리뷰**${file} [${mr.title}](${a.url})`,
      `${p.user.name} → ${at(mr.author_id)}`,
      quote + more,
    ].join("\n");
  }

  return null;
}

// ---------- Jira ----------

// 카드에 다는 링크의 텍스트. 제목 끝의 (이슈키)를 떼어낸다.
// 카드 본인 번호라 중복이고, 링크가 길어지기만 한다.
const TRAILING_KEY_RE = /\s*\(S15P31B104-\d+\)\s*$/;
export function linkText(title) {
  return (title || "").replace(TRAILING_KEY_RE, "");
}

// MR 제목이나 브랜치명에서 이슈키를 뽑는다. 둘 중 하나만 있어도 됨.
export function issueKey(p) {
  const a = p.object_attributes || {};
  return `${a.title || ""} ${a.source_branch || ""}`.match(KEY_RE)?.[0] || null;
}

// Jira Cloud REST v2. v3(ADF)와 달리 본문이 평문이라 훨씬 간단하다.
function jira(env, path, body, method = "POST") {
  return fetch(`${env.JIRA_BASE}/rest/api/2${path}`, {
    method,
    headers: {
      authorization: "Basic " + btoa(`${env.JIRA_EMAIL}:${env.JIRA_TOKEN}`),
      "content-type": "application/json",
    },
    body: body ? JSON.stringify(body) : undefined,
  });
}

// 전이 id는 프로젝트마다 다르므로 이름으로 찾는다. 없으면 조용히 건너뜀.
async function transition(env, key, name) {
  if (!name) return;
  const r = await jira(env, `/issue/${key}/transitions`, null, "GET");
  if (!r.ok) return;
  const t = (await r.json()).transitions.find((x) => x.name === name);
  if (t) await jira(env, `/issue/${key}/transitions`, { transition: { id: t.id } });
}

async function syncJira(env, p) {
  if (!env.JIRA_TOKEN || p.object_kind !== "merge_request") return;
  const key = issueKey(p);
  if (!key) return;

  const a = p.object_attributes;

  if (a.action === "open" || a.action === "reopen") {
    await jira(env, `/issue/${key}/comment`, {
      body: [
        `🔀 MR 생성: [${linkText(a.title)}|${a.url}]`,
        `브랜치: {{${a.source_branch}}} → {{${a.target_branch}}}`,
        `작성자: ${p.user.name}`,
      ].join("\n"),
    });
    await transition(env, key, env.STATUS_IN_REVIEW);
  } else if (a.action === "merge") {
    await jira(env, `/issue/${key}/comment`, { body: `✅ 머지됨: [${linkText(a.title)}|${a.url}]` });
    await transition(env, key, env.STATUS_DONE);
  }
}

// ---------- 엔트리 ----------

export default {
  async fetch(req, env) {
    if (req.headers.get("x-gitlab-token") !== env.SECRET) {
      return new Response("unauthorized", { status: 401 });
    }
    const p = await req.json();

    const text = render(p);
    const mm = text
      ? fetch(env.MM_HOOK, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ text }),
        }).then((r) => {
          // 웹훅이 폐기되거나 채널이 지워지면 알림이 조용히 끊긴다. 로그라도 남긴다.
          if (!r.ok) console.error("mattermost", r.status);
        })
      : null;

    // Jira가 느리거나 죽어도 Mattermost 알림은 나가야 한다.
    const [, jiraResult] = await Promise.allSettled([mm, syncJira(env, p)]);
    if (jiraResult.status === "rejected") console.error("jira", jiraResult.reason);

    return new Response("ok");
  },
};
