"""CEO screen pieces: the live activity feed, and answer cards with key figures, a chart and definitions.

Everything here is plain HTML and inline SVG built on the server: no chart library, nothing to load.
Chart rules: one colour per series, thin bars with a rounded data end, values on the bar end,
a light grid, the exact numbers available in a table under every chart.
"""

from __future__ import annotations

import html
import math
from datetime import UTC, datetime
from typing import Any

from src.observability.activity import DECISION_WORDS, age_words, paris_clock

SERIES_COLORS = ["#C6613F", "#2F78B7"]  # checked for colour-blind separation and contrast on white
CONTEXT_COLOR = "#CFCBBD"  # bars that are only there for comparison when one bar is the answer
GRID = "#E8E6DC"
INK = "#141413"
MUTED = "#6B6A65"

ROLE_NAMES = {
    "sav": "Service client",
    "planner": "Planning",
    "technician": "Technicien",
    "sales_admin": "Devis",
    "qhse": "Offres de suivi",
    "collections": "Recouvrement",
    "management": "Direction",
}
ROLE_NOUNS = {
    "sav": "Fiche client",
    "planner": "Liste des interventions prêtes",
    "technician": "Compte-rendu d'intervention",
    "sales_admin": "Devis",
    "qhse": "Offre de suivi",
    "collections": "Relance de paiement",
    "management": "Vue des effectifs",
}

