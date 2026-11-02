// index.js 의 Workers 핸들러를 Node 에서 그대로 돌리는 어댑터.
// Node 18+ 는 fetch·Request·Response·btoa 가 전역이라 중계기 코드는 손대지 않는다.
//
// nginx 뒤에서만 받는다. 0.0.0.0 으로 열면 TLS 없이 평문으로 토큰이 오간다.
import { createServer } from "node:http";
import worker from "./index.js";

const PORT = Number(process.env.PORT || 8787);

const server = createServer(async (req, res) => {
  try {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    const r = await worker.fetch(
      new Request(`http://localhost${req.url}`, {
        method: req.method,
        headers: req.headers,
        body: chunks.length ? Buffer.concat(chunks) : undefined,
      }),
      process.env,
    );
    res.writeHead(r.status, { "content-type": "text/plain" });
    res.end(await r.text());
  } catch (e) {
    // 중계기가 죽으면 알림이 조용히 끊긴다. journalctl 에 남긴다.
    console.error("relay", e);
    res.writeHead(500).end("error");
  }
});

// 포트를 못 열면 systemd 가 재시작만 반복한다. 왜 못 열었는지는 남겨야 한다.
server.on("error", (e) => {
  console.error(`listen 실패 (127.0.0.1:${PORT}): ${e.code}`);
  process.exit(1);
});

// PORT=0 이면 OS 가 고른다. 설정값이 아니라 실제로 붙은 포트를 찍어야 쓸모가 있다.
server.listen(PORT, "127.0.0.1", () =>
  console.log(`relay listening on 127.0.0.1:${server.address().port}`),
);

// systemd 가 stop 할 때 받던 요청은 마저 끝낸다.
process.on("SIGTERM", () => server.close(() => process.exit(0)));
