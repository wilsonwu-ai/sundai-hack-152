#!/usr/bin/env python3
"""Draw the explainer graphics in docs/img/ for the README and the GitHub Pages site.

Style: Wilson Wu's personal brand. Harbor Navy and Copper on Chalk paper, the Benton Sans
stack with Public Sans and system fallbacks. Each SVG is self-contained (no scripts, nothing
loaded from the network) with its own <title> and <desc>. Every class, id and keyframe name
carries a per-file prefix, so the files can also be inlined on one page.

Numbers: 7.7% and 0.3% are the two figures Dan's family published (openastrocytoma.com,
question 07). Every MixCheck number here comes from the SYNTHETIC demo and is labeled so.

    python scripts/make_visuals.py            # writes docs/img/
    python scripts/make_visuals.py OUT_DIR    # writes elsewhere (the tests use this)
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

NAVY, COPPER, INK, PAPER, SURFACE = "#0A2942", "#A8481B", "#14212F", "#F5F7FA", "#FFFFFF"
LINE, LINE_STRONG, SLATE = "#D5DCE5", "#77859A", "#4C5A6B"
NAVY_TINT, COPPER_TINT, SKY, VERDIGRIS = "#E6ECF3", "#FBEEE3", "#3A86C8", "#0F6F72"
FONT = '"Benton Sans", "BentonSans", "Public Sans", "Helvetica Neue", Arial, sans-serif'
MONO = 'ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace'


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def svg(slug: str, w: int, h: int, title: str, desc: str, css: str, body: list[str]) -> str:
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'role="img" aria-labelledby="{slug}-title {slug}-desc">',
        f'<title id="{slug}-title">{esc(title)}</title>',
        f'<desc id="{slug}-desc">{esc(desc)}</desc>',
        f"<style>{css}</style>",
        f'<rect width="{w}" height="{h}" fill="{PAPER}"/>',
        *body,
        "</svg>",
        "",
    ])


def t(x: float, y: float, s: str, cls: str, anchor: str = "start", fill: str | None = None) -> str:
    a = "" if anchor == "start" else f' text-anchor="{anchor}"'
    f = "" if fill is None else f' fill="{fill}"'
    return f'<text x="{x:g}" y="{y:g}" class="{cls}"{a}{f}>{esc(s)}</text>'


def beat(gid: str, n: int, enter: str, inner: str, focal: bool = False) -> str:
    """A reveal group for a video tool (data-beat tags, per the diagram skill's video-frame rules)."""
    f = ' data-focal="true"' if focal else ""
    return f'<g id="{gid}" data-beat="{n}" data-enter="{enter}"{f}>{inner}</g>'


# ---- cells -------------------------------------------------------------------------------

def tumor(cx: float, cy: float, r: float) -> str:
    sw = max(1.5, r / 14)
    return (f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{NAVY_TINT}" stroke="{LINE_STRONG}" '
            f'stroke-width="{sw:.1f}"/><circle cx="{cx - r * .2:.1f}" cy="{cy - r * .14:.1f}" '
            f'r="{r * .34:.1f}" fill="{LINE}" stroke="{LINE_STRONG}" stroke-width="{sw * .7:.1f}"/>')


def microglia(cx: float, cy: float, r: float) -> str:
    arms = "".join(
        f"M{cx + r * .7 * math.cos(a):.1f},{cy + r * .7 * math.sin(a):.1f}"
        f"L{cx + r * 1.55 * math.cos(a):.1f},{cy + r * 1.55 * math.sin(a):.1f}"
        for a in (math.radians(-78 + 72 * k) for k in range(5)))
    return (f'<path d="{arms}" fill="none" stroke="{VERDIGRIS}" stroke-width="{max(2.0, r / 4):.1f}" '
            f'stroke-linecap="round"/><circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{VERDIGRIS}"/>')


def guard(cx: float, cy: float, r: float) -> str:
    return f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="{COPPER}"/>'


def ring(cx: float, cy: float, r: float, width: float = 4, cls: str = "") -> str:
    c = f' class="{cls}"' if cls else ""
    return (f'<circle{c} cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" stroke="{COPPER}" '
            f'stroke-width="{width:g}"/>')


DRAW = {"tumor": tumor, "microglia": microglia, "guard": guard}


def crowd(seed: int, ellipse: tuple, specs: list, fixed: tuple = (), gap: float = 6.0) -> list:
    """Scatter cells inside an ellipse without overlaps. specs: (kind, radius, count, footprint)."""
    rng = random.Random(seed)
    cx, cy, rx, ry = ellipse
    placed = list(fixed)
    for kind, r, n, foot in specs:
        for _ in range(n):
            for _attempt in range(40000):
                x, y = rng.uniform(cx - rx, cx + rx), rng.uniform(cy - ry, cy + ry)
                fr = r * foot
                if ((x - cx) / (rx - fr)) ** 2 + ((y - cy) / (ry - fr)) ** 2 > 1:
                    continue
                if all(math.hypot(x - px, y - py) >= fr + pr * pf + gap for _k, px, py, pr, pf in placed):
                    placed.append((kind, x, y, r, foot))
                    break
            else:
                raise SystemExit(f"crowd: no room for another {kind} (seed {seed})")
    return placed


def glass(cx: float, top: float, wt: float, wb: float, h: float, level: float = .82) -> str:
    """A smoothie glass: the bulk RNA, everything blended."""
    bottom = top + h
    ly = bottom - h * level
    f = (ly - top) / h
    lx0, lx1 = cx - wt / 2 + (wt - wb) / 2 * f, cx + wt / 2 - (wt - wb) / 2 * f
    sw = max(3.0, wt / 52)
    bits = "".join(
        f'<circle cx="{cx + dx * wb / 2:.1f}" cy="{ly + dy * (bottom - ly):.1f}" r="{wt / 40:.1f}" '
        f'fill="{SURFACE}" opacity=".45"/>'
        for dx, dy in ((-.45, .3), (.2, .22), (.5, .55), (-.15, .62), (.3, .85), (-.55, .8)))
    return (f'<path d="M{lx0:.1f},{ly:.1f}L{cx - wb / 2:.1f},{bottom:.1f}L{cx + wb / 2:.1f},{bottom:.1f}'
            f'L{lx1:.1f},{ly:.1f}Z" fill="{SKY}"/>{bits}'
            f'<path d="M{cx + wt * .12:.1f},{top - wt * .28:.1f}L{cx + wt * .02:.1f},{ly + (bottom - ly) * .35:.1f}" '
            f'stroke="{LINE_STRONG}" stroke-width="{sw * 1.6:.1f}" stroke-linecap="round"/>'
            f'<path d="M{cx - wt / 2:.1f},{top:.1f}L{cx - wb / 2:.1f},{bottom:.1f}L{cx + wb / 2:.1f},{bottom:.1f}'
            f'L{cx + wt / 2:.1f},{top:.1f}" fill="none" stroke="{NAVY}" stroke-width="{sw:.1f}" '
            f'stroke-linejoin="round" stroke-linecap="round"/>')


# ---- motion: the whole idea in one 17-second loop -----------------------------------------

def motion() -> str:
    T, OUT = 17.0, 16.4  # loop length; everything fades out from OUT so the loop restarts clean
    DEC, STD, ACC = "cubic-bezier(.05,.7,.1,1)", "cubic-bezier(.4,0,.2,1)", "cubic-bezier(.3,0,1,1)"
    kf: list[str] = []

    def p(sec: float) -> str:
        return f"{sec / T * 100:.2f}%"

    def appear(name: str, t0: float, dur: float = .4, rise: int = 10) -> None:
        kf.append(f"@keyframes mo-{name}{{0%,{p(t0)}{{opacity:0;transform:translateY({rise}px);"
                  f"animation-timing-function:{DEC}}}{p(t0 + dur)},{p(OUT)}{{opacity:1;transform:translateY(0);"
                  f"animation-timing-function:{ACC}}}100%{{opacity:0;transform:translateY(0)}}}}")

    def drop(name: str, t0: float, dim: float | None = None) -> None:
        fr = [f"0%,{p(t0)}{{opacity:0;transform:translateY(-40px);animation-timing-function:{DEC}}}",
              f"{p(t0 + .5)}{{opacity:1;transform:translateY(0)}}"]
        end = "1"
        if dim is not None:
            fr += [f"{p(dim)}{{opacity:1;transform:translateY(0);animation-timing-function:{STD}}}",
                   f"{p(dim + .4)}{{opacity:.45;transform:translateY(0)}}"]
            end = ".45"
        fr += [f"{p(OUT)}{{opacity:{end};transform:translateY(0);animation-timing-function:{ACC}}}",
               "100%{opacity:0;transform:translateY(0)}"]
        kf.append(f"@keyframes mo-{name}{{{''.join(fr)}}}")

    def draw(name: str, t0: float, t1: float) -> None:
        kf.append(f"@keyframes mo-{name}{{0%,{p(t0)}{{stroke-dashoffset:1;opacity:1;animation-timing-function:{STD}}}"
                  f"{p(t1)},{p(OUT)}{{stroke-dashoffset:0;opacity:1;animation-timing-function:{ACC}}}"
                  f"100%{{stroke-dashoffset:0;opacity:0}}}}")

    def caption(name: str, t0: float, t1: float) -> None:
        kf.append(f"@keyframes mo-{name}{{0%,{p(t0)}{{opacity:0;transform:translateY(8px);animation-timing-function:{DEC}}}"
                  f"{p(t0 + .35)},{p(t1 - .3)}{{opacity:1;transform:translateY(0);animation-timing-function:{ACC}}}"
                  f"{p(t1)},100%{{opacity:0;transform:translateY(0)}}}}")

    # Primary: cells pop in, then arc into the tube (each cell carries its own path in custom properties).
    kf.append(f"@keyframes mo-fly{{0%{{opacity:0;transform:translate(0px,0px) scale(.6);animation-timing-function:{DEC}}}"
              f"{p(.64)},{p(3.6)}{{opacity:1;transform:translate(0px,0px) scale(1);"
              f"animation-timing-function:cubic-bezier(.4,0,.6,1)}}"
              f"{p(4.25)}{{opacity:1;transform:translate(var(--mx),var(--my)) scale(.78);"
              f"animation-timing-function:cubic-bezier(.4,0,1,1)}}"
              f"{p(4.9)},{p(7.9)}{{opacity:0;transform:translate(var(--dx),var(--dy)) scale(.3)}}"
              # back as faint ghosts while the chart builds: the same cells are the single-cell count
              # and MixCheck's reference, and the sample area never sits empty
              f"{p(7.91)}{{opacity:0;transform:translate(0px,0px) scale(.9);animation-timing-function:{DEC}}}"
              f"{p(8.5)},{p(OUT)}{{opacity:.3;transform:translate(0px,0px) scale(1);animation-timing-function:{ACC}}}"
              "100%{opacity:0;transform:translate(0px,0px) scale(1)}}")
    # Secondary: the immune cells ring once, the tube fills, the chart builds.
    kf.append(f"@keyframes mo-ring{{0%,{p(1.4)}{{opacity:0;transform:scale(1)}}"
              f"{p(1.5)}{{opacity:.9;transform:scale(1);animation-timing-function:cubic-bezier(.2,0,0,1)}}"
              f"{p(2.5)},100%{{opacity:0;transform:scale(2)}}}}")
    kf.append(f"@keyframes mo-fill{{0%,{p(3.9)}{{transform:scaleY(0);opacity:1;animation-timing-function:{STD}}}"
              f"{p(6.0)},{p(OUT)}{{transform:scaleY(1);opacity:1;animation-timing-function:{ACC}}}"
              f"100%{{transform:scaleY(1);opacity:0}}}}")
    draw("axis", 6.6, 7.2)
    appear("ticks", 7.0, .4, 6)
    drop("claim", 7.2, dim=13.0)
    appear("claimlab", 7.5)
    drop("sc", 8.2)
    appear("sclab", 8.5)
    draw("link", 9.8, 10.4)
    appear("head", 10.25, .2, 0)
    kf.append(f"@keyframes mo-bar{{0%,{p(10.4)}{{transform:scaleX(0);opacity:1;animation-timing-function:cubic-bezier(.2,0,0,1)}}"
              f"{p(11.2)},{p(OUT)}{{transform:scaleX(1);opacity:1;animation-timing-function:{ACC}}}"
              f"100%{{transform:scaleX(1);opacity:0}}}}")
    kf.append(f"@keyframes mo-pop{{0%,{p(10.4)}{{opacity:0;transform:scale(.3);animation-timing-function:{DEC}}}"
              f"{p(10.8)},{p(OUT)}{{opacity:1;transform:scale(1);animation-timing-function:{ACC}}}"
              f"100%{{opacity:0;transform:scale(1)}}}}")
    appear("mixlab", 11.0)
    appear("out", 13.0, .5)
    # Focal hold: a slow ring on MixCheck's estimate, so the last frame never sits still.
    kf.append(f"@keyframes mo-pulse{{0%,{p(13.6)}{{opacity:0;transform:scale(1)}}"
              f"{p(13.65)}{{opacity:.8;transform:scale(1);animation-timing-function:cubic-bezier(.2,0,0,1)}}"
              f"{p(14.6)},{p(14.8)}{{opacity:0;transform:scale(2.2)}}"
              f"{p(14.85)}{{opacity:.8;transform:scale(1);animation-timing-function:cubic-bezier(.2,0,0,1)}}"
              f"{p(15.8)},100%{{opacity:0;transform:scale(2.2)}}}}")
    caps = [(0.0, 3.4, "A tumor sample is a crowd of cells."),
            (3.4, 6.6, "Bulk RNA blends them into one reading."),
            (6.6, 9.8, "Two counts of the immune cells disagree."),
            (9.8, 13.0, "MixCheck un-blends it using the tumor's own cells."),
            (13.0, 17.0, "In a synthetic test, its range rules out 7.7%.")]
    for i, (a, b, _s) in enumerate(caps, 1):
        caption(f"c{i}", a, b)
    # Ambient: the crowd breathes (8.5 s cycle, two per loop).
    kf.append("@keyframes mo-bob{from{transform:translateY(-3px)}to{transform:translateY(3px)}}")

    def anim(name: str) -> str:
        return f"animation:mo-{name} {T:g}s infinite"

    # Base styles are the complete summary frame; reduced motion shows exactly that.
    css = "".join([
        f".mo-title{{font:700 34px/1 {FONT};fill:{NAVY};letter-spacing:-.01em}}",
        f".mo-cap{{font:500 28px/1 {FONT};fill:{INK}}}",
        f".mo-lab{{font:600 20px/1 {FONT};fill:{INK}}}",
        f".mo-lab-n{{font:700 20px/1 {FONT};fill:{NAVY}}}",
        f".mo-small{{font:400 18px/1 {FONT};fill:{SLATE}}}",
        f".mo-small-c{{font:600 18px/1 {FONT};fill:{COPPER}}}",
        f".mo-val{{font:700 22px/1 {FONT}}}",
        f".mo-tube-lab{{font:700 22px/1 {FONT};fill:{NAVY}}}",
        ".mo-crowd{animation:mo-bob 4.25s cubic-bezier(.37,0,.63,1) infinite alternate}",
        f".mo-cell{{transform-box:fill-box;transform-origin:center;animation:mo-fly {T:g}s infinite backwards;"
        "animation-delay:var(--d)}",
        f".mo-ring{{opacity:0;transform-box:fill-box;transform-origin:center;animation:mo-ring {T:g}s infinite "
        "backwards;animation-delay:var(--d)}",
        f".mo-liquid{{transform-box:fill-box;transform-origin:50% 100%;{anim('fill')}}}",
        ".mo-axis,.mo-link{stroke-dasharray:1;stroke-dashoffset:0}",
        f".mo-axis{{{anim('axis')}}}.mo-link{{{anim('link')}}}.mo-head{{{anim('head')}}}.mo-ticks{{{anim('ticks')}}}",
        f".mo-claim{{opacity:.45;{anim('claim')}}}.mo-claimlab{{{anim('claimlab')}}}",
        f".mo-sc{{{anim('sc')}}}.mo-sclab{{{anim('sclab')}}}",
        f".mo-bar{{transform-box:fill-box;transform-origin:0 50%;{anim('bar')}}}",
        f".mo-dot{{transform-box:fill-box;transform-origin:center;{anim('pop')}}}",
        f".mo-pulse{{opacity:0;transform-box:fill-box;transform-origin:center;{anim('pulse')}}}",
        f".mo-mixlab{{{anim('mixlab')}}}.mo-out{{{anim('out')}}}",
        *(f".mo-c{i}{{opacity:{1 if i == len(caps) else 0};{anim(f'c{i}')}}}" for i in range(1, len(caps) + 1)),
        *kf,
        "@media (prefers-reduced-motion:reduce){*{animation:none!important}}",
    ])

    def xp(v: float) -> float:  # log axis: 0.1% at 800, 1% at 940, 10% at 1080; 0 drawn at the left edge
        return 800 + 140 * math.log10(v / 0.1)

    yc, ys, ym = 196, 286, 376
    body = [
        f'<defs><clipPath id="mo-tube-clip"><path d="M524,140L524,396A46,46 0 0 0 616,396L616,140Z"/></clipPath></defs>',
        t(60, 72, "How many immune cells are really in this tumor?", "mo-title"),
        f'<ellipse cx="250" cy="300" rx="214" ry="176" fill="{SURFACE}" stroke="{LINE}" stroke-width="2"/>',
        f'<g>{tumor(60, 504, 10)}{t(78, 510, "tumor", "mo-small")}{microglia(160, 504, 6)}'
        f'{t(176, 510, "microglia", "mo-small")}{guard(282, 504, 7)}{t(296, 510, "NK and T cells", "mo-small-c")}</g>',
        # the tube: bulk RNA
        f'<g clip-path="url(#mo-tube-clip)"><rect class="mo-liquid" x="520" y="208" width="100" height="242" fill="{SKY}"/></g>',
        f'<path d="M520,128L520,396A50,50 0 0 0 620,396L620,128" fill="none" stroke="{NAVY}" stroke-width="4"/>',
        f'<path d="M506,128L634,128" stroke="{NAVY}" stroke-width="4" stroke-linecap="round"/>',
        f'<path d="M538,156L538,382" stroke="{SURFACE}" stroke-width="5" stroke-linecap="round" opacity=".55"/>',
        t(570, 488, "Bulk RNA", "mo-tube-lab", "middle"),
        t(570, 514, "one blended reading", "mo-small", "middle"),
        # the chart
        f'<path class="mo-axis" pathLength="1" d="M712,430L1130,430" fill="none" stroke="{LINE_STRONG}" stroke-width="2"/>',
        '<g class="mo-ticks">'
        + "".join(f'<path d="M{x},160L{x},430" stroke="{LINE}" stroke-width="1"/>' for x in (800, 940, 1080))
        + "".join(f'<path d="M{x},430L{x},438" stroke="{LINE_STRONG}" stroke-width="1.5"/>'
                  + t(x, 458, lab, "mo-small", "middle")
                  for x, lab in ((720, "0"), (800, "0.1%"), (940, "1%"), (1080, "10%")))
        + f'<rect x="752" y="422" width="14" height="16" fill="{PAPER}"/>'
        + f'<path d="M748,438L756,422M758,438L766,422" stroke="{LINE_STRONG}" stroke-width="1.5"/>'
        + t(920, 486, "NK cells, % of all cells (log scale)", "mo-small", "middle") + "</g>",
        f'<g class="mo-claimlab">{t(720, yc - 24, "Bulk method says", "mo-lab")}</g>',
        f'<g class="mo-claim"><circle cx="{xp(7.7):.1f}" cy="{yc}" r="11" fill="{COPPER}"/>'
        f'{t(round(xp(7.7) + 20), yc + 8, "7.7%", "mo-val", fill=COPPER)}</g>',
        f'<g class="mo-out">{t(round(xp(7.7)), yc + 36, "outside the range", "mo-small", "middle")}</g>',
        f'<g class="mo-sclab">{t(720, ys - 24, "Single-cell count", "mo-lab")}</g>',
        f'<g class="mo-sc"><circle cx="{xp(0.3):.1f}" cy="{ys}" r="11" fill="{LINE_STRONG}"/>'
        f'{t(round(xp(0.3) + 20), ys + 8, "0.3%", "mo-val", fill=SLATE)}</g>',
        f'<path class="mo-link" pathLength="1" d="M628,300L672,300Q680,300 680,308L680,{ym - 8}Q680,{ym} 688,{ym}L700,{ym}" '
        f'fill="none" stroke="{NAVY}" stroke-width="2.5"/>',
        f'<path class="mo-head" d="M698,{ym - 6}L708,{ym}L698,{ym + 6}Z" fill="{NAVY}"/>',
        f'<g class="mo-bar"><rect x="720" y="{ym - 5}" width="{xp(1.5) - 720:.1f}" height="10" rx="5" fill="{NAVY}"/>'
        f'<path d="M720,{ym - 12}L720,{ym + 12}M{xp(1.5):.1f},{ym - 12}L{xp(1.5):.1f},{ym + 12}" stroke="{NAVY}" '
        f'stroke-width="3"/></g>',
        f'<circle class="mo-pulse" cx="720" cy="{ym}" r="11" fill="none" stroke="{NAVY}" stroke-width="2.5"/>',
        f'<circle class="mo-dot" cx="720" cy="{ym}" r="11" fill="{NAVY}"/>',
        f'<g class="mo-mixlab">{t(720, ym - 24, "MixCheck, synthetic test", "mo-lab-n")}'
        f'{t(1004, ym - 24, "(true value 0.3%)", "mo-small")}'
        f'{t(round(xp(1.5) + 16), ym + 8, "0 to 1.5%", "mo-val", fill=NAVY)}'
        f'{t(round(xp(1.5) + 16), ym + 32, "95% range", "mo-small")}</g>',
    ]
    # the crowd, drawn last so the cells fly over everything
    cells = crowd(158, (250, 300, 196, 158), [("tumor", 26, 14, 1.0), ("microglia", 14, 7, 1.6)],
                  fixed=(("guard", 304.0, 236.0, 10.0, 2.4), ("guard", 178.0, 356.0, 10.0, 2.4)), gap=6)
    order = sorted(range(len(cells)), key=lambda i: -cells[i][1])  # nearest the tube leaves first
    rank = {i: k for k, i in enumerate(order)}
    tube_x, tube_mouth = 570.0, 118.0
    groups = []
    for i, (kind, x, y, r, _f) in enumerate(cells):
        d = .9 * rank[i] / (len(cells) - 1)
        dx, dy = tube_x - x, tube_mouth - y
        inner = DRAW[kind](x, y, r)
        if kind == "guard":
            inner += ring(x, y, r + 8, 2.5, "mo-ring")
        groups.append(f'<g class="mo-cell" style="--d:{d:.2f}s;--mx:{dx * .5:.1f}px;--my:{dy * .5 - 70:.1f}px;'
                      f'--dx:{dx:.1f}px;--dy:{dy:.1f}px">{inner}</g>')
    body.append(f'<g class="mo-crowd">{"".join(groups)}</g>')
    body += [f'<g class="mo-c{i}">{t(600, 600, s, "mo-cap", "middle")}</g>' for i, (_a, _b, s) in enumerate(caps, 1)]
    return svg("mo", 1200, 640, "MixCheck in one loop",
               "A tumor sample's cells blend into one bulk RNA reading. On a log scale, the bulk method's 7.7% "
               "and the single-cell count's 0.3% disagree. In a synthetic test whose true value is 0.3%, "
               "MixCheck's 95% range of 0 to 1.5% rules out 7.7%.", css, body)


# ---- The idea in four pictures (1920x1080, every word 28px or larger, beats tagged for a video tool) -------

def idea_css(s: str) -> str:
    return "".join([
        f".{s}-title{{font:700 64px/1.1 {FONT};fill:{NAVY};letter-spacing:-.015em}}",
        f".{s}-name{{font:700 40px/1 {FONT};fill:{INK}}}",
        f".{s}-sub{{font:400 32px/1 {FONT};fill:{SLATE}}}",
        f".{s}-src{{font:400 28px/1 {FONT};fill:{SLATE}}}",
        f".{s}-num{{font:700 104px/1 {FONT};fill:{NAVY};letter-spacing:-.02em}}",
        f".{s}-key{{font:700 40px/1 {FONT};fill:{NAVY}}}",
        f".{s}-gene{{font:600 36px/1 {FONT};fill:{NAVY}}}",
        f".{s}-cell{{font:600 32px/1 {FONT};fill:{INK}}}",
        f".{s}-verdict{{font:700 36px/1 {FONT};fill:{NAVY}}}",
        f".{s}-op{{font:700 72px/1 {FONT};fill:{SLATE}}}",
        f".{s}-tag{{font:700 28px/1 {FONT};fill:{SLATE};letter-spacing:.06em}}",
        f".{s}-acc{{fill:{COPPER}}}",
    ])


def idea_crowd() -> str:
    s = "e1"
    cells = crowd(7, (560, 640, 436, 316), [("tumor", 44, 18, 1.0), ("microglia", 24, 9, 1.6)],
                  fixed=(("guard", 700.0, 520.0, 18.0, 1.9), ("guard", 420.0, 792.0, 18.0, 1.9)), gap=10)
    g = [f'<ellipse cx="560" cy="640" rx="464" ry="344" fill="{SURFACE}" stroke="{LINE}" stroke-width="3"/>']
    for kind, x, y, r, _f in cells:
        g.append(DRAW[kind](x, y, r) + (ring(x, y, r + 12) if kind == "guard" else ""))
    body = [
        beat("e1-title", 0, "fade", t(96, 176, "A tumor is a crowd of many kinds of cells", "e1-title")),
        beat("e1-crowd", 0, "fade", "".join(g)),
        beat("e1-key-tumor", 1, "pop", tumor(1184, 430, 40) + t(1264, 424, "Tumor cells", "e1-name")
             + t(1264, 470, "most of the crowd", "e1-sub")),
        beat("e1-key-cleanup", 2, "pop", microglia(1184, 620, 24) + t(1264, 614, "Cleanup cells", "e1-name")
             + t(1264, 660, "called microglia", "e1-sub")),
        beat("e1-key-guards", 3, "rise", guard(1184, 810, 18) + ring(1184, 810, 30)
             + t(1264, 804, "Immune guards", "e1-name e1-acc") + t(1264, 850, "NK and T cells", "e1-sub"), focal=True),
    ]
    return svg(s, 1920, 1080, "A tumor is a crowd of many kinds of cells",
               "A tumor sample drawn as a crowd: mostly tumor cells, some microglia (the brain's cleanup cells) "
               "and a few immune guards, the NK and T cells this project counts.", idea_css(s), body)


def idea_counts() -> str:
    s = "e2"
    grid = []
    for k, ch in enumerate("TTMTTTTTTMTTTTTTTMTTTTMT"):  # 24 cells counted one by one; no guard at 0.3%
        x, y = 1212 + 72 * (k % 6), 362 + 72 * (k // 6)
        grid.append(tumor(x, y, 26) if ch == "T" else microglia(x, y, 15))
    body = [
        beat("e2-title", 0, "fade", t(96, 176, "Two ways of counting the guards disagree", "e2-title")
             + t(96, 236, "Numbers from openastrocytoma.com, question 07", "e2-src")),
        f'<path d="M960,300L960,960" stroke="{LINE}" stroke-width="3"/>',
        beat("e2-blend", 1, "pop", glass(528, 352, 250, 190, 280) + t(528, 712, "Blend it all", "e2-name", "middle")
             + t(528, 758, "bulk RNA", "e2-sub", "middle")),
        beat("e2-blend-num", 2, "stamp", t(528, 872, "7.7%", "e2-num", "middle")
             + t(528, 924, "NK cells", "e2-sub", "middle")),
        beat("e2-count", 3, "pop", "".join(grid) + t(1392, 712, "Count one by one", "e2-name", "middle")
             + t(1392, 758, "single-cell RNA", "e2-sub", "middle")),
        beat("e2-count-num", 4, "stamp", t(1392, 872, "0.3%", "e2-num", "middle")
             + t(1392, 924, "T and NK cells together", "e2-sub", "middle")),
        beat("e2-gap", 5, "rise", f'<rect x="810" y="790" width="300" height="96" rx="8" fill="{COPPER_TINT}" '
             f'stroke="{COPPER}" stroke-width="3"/>' + t(960, 854, "25× apart", "e2-key e2-acc", "middle"), focal=True),
    ]
    return svg(s, 1920, 1080, "Two ways of counting the guards disagree",
               "Blending the tumor and reading its RNA (bulk RNA) says NK cells are 7.7% of its cells; counting "
               "cells one by one (single-cell RNA) finds T and NK cells together at 0.3%, about 25 times fewer.",
               idea_css(s), body)


def idea_unblend() -> str:
    s = "e3"

    def card(x: int, kind: str, name: str, bars: tuple) -> str:
        cx = x + 140
        r = {"tumor": 44, "microglia": 24, "guard": 22}[kind]
        col = {"tumor": LINE_STRONG, "microglia": VERDIGRIS, "guard": COPPER}[kind]
        b = "".join(f'<rect x="{cx - 107 + 28 * k}" y="{600 - h}" width="18" height="{h}" rx="3" fill="{col}"/>'
                    for k, h in enumerate(bars))
        return (f'<rect x="{x}" y="340" width="280" height="280" rx="10" fill="{SURFACE}" stroke="{INK}" '
                f'stroke-width="2"/>' + DRAW[kind](cx, 412, r) + t(cx, 512, name, "e3-name", "middle") + b)

    def chip(cx: int, acc: bool = False) -> str:
        fill, stroke, cls = (COPPER_TINT, COPPER, "e3-key e3-acc") if acc else (NAVY_TINT, NAVY, "e3-key")
        return (f'<rect x="{cx - 80}" y="652" width="160" height="76" rx="8" fill="{fill}" stroke="{stroke}" '
                f'stroke-width="3"/>' + t(cx, 704, "× ?", cls, "middle"))

    body = [
        beat("e3-title", 0, "fade", t(96, 150, "MixCheck un-blends the smoothie", "e3-title")
             + t(96, 226, "with this tumor's own recipes", "e3-title")),
        beat("e3-smoothie", 0, "fade", glass(1524, 372, 210, 160, 236) + t(1524, 676, "Bulk RNA", "e3-name", "middle")
             + t(1524, 720, "the smoothie", "e3-sub", "middle")),
        beat("e3-cards", 1, "pop", card(256, "tumor", "Tumor", (40, 58, 22, 64, 30, 48, 18, 36))
             + card(632, "microglia", "Cleanup", (20, 34, 62, 28, 52, 16, 60, 26))
             + card(1008, "guard", "Guard", (62, 18, 26, 54, 20, 64, 30, 14))),
        beat("e3-amounts", 2, "pop", t(584, 504, "+", "e3-op", "middle") + t(960, 504, "+", "e3-op", "middle")
             + t(1336, 504, "=", "e3-op", "middle") + chip(396) + chip(772)),
        beat("e3-guard-amount", 3, "rise", chip(1148, acc=True), focal=True),
        beat("e3-recipes", 4, "fade", f'<path d="M256,760L256,772L1288,772L1288,760M772,772L772,784" fill="none" '
             f'stroke="{NAVY}" stroke-width="3"/>' + t(772, 832, "Recipes from this same tumor's cells", "e3-key", "middle")),
        beat("e3-goal", 5, "write", t(960, 948, "Find the amounts that remake the smoothie", "e3-name", "middle")),
    ]
    return svg(s, 1920, 1080, "MixCheck un-blends the smoothie with this tumor's own recipes",
               "Recipe cards for tumor cells, microglia and immune guards, each built from this same tumor's single "
               "cells, are mixed in unknown amounts to remake the bulk RNA smoothie; the amount of the guard recipe "
               "is the number we want.", idea_css(s), body)


def idea_checks() -> str:
    s = "e4"
    head = f'<polygon points="{{x}},{{y}} {{a}},{{b}} {{c}},{{b}}" fill="{SLATE}"/>'
    arrows = "".join(
        f'<path d="M{x},476L{x},{tip - 14}" stroke="{SLATE}" stroke-width="3" fill="none"/>'
        + head.format(x=x, y=tip, a=x - 9, b=tip - 16, c=x + 9)
        for x, tip in ((404, 616), (604, 654)))
    left = (f'<rect x="96" y="264" width="816" height="680" rx="10" fill="{SURFACE}" stroke="{LINE}" stroke-width="2"/>'
            + t(504, 344, "Who makes the guard genes?", "e4-name", "middle")
            + f'<rect x="354" y="392" width="300" height="84" rx="8" fill="{NAVY_TINT}" stroke="{NAVY}" stroke-width="2"/>'
            + t(504, 446, "a guard gene", "e4-gene", "middle") + arrows
            + t(504, 566, "made where?", "e4-sub", "middle")
            + tumor(404, 684, 64) + guard(604, 684, 26)
            + t(404, 800, "Tumor cell", "e4-cell", "middle") + t(604, 800, "Guard cell", "e4-cell", "middle")
            + t(504, 892, "Tumor-made genes can't count guards", "e4-verdict", "middle"))
    right = (f'<rect x="1008" y="264" width="816" height="680" rx="10" fill="{SURFACE}" stroke="{LINE}" stroke-width="2"/>'
             + t(1416, 344, "Would 7.7% show in the bulk?", "e4-name", "middle")
             + f'<rect x="1648" y="372" width="152" height="44" rx="6" fill="none" stroke="{SLATE}" stroke-width="2"/>'
             + t(1724, 404, "EXAMPLE", "e4-tag", "middle")
             + f'<path d="M1100,780L1732,780" stroke="{LINE_STRONG}" stroke-width="2"/>'
             + f'<rect x="1492" y="719" width="160" height="61" fill="{NAVY}"/>'
             + t(1260, 828, "Needed if 7.7%", "e4-cell", "middle") + t(1572, 828, "Found in bulk", "e4-cell", "middle"))
    body = [
        beat("e4-title", 0, "fade", t(96, 176, "Two simple checks catch a wrong answer", "e4-title")),
        beat("e4-who-makes", 1, "pop", left),
        beat("e4-trace", 2, "pop", right),
        beat("e4-needed", 3, "rise", f'<rect x="1180" y="420" width="160" height="360" fill="none" stroke="{COPPER}" '
             f'stroke-width="4" stroke-dasharray="14 10"/>', focal=True),
        beat("e4-verdict", 4, "fade", t(1416, 892, "Too little rules out 7.7%", "e4-verdict", "middle")),
    ]
    return svg(s, 1920, 1080, "Two simple checks catch a wrong answer",
               "Check one asks which cells make each gene sold as an immune-guard marker, since a gene made by tumor "
               "cells cannot count guards. Check two compares the guard RNA that 7.7% would need with what the bulk "
               "holds, shown with example bar heights.", idea_css(s), body)


# ---- method flowchart (diagram-design: flowchart, doc-inline width, presentation type ramp) --

def method() -> str:
    css = "".join([
        f".md-name{{font:600 16px/1 {FONT};fill:{INK}}}",
        f".md-sub{{font:400 12px/1 {MONO};fill:{SLATE}}}",
        f".md-eyebrow{{font:600 12px/1 {MONO};fill:{SLATE};letter-spacing:.08em}}",
        f".md-lbl{{font:500 12px/1 {MONO};fill:{SLATE};letter-spacing:.06em}}",
        f".md-leg{{font:400 12px/1 {FONT};fill:{SLATE}}}",
    ])
    style = {
        "input": (f'fill="{SLATE}" fill-opacity=".10" stroke="{LINE_STRONG}" stroke-width="1.2"', True),
        "step": (f'fill="{SURFACE}" stroke="{INK}" stroke-width="1.2"', False),
        "focal": (f'fill="{COPPER_TINT}" stroke="{COPPER}" stroke-width="1.6"', False),
        "output": (f'fill="{NAVY_TINT}" stroke="{NAVY}" stroke-width="1.2"', False),
    }

    def node(x: int, y: int, name: str, sub: str, kind: str, w: int = 240, h: int = 64) -> str:
        attrs, mask = style[kind]
        m = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{PAPER}"/>' if mask else ""
        return (m + f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" {attrs}/>'
                + t(x + w / 2, y + 28, name, "md-name", "middle") + t(x + w / 2, y + 48, sub, "md-sub", "middle"))

    arrow = f'fill="none" stroke="{SLATE}" stroke-width="1.2" marker-end="url(#md-arrow)"'
    paths = [
        "M312,224L359,224",                                                 # single-cell -> reference
        "M480,256L480,295",                                                 # reference -> un-blend
        "M480,192L480,153",                                                 # reference -> checks
        "M312,328L359,328",                                                 # bulk -> un-blend
        "M72,328L64,328Q56,328 56,320L56,104Q56,96 64,96L359,96",           # bulk -> checks, outside route
        "M600,328L647,328",                                                 # un-blend -> cell shares
        "M768,360L768,399",                                                 # cell shares -> report
        "M888,96L904,96Q912,96 912,104L912,424Q912,432 904,432L889,432",    # checks -> report
    ]

    def swatch(x: int, kind: str) -> str:
        return f'<rect x="{x}" y="512" width="28" height="16" rx="3" {style[kind][0]}/>'

    body = [
        f'<defs><marker id="md-arrow" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">'
        f'<polygon points="0 0, 8 3, 0 6" fill="{SLATE}"/></marker></defs>',
        f'<rect x="360" y="40" width="528" height="112" rx="8" fill="none" stroke="{LINE_STRONG}" stroke-width="1.2" '
        f'stroke-dasharray="4 4"/>',
        t(376, 64, "TWO CHECKS THAT NEVER USE THE FIT", "md-eyebrow"),
        *(f'<path d="{d}" {arrow}/>' for d in paths),
        f'<rect x="164" y="72" width="72" height="16" fill="{PAPER}"/>',
        t(200, 84, "RAW BULK", "md-lbl", "middle"),
        node(376, 76, "Who makes each marker?", "share by source cell type", "step"),
        node(632, 76, "Would the claim show?", "observed ÷ expected", "step"),
        node(72, 192, "Single-cell RNA", "same tumor, labeled cells", "input"),
        node(360, 192, "Reference profiles", "genes + RNA per cell, by type", "step"),
        node(72, 296, "Bulk RNA", "one blended sample", "input"),
        node(360, 296, "Un-blend the bulk", "robust NNLS, trim at tau 3", "focal"),
        node(648, 296, "Cell shares, 95% range", "÷ RNA per cell, bootstrap", "step"),
        node(648, 400, "One-page report", "report.html, works offline", "output"),
        f'<path d="M40,488L920,488" stroke="{LINE}" stroke-width="1"/>',
        t(40, 524, "LEGEND", "md-eyebrow"),
        swatch(136, "input") + t(172, 524, "Input", "md-leg"),
        swatch(236, "step") + t(272, 524, "Step", "md-leg"),
        swatch(336, "focal") + t(372, 524, "Core step", "md-leg"),
        swatch(476, "output") + t(512, 524, "Output", "md-leg"),
        f'<rect x="596" y="512" width="28" height="16" rx="3" fill="none" stroke="{LINE_STRONG}" stroke-width="1.2" '
        f'stroke-dasharray="4 4"/>' + t(632, 524, "Checks that never use the fit", "md-leg"),
    ]
    return svg("md", 960, 556, "How MixCheck works",
               "Flowchart: the tumor's own single-cell RNA becomes reference profiles; the bulk RNA is un-blended "
               "against them, converted from RNA shares to cell shares with a 95% range, and written to a one-page "
               "report, while two checks read the bulk and the reference directly and never use the fit.", css, body)


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "mixcheck-loop.svg": motion(),
        "idea-1-crowd.svg": idea_crowd(),
        "idea-2-two-counts.svg": idea_counts(),
        "idea-3-unblend.svg": idea_unblend(),
        "idea-4-checks.svg": idea_checks(),
        "method.svg": method(),
    }
    for name, s in files.items():
        assert "—" not in s and "<script" not in s.lower(), name
        (out / name).write_text(s, encoding="utf-8")
        print(f"wrote {out / name} ({len(s.encode()):,} bytes)")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "img")
