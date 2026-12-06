"""Self-contained HTML report: one file, no scripts, no network requests, opens in any browser.

Every piece of text taken from the results (cell-type labels, gene names, claim labels) is HTML-escaped. The
figure is the run's own SVG, inlined. The full tables come from summary.md, so the page and the markdown never
disagree.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

from .report import fmt_pct

REPO = "https://github.com/wilsonwu-ai/sundai-hack-152"

CSS = """
:root{--navy:#0A2942;--copper:#A8481B;--ink:#14212F;--paper:#F5F7FA;--surface:#FFFFFF;--line:#D5DCE5;
--line-strong:#77859A;--muted:#4C5A6B;--tint-navy:#E6ECF3;--tint-copper:#FBEEE3;--caution:#8A5B00;
--tint-caution:#FBF2DC;color-scheme:light}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font-family:"Benton Sans","BentonSans","Public Sans",
"Helvetica Neue",Arial,sans-serif;font-size:18px;line-height:1.65;font-variant-numeric:tabular-nums}
main{max-width:1040px;margin:0 auto;padding:48px 28px 64px}
.kicker{font-size:13px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--copper);margin:0 0 12px}
h1{font-size:48px;font-weight:700;line-height:1.08;letter-spacing:-.022em;color:var(--navy);margin:0 0 20px;max-width:28ch}
h2{font-size:30px;font-weight:700;line-height:1.2;letter-spacing:-.015em;color:var(--navy);margin:0 0 10px}
h3{font-size:20px;font-weight:700;line-height:1.3;color:var(--navy);margin:28px 0 8px}
p{max-width:72ch;margin:0 0 14px}
.standfirst{font-size:22px;font-weight:300;line-height:1.45;letter-spacing:-.005em;max-width:66ch;margin:0 0 16px}
.banner{background:var(--tint-copper);border-left:4px solid var(--copper);color:var(--copper);padding:10px 14px;
font-size:15px;font-weight:700;max-width:none;margin:0 0 20px}
.stability{font-size:15px;color:var(--muted);max-width:80ch}
.warning{background:var(--tint-caution);border-left:4px solid var(--caution);color:#5C3D00;padding:12px 16px;
font-size:15px;font-weight:600;max-width:none}
figure{margin:24px 0 8px;background:var(--surface);border:1px solid var(--line);border-radius:6px;padding:12px}
figure svg{display:block;width:100%;height:auto}
figcaption{font-size:13px;font-weight:500;color:var(--muted);margin-top:8px}
section{margin-top:44px}
.lede{color:var(--muted);font-size:16px}
.table{overflow-x:auto;background:var(--surface);border:1px solid var(--line);border-radius:6px;margin:12px 0 20px}
table{border-collapse:collapse;width:100%;font-size:15px;line-height:1.45}
th,td{padding:8px 12px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle;white-space:nowrap}
th{font-size:13px;font-weight:700;color:var(--muted);background:var(--tint-navy)}
td.num,th.num{text-align:right}
tr:last-child td{border-bottom:none}
tr.hl td{background:var(--tint-copper)}
.bar{position:relative;height:10px;width:180px;background:var(--tint-navy);border-radius:5px}
.bar span{position:absolute;left:0;top:0;bottom:0;border-radius:5px;background:var(--navy)}
.bar span.low{background:var(--copper)}
.bar i{position:absolute;left:50%;top:-4px;bottom:-4px;width:2px;background:var(--line-strong)}
details{margin-top:44px;border-top:1px solid var(--line);padding-top:20px}
summary{cursor:pointer;font-size:20px;font-weight:700;color:var(--navy)}
code{font-family:ui-monospace,"SF Mono",SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace;font-size:.85em;
background:var(--tint-navy);padding:1px 5px;border-radius:4px}
footer{margin-top:48px;padding-top:16px;border-top:1px solid var(--line);font-size:13px;color:var(--muted)}
footer p{max-width:none;margin:0 0 6px}
a{color:var(--navy);text-underline-offset:2px}
@media (max-width:640px){main{padding:28px 18px 48px}body{font-size:17px}h1{font-size:32px}h2{font-size:24px}
.standfirst{font-size:18px}}
"""

_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`]+)`")
_NUM = re.compile(r"^[<>~]?-?\d[\d,]*(\.\d+)?%?( to -?\d[\d,]*(\.\d+)?%?)?$")
_SEP = re.compile(r"^:?-{3,}:?$")


def esc(x) -> str:
    return html.escape(str(x), quote=True)


def _inline(text: str) -> str:
    """Escape, then allow the two markdown marks summary.md uses: **bold** and `code`."""
    s = esc(text)
    s = _CODE.sub(lambda m: f"<code>{m.group(1)}</code>", s)
    return _BOLD.sub(lambda m: f"<strong>{m.group(1)}</strong>", s)


def _cell(tag: str, text: str) -> str:
    cls = ' class="num"' if _NUM.match(text.strip()) else ""
    return f"<{tag}{cls}>{_inline(text)}</{tag}>"


def _table_html(rows: list) -> str:
    if len(rows) >= 2 and rows[1] and all(_SEP.match(c) for c in rows[1]):
        head, body = rows[0], rows[2:]
    else:
        head, body = None, rows
    out = ['<div class="table"><table>']
    if head:
        out.append("<thead><tr>" + "".join(_cell("th", c) for c in head) + "</tr></thead>")
    out.append("<tbody>")
    out.extend("<tr>" + "".join(_cell("td", c) for c in r) + "</tr>" for r in body)
    out.append("</tbody></table></div>")
    return "".join(out)


def md_to_html(md: str) -> str:
    """Convert the markdown subset summary.md uses: headings, paragraphs, tables, bullets, bold, code."""
    lines, out, para, i = md.splitlines(), [], [], 0

    def flush():
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()

    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            flush()
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            flush()
            level = min(len(m.group(1)) + 1, 4)  # inside the report, '#' is an h2 and '##' an h3
            out.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            i += 1
            continue
        if line.lstrip().startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append(_table_html(rows))
            continue
        if line.startswith("- "):
            flush()
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append("<li>" + _inline(lines[i][2:]) + "</li>")
                i += 1
            out.append("<ul>" + "".join(items) + "</ul>")
            continue
        para.append(line.strip())
        i += 1
    flush()
    return "\n".join(out)


def svg_inline(svg_text: str, alt: str) -> str:
    """The run's SVG without its XML prolog and fixed size, so CSS can scale it (the viewBox stays)."""
    start = svg_text.find("<svg")
    if start < 0:
        return ""
    s = svg_text[start:]
    s = re.sub(r'(<svg\b[^>]*?)\s+width="[^"]*"', r"\1", s, count=1)
    s = re.sub(r'(<svg\b[^>]*?)\s+height="[^"]*"', r"\1", s, count=1)
    return s.replace("<svg", f'<svg role="img" aria-label="{esc(alt)}"', 1)