CEO_CSS = """
/* CEO screen */
.bv-ceo .bv-q { color: var(--muted); font-size: 13px; margin: 0 0 2px; }
.bv-answer { font-size: 16.5px; line-height: 1.6; color: var(--ink); margin: 6px 0 2px; }
.bv-note { background: var(--warn-bg); color: var(--warn); border-radius: 12px; padding: 10px 14px; font-size: 14px; margin: 0 0 6px; }
.bv-tiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-top: 16px; }
.bv-tile { background: var(--paper); border-radius: 14px; padding: 12px 14px; min-width: 0; }
.bv-tile .l { font-size: 12.5px; color: var(--muted); line-height: 1.3; }
.bv-tile .v { font-size: 23px; font-weight: 600; color: var(--ink); line-height: 1.25; margin-top: 4px; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; }
.bv-tile .h { font-size: 12px; color: var(--muted); margin-top: 2px; line-height: 1.3; }
.bv-chart { margin-top: 4px; }
.bv-chart-row { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 30px; align-items: center; }
.bv-card .bv-chart-side table.bv-table th, .bv-card .bv-chart-side table.bv-table th.num { white-space: normal; line-height: 1.3;
  vertical-align: bottom; padding-left: 10px !important; }
.bv-card .bv-chart-side table.bv-table td { font-size: 13.5px; }
.bv-card .bv-chart-side table.bv-table td.num { padding-left: 10px !important; }
@media (max-width: 760px) { .bv-chart-row { grid-template-columns: minmax(0, 1fr); gap: 10px; } }
.bv-chart svg { display: block; max-width: 100%; height: auto; overflow: visible; }
.bv-chart svg text { font-family: Inter, ui-sans-serif, system-ui, sans-serif; }
.bv-chart .mark { transition: opacity .12s; cursor: default; }
.bv-chart .mark:hover { opacity: .78; }
.bv-legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 12.5px; color: var(--muted); margin: 0 0 8px; }
.bv-legend i { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 6px; vertical-align: -1px; }
.bv-chart-note { color: var(--muted); font-size: 12.5px; margin: 8px 0 0; }
.bv-hbars { display: grid; gap: 12px; }
.bv-hbar .name { font-size: 13.5px; color: var(--ink); line-height: 1.35; margin-bottom: 5px; }
.bv-hbar .line { display: flex; align-items: center; gap: 10px; }
.bv-hbar .track { flex: 1 1 auto; min-width: 0; height: 14px; }
.bv-hbar .fill { display: block; height: 14px; min-width: 2px; border-radius: 0 4px 4px 0; transition: opacity .12s; }
.bv-hbar .fill:hover { opacity: .78; }
.bv-hbar .val { flex: 0 0 auto; font-size: 13.5px; font-weight: 600; color: var(--ink); font-variant-numeric: tabular-nums; white-space: nowrap; }
details.bv-fold { margin-top: 12px; border-top: 1px solid #F1EFE7; padding-top: 10px; }
details.bv-fold > summary { cursor: pointer; color: var(--muted); font-size: 13px; font-weight: 500; list-style: none; }
details.bv-fold > summary::-webkit-details-marker { display: none; }
details.bv-fold > summary::before { content: "▸"; display: inline-block; margin-right: 6px; transition: transform .15s; }
details.bv-fold[open] > summary::before { transform: rotate(90deg); }
details.bv-fold > summary:hover { color: var(--ink); }
details.bv-fold .bv-label:first-child { margin-top: 10px; }
dl.bv-defs { margin: 0; display: grid; gap: 10px; }
dl.bv-defs div { background: var(--paper); border-radius: 12px; padding: 10px 14px; }
dl.bv-defs dt { font-weight: 600; font-size: 14px; color: var(--ink); }
dl.bv-defs dd { margin: 2px 0 0; font-size: 14px; line-height: 1.5; color: var(--ink); }
dl.bv-defs code { display: inline-block; margin-top: 6px; background: #FFFFFF; border: 1px solid var(--line); border-radius: 8px;
  padding: 3px 8px; font-size: 12.5px; color: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, monospace; white-space: normal; }
.bv-reading { border-left: 3px solid var(--line); padding: 2px 0 2px 12px; color: var(--ink); font-size: 14.5px; line-height: 1.55; }
.bv-excerpt { background: var(--paper); border-radius: 12px; padding: 10px 14px; margin-top: 8px; }
.bv-excerpt .src { font-size: 12.5px; color: var(--muted); font-weight: 600; }
.bv-excerpt .txt { font-size: 14.5px; line-height: 1.55; color: var(--ink); margin-top: 3px; }

/* Live activity feed */
.bv-live { display: inline-flex; align-items: center; gap: 7px; font-size: 12.5px; font-weight: 600; color: var(--ok); background: var(--ok-bg);
  padding: 4px 10px; border-radius: 999px; }
.bv-live i { width: 7px; height: 7px; border-radius: 50%; background: currentColor; animation: bv-pulse 1.6s ease-in-out infinite; }
@keyframes bv-pulse { 0%, 100% { opacity: 1; } 50% { opacity: .25; } }
ul.bv-events { list-style: none; margin: 14px 0 0; padding: 0; display: grid; gap: 6px; }
ul.bv-events li { display: grid; grid-template-columns: 46px minmax(0, 1fr) auto; gap: 10px; align-items: baseline; padding: 9px 12px;
  border-radius: 12px; background: var(--paper); font-size: 14px; line-height: 1.45; }
ul.bv-events li.fresh { background: var(--ok-bg); }
ul.bv-events .t { color: var(--muted); font-variant-numeric: tabular-nums; font-size: 12.5px; }
ul.bv-events .what b { font-weight: 600; }
ul.bv-events .who { color: var(--muted); }
ul.bv-events .st { font-size: 12px; font-weight: 600; padding: 2px 8px; border-radius: 999px; white-space: nowrap; }
ul.bv-events .st.wait { color: var(--warn); background: var(--warn-bg); }
ul.bv-events .st.ok { color: var(--ok); background: var(--ok-bg); }
ul.bv-events .st.no { color: var(--stop); background: var(--stop-bg); }
ul.bv-events .st.read { color: var(--muted); background: #F1EFE7; }
.bv-empty { color: var(--muted); font-size: 14.5px; line-height: 1.55; margin: 14px 0 0; background: var(--paper); border-radius: 12px; padding: 14px 16px; }
#ceo-chips { gap: 8px !important; flex-wrap: wrap !important; }
#ceo-chips button { border: 1px solid var(--line) !important; background: var(--card) !important; border-radius: 999px !important;
  font-size: 13.5px !important; font-weight: 500 !important; color: var(--ink) !important; padding: 7px 13px !important; box-shadow: none !important;
  min-width: 0 !important; flex: 0 1 auto !important; white-space: normal !important; }
#ceo-chips button:hover { border-color: #CFCBBD !important; background: var(--paper) !important; }
@media (max-width: 560px) {
  .bv-tiles { grid-template-columns: 1fr; }
  ul.bv-events li { grid-template-columns: 40px minmax(0, 1fr); }
  ul.bv-events .st { grid-column: 2; justify-self: start; }
}
"""


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _fr(number: float, digits: int = 0) -> str:
    text = f"{number:,.{digits}f}".replace(",", "\u202f").replace(".", ",")
    return text.replace("-", "−")


