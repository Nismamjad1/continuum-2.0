"""HTML cards for the Unified Memory Brain & Cross-Profile Chain of Command."""

from __future__ import annotations

import html
from typing import Any

from src.orchestrator.chain_of_command import ROLE_LABELS


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val))


def _role_name(role: str, lang: str = "fr") -> str:
    return ROLE_LABELS.get(role, {}).get("en" if lang == "en" else "fr", role)


def inbox_banner_html(role: str, handoffs: list[dict[str, Any]], lang: str = "fr") -> str:
    """Compact banner shown on the Assistant screen when upstream teams routed work to `role`."""
    if not handoffs:
        return ""
    is_en = lang == "en"
    title = (
        f"Unified Memory · {len(handoffs)} incoming handoff{'s' if len(handoffs) > 1 else ''} for {_role_name(role, lang)}"
        if is_en
        else f"Mémoire unifiée · {len(handoffs)} transmission{'s' if len(handoffs) > 1 else ''} reçue{'s' if len(handoffs) > 1 else ''} pour {_role_name(role, lang)}"
    )
    items = []
    for h in handoffs[:4]:
        src = _role_name(str(h.get("from_role", "")), lang)
        reason = h.get("reason_en") if is_en else h.get("reason_fr")
        client = h.get("client_ref") or ""
        badge = ""
        if h.get("guardrail"):
            badge = f' <span class="bv-pill bv-no" style="font-size:11px;padding:1px 7px">{_esc(h["guardrail"])}</span>'
        items.append(
            '<li style="margin:4px 0;font-size:13.5px;line-height:1.45">'
            f'<b>{_esc(src)} →</b> {(_esc(client) + " · ") if client else ""}{_esc(reason)}{badge}</li>'
        )
    return (
        '<div class="bv-card bv-static" style="padding:14px 18px;margin-top:8px;border-left:3px solid #C6613F">'
        f'<div class="bv-label" style="margin-top:0;color:#9B4527">{_esc(title)}</div>'
        f'<ul style="margin:6px 0 0 18px;padding:0">{"".join(items)}</ul>'
        "</div>"
    )


