"""out/last_request 에 저장된 마지막 요청을 그대로 다시 보내 결과(트윈·경고·사진별 확인 이미지)를 out/replay 에 남긴다.

  .venv\\Scripts\\python -X utf8 replay_last.py [--no-room]   # --no-room: 교실 크기를 비우고(추정) 보낸다
"""
import base64
import json
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

base = Path(__file__).parent / "out"
src = base / "last_request"
meta = json.loads((src / "meta.json").read_text(encoding="utf-8"))
if "--no-room" in sys.argv:
    meta["room"] = {"w": None, "d": None, "h": meta["room"].get("h")}
photos = sorted(src.glob("photo*"))
# 다시 보내면 서버가 last_request 를 덮어쓰므로 먼저 읽어 둔다
blobs = [(p.name, p.read_bytes()) for p in photos]

boundary = uuid.uuid4().hex
parts = [f"--{boundary}\r\nContent-Disposition: form-data; name=\"meta\"\r\n\r\n{json.dumps(meta)}\r\n".encode()]
for name, data in blobs:
    parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"photos\"; filename=\"{name}\"\r\n"
                 f"Content-Type: image/jpeg\r\n\r\n".encode() + data + b"\r\n")
parts.append(f"--{boundary}--\r\n".encode())
req = urllib.request.Request("http://127.0.0.1:8100/api/layout", data=b"".join(parts),
                             headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
try:
    r = json.load(urllib.request.urlopen(req, timeout=900))
except urllib.error.HTTPError as e:
    raise SystemExit(f"{e.code}: {e.read().decode('utf-8', 'replace')}")

out = base / "replay"
out.mkdir(exist_ok=True)
for p in r.pop("photos"):
    (out / f"photo{p['index']}.jpg").write_bytes(base64.b64decode(p.pop("image").split(",", 1)[1]))
    print("photo", p)
(out / "twin.json").write_text(json.dumps(r["twin"], ensure_ascii=False, indent=1), encoding="utf-8")
print("template", r.get("template"), "grid", r["grid"], "seats", len(r["seats"]), "elapsed", r["elapsed"])
print("warnings", r["warnings"])
print("calibration", r["twin"]["calibration"])
print("detected seats", sum(s["detected"] for s in r["twin"]["seats"]), "/", len(r["twin"]["seats"]),
      "unplaced", len(r["twin"]["unplaced_detections"]))
