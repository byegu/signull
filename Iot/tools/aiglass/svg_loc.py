"""위치 실험용 의존성 없는 SVG: 오차 누적분포(CDF) 선그래프, 실제 위치 대비 추정 위치 지도.

svg.py 와 같은 팔레트·다크 모드·툴팁 규칙을 쓴다. 선마다 끝에 이름을 직접 적어 색만으로 구분하지 않는다.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

from .svg import DARK, LIGHT, _nice_max

DASHES = ["", "6 4", "2 3", "8 3 2 3"]  # 시리즈 4개 초과 시 색이 반복되므로 선 모양으로도 구분


def _top(subtitle: str, synthetic: bool) -> int:
    return 52 + (18 if subtitle else 0) + (18 if synthetic else 0)


def _head(W: int, H: int, title: str, subtitle: str, synthetic: bool, left: int) -> tuple[list[str], int]:
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        f'role="img" aria-label="{escape(title)}" font-family="system-ui, sans-serif">',
        "<style>",
        "svg{--bg:#fcfcfb;--ink:#1f1f1e;--muted:#6b6a64;--grid:#e4e3de;--warn:#b42318;"
        + "".join(f"--s{i}:{c};" for i, c in enumerate(LIGHT)) + "}",
        "@media (prefers-color-scheme: dark){svg{--bg:#1a1a19;--ink:#f0efec;--muted:#a09f97;--grid:#33332f;"
        "--warn:#f97066;" + "".join(f"--s{i}:{c};" for i, c in enumerate(DARK)) + "}}",
        ".t{fill:var(--ink)} .m{fill:var(--muted);font-size:11px} .g{stroke:var(--grid);stroke-width:1}"
        " .ln{fill:none;stroke-width:2} .ar{stroke-width:1.5;opacity:.85}",
        "</style>",
        f'<rect width="{W}" height="{H}" fill="var(--bg)"/>',
        f'<text class="t" x="{left}" y="24" font-size="15" font-weight="600">{escape(title)}</text>',
    ]
    y = 44
    if subtitle:
        out.append(f'<text class="m" x="{left}" y="{y - 2}">{escape(subtitle)}</text>')
        y += 18
    if synthetic:
        out.append(f'<text x="{left}" y="{y}" font-size="12" font-weight="600" fill="var(--warn)">'
                   "⚠ 예시(합성) 데이터 — 실제 측정 결과가 아님</text>")
        y += 18
    return out, y + 8


def _save(path: Path, out: list[str]) -> Path:
    out.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def cdf_chart(path: Path, title: str, series: dict[str, list[float]], unit: str = "m",
              subtitle: str = "", footer: str = "", synthetic: bool = False, x_max: float | None = None) -> Path:
    """series[name] = 오차 값 목록. x = 오차, y = 그 오차 이하 비율(0–1). 중앙값·p90 보조선."""
    W, H, left, right, bottom = 640, 400, 56, 150, 52
    out, top = _head(W, H, title, subtitle, synthetic, left)
    allv = [v for vs in series.values() for v in vs]
    xmax = x_max or _nice_max(max(allv, default=1.0))
    pw, ph = W - left - right, H - top - bottom

    def X(v: float) -> float:
        return left + pw * min(v, xmax) / xmax

    def Y(p: float) -> float:
        return top + ph * (1 - p)

    for i in range(5):
        p = i / 4
        out.append(f'<line class="g" x1="{left}" x2="{left + pw}" y1="{Y(p):.1f}" y2="{Y(p):.1f}"/>')
        out.append(f'<text class="m" x="{left - 6}" y="{Y(p) + 4:.1f}" text-anchor="end">{p:g}</text>')
        xv = xmax * i / 4
        out.append(f'<text class="m" x="{X(xv):.1f}" y="{top + ph + 16}" text-anchor="middle">{xv:g}</text>')
    out.append(f'<text class="m" x="{left + pw / 2:.1f}" y="{top + ph + 32}" text-anchor="middle">'
               f'위치 오차 ({escape(unit)})</text>')
    out.append(f'<text class="m" x="{left - 6}" y="{top - 8}" text-anchor="end">누적 비율</text>')
    for p in (0.5, 0.9):
        out.append(f'<line class="g" x1="{left}" x2="{left + pw}" y1="{Y(p):.1f}" y2="{Y(p):.1f}" '
                   'stroke-dasharray="2 3"/>')
        out.append(f'<text class="m" x="{left + pw + 4}" y="{Y(p) + 4:.1f}">p{int(p * 100)}</text>')

    for si, (name, vals) in enumerate(series.items()):
        if not vals:
            continue
        vs = sorted(vals)
        n = len(vs)
        pts = [(X(0), Y(0))]
        for i, v in enumerate(vs):
            pts.append((X(v), Y(i / n)))
            pts.append((X(v), Y((i + 1) / n)))
        pts.append((X(xmax), Y(1)))
        col = f"var(--s{si % len(LIGHT)})"
        d = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        med = vs[(n - 1) // 2] if n % 2 else (vs[n // 2 - 1] + vs[n // 2]) / 2
        p90 = vs[min(n - 1, int(round(0.9 * (n - 1))))]
        dash = DASHES[(si // len(LIGHT)) % len(DASHES)]
        out.append(f'<path class="ln" d="{d}" stroke="{col}"' + (f' stroke-dasharray="{dash}"' if dash else "")
                   + f'><title>{escape(name)}: n={n}, 중앙값 {med:.2f} {unit}, p90 {p90:.2f} {unit}</title></path>')
        ly = top + 12 + si * 32  # 이름·요약은 오른쪽 여백에 위에서부터 쌓는다
        out.append(f'<line x1="{left + pw + 30}" x2="{left + pw + 44}" y1="{ly - 4:.1f}" y2="{ly - 4:.1f}" '
                   f'stroke="{col}" stroke-width="2"' + (f' stroke-dasharray="{dash}"' if dash else "") + "/>")
        out.append(f'<text class="t" x="{left + pw + 48}" y="{ly:.1f}" font-size="11">{escape(name)}</text>')
        out.append(f'<text class="m" x="{left + pw + 48}" y="{ly + 12:.1f}" font-size="10">'
                   f'중앙 {med:.2f} · p90 {p90:.2f}</text>')
    if footer:
        out.append(f'<text class="m" x="{left}" y="{H - 8}">{escape(footer)}</text>')
    return _save(path, out)


def position_map(path: Path, title: str, area: dict, anchors: dict[str, dict], points: list[dict],
                 quadrant: dict | None = None, subtitle: str = "", footer: str = "",
                 synthetic: bool = False) -> Path:
    """points: {label, x, y (실제), ex, ey (추정 평균, 없으면 None), err (중앙 오차)}. 실제 → 추정 화살표."""
    (x0, x1), (y0, y1) = area["x"], area["y"]
    left, right, bottom = 56, 24, 60
    W = 560
    side = W - left - right
    H = _top(subtitle, synthetic) + side + bottom
    out, top = _head(W, H, title, subtitle, synthetic, left)
    pad = 0.3
    span = max(x1 - x0, y1 - y0) + 2 * pad

    def X(v: float) -> float:
        return left + side * (v - x0 + pad) / span

    def Y(v: float) -> float:
        return top + side * (1 - (v - y0 + pad) / span)

    out.append(f'<rect x="{X(x0):.1f}" y="{Y(y1):.1f}" width="{X(x1) - X(x0):.1f}" height="{Y(y0) - Y(y1):.1f}" '
               'fill="none" stroke="var(--muted)" stroke-width="1"/>')
    step = 1.0
    v = x0
    while v <= x1 + 1e-9:
        out.append(f'<line class="g" x1="{X(v):.1f}" x2="{X(v):.1f}" y1="{Y(y0):.1f}" y2="{Y(y1):.1f}"/>')
        out.append(f'<text class="m" x="{X(v):.1f}" y="{Y(y0) + 14:.1f}" text-anchor="middle">{v:g}</text>')
        v += step
    v = y0
    while v <= y1 + 1e-9:
        out.append(f'<line class="g" x1="{X(x0):.1f}" x2="{X(x1):.1f}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>')
        out.append(f'<text class="m" x="{X(x0) - 6:.1f}" y="{Y(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
        v += step
    if quadrant:
        qx, qy = quadrant["x"], quadrant["y"]
        out.append(f'<line x1="{X(qx):.1f}" x2="{X(qx):.1f}" y1="{Y(y0):.1f}" y2="{Y(y1):.1f}" '
                   'stroke="var(--muted)" stroke-dasharray="5 4"/>')
        out.append(f'<line x1="{X(x0):.1f}" x2="{X(x1):.1f}" y1="{Y(qy):.1f}" y2="{Y(qy):.1f}" '
                   'stroke="var(--muted)" stroke-dasharray="5 4"/>')
    for aid, a in anchors.items():
        cx, cy = X(a["x"]), Y(a["y"])
        out.append(f'<rect x="{cx - 6:.1f}" y="{cy - 6:.1f}" width="12" height="12" fill="var(--ink)">'
                   f'<title>{escape(aid)} ({a["x"]}, {a["y"]})</title></rect>')
        out.append(f'<text class="m" x="{cx:.1f}" y="{cy - 10:.1f}" text-anchor="middle">{escape(aid)}</text>')
    for p in points:
        tx, ty = X(p["x"]), Y(p["y"])
        out.append(f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="5" fill="none" stroke="var(--ink)" stroke-width="1.5">'
                   f'<title>{escape(p["label"])} 실제 ({p["x"]}, {p["y"]})</title></circle>')
        if p.get("ex") is None:
            out.append(f'<text class="m" x="{tx + 7:.1f}" y="{ty - 6:.1f}">{escape(p["label"])} n/a</text>')
            continue
        ex, ey = X(p["ex"]), Y(p["ey"])
        out.append(f'<line class="ar" x1="{tx:.1f}" y1="{ty:.1f}" x2="{ex:.1f}" y2="{ey:.1f}" stroke="var(--s1)"/>')
        out.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="4" fill="var(--s0)"><title>{escape(p["label"])} 추정 평균 '
                   f'({p["ex"]:.2f}, {p["ey"]:.2f}) · 중앙 오차 {p.get("err", 0):.2f} m · n={p.get("n", "")}</title></circle>')
        out.append(f'<text class="m" x="{tx + 7:.1f}" y="{ty - 6:.1f}">{escape(p["label"])}</text>')
    ly = H - 14
    out.append(f'<circle cx="{left + 6}" cy="{ly - 4}" r="5" fill="none" stroke="var(--ink)" stroke-width="1.5"/>')
    out.append(f'<text class="t" x="{left + 16}" y="{ly}" font-size="11">실제 위치</text>')
    out.append(f'<circle cx="{left + 90}" cy="{ly - 4}" r="4" fill="var(--s0)"/>')
    out.append(f'<text class="t" x="{left + 100}" y="{ly}" font-size="11">추정 평균 (선 = 오차)</text>')
    out.append(f'<rect x="{left + 228}" y="{ly - 10}" width="12" height="12" fill="var(--ink)"/>')
    out.append(f'<text class="t" x="{left + 246}" y="{ly}" font-size="11">센서</text>')
    if footer:
        out.append(f'<text class="m" x="{left}" y="{ly - 20}">{escape(footer)}</text>')
    return _save(path, out)
