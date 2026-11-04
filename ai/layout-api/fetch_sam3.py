"""SAM 3 가중치를 ai/layout-api/models/sam3 에 받는다 (이어받기 지원).

huggingface_hub 의 대용량 다운로더가 일부 네트워크에서 멈추는 경우가 있어, 작은 설정 파일은 hub 로,
model.safetensors(3.4 GB)는 직접 HTTPS 로 이어받는다. Hugging Face 에서 facebook/sam3 사용 승인 +
`hf auth login` 이 되어 있어야 한다.

  .venv\\Scripts\\python fetch_sam3.py
"""
import shutil
import sys
import time
import urllib.request
from pathlib import Path

from huggingface_hub import hf_hub_download, hf_hub_url
from huggingface_hub.utils import build_hf_headers

REPO = "facebook/sam3"
DEST = Path(__file__).parent / "models" / "sam3"
SMALL = ["config.json", "processor_config.json", "tokenizer.json", "tokenizer_config.json",
         "special_tokens_map.json", "vocab.json", "merges.txt", "LICENSE"]


class NoAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            new.remove_header("Authorization")  # CDN 서명 URL 에는 토큰을 보내지 않는다
        return new


def fetch_big(name: str):
    out = DEST / name
    part = out.with_suffix(out.suffix + ".part")
    if out.exists():
        print(f"{name}: 이미 있음")
        return
    opener = urllib.request.build_opener(NoAuthOnRedirect)
    for attempt in range(50):
        have = part.stat().st_size if part.exists() else 0
        headers = build_hf_headers()
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            with opener.open(urllib.request.Request(hf_hub_url(REPO, name), headers=headers), timeout=30) as r:
                content_len = int(r.headers.get("Content-Length", 0))
                resumed = bool(have and r.status == 206)
                total = have + content_len if resumed and content_len else content_len
                mode = "ab" if resumed else "wb"
                base = have if resumed else 0
                done, t0, last = base, time.time(), 0.0
                with open(part, mode) as f:
                    while True:
                        b = r.read(4 << 20)
                        if not b:
                            break
                        f.write(b)
                        done += len(b)
                        if time.time() - last > 10:
                            last = time.time()
                            rate = (done - base) / 1e6 / max(time.time() - t0, 1e-6)
                            print(f"  {done / 1e9:.2f} / {total / 1e9:.2f} GB  {rate:.1f} MB/s", flush=True)
            # Content-Length가 없으면 EOF까지 정상 수신한 것을 완료로 본다.
            final_size = part.stat().st_size
            if total <= 0 or final_size >= total:
                part.rename(out)
                print(f"{name}: 완료 {final_size / 1e9:.2f} GB")
                return
        except Exception as e:  # 연결 끊김 → 이어받기
            print(f"  재시도 {attempt + 1}: {e}", flush=True)
            time.sleep(3)
    sys.exit(f"{name} 받기 실패")


DEST.mkdir(parents=True, exist_ok=True)
for n in SMALL:
    shutil.copy(hf_hub_download(REPO, n), DEST / n)
print("설정 파일 완료")
fetch_big("model.safetensors")
