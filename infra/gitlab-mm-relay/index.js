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
      // 🎉 는 머지 전용. ✅/❌ 는 빌드 결과 한 쌍이라 섞으면 헷갈린다.
      return `🎉 **머지됨** [${a.title}](${a.url}) · ${p.user.name}`;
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

  // 3) 파이프라인 완료
  if (p.object_kind === "pipeline") {
    const mark = { success: "✅", failed: "❌" }[a.status];
    if (!mark) return null; // created·running·canceled·skipped은 알릴 가치가 없다

    const secs = a.duration || 0;
    const dur = secs >= 60 ? ` · ${Math.floor(secs / 60)}분 ${secs % 60}초` : secs ? ` · ${secs}초` : "";
    const mr = p.merge_request;
    const where = mr ? `[${mr.title}](${mr.url})` : `\`${a.ref}\``;
    const link = `[파이프라인 #${a.id}](${p.project.web_url}/-/pipelines/${a.id})`;

    if (a.status === "success") return `${mark} **빌드 성공** ${where}${dur}\n${link}`;

    // review 잡은 allow_failure라 파이프라인을 실패시키지 않는다. 범인 목록에서도 뺀다.
    const failed = (p.builds || [])
      .filter((b) => b.status === "failed" && !b.allow_failure)
      .map((b) => `- \`${b.name}\` [로그](${p.project.web_url}/-/jobs/${b.id})`)
      .join("\n");

    return [`${mark} **빌드 실패** ${where}${dur} · ${at(p.user?.id)}`, link, failed]
      .filter(Boolean)
      .join("\n");
  }

  return null;
}

// ---------- 실패한 잡 로그 요약 ----------

// GitLab 잡 로그는 ANSI 색과 "2026-11-02T04:52:41.185Z 01E " 같은 줄머리가 붙어 온다.
const TRACE_HEAD = /^\S+Z \w{3}\+?\s?/;
// 러너가 매번 찍는 준비·업로드 잡음. 실패 원인과 무관하다.
const TRACE_NOISE = /^(Running with|Preparing|Getting source|Fetching changes|Checking out|Skipping|Reinitialized|Created fresh|Executing|Uploading|Cleaning|Restoring|section_|\$ |\[Incubating\]|> Task \S+ (UP-TO-DATE|NO-SOURCE|SKIPPED))/;
// 사람이 실제로 보는 줄.
const TRACE_SIGNAL = /tests? completed|FAILED|FAILURE|What went wrong|Error|Exception|assert|Caused by|ERR!|error:/i;

/** 잡 로그에서 원인 줄만 추린다. 신호가 없으면 마지막 줄들로 떨어진다. */
export function summarizeTrace(raw, max = 10) {
  const lines = (raw || "")
    .replace(/\u001b\[[0-9;]*[A-Za-z]/g, "") // 색(m) 뿐 아니라 줄 지우기(K) 같은 것도 온다
    .split("\n")
    .map((l) => l.replace(TRACE_HEAD, "").trimEnd())
    .filter((l) => l && !TRACE_NOISE.test(l));
  const signal = lines.filter((l) => TRACE_SIGNAL.test(l));
  return (signal.length ? signal : lines).slice(-max).join("\n").slice(-1200);
}

// ponytail: GITLAB_TOKEN 은 로그를 읽기만 한다. 개인 토큰 대신 read_api 스코프의
// 프로젝트 액세스 토큰으로 좁히는 게 맞지만, 지금은 이미 있는 토큰을 쓴다.
async function traceBlock(env, p) {
  const job = (p.builds || []).find((b) => b.status === "failed" && !b.allow_failure);
  if (!job || !env.GITLAB_TOKEN) return "";
  const api = `${new URL(p.project.web_url).origin}/api/v4`;
  const r = await fetch(`${api}/projects/${p.project.id}/jobs/${job.id}/trace`, {
    headers: { "private-token": env.GITLAB_TOKEN },
  });
  if (!r.ok) {
    console.error("trace", r.status); // 토큰 만료·권한 부족이면 여기 남는다
    return "";
  }
  const summary = summarizeTrace(await r.text());
  return summary ? `\n\`\`\`\n${summary}\n\`\`\`` : "";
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
    await jira(env, `/issue/${key}/comment`, { body: `🎉 머지됨: [${linkText(a.title)}|${a.url}]` });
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

    let text = render(p);
    // 실패 알림에는 왜 깨졌는지도 같이 보낸다. GitLab 은 웹훅에 로그를 담아주지 않는다.
    if (text && p.object_kind === "pipeline" && p.object_attributes?.status === "failed") {
      text += await traceBlock(env, p).catch((e) => (console.error("trace", e), ""));
    }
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