def exact_value(value: float, unit: str) -> str:
    """The full number, for tooltips and the table under the chart."""
    if unit == "eur":
        return _fr(value) + "\u00a0€"
    if unit == "keur":
        return _fr(value) + "\u00a0k€"
    if unit == "pct":
        return _fr(value, 1) + "\u00a0%"
    return _fr(value)


def short_value(value: float, unit: str) -> str:
    """A compact number for bar ends and axis ticks: 439 k€, 1,61 M€, 81,8 %."""
    euros = value * 1000 if unit == "keur" else value
    if unit in ("eur", "keur"):
        size = abs(euros)
        if size >= 1_000_000:
            return _fr(euros / 1_000_000, 2 if size < 10_000_000 else 1) + "\u00a0M€"
        if size >= 1_000:
            return _fr(euros / 1_000) + "\u00a0k€"
        return _fr(euros) + "\u00a0€"
    if unit == "pct":
        return _fr(value, 1 if value % 1 else 0) + "\u00a0%"
    return _fr(value)


def _nice_ticks(low: float, high: float, target: int = 4) -> list[float]:
    """Round axis steps (1, 2, 2.5 or 5 times a power of ten) covering low..high, always through zero."""
    low, high = min(0.0, low), max(0.0, high)
    span = (high - low) or 1.0
    raw = span / target
    power = 10 ** math.floor(math.log10(raw))
    step = next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw)
    start = math.floor(low / step) * step
    ticks = []
    value = start
    while value <= high + step * 0.999:
        ticks.append(round(value, 6))
        value += step
    return ticks


def _column_path(x: float, y_base: float, y_end: float, width: float, round_end: bool) -> str:
    """One column segment; the data end is rounded (4px), the baseline end is square."""
    r = min(4.0, width / 2, abs(y_end - y_base)) if round_end else 0.0
    if y_end <= y_base:  # grows upward
        return (
            f"M{x:.1f},{y_base:.1f} V{y_end + r:.1f} Q{x:.1f},{y_end:.1f} {x + r:.1f},{y_end:.1f} "
            f"H{x + width - r:.1f} Q{x + width:.1f},{y_end:.1f} {x + width:.1f},{y_end + r:.1f} V{y_base:.1f} Z"
        )
    return (  # negative value: hangs below the zero line
        f"M{x:.1f},{y_base:.1f} V{y_end - r:.1f} Q{x:.1f},{y_end:.1f} {x + r:.1f},{y_end:.1f} "
        f"H{x + width - r:.1f} Q{x + width:.1f},{y_end:.1f} {x + width:.1f},{y_end - r:.1f} V{y_base:.1f} Z"
    )


