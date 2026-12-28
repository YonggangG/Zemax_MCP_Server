"""Network-free HTML and SVG primitives; no GUI or plotting runtime required."""

from __future__ import annotations

import json
import math
import re
from html import escape
from typing import Any

COLORS = ("#006c70", "#bd451b", "#345bb1", "#93277a", "#475c15", "#8c511e")


def text(v: Any) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.7g}" if math.isfinite(v) else "—"
    return escape(str(v))


def details(obj: Any) -> str:
    return (
        "<details><summary>Settings and evidence</summary><pre>"
        + escape(json.dumps(obj, indent=2, allow_nan=False))
        + "</pre></details>"
    )


def table(rows: list[dict[str, Any]], keys: str) -> str:
    names = keys.split()
    head = "".join(f"<th>{text(k)}</th>" for k in names)
    body = "".join(
        "<tr>" + "".join(f"<td>{text(r.get(k))}</td>" for k in names) + "</tr>" for r in rows
    )
    return (
        f'<div class="scroll"><table><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )


def chart(
    title: str,
    series: dict[str, list[tuple[float, float]]],
    *,
    scatter: bool = False,
    airy: float | None = None,
) -> str:
    points = [p for line in series.values() for p in line]
    if not points or any(not math.isfinite(v) for p in points for v in p):
        raise ValueError("missing graph coordinates")
    x, y = zip(*points, strict=True)
    low, high = min(x), max(x)
    bottom, top = min(y), max(y)
    if scatter:
        radius = max(0.001, airy or 0.0, max(abs(v) for p in points for v in p)) * 1.1
        low = bottom = -radius
        top = high = radius
    if high == low:
        high += 0.5
        low -= 0.5
    if top == bottom:
        top += 0.05
        bottom -= 0.05
    width = 240 if scatter else 510
    parts = [
        f"<figure><figcaption>{text(title)}</figcaption>"
        f'<svg role="img" aria-label="{text(title)}" '
        f'viewBox="0 0 {width + 112} 295">'
    ]
    for i in range(5):
        u, v = 74 + width * i / 4, 252 - 60 * i
        parts.append(
            f'<path d="M{u} 12V252 M74 {v}h{width}" stroke="#d5e2e8"/>'
            f'<text x="{u}" y="274" text-anchor="middle">'
            f"{low + (high - low) * i / 4:.4g}</text>"
            f'<text x="68" y="{v + 4}" text-anchor="end">'
            f"{bottom + (top - bottom) * i / 4:.4g}</text>"
        )
    legend = []
    for i, (name, line) in enumerate(series.items()):
        color = COLORS[i % len(COLORS)]
        xy = [
            (74 + width * (a - low) / (high - low), 252 - 240 * (b - bottom) / (top - bottom))
            for a, b in line
        ]
        if scatter or len(line) <= 12:
            parts.extend(
                f'<circle cx="{a:.3f}" cy="{b:.3f}" r="2.2" fill="{color}"/>' for a, b in xy
            )
        if not scatter:
            coords = " ".join(f"{a:.3f},{b:.3f}" for a, b in xy)
            parts.append(
                f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="2"/>'
            )
        legend.append(f'<span style="color:{color}">● {text(name)}</span>')
    if scatter and airy is not None:
        parts.append(
            f'<circle class="airy" cx="194" cy="132" r="{120 * airy / radius:.6g}" '
            'fill="none" stroke="#b03116" stroke-width="1.5" stroke-dasharray="5 3"/>'
        )
        legend.append(
            f'<span style="color:#b03116">Airy Ø {2 * airy:.4g} µm · r {airy:.4g} µm</span>'
        )
    return "".join(parts) + "</svg>" + " &nbsp; ".join(legend) + "</figure>"


def heatmap(grid: dict[str, Any], label: str) -> str:
    rows = grid["values"]
    n = len(rows)
    z = [v for row in rows for v in row if v is not None]
    if not z or not all(math.isfinite(v) for v in z):
        raise ValueError("empty wavefront")
    scale = max(map(abs, z)) or 1e-12
    out = [
        f"<figure><figcaption>{text(label)} · waves · +Y up</figcaption>"
        f'<svg viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
    ]
    for y, row in enumerate(reversed(rows)):
        for x, v in enumerate(row):
            if v is None:
                continue
            k = round(245 - 210 * abs(v) / scale)
            rgb = (245, k, k) if v > 0 else (k, k, 245)
            out.append(f'<rect x="{x}" y="{y}" width="1" height="1" fill="rgb{rgb}"/>')
    return (
        "".join(out)
        + f"</svg>Blue -{scale:.4g} · white 0 · red +{scale:.4g} · blank = invalid</figure>"
    )


def render(sections: dict[str, str], verdict: str, missing: list[str]) -> str:
    nav = "".join(f'<a href="#s{i}">{i:02} {text(k)}</a>' for i, k in enumerate(sections, 1))
    body = "".join(
        f'<section id="s{i}"><h2>{i:02} / {text(k)}</h2>{v}</section>'
        for i, (k, v) in enumerate(sections.items(), 1)
    )
    popups: list[str] = []

    def enlarge(match: re.Match[str]) -> str:
        key = f"plot{len(popups) + 1}"
        figure = match.group(0)
        controls = "".join(
            f'<label><input type="radio" name="{key}" value="{z}" '
            + ("checked" if z == 1 else "")
            + f">{z}x</label>"
            for z in (1, 2, 4, 8)
        )
        popups.append(
            f'<div class="viewer" id="{key}" popover><div class="controls">'
            + controls
            + f'<button popovertarget="{key}" popovertargetaction="hide">'
            f'Close (Esc)</button></div><div class="canvas">{figure}</div></div>'
        )
        return (
            f'<div class="plot">{figure}<button class="expand" popovertarget="{key}" '
            f'aria-label="Enlarge plot {len(popups)}"></button></div>'
        )

    body = re.sub(r"<figure>.*?</figure>", enlarge, body, flags=re.S)
    return (
        """<!doctype html><html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy"
content="default-src 'none';img-src data:;style-src 'unsafe-inline';
base-uri 'none';form-action 'none'">
<title>Optical Design Review</title><style>
body{background:#f1f5f8;
color:#172d41;
font:15px/1.55 system-ui;
margin:auto;
max-width:1120px;
padding:2vw}
header,section,nav{padding:22px;
margin:14px 0;
border-radius:10px;
background:white}
header{background:#103046;
color:white}
h1,h2{margin:0 0 12px}
h2{font-size:20px;
color:#006c70}
nav,.grid{display:grid;
grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));
gap:12px}
a{color:#006064}
table{width:100%;
border-collapse:collapse;
font-variant-numeric:tabular-nums;
font-size:13px}
td,th{padding:6px;
text-align:left;
border-bottom:1px solid #dde6eb}
th{background:#e8f1f3}
figure{margin:12px auto;
max-width:780px;
break-inside:avoid}
figcaption{font-weight:600}
svg,img{width:100%;
display:block}
svg{font:11px system-ui}
.plot{position:relative;min-width:0}
.expand{position:absolute;inset:0;width:100%;border:none;background:transparent;cursor:zoom-in}
.expand:focus-visible,.expand:hover{outline:2px solid #006c70}
.viewer{width:94vw;height:93vh;overflow:hidden;border:none;border-radius:10px;padding:0}
.viewer:not(:popover-open){display:none}
.viewer::backdrop{background:#102a40c9}
.controls{display:flex;align-items:center;gap:1em;height:54px;padding:0 12px;background:#edf5f6}
.controls button{margin-left:auto;padding:6px 12px;cursor:pointer}
.canvas{overflow:auto;height:calc(100% - 54px)}
.canvas figure{width:96%;max-width:none;text-align:center}
.canvas svg{max-height:69vh}
.viewer:has([value="2"]:checked) figure{width:200%}
.viewer:has([value="4"]:checked) figure{width:400%}
.viewer:has([value="8"]:checked) figure{width:800%}
.viewer:has([value="2"]:checked) svg{max-height:138vh}
.viewer:has([value="4"]:checked) svg{max-height:276vh}
.viewer:has([value="8"]:checked) svg{max-height:552vh}
@supports not selector(:popover-open){.viewer,.expand{display:none}}
pre,.scroll{overflow:auto}
summary{cursor:pointer;
color:#006064}
details{margin-top:16px}
.warning{color:#a53a11}
section{overflow-wrap:anywhere}
@media print{body{background:white;
font-size:11px}
nav,.viewer,.expand{display:none!important}
section{padding:4px}
h2{break-after:avoid}
.scroll{overflow:visible}
td,th{font-size:9px;
padding:2px}
}

</style><header>PRIVATE / ZEMAX MCP · 0.5.0<h1>Optical Design Review</h1>"""
        + f"Nominal specification: <b>{text(verdict)}</b> · "
        f"{len(missing)} unavailable panels</header><nav>{nav}</nav>"
        + "<p>Select a plot to enlarge it. Use 1x to 8x and scroll to inspect. Esc closes.</p>"
        + body
        + "".join(popups)
        + "</html>"
    )