def chain_overview_html(overview: dict[str, Any], lang: str = "fr", run_trace: list[dict[str, Any]] | None = None) -> str:
    """Visual 7-profile Chain of Command + live cross-department handoff ledger."""
    is_en = lang == "en"
    nodes = overview.get("nodes") or []
    handoffs = overview.get("recent_handoffs") or []

    # 1. Pipeline strip across the 7 roles
    cards = []
    for idx, n in enumerate(nodes):
        label = n["label_en"] if is_en else n["label_fr"]
        signed = int(n.get("decisions_signed", 0))
        sent = int(n.get("handoffs_sent", 0))
        recv = int(n.get("handoffs_received", 0))
        blocks = int(n.get("guardrails_triggered", 0))
        active_border = "#141413" if signed or recv else "#E8E6DC"
        bg = "#FFFFFF" if signed or recv else "#FAF9F5"
        block_html = (
            f'<div style="color:#B42318;font-size:11.5px;font-weight:600;margin-top:3px">⛔ {blocks} {"guardrail" if is_en else "garde-fou"}</div>'
            if blocks
            else ""
        )
        cards.append(
            f'<div style="flex:1 1 135px;min-width:130px;border:1.5px solid {active_border};border-radius:14px;'
            f'padding:10px 12px;background:{bg}">'
            f'<div style="font-size:11px;color:#6B6A63;text-transform:uppercase;letter-spacing:.04em">#{idx + 1}</div>'
            f'<div style="font-size:13.5px;font-weight:600;color:#141413;margin-top:2px">{_esc(label)}</div>'
            f'<div style="font-size:12px;color:#55534C;margin-top:6px">'
            f'<b>{signed}</b> {"signed" if is_en else "validé(s)"} · '
            f'<b>{recv}</b> {"in" if is_en else "reçu(s)"} · '
            f'<b>{sent}</b> {"out" if is_en else "transmis"}</div>'
            f"{block_html}"
            "</div>"
        )

    pipeline_html = (
        '<div class="bv-card bv-static" style="padding:18px 20px">'
        f'<div class="bv-label" style="margin-top:0">{"LIVE CHAIN OF COMMAND · 7 CONNECTED PROFILES" if is_en else "CHAÎNE DE DÉCISION EN DIRECT · 7 PROFILS CONNECTÉS"}</div>'
        f'<div style="font-size:13px;color:#6B6A63;margin:4px 0 12px">'
        + (
            f"Total signed decisions in Unified Memory: <b>{overview.get('total_signed_decisions', 0)}</b> · "
            f"Cross-department handoffs routed: <b>{overview.get('total_handoffs', 0)}</b>"
            if is_en
            else f"Décisions signées en mémoire unifiée : <b>{overview.get('total_signed_decisions', 0)}</b> · "
            f"Transmissions inter-équipes routées : <b>{overview.get('total_handoffs', 0)}</b>"
        )
        + "</div>"
        f'<div style="display:flex;flex-wrap:wrap;gap:8px">{"".join(cards)}</div>'
        "</div>"
    )

    # Optional just-executed 5-step chain banner
    trace_html = ""
    if run_trace:
        t_rows = []
        for s in run_trace:
            lbl = s["label_en"] if is_en else s["label_fr"]
            next_targets = ", ".join(_role_name(h["to_role"], lang) for h in (s.get("handoffs") or [])) or "—"
            guards = [c.split(":")[0] for c in (s.get("checks") or []) if "UNPAID" in c or "GROUP_4" in c or "QUOTE_REQUEST" in c]
            g_str = ", ".join(guards) or "OK"
            t_rows.append(
                f"<tr><td><b>#{s['step']}</b></td><td>{_esc(lbl)}</td><td><code>{_esc(s.get('client_ref') or 'ALL')}</code></td>"
                f"<td>{_esc(s.get('decision'))}</td><td>{_esc(g_str)}</td><td><b>→ {_esc(next_targets)}</b></td></tr>"
            )
        trace_html = (
            '<div class="bv-card bv-static" style="padding:18px 20px;margin-top:12px;border-left:3px solid #2E6F40">'
            f'<div class="bv-label" style="margin-top:0;color:#2E6F40">'
            + ("JUST EXECUTED · END-TO-END ORCHESTRATED CHAIN" if is_en else "CHAÎNE ORCHESTRÉE EXÉCUTÉE EN DIRECT")
            + "</div>"
            '<table class="bv-table"><thead><tr>'
            + (
                "<th>Step</th><th>Profile</th><th>Client</th><th>Decision</th><th>Guardrail</th><th>Auto-routed to</th>"
                if is_en
                else "<th>Étape</th><th>Profil</th><th>Client</th><th>Décision</th><th>Garde-fou</th><th>Transmis à</th>"
            )
            + f"</tr></thead><tbody>{''.join(t_rows)}</tbody></table></div>"
        )

    # 2. Recent cross-team handoff ledger
    if handoffs:
        rows = []
        for h in handoffs[:15]:
            frm = _role_name(str(h.get("from_role", "")), lang)
            to = _role_name(str(h.get("to_role", "")), lang)
            reason = h.get("reason_en") if is_en else h.get("reason_fr")
            prio = str(h.get("priority") or "NORMAL")
            prio_cls = "bv-no" if prio in ("CRITICAL", "HIGH") else "bv-done"
            rows.append(
                f"<tr><td><b>{_esc(frm)}</b> → <b>{_esc(to)}</b></td>"
                f"<td><code>{_esc(h.get('client_ref') or '—')}</code></td>"
                f"<td>{_esc(reason)}</td>"
                f"<td><span class='bv-pill {prio_cls}' style='font-size:11px'>{_esc(prio)}</span></td>"
                f"<td>{_esc(h.get('approver') or '')}</td></tr>"
            )
        ledger = (
            '<div class="bv-card bv-static" style="padding:18px 20px;margin-top:12px">'
            f'<div class="bv-label" style="margin-top:0">{"CROSS-TEAM HANDOFF LEDGER (UNIFIED MEMORY)" if is_en else "REGISTRE DES TRANSMISSIONS INTER-ÉQUIPES (MÉMOIRE UNIFIÉE)"}</div>'
            '<table class="bv-table"><thead><tr>'
            + (
                "<th>Route</th><th>Client</th><th>Context</th><th>Priority</th><th>Signed by</th>"
                if is_en
                else "<th>Flux</th><th>Client</th><th>Contexte</th><th>Priorité</th><th>Signé par</th>"
            )
            + f"</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
        )
    else:
        ledger = (
            '<div class="bv-card bv-static" style="padding:18px 20px;margin-top:12px">'
            f'<p class="bv-more">{"No cross-team handoffs yet. Click the button above to run the full 5-role chain, or validate any ticket in the Assistant tab." if is_en else "Aucune transmission enregistrée pour l\'instant. Cliquez sur le bouton ci-dessus pour lancer la chaîne complète, ou validez une demande dans l\'onglet Assistant."}</p>'
            "</div>"
        )

    return pipeline_html + trace_html + ledger