def columns_svg(chart: dict[str, Any]) -> str:
    """Vertical bars (one or two stacked series), used for years."""
    cats: list[str] = chart["categories"]
    series: list[dict[str, Any]] = chart["series"]
    unit = chart.get("unit", "count")
    highlight = chart.get("highlight")
    totals = [sum(float(s["values"][i]) for s in series) for i in range(len(cats))]
    ticks = _nice_ticks(min(totals, default=0.0), max(totals, default=0.0))
    low, high = ticks[0], ticks[-1]
    left, right, top, bottom = 62, 16, 26, 30
    band, bar_w, plot_h = 104, 24, 168
    width = left + band * len(cats) + right
    height = top + plot_h + bottom

    def y(value: float) -> float:
        return top + plot_h * (high - value) / ((high - low) or 1.0)

    out = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" '
        f'aria-label="{_esc(chart.get("title", ""))}" xmlns="http://www.w3.org/2000/svg">'
    ]
    for tick in ticks:
        colour = "#CFCBBD" if tick == 0 else GRID
        out.append(f'<line x1="{left}" x2="{width - right}" y1="{y(tick):.1f}" y2="{y(tick):.1f}" stroke="{colour}" stroke-width="1"/>')
        out.append(
            f'<text x="{left - 8}" y="{y(tick) + 4:.1f}" text-anchor="end" font-size="11" fill="{MUTED}">'
            f"{_esc(short_value(tick, unit))}</text>"
        )
    y_zero = y(0.0)
    for i, cat in enumerate(cats):
        x = left + band * i + (band - bar_w) / 2
        dim = highlight is not None and cat != highlight
        base_value = 0.0
        live = [(si, float(s["values"][i])) for si, s in enumerate(series) if float(s["values"][i]) != 0]
        for position, (si, value) in enumerate(live):
            is_last = position == len(live) - 1
            y_from, y_to = y(base_value), y(base_value + value)
            if position > 0:  # 2px gap in the surface colour between stacked parts
                y_from += -2 if value > 0 else 2
            colour = SERIES_COLORS[si % len(SERIES_COLORS)]
            if dim and len(series) == 1:
                colour = CONTEXT_COLOR
            opacity = ' opacity="0.38"' if dim and len(series) > 1 else ""
            tip = f"{cat} · {series[si]['name']} : {exact_value(value, unit)}"
            out.append(
                f'<path class="mark" d="{_column_path(x, y_from, y_to, bar_w, is_last)}" fill="{colour}"{opacity}>'
                f"<title>{_esc(tip)}</title></path>"
            )
            base_value += value
        total = totals[i]
        label_y = y(total) - 7 if total >= 0 else y(total) + 16
        weight = "600" if not dim else "500"
        out.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{label_y:.1f}" text-anchor="middle" font-size="12" font-weight="{weight}" '
            f'fill="{INK if not dim else MUTED}">{_esc(short_value(total, unit))}</text>'
        )
        cat_y = top + plot_h + 19 if min(totals) >= 0 else top - 10
        out.append(
            f'<text x="{x + bar_w / 2:.1f}" y="{cat_y:.1f}" text-anchor="middle" font-size="12.5" '
            f'font-weight="{"600" if cat == highlight else "400"}" fill="{INK if not dim else MUTED}">{_esc(cat)}</text>'
        )
    if min(totals, default=0.0) < 0:
        out.append(f'<line x1="{left}" x2="{width - right}" y1="{y_zero:.1f}" y2="{y_zero:.1f}" stroke="#B0AEA5" stroke-width="1"/>')
    out.append("</svg>")
    return "".join(out)


def bars_html(chart: dict[str, Any]) -> str:
    """Horizontal bars for categories with long names: the name above, the value at the bar end."""
    cats: list[str] = chart["categories"]
    values = [float(v) for v in chart["series"][0]["values"]]
    unit = chart.get("unit", "count")
    highlight = chart.get("highlight")
    top = max((abs(v) for v in values), default=0.0) or 1.0
    rows = []
    for cat, value in zip(cats, values, strict=True):
        colour = SERIES_COLORS[0] if (highlight is None or cat == highlight) else CONTEXT_COLOR
        share = max(0.0, min(100.0, 100.0 * abs(value) / top))
        rows.append(
            '<div class="bv-hbar">'
            f'<div class="name">{_esc(cat)}</div>'
            '<div class="line"><div class="track">'
            f'<span class="fill" style="width:{share:.1f}%;background:{colour}" '
            f'title="{_esc(cat)} : {_esc(exact_value(value, unit))}"></span></div>'
            f'<span class="val">{_esc(short_value(value, unit))}</span></div></div>'
        )
    return f'<div class="bv-hbars" role="img" aria-label="{_esc(chart.get("title", ""))}">{"".join(rows)}</div>'


def chart_table_html(chart: dict[str, Any], folded: bool = True) -> str:
    """The exact numbers behind the chart, one row per bar."""
    unit = chart.get("unit", "count")
    series = chart["series"]
    head = "<th></th>" + "".join(f'<th class="num">{_esc(s["name"])}</th>' for s in series)
    if len(series) > 1:
        head += '<th class="num">Total</th>'
    body = ""
    for i, cat in enumerate(chart["categories"]):
        cells = "".join(f'<td class="num">{_esc(exact_value(float(s["values"][i]), unit))}</td>' for s in series)
        if len(series) > 1:
            cells += f'<td class="num">{_esc(exact_value(sum(float(s["values"][i]) for s in series), unit))}</td>'
        body += f"<tr><td>{_esc(cat)}</td>{cells}</tr>"
    table = f'<div class="bv-scroll"><table class="bv-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'
    if not folded:
        return table
    return f'<details class="bv-fold"><summary>Voir les chiffres exacts en tableau</summary>{table}</details>'


