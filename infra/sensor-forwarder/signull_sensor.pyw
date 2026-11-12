"""Signull 센서 연결 — 바탕화면 아이콘으로 여는 창 (S15P31B104-197).

처음 열면 서버 주소·접속 키를 묻고 %APPDATA%\\Signull\\sensor-agent.json 에 저장한다.
창을 켜 두는 동안 센서 상태를 서버로 보낸다. 창을 닫으면 센서에 STOP, 서버에 OFFLINE 을 알린다.
"""
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent import Agent, load_config, save_config  # noqa: E402

COLORS = {"ONLINE": ("#1f8f4e", "연결됨"), "DELAYED": ("#c27c0e", "응답 지연"), "OFFLINE": ("#d23b3b", "확인 필요")}


def ask_settings(root: tk.Tk, cfg: dict) -> bool:
    """서버 주소·접속 키 입력 창. 저장하면 True."""
    win = tk.Toplevel(root)
    win.title("Signull 센서 연결 · 처음 설정")
    win.resizable(False, False)
    tk.Label(win, text="서버 주소").grid(row=0, column=0, sticky="w", padx=12, pady=(12, 4))
    service = tk.Entry(win, width=42)
    service.insert(0, cfg["service"])
    service.grid(row=0, column=1, padx=12, pady=(12, 4))
    tk.Label(win, text="접속 키").grid(row=1, column=0, sticky="w", padx=12, pady=4)
    token = tk.Entry(win, width=42, show="•")
    token.insert(0, cfg["token"])
    token.grid(row=1, column=1, padx=12, pady=4)
    tk.Label(win, text="이 노트북 사용자 폴더에만 저장돼요.", fg="#666").grid(row=2, column=1, sticky="w", padx=12)
    result = {"ok": False}

    def ok():
        s, t = service.get().strip().rstrip("/"), token.get().strip()
        if not s.startswith(("http://", "https://")):
            messagebox.showerror("서버 주소", "https:// 로 시작하는 주소를 넣어 주세요.", parent=win)
            return
        if len(t) < 32:
            messagebox.showerror("접속 키", "접속 키는 32자 이상이에요. 담당자에게 받은 값을 넣어 주세요.", parent=win)
            return
        cfg.update(service=s, token=t)
        save_config(cfg)
        result["ok"] = True
        win.destroy()

    tk.Button(win, text="저장", width=10, command=ok).grid(row=3, column=1, sticky="e", padx=12, pady=12)
    win.protocol("WM_DELETE_WINDOW", win.destroy)
    win.grab_set()
    root.wait_window(win)
    return result["ok"]


def main() -> None:
    root = tk.Tk()
    root.title("Signull 센서 연결")
    root.resizable(False, False)
    root.withdraw()
    cfg = load_config()
    if len(cfg.get("token", "")) < 32 and not ask_settings(root, cfg):
        root.destroy()
        return
    agent = Agent(cfg, log=lambda m: None)
    try:
        agent.start()
    except OSError:
        messagebox.showerror("Signull 센서 연결",
                             f"센서 수신 포트 {cfg['listen_port']} 을(를) 열 수 없어요.\n"
                             "다른 센서 프로그램(net-relay·make live)이 켜져 있으면 끄고 다시 열어 주세요.")
        root.destroy()
        return
    root.deiconify()

    server = tk.Label(root, font=("Malgun Gothic", 11), anchor="w")
    server.pack(fill="x", padx=16, pady=(14, 6))
    rows = {}
    box = tk.Frame(root)
    box.pack(fill="x", padx=16)
    for i, uid in enumerate(cfg["nodes"]):
        name = tk.Label(box, text=cfg["nodes"][uid], font=("Malgun Gothic", 14, "bold"), width=4, anchor="w")
        state = tk.Label(box, font=("Malgun Gothic", 13), width=10, anchor="w")
        age = tk.Label(box, font=("Malgun Gothic", 10), fg="#666", width=14, anchor="w")
        name.grid(row=i, column=0, pady=3)
        state.grid(row=i, column=1)
        age.grid(row=i, column=2)
        rows[cfg["nodes"][uid]] = (state, age)
    hint = tk.Label(root, text="이 창을 켜 둔 채 웹 화면(시험 준비 → 03 센서 연결)에서 확인하세요.\n창을 닫으면 센서 연결이 끝나요.",
                    font=("Malgun Gothic", 9), fg="#666", justify="left")
    hint.pack(fill="x", padx=16, pady=(8, 4))
    tk.Button(root, text="서버·키 다시 설정", command=lambda: ask_settings(root, cfg) and agent.cfg.update(cfg)).pack(anchor="e", padx=16, pady=(0, 12))

    def refresh():
        s = agent.server
        text = s["message"] + (f" · 서버 미등록 센서: {', '.join(s['unknown'])}" if s["unknown"] else "")
        server.config(text=("● " if s["ok"] else "○ ") + text, fg="#1f8f4e" if s["ok"] else "#d23b3b" if s["ok"] is False else "#666")
        for label, st, age in agent.snapshot():
            color, word = COLORS[st]
            state, age_label = rows[label]
            state.config(text=word, fg=color)
            age_label.config(text="신호 없음" if age is None else f"{age:.0f}초 전 수신" if age >= 1 else "방금 수신")
        root.after(500, refresh)

    def close():
        # 종료(보고 스레드 정리·OFFLINE 보고)는 몇 초 걸릴 수 있어 화면을 멈추지 않게 따로 돌리고 끝나면 닫는다
        root.config(cursor="watch")
        server.config(text="○ 센서 연결을 끝내는 중…", fg="#666")
        done = threading.Event()
        threading.Thread(target=lambda: (agent.shutdown(), done.set()), daemon=True).start()

        def wait():
            if done.is_set():
                root.destroy()
            else:
                root.after(200, wait)
        wait()

    root.protocol("WM_DELETE_WINDOW", close)
    refresh()
    root.mainloop()


if __name__ == "__main__":
    main()