def client_memory_html(dossier: dict[str, Any], lang: str = "fr") -> str:
    """Render a client's Unified Memory Brain dossier (DuckDB 360 + overrides + cross-role timeline)."""
    is_en = lang == "en"
    ref = dossier.get("client_ref") or ""
    c360 = dossier.get("client_360") or {}
    overrides = dossier.get("memory_overrides") or {}
    timeline = dossier.get("cross_role_timeline") or []

    if not ref:
        return ""

    header = (
        f"<b>{_esc(c360.get('name') or ref)}</b> · <code>{_esc(ref)}</code>"
        + (f" · {_esc(c360.get('branch'))}" if c360.get("branch") else "")
        + (
            f" · {c360.get('equipment_count', 0)} machines · "
            f"{c360.get('unpaid_invoices_count', 0)} {'overdue invoices' if is_en else 'factures en retard'}"
            if c360
            else ""
        )
    )

    ov_html = ""
    if overrides:
        ov_items = "".join(f"<li><code>{_esc(k)}</code> = <b>{_esc(v)}</b></li>" for k, v in overrides.items())
        ov_html = (
            f'<div class="bv-label">{"LIVE HUMAN MEMORY OVERRIDES" if is_en else "CORRECTIONS MÉMOIRE HUMAINES ACTIVES"}</div>'
            f"<ul style='margin:4px 0 8px 18px;font-size:13.5px'>{ov_items}</ul>"
        )

    if timeline:
        rows = []
        for ev in timeline[:12]:
            r_lbl = ev["role_label_en"] if is_en else ev["role_label_fr"]
            next_r = ", ".join(_role_name(h["to_role"], lang) for h in (ev.get("handoffs") or [])) or "—"
            rows.append(
                f"<tr><td><b>{_esc(r_lbl)}</b></td><td>{_esc(ev.get('decision'))}</td>"
                f"<td>{_esc(ev.get('approver'))}</td><td>→ {_esc(next_r)}</td>"
                f"<td><code>{_esc(str(ev.get('logged_at') or '')[:19].replace('T', ' '))}</code></td></tr>"
            )
        tl_html = (
            '<table class="bv-table"><thead><tr>'
            + ("<th>Profile</th><th>Decision</th><th>Approver</th><th>Routed to</th><th>Timestamp</th>" if is_en else "<th>Profil</th><th>Décision</th><th>Signé par</th><th>Transmis à</th><th>Horodatage</th>")
            + f"</tr></thead><tbody>{''.join(rows)}</tbody></table>"
        )
    else:
        tl_html = (
            f'<p class="bv-more">{"No signed cross-role events for this client yet." if is_en else "Aucune décision signée enregistrée pour ce client pour le moment."}</p>'
        )

    return (
        '<div class="bv-card bv-static" style="padding:18px 20px;margin-top:12px">'
        f'<div class="bv-label" style="margin-top:0">{"CLIENT UNIFIED MEMORY DOSSIER" if is_en else "DOSSIER MÉMOIRE UNIFIÉE CLIENT"}</div>'
        f'<div style="font-size:14.5px;margin:6px 0 10px">{header}</div>'
        f"{ov_html}{tl_html}</div>"
    )