def chart_html(chart: dict[str, Any] | None) -> str:
    if not chart or not chart.get("categories"):
        return ""
    legend = ""
    if len(chart["series"]) > 1:
        legend = '<div class="bv-legend">' + "".join(
            f'<span><i style="background:{SERIES_COLORS[i % len(SERIES_COLORS)]}"></i>{_esc(s["name"])}</span>'
            for i, s in enumerate(chart["series"])
        ) + "</div>"
    note = f'<p class="bv-chart-note">{_esc(chart["note"])}</p>' if chart.get("note") else ""
    title = f'<div class="bv-label">{_esc(chart.get("title", ""))}</div>'
    if chart.get("kind") == "columns":
        # A few years: the drawing on the left, the exact figures beside it (stacked on a phone).
        return (
            f'{title}<div class="bv-chart-row"><div class="bv-chart">{legend}{columns_svg(chart)}</div>'
            f'<div class="bv-chart-side">{chart_table_html(chart, folded=False)}</div></div>{note}'
        )
    return f'{title}<div class="bv-chart">{legend}{bars_html(chart)}{note}</div>{chart_table_html(chart)}'


def tiles_html(tiles: list[dict[str, str]]) -> str:
    if not tiles:
        return ""
    cells = "".join(
        f'<div class="bv-tile"><div class="l">{_esc(t["label"])}</div><div class="v" title="{_esc(t["value"])}">{_esc(t["value"])}</div>'
        f'<div class="h">{_esc(t.get("hint", ""))}</div></div>'
        for t in tiles[:3]
    )
    return f'<div class="bv-tiles">{cells}</div>'


def definitions_html(definitions: list[dict[str, str]]) -> str:
    if not definitions:
        return ""
    items = ""
    for d in definitions:
        formula = f'<br><code>{_esc(d["formula"])}</code>' if d.get("formula") else ""
        items += f'<div><dt>{_esc(d["term"])}</dt><dd>{_esc(d["meaning"])}{formula}</dd></div>'
    return f'<div class="bv-label">Comment lire ces chiffres</div><dl class="bv-defs">{items}</dl>'


def _chips(sources: list[str]) -> str:
    if not sources:
        return ""
    chips = "".join(f'<span class="bv-chip" title="{_esc(s)}">{_esc(s if len(s) <= 60 else s[:59] + "…")}</span>' for s in sources[:6])
    return f'<div class="bv-label">Sources</div><div class="bv-chips">{chips}</div>'


def answer_html(result: dict[str, Any]) -> str:
    """One CEO question -> one or two cards: sentence, key figures, chart, definitions, sources."""
    question = result.get("question", "")
    reading = result.get("reading", "")
    excerpts = result.get("excerpts", [])
    blocks = []
    for index, card in enumerate(result.get("cards", [])):
        first = index == 0
        head = f'<p class="bv-q">Votre question · «\u00a0{_esc(question)}\u00a0»</p>' if first else ""
        note = f'<p class="bv-note">{_esc(result["note"])}</p>' if first and result.get("note") else ""
        ai = ""
        if first and reading:
            ai = f'<div class="bv-label">Lecture de l\'IA</div><div class="bv-reading">{_esc(reading)}</div>'
        blocks.append(
            '<div class="bv-card bv-ceo">'
            f"{head}{note}"
            f'<h2 class="bv-title">{_esc(card["title"])}</h2>'
            f'<p class="bv-answer">{_esc(card["answer"])}</p>'
            f"{tiles_html(card.get('tiles', []))}"
            f"{chart_html(card.get('chart'))}"
            f"{definitions_html(card.get('definitions', []))}"
            f"{ai}"
            f"{_chips(card.get('sources', []))}"
            f'<p class="bv-meta">Chiffres calculés par le code sur les données de l\'entreprise, arrêtées au {_esc(card.get("as_of", ""))}. '
            "L'IA ne calcule aucun chiffre.</p>"
            "</div>"
        )
    if excerpts:
        head = "" if blocks else f'<p class="bv-q">Votre question · «\u00a0{_esc(question)}\u00a0»</p>'
        ai = ""
        if reading and not blocks:
            ai = f'<p class="bv-answer">{_esc(reading)}</p>'
        elif not blocks:
            ai = '<p class="bv-answer">Voici les passages des documents de l\'entreprise les plus proches de votre question.</p>'
        items = "".join(
            f'<div class="bv-excerpt"><div class="src">{_esc(e["label"])}</div><div class="txt">{_esc(e["text"])}</div></div>'
            for e in excerpts
        )
        blocks.append(
            '<div class="bv-card bv-ceo">'
            f'{head}<h2 class="bv-title">Dans les documents de l\'entreprise</h2>{ai}'
            f'<div class="bv-label">Passages retrouvés</div>{items}'
            f"{_chips(list(dict.fromkeys(e['source'] for e in excerpts)))}"
            '<p class="bv-meta">Passages cités tels qu\'ils sont écrits dans les documents et les entretiens.</p>'
            "</div>"
        )
    return "".join(blocks)