# ----------------------------------------------------------------------------- sections

_SCENARIOS = {"claim": "Claimed fraction", "deconvolution_estimate": "MixCheck estimate",
              "single_cell_composition": "Single-cell count"}


def _ratio_bar(ratio: float) -> str:
    width = max(0.0, min(ratio, 2.0)) / 2.0 * 100.0  # 1.0 sits at the midpoint mark
    low = ' class="low"' if ratio < 0.5 else ""
    return f'<div class="bar"><span{low} style="width:{width:.1f}%"></span><i></i></div>'


def _claim_section(r: dict) -> str:
    checks = []
    for c in r.get("claims") or []:
        ev = c.get("check")
        if ev and ev.get("scenarios"):
            checks.append((c, ev))
    target = r.get("target") or {}
    if not checks and target.get("check") and target["check"].get("scenarios"):
        checks.append((None, target["check"]))
    if not checks:
        return ""
    out = ['<section><h2>Would that fraction leave a trace in the bulk RNA?</h2>']
    for c, ev in checks:
        who = (f"Claim: {c['label']} = {fmt_pct(c['percent'])}% of cells. " if c else "")
        out.append(
            f'<p class="lede">{esc(who)}At the {esc(ev["n_markers"])} top markers of {esc(ev["target"])}, '
            "compare the bulk RNA with what each composition predicts. A median near 1 fits; far below 1 "
            "means the bulk holds much less of this type's RNA than that composition needs.</p>")
        rows = []
        for key, v in ev["scenarios"].items():
            ratio = float(v["median_ratio"])
            hl = ' class="hl"' if key == "claim" else ""
            rows.append(f"<tr{hl}><td>{esc(_SCENARIOS.get(key, key))}</td>"
                        f'<td class="num">{esc(fmt_pct(v["cell_fraction"] * 100))}%</td>'
                        f'<td class="num">{ratio:.2f}</td><td>{_ratio_bar(ratio)}</td></tr>')
        out.append('<div class="table"><table><thead><tr><th>Composition</th><th class="num">Cells</th>'
                   '<th class="num">Median observed / expected</th><th>0 to 2 (mark at 1)</th></tr></thead>'
                   "<tbody>" + "".join(rows) + "</tbody></table></div>")
    out.append("</section>")
    return "".join(out)


