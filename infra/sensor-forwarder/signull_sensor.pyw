"""Signull 센서 연결 — 바탕화면 아이콘으로 여는 창 (S15P31B104-197).

처음 열면 서버 주소와 웹 로그인과 같은 감독관 이름·개인 접속 코드를 묻고 %APPDATA%\\Signull\\sensor-agent.json 에 저장한다.
배정 고사실이 여럿이면 고르게 한다.
관측 전송(MQTT) 자격 증명은 로그인한 감독관 기준으로 서버가 자동 발급한다(S15P31B104-207). 창에는 상태 한 줄만 보인다.
창을 켜 두는 동안 센서 상태를 서버로 보낸다. 창을 닫으면 센서에 STOP, 서버에 OFFLINE 을 알린다.
감독관 확인 단축키(S15P31B104-229): 이 창이 앞에 있을 때 숫자 키(설정 hotkey_seats, 기본 1=A1 2=A2 3=B2 4=B1)를 누르면
실물을 확인한 그 자리로 확정해 분석 사건과 같은 알림을 보내고, 확정 중에는 그 세션의 안경 탐지 알림을 막는다.
같은 키를 다시 누르면 확정을 풀고 측정 모드로 돌아가며, 다른 키를 누르면 그 자리로 바꿔 고정한다.
"""
import os
import re
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent import Agent, file_logger, load_config, save_config  # noqa: E402

ICON = Path(__file__).resolve().parent / "signull.ico"
CODE = re.compile(r"[0-9A-F]{8}|P[0-9A-F]{32}")
COLORS = {"ONLINE": ("#1f8f4e", "연결됨"), "DELAYED": ("#c27c0e", "응답 지연"), "OFFLINE": ("#d23b3b", "확인 필요")}


def set_icon(win: tk.Misc) -> None:
    try:
        win.iconbitmap(default=str(ICON))
    except tk.TclError:
        pass


def has_login(cfg: dict) -> bool:
    return bool(cfg.get("name", "").strip()) and bool(CODE.fullmatch(re.sub(r"[^0-9A-Za-z]", "", cfg.get("code", "")).upper()))


def ask_settings(root: tk.Tk, cfg: dict) -> bool:
    """서버 주소·감독관 이름·개인 접속 코드 입력 창(웹 로그인과 같은 값). 저장하면 True."""
    win = tk.Toplevel(root)
    win.title("Signull 센서 연결 · 로그인")
    win.resizable(False, False)
    tk.Label(win, text="웹 화면에 로그인할 때 쓰는 이름과 개인 접속 코드를 넣어 주세요.").grid(row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(12, 8))
    fields = {}
    for row, (key, label, show) in enumerate((("service", "서버 주소", ""), ("name", "이름", ""), ("code", "개인 접속 코드", "•")), start=1):
        tk.Label(win, text=label).grid(row=row, column=0, sticky="w", padx=12, pady=4)
        e = tk.Entry(win, width=42, show=show)
        e.insert(0, cfg.get(key, ""))
        e.grid(row=row, column=1, padx=12, pady=4)
        fields[key] = e
    tk.Label(win, text="이 노트북 사용자 폴더에만 저장돼요.", fg="#666").grid(row=4, column=1, sticky="w", padx=12)
    result = {"ok": False}

    def ok():
        s = fields["service"].get().strip().rstrip("/")
        name, code = fields["name"].get().strip(), fields["code"].get().strip()
        if not s.startswith(("http://", "https://")):
            messagebox.showerror("서버 주소", "https:// 로 시작하는 주소를 넣어 주세요.", parent=win)
            return
        if not has_login({"name": name, "code": code}):
            messagebox.showerror("로그인", "이름과 개인 접속 코드(8자리 또는 P로 시작하는 33자리)를 확인해 주세요.", parent=win)
            return
        cfg.update(service=s, name=name, code=code, room_id="")
        cfg.pop("token", None)   # 예전 버전의 서버 전용 키는 더 쓰지 않는다
        save_config(cfg)
        result["ok"] = True
        win.destroy()

    tk.Button(win, text="저장", width=10, command=ok).grid(row=5, column=1, sticky="e", padx=12, pady=12)
    win.bind("<Return>", lambda _e: ok())
    win.protocol("WM_DELETE_WINDOW", win.destroy)
    win.grab_set()
    fields["name" if cfg.get("service") else "service"].focus_set()
    root.wait_window(win)
    return result["ok"]


