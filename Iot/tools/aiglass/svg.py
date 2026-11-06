"""의존성 없는 SVG 묶음 막대그래프.

- x축 범주(예: 거리 1/3/8 m) × 시리즈(예: 관측 방식 ble/wifi/ble+wifi)
- 시리즈 색은 고정 순서로 배정(라이트/다크 각각 검증된 팔레트), 막대 위에 값을 직접 표기해
  색만으로 구분하지 않는다. 값이 없으면(분모 0) 'n/a' 로 표시.
- intervals 를 주면 95% 신뢰구간 수염을 그린다.
- 마우스를 올리면 <title> 툴팁으로 시리즈·범주·값·n 을 보여 준다.
"""

from __future__ import annotations

import math
from html import escape
from pathlib import Path

# 범주형 팔레트 슬롯 1–4 (라이트/다크). 대비 3:1 미만 슬롯은 값 라벨로 보완
LIGHT = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
DARK = ["#3987e5", "#d95926", "#199e70", "#c98500"]


def _nice_max(vmax: float) -> float:
    if vmax <= 0:
        return 1.0
    exp = 10 ** math.floor(math.log10(vmax))
    for m in (1, 2, 2.5, 5, 10):
        if m * exp >= vmax:
            return m * exp
    return 10 * exp


def text_w(t: str, px: float = 7.0) -> float:
    """대략적 글자 폭: 한글 등 전각 문자는 1.7배."""
    return sum(px * (1.7 if ord(ch) > 0x2E80 else 1.0) for ch in t)