def _provenance_section(r: dict) -> str:
    prov = (r.get("provenance") or {}).get("table") or []
    types = [t["type"] for t in (r.get("reference") or {}).get("types", [])]
    target = (r.get("target") or {}).get("label")
    picked = []
    for p in prov:
        why = str(p.get("listed_as", ""))
        listed = why[len("marker of "):] if why.startswith("marker of ") else None
        if why == "user-listed" or (listed is not None and p.get("main_source") != listed):
            picked.append(p)
    if not picked:
        return ""
    picked.sort(key=lambda p: (p.get("listed_as") != "user-listed", -float(p.get("main_share", 0))))
    picked = picked[:15]
    show_target = target in types
    head = ("<tr><th>Gene</th><th>Listed as</th><th>Main source in this tumor</th><th class=\"num\">Its share</th>"
            + (f'<th class="num">{esc(target)} share</th>' if show_target else "") + "</tr>")
    rows = []
    for p in picked:
        rows.append("<tr>" + f"<td>{esc(p['gene'])}</td><td>{esc(p['listed_as'])}</td>"
                    f"<td>{esc(p['main_source'])}</td>"
                    f'<td class="num">{esc(fmt_pct(float(p["main_share"]) * 100))}%</td>'
                    + (f'<td class="num">{esc(fmt_pct(float(p[target]) * 100))}%</td>' if show_target else "")
                    + "</tr>")
    return ('<section><h2>Which cells make these genes in this tumor?</h2>'
            '<p class="lede">Share of each gene\'s transcripts by source cell type, from this tumor\'s own '
            "single-cell data. Shown: genes you asked about, and markers whose main source is not the type "
            "they are listed for.</p>"
            f'<div class="table"><table><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table></div>'
            "</section>")


def _stability_block(r: dict) -> str:
    t = r.get("target") or {}
    st = t.get("stability")
    if not st or not st.get("tau_sweep_range_percent"):
        return ""
    a, c = st["tau_sweep_range_percent"]
    name = t["label"]
    out = [f'<p class="stability">Stability: across trimming settings (tau = '
           f'{esc(", ".join(st["tau_sweep_percent"]))}) the {esc(name)} estimate ranges {esc(fmt_pct(a))} to '
           f'{esc(fmt_pct(c))}% of cells. The default fit kept {esc(st["target_markers_kept"])} of '
           f'{esc(st["target_markers_total"])} {esc(name)} marker genes.</p>']
    if st["target_markers_total"] and st["target_markers_kept"] < 0.8 * st["target_markers_total"]:
        out.append('<p class="warning">Warning: the default fit trimmed away more than a fifth of the target\'s '
                   "own marker genes. Those genes carry the evidence against an overestimate, so the estimate "
                   "may be confirming itself. Compare the tau = inf row in the tables below.</p>")
    return "".join(out)


def _footer(r: dict) -> str:
    lines = []
    d = r.get("default_estimate")
    if d:
        tau = f"{d['tau']:g}" if d.get("tau") is not None else "inf"
        gs = {"markers": "marker", "custom": "selected"}.get(d["gene_set"], d["gene_set"])
        lines.append(f"Default fit: {gs} genes, {d['n_genes']} of {d['n_genes_start']} kept, Huber IRLS, "
                     f"trimming at tau = {tau}, content-corrected to cells, {d['n_bootstrap']} bootstrap draws "
                     "over genes.")
    lines.append(f"mixcheck {r.get('mixcheck_version', '')}, {r.get('kind', '')}, {r.get('timestamp_utc', '')}.")
    if r.get("input_sha256"):
        lines.append("Input SHA-256: " + json.dumps(r["input_sha256"], sort_keys=True))
    out = ["<footer>"] + [f"<p>{esc(x)}</p>" for x in lines]
    out.append(f'<p>Method: <a href="{REPO}/blob/main/docs/METHOD.md">docs/METHOD.md</a>. '
               f'Code: <a href="{REPO}">{esc(REPO.replace("https://", ""))}</a>. This page loads nothing '
               "from the network.</p></footer>")
    return "".join(out)


def render(r: dict, summary_md: str, svg_text: str) -> str:
    title = r.get("figure_title") or r.get("title") or "MixCheck result"
    kicker = "MixCheck" + (" · SYNTHETIC data" if r.get("synthetic") else "")
    body = [f'<p class="kicker">{esc(kicker)}</p>', f"<h1>{esc(title)}</h1>"]
    if r.get("synthetic"):
        body.append('<p class="banner">SYNTHETIC data generated in code. Nothing here is a patient result.</p>')
    if r.get("headline"):
        body.append(f'<p class="standfirst">{esc(r["headline"])}</p>')
    body.append(_stability_block(r))
    if svg_text:
        alt = r.get("headline") or title
        body.append(f"<figure>{svg_inline(svg_text, alt)}<figcaption>Log scale. The bar is the 95% interval from "
                    "resampling genes.</figcaption></figure>")
    body.append(_claim_section(r))
    body.append(_provenance_section(r))
    cut = summary_md.find("\n## ")
    details = md_to_html(summary_md[cut + 1:] if cut >= 0 else summary_md)
    body.append(f"<details><summary>All tables</summary>{details}</details>")
    body.append(_footer(r))
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{esc(title)}</title><style>{CSS}</style></head>"
            f"<body><main>{''.join(body)}</main></body></html>\n")


def write_html(out_dir, results: dict) -> Path:
    out = Path(out_dir)
    svg = out / "figure.svg"
    page = render(results, (out / "summary.md").read_text(), svg.read_text() if svg.exists() else "")
    path = out / "report.html"
    path.write_text(page)
    return path
