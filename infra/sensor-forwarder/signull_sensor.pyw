"""Signull 센서 연결 — 바탕화면 아이콘으로 여는 창 (S15P31B104-197).

처음 열면 서버 주소와 웹 로그인과 같은 감독관 이름·개인 접속 코드를 묻고 %APPDATA%\\Signull\\sensor-agent.json 에 저장한다.
배정 고사실이 여럿이면 고르게 한다.
창을 켜 두는 동안 센서 상태를 서버로 보낸다. 창을 닫으면 센서에 STOP, 서버에 OFFLINE 을 알린다.
"""
import re
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent import MQTT_ENVS, Agent, load_config, mqtt_config_error, save_config  # noqa: E402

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


def ask_mqtt(root: tk.Tk, cfg: dict) -> bool:
    """관측 전송(MQTT) 설정 입력 창. 서버 주소를 비우면 꺼진다. 저장하면 True(프로그램을 다시 열면 적용).
    비밀번호는 화면에 채워 보여 주지 않는다 — 비워 두면 저장된 값을 그대로 쓴다.
    사용자명 입력란은 두지 않는다 — 브로커 ACL 이 사용자명=게이트웨이 ID 만 허용하므로 저장 때 비워 게이트웨이 ID 를 쓰게 한다
    (예전에 다른 사용자명을 저장했어도 여기서 저장하면 바로잡힌다)."""
    m = dict(cfg.get("mqtt") or {})
    win = tk.Toplevel(root)
    win.title("Signull 센서 연결 · 관측 전송 설정")
    win.resizable(False, False)
    tk.Label(win, text="운영팀이 알려 준 MQTT 브로커 정보를 넣어 주세요. 브로커 주소를 비우면 관측 전송을 끕니다.").grid(
        row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(12, 8))
    fields = {}
    for row, (key, label, show) in enumerate((("host", "브로커 주소", ""), ("port", "포트", ""),
                                              ("gateway_id", "게이트웨이 ID(브로커 사용자명)", ""),
                                              ("password", "비밀번호", "•")), start=1):
        tk.Label(win, text=label).grid(row=row, column=0, sticky="w", padx=12, pady=4)
        e = tk.Entry(win, width=42, show=show)
        if key != "password":
            e.insert(0, str(m.get(key, "")))
        e.grid(row=row, column=1, padx=12, pady=4)
        fields[key] = e
    tk.Label(win, text="비워 두면 저장된 비밀번호를 그대로 써요." if m.get("password") else "",
             fg="#666").grid(row=5, column=1, sticky="w", padx=12)
    tls = tk.BooleanVar(value=bool(m.get("tls", True)))
    tk.Checkbutton(win, text="TLS 사용", variable=tls).grid(row=6, column=1, sticky="w", padx=12)
    env = tk.StringVar(value=m.get("env") if m.get("env") in MQTT_ENVS else "dev")
    tk.Label(win, text="환경").grid(row=7, column=0, sticky="w", padx=12, pady=4)
    tk.OptionMenu(win, env, *MQTT_ENVS).grid(row=7, column=1, sticky="w", padx=12)
    tk.Label(win, text="이 노트북 사용자 폴더에만 저장돼요. 저장한 뒤 이 창을 닫고 다시 열면 적용돼요.", fg="#666").grid(
        row=8, column=0, columnspan=2, sticky="w", padx=12)
    result = {"ok": False}

    def ok():
        new = {k: fields[k].get().strip() for k in ("host", "port", "gateway_id")}
        new.update(username="", tls=tls.get(), env=env.get(), password=fields["password"].get() or m.get("password", ""))
        err = mqtt_config_error(new)
        if err:
            messagebox.showerror("관측 전송 설정", err, parent=win)
            return
        new["port"] = int(new["port"]) if new["port"].isdigit() else 8883
        cfg["mqtt"] = new
        save_config(cfg)
        result["ok"] = True
        win.destroy()

    tk.Button(win, text="저장", width=10, command=ok).grid(row=9, column=1, sticky="e", padx=12, pady=12)
    win.protocol("WM_DELETE_WINDOW", win.destroy)
    win.grab_set()
    fields["host"].focus_set()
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


def main() -> None:
    root = tk.Tk()
    root.title("Signull 센서 연결")
    root.resizable(False, False)
    set_icon(root)
    root.withdraw()
    cfg = load_config()
    if not has_login(cfg) and not ask_settings(root, cfg):
        root.destroy()
        return
    agent = Agent(cfg, log=lambda m: None)
    try:
        agent.start()
    except OSError:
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
    for i, uid in enumerate(cfg["nodes"]):
        name = tk.Label(box, text=cfg["nodes"][uid], font=("Malgun Gothic", 14, "bold"), width=5, anchor="w")
        state = tk.Label(box, font=("Malgun Gothic", 13), width=10, anchor="w")
        age = tk.Label(box, font=("Malgun Gothic", 10), fg="#666", width=14, anchor="w")
        name.grid(row=i, column=0, pady=3)
        state.grid(row=i, column=1)
        age.grid(row=i, column=2)
        rows[cfg["nodes"][uid]] = (state, age)
    mqtt_line = tk.Label(root, font=("Malgun Gothic", 9), fg="#d23b3b", anchor="w", justify="left", wraplength=520)
    mqtt_line.pack(fill="x", padx=16)
    hint = tk.Label(root, text="이 창을 켜 둔 채 웹 화면(시험 준비 → 03 센서 연결)에서 확인하세요.\n창을 닫으면 센서 연결이 끝나요.",
                    font=("Malgun Gothic", 9), fg="#666", justify="left")
    hint.pack(fill="x", padx=16, pady=(8, 4))
    def relogin():
        if ask_settings(root, cfg):
            agent.set_credentials(cfg["service"], cfg["name"], cfg["code"])

    buttons = tk.Frame(root)
    buttons.pack(fill="x", padx=16, pady=(0, 12))
    tk.Button(buttons, text="로그인 정보 다시 입력", command=relogin).pack(side="right")
    tk.Button(buttons, text="관측 전송 설정", command=lambda: ask_mqtt(root, cfg)).pack(side="right", padx=(0, 6))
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
        mqtt_line.config(text=f"관측 전송 꺼짐: {agent.mqtt_error}" if agent.gateway is None and agent.mqtt_error else "")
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