def ask_room(root: tk.Tk, rooms: list[tuple[str, str]]) -> str | None:
    """배정 고사실이 여럿일 때 하나를 고른다."""
    win = tk.Toplevel(root)
    win.title("고사실 선택")
    win.resizable(False, False)
    tk.Label(win, text="센서를 연결할 고사실을 골라 주세요.").pack(anchor="w", padx=12, pady=(12, 6))
    choice = tk.StringVar(value=rooms[0][0])
    for rid, name in rooms:
        tk.Radiobutton(win, text=name, value=rid, variable=choice).pack(anchor="w", padx=20)
    result = {"room": None}

    def ok():
        result["room"] = choice.get()
        win.destroy()

    tk.Button(win, text="선택", width=10, command=ok).pack(anchor="e", padx=12, pady=12)
    win.grab_set()
    root.wait_window(win)
    return result["room"]


def open_logger():
    """운영 로그 파일. 폴더를 못 만들면 로그 없이 동작한다(센서 연결이 먼저)."""
    try:
        log = file_logger()
    except OSError:
        return None
    sys.excepthook = lambda t, e, tb: log(f"[오류] 처리되지 않은 예외 {t.__name__}: {e}")
    threading.excepthook = lambda a: log(f"[오류] {a.thread.name if a.thread else '?'} 스레드 예외 "
                                         f"{a.exc_type.__name__}: {a.exc_value}")
    return log