# ── live activity feed ───────────────────────────────────────────────────────
def _event_line(event: dict[str, Any], now: datetime) -> str:
    role = str(event.get("role", ""))
    noun = ROLE_NOUNS.get(role, "Demande")
    client = f" · <b>{_esc(event['client'])}</b>" if event.get("client") else ""
    kind = event.get("kind")
    if kind == "decided":
        word = DECISION_WORDS.get(str(event.get("decision")), "Décidé")
        css = {"VALIDE": "ok", "CORRIGE": "wait", "REFUSE": "no"}.get(str(event.get("decision")), "read")
        who = f' <span class="who">par {_esc(event["actor"])}</span>' if event.get("actor") else ""
        what = f"{_esc(noun)}{client}{who}"
        status = f'<span class="st {css}">{_esc(word)}</span>'
    elif kind == "prepared":
        what = f"{_esc(noun)}{client} · en attente de signature"
        status = '<span class="st wait">À valider</span>'
    else:
        what = f"{_esc(noun)}{client} · consultation"
        status = '<span class="st read">Lecture</span>'
    try:
        fresh = (now - datetime.fromisoformat(event["timestamp"])).total_seconds() < 90
    except (TypeError, ValueError, KeyError):
        fresh = False
    chip = f'<span class="bv-chip">{_esc(ROLE_NAMES.get(role, role or "Assistant"))}</span> '
    stamp = str(event.get("timestamp", ""))
    return (
        f'<li class="{"fresh" if fresh else ""}"><span class="t" title="{_esc(age_words(stamp, now))}">{_esc(paris_clock(stamp))}</span>'
        f'<span class="what">{chip}{what} <span class="bv-ref">{_esc(event.get("request_id", ""))}</span></span>{status}</li>'
    )


def activity_html(activity: dict[str, Any], indicators: list[dict[str, str]], live: bool = True) -> str:
    """CEO screen: what the assistants just did (live card), and/or the company indicators card."""
    now = datetime.now(UTC)
    counters = activity.get("counters", {})
    events = activity.get("events", [])
    tiles = tiles_html(
        [
            {"label": "En attente de validation", "value": str(counters.get("waiting", 0)), "hint": "préparé, pas encore signé"},
            {"label": "Validées", "value": str(counters.get("validated", 0)), "hint": "signées par une personne"},
            {
                "label": "Corrigées ou refusées",
                "value": str(counters.get("corrected", 0) + counters.get("refused", 0)),
                "hint": "l'assistant a été repris",
            },
        ]
    )
    if events:
        feed = f'<ul class="bv-events">{"".join(_event_line(e, now) for e in events)}</ul>'
    else:
        feed = (
            '<p class="bv-empty">Aucune activité pour l\'instant. Lancez une demande dans l\'onglet Assistant : '
            "elle apparaîtra ici en quelques secondes, puis sa validation.</p>"
        )
    clock = paris_clock(now.isoformat()) + now.strftime(":%S")
    live_card = (
        '<div class="bv-card">'
        f'<div class="bv-head"><span class="bv-live"><i></i>En direct</span><span class="bv-ref">mis à jour à {_esc(clock)}</span></div>'
        '<h2 class="bv-title">Activité des assistants</h2>'
        f"{tiles}{feed}"
        "</div>"
    )
    cls_map = {"CRITICAL": "stop", "HIGH": "warn", "MEDIUM": "info"}
    lis = "".join(
        f'<li class="{cls_map.get(n.get("severity", ""), "info")}"><div><b>{_esc(n["category"])}</b> · {_esc(n["message"])}</div></li>'
        for n in indicators
    )
    stock = (
        '<div class="bv-card"><div class="bv-label" style="margin-top:0">Points d\'attention · calculés sur les données de l\'entreprise</div>'
        f'<ul class="bv-checks">{lis}</ul></div>'
        if lis
        else ""
    )
    return (live_card if live else "") + stock