def grouped_bar_chart(path: Path, title: str, categories: list[str], series: list[str],
                      values: list[list[float | None]], unit: str = "ratio", synthetic: bool = False,
                      footer: str = "", subtitle: str = "",
                      intervals: list[list[tuple | None]] | None = None,
                      counts: list[list[int | None]] | None = None) -> Path:
    """values[s][c] = 시리즈 s, 범주 c 의 값. unit='ratio' 면 0–1 축, 아니면 자동 축(단위 표기)."""
    series = series[: len(LIGHT)]
    flat = [v for row in values for v in row if v is not None]
    hi = [iv[1] for row in (intervals or []) for iv in row if iv and iv[1] is not None]
    ymax = 1.0 if unit == "ratio" else _nice_max(max(flat + hi, default=1.0))
    lo = [iv[0] for row in (intervals or []) for iv in row if iv and iv[0] is not None]
    ymin = min(0.0, min(flat + lo, default=0.0))

    bar_w = 26
    group_w = max(len(series) * (bar_w + 2) + 28, 96)
    left, right, top, bottom = 56, 20, 72 if synthetic else 56, 64
    W = max(560, left + right + group_w * len(categories))
    H = 380
    pw, ph = W - left - right, H - top - bottom
    group_w = pw / max(1, len(categories))

    def y(v: float) -> float:
        return top + ph * (1 - (v - ymin) / (ymax - ymin))

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        f'role="img" aria-label="{escape(title)}" font-family="system-ui, sans-serif">',
        "<style>",
        "svg{--bg:#fcfcfb;--ink:#1f1f1e;--muted:#6b6a64;--grid:#e4e3de;--warn:#b42318;"
        + "".join(f"--s{i}:{c};" for i, c in enumerate(LIGHT)) + "}",
        "@media (prefers-color-scheme: dark){svg{--bg:#1a1a19;--ink:#f0efec;--muted:#a09f97;--grid:#33332f;--warn:#f97066;"
        + "".join(f"--s{i}:{c};" for i, c in enumerate(DARK)) + "}}",
        ".t{fill:var(--ink)} .m{fill:var(--muted);font-size:11px} .g{stroke:var(--grid);stroke-width:1}"
        " .ci{stroke:var(--ink);stroke-width:1.2;opacity:.7} .bar:hover{opacity:.85}",
        "</style>",
        f'<rect width="{W}" height="{H}" fill="var(--bg)"/>',
        f'<text class="t" x="{left}" y="24" font-size="15" font-weight="600">{escape(title)}</text>',
    ]
    yline = 44
    if subtitle:
        out.append(f'<text class="m" x="{left}" y="{yline - 2}">{escape(subtitle)}</text>')
        yline += 18
    if synthetic:
        out.append(f'<text x="{left}" y="{yline}" font-size="12" font-weight="600" fill="var(--warn)">'
                   "⚠ 예시(합성) 데이터 — 실제 측정 결과가 아님</text>")

    ticks = 4
    if ymin < 0:  # 음수 축: 0 을 지나는 보기 좋은 눈금
        step = _nice_max((ymax - ymin) / ticks)
        ymin = math.floor(ymin / step) * step
        ymax = max(step, math.ceil(max(flat + hi, default=0) / step) * step)
        ticks = int(round((ymax - ymin) / step))
    for i in range(ticks + 1):
        v = round(ymin + (ymax - ymin) * i / ticks, 10)
        out.append(f'<line class="g" x1="{left}" x2="{W - right}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>')
        out.append(f'<text class="m" x="{left - 6}" y="{y(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
    if unit != "ratio":
        out.append(f'<text class="m" x="{left - 6}" y="{top - 10}" text-anchor="end">({escape(unit)})</text>')

    for ci, cat in enumerate(categories):
        gx = left + ci * group_w
        total_w = len(series) * (bar_w + 2) - 2
        x0 = gx + (group_w - total_w) / 2
        for si, name in enumerate(series):
            v = values[si][ci]
            x = x0 + si * (bar_w + 2)
            cx = x + bar_w / 2
            n_txt = f" · n={counts[si][ci]}" if counts and counts[si][ci] is not None else ""
            if v is None:
                out.append(f'<text class="m" x="{cx:.1f}" y="{y(0) - 4:.1f}" text-anchor="middle">n/a'
                           f'<title>{escape(name)} · {escape(cat)}: 계산 불가(분모 0){n_txt}</title></text>')
                continue
            yt, y0 = y(max(v, 0)), y(min(v, 0))
            h = y0 - yt
            r = min(4, h / 2, bar_w / 2)
            d = (f"M{x:.1f},{y0:.1f} V{yt + r:.1f} Q{x:.1f},{yt:.1f} {x + r:.1f},{yt:.1f} "
                 f"H{x + bar_w - r:.1f} Q{x + bar_w:.1f},{yt:.1f} {x + bar_w:.1f},{yt + r:.1f} V{y0:.1f} Z")
            iv = intervals[si][ci] if intervals else None
            ci_txt = f" [95% CI {iv[0]:.3f}–{iv[1]:.3f}]" if iv and iv[0] is not None else ""
            out.append(f'<path class="bar" d="{d}" fill="var(--s{si})"><title>{escape(name)} · {escape(cat)}: '
                       f'{v:.3f}{ci_txt}{n_txt}</title></path>')
            label_y = yt - 4
            if iv and iv[0] is not None:
                ylo, yhi = y(iv[0]), y(iv[1])
                out.append(f'<line class="ci" x1="{cx:.1f}" x2="{cx:.1f}" y1="{ylo:.1f}" y2="{yhi:.1f}"/>')
                out.append(f'<line class="ci" x1="{cx - 4:.1f}" x2="{cx + 4:.1f}" y1="{yhi:.1f}" y2="{yhi:.1f}"/>')
                out.append(f'<line class="ci" x1="{cx - 4:.1f}" x2="{cx + 4:.1f}" y1="{ylo:.1f}" y2="{ylo:.1f}"/>')
                label_y = min(label_y, yhi - 4)
            fmt = f"{v:.2f}" if unit == "ratio" else f"{v:.3g}"
            out.append(f'<text class="t" x="{cx:.1f}" y="{label_y:.1f}" font-size="10" text-anchor="middle">{fmt}</text>')
        for li, part in enumerate(cat.split("\n")):  # 범주 이름의 \n 은 줄바꿈
            out.append(f'<text class="t" x="{gx + group_w / 2:.1f}" y="{top + ph + 18 + 14 * li}" font-size="12" '
                       f'text-anchor="middle">{escape(part)}</text>')

    lx = left
    for si, name in enumerate(series):
        out.append(f'<rect x="{lx}" y="{H - 22}" width="10" height="10" rx="2" fill="var(--s{si})"/>')
        out.append(f'<text class="t" x="{lx + 14}" y="{H - 13}" font-size="11">{escape(name)}</text>')
        lx += 14 + text_w(name) + 18
    if footer:
        out.append(f'<text class="m" x="{W - right}" y="{H - 13}" text-anchor="end">{escape(footer)}</text>')
    out.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path