def main() -> None:
    log = open_logger()
    root = tk.Tk()
    root.title("Signull 센서 연결")
    root.resizable(False, False)
    set_icon(root)
    root.withdraw()
    cfg = load_config()
    if not has_login(cfg) and not ask_settings(root, cfg):
        root.destroy()
        return
    agent = Agent(cfg, log=log or (lambda m: None))
    try:
        agent.start()
    except OSError:
        if log:
            log(f"[오류] 센서 수신 포트 {cfg['listen_port']} 를 열 수 없음 — 다른 수신 프로그램 확인")
        messagebox.showerror("Signull 센서 연결",
                             f"센서 수신 포트 {cfg['listen_port']} 을(를) 열 수 없어요.\n"
                             "다른 센서 프로그램(win_relay·net-relay·make live)이 켜져 있으면 끄고 다시 열어 주세요.")
        root.destroy()
        return
    root.deiconify()

    server = tk.Label(root, font=("Malgun Gothic", 11), anchor="w")
    server.pack(fill="x", padx=16, pady=(14, 6))
    rows = {}
    box = tk.Frame(root)
    box.pack(fill="x", padx=16)
    shown = {"nodes": None}

    def build_rows(nodes: dict):
        """센서 줄을 다시 그린다. 웹에서 센서를 더하거나 빼면 프로그램이 서버 목록을 받아 nodes 가 바뀐다."""
        for w in box.winfo_children():
            w.destroy()
        rows.clear()
        if not nodes:
            tk.Label(box, text="이 고사실에 사용하는 센서가 없어요 (웹 센서·구역 지정에서 정해요)",
                     font=("Malgun Gothic", 10), fg="#666", anchor="w").grid(row=0, column=0, pady=3)
        for i, uid in enumerate(nodes):
            name = tk.Label(box, text=nodes[uid], font=("Malgun Gothic", 14, "bold"), width=5, anchor="w")
            state = tk.Label(box, font=("Malgun Gothic", 13), width=10, anchor="w")
            age = tk.Label(box, font=("Malgun Gothic", 10), fg="#666", width=14, anchor="w")
            name.grid(row=i, column=0, pady=3)
            state.grid(row=i, column=1)
            age.grid(row=i, column=2)
            rows[nodes[uid]] = (state, age)
        shown["nodes"] = nodes
    mqtt_line = tk.Label(root, font=("Malgun Gothic", 9), anchor="w", justify="left", wraplength=520)
    mqtt_line.pack(fill="x", padx=16)
    seats = agent.hotkey_seats()
    keys_text = " · ".join(f"{k} → {v}" for k, v in sorted(seats.items()))
    tk.Label(root, text=f"실물 확인 후 숫자 키로 자리 확정(다시 누르면 취소): {keys_text}" if seats else "자리 확정 단축키가 설정되지 않았어요",
             font=("Malgun Gothic", 9, "bold"), anchor="w").pack(fill="x", padx=16, pady=(8, 0))
    mode_line = tk.Label(root, font=("Malgun Gothic", 13, "bold"), anchor="w")
    mode_line.pack(fill="x", padx=16)
    manual_line = tk.Label(root, font=("Malgun Gothic", 10), anchor="w", justify="left", wraplength=520)
    manual_line.pack(fill="x", padx=16)

    def on_key(event):
        # 이 창(root)의 키만 받는다. 로그인·고사실 창은 따로라 숫자 입력이 알림이 되지 않는다. 입력 칸 포커스도 무시
        if isinstance(event.widget, tk.Entry) or picking["open"]:
            return
        key = event.char or (event.keysym[3:] if event.keysym.startswith("KP_") else "")
        if key and agent.confirm_seat(key):
            manual_line.config(text=agent.manual["message"], fg="#666")
    root.bind("<KeyPress>", on_key)
    hint = tk.Label(root, text="이 창을 켜 둔 채 웹 화면(시험 준비 → 03 센서 연결)에서 확인하세요.\n창을 닫으면 센서 연결이 끝나요.",
                    font=("Malgun Gothic", 9), fg="#666", justify="left")
    hint.pack(fill="x", padx=16, pady=(8, 4))
    def relogin():
        if ask_settings(root, cfg):
            agent.set_credentials(cfg["service"], cfg["name"], cfg["code"])

    buttons = tk.Frame(root)
    buttons.pack(fill="x", padx=16, pady=(0, 12))
    tk.Button(buttons, text="로그인 정보 다시 입력", command=relogin).pack(side="right")

    def open_logs():
        folder = log.path.parent if log else None
        if folder and hasattr(os, "startfile"):
            os.startfile(folder)   # noqa: S606 — Windows 탐색기로 사용자 폴더를 연다
        elif folder:
            messagebox.showinfo("운영 로그", str(folder), parent=root)

    if log:
        tk.Button(buttons, text="로그 폴더 열기", command=open_logs).pack(side="right", padx=(0, 8))
    picking = {"open": False}

    def pick_room():
        picking["open"] = True
        rid = ask_room(root, agent.rooms)
        picking["open"] = False
        if rid:
            agent.choose_room(rid)
            cfg["room_id"] = rid
            save_config(cfg)

    def refresh():
        s = agent.server
        if len(agent.rooms) > 1 and not picking["open"]:
            root.after(0, pick_room)
        room = f"{agent.room_name} · " if agent.room_name else ""
        text = room + s["message"] + (f" · 이 고사실에 없는 센서: {', '.join(s['unknown'])}" if s["unknown"] else "")
        server.config(text=("● " if s["ok"] else "○ ") + text, fg="#1f8f4e" if s["ok"] else "#d23b3b" if s["ok"] is False else "#666")
        ok, line = agent.mqtt_line()   # 켜짐 + gatewayId / 서버 준비 중 / 권한 없음 / 꺼짐 + 이유 (비밀번호는 없음)
        mqtt_line.config(text=line, fg="#1f8f4e" if ok else "#d23b3b" if ok is False else "#666")
        m = agent.manual
        manual_line.config(text=m["message"], fg="#1f8f4e" if m["ok"] else "#d23b3b" if m["ok"] is False else "#666")
        # 마지막으로 서버가 알려 준 상태. 보고 주기마다 sensor_sync_s 간격으로 서버 상태를 다시 읽는다
        if not m.get("known"):
            mode_line.config(text="○ 자리 확정 상태를 서버에서 확인하는 중", fg="#666")
        else:
            mode_line.config(text=f"● {m['active']} 자리 고정 중 · 안경 알림 멈춤 (같은 키로 취소)" if m["active"] else "○ 측정 모드",
                             fg="#d23b3b" if m["active"] else "#1f8f4e")
        if agent.tracker.nodes != shown["nodes"]:
            build_rows(agent.tracker.nodes)
        for label, st, age in agent.snapshot():
            if label not in rows:   # 목록이 방금 바뀌어 다음 갱신에 다시 그린다
                continue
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
