from __future__ import annotations

import html
import json
import os
import re
import uuid
from pathlib import Path
from typing import Any

import gradio as gr
import pandas as pd
from src.app.ui_brain import chain_overview_html, client_memory_html, inbox_banner_html
from src.app.ui_ceo import CEO_CSS, activity_html, answer_html
from src.app.ui_followup import followup_html
from src.contracts import MemoryCorrection
from src.orchestrator.ceo_insights import SUGGESTED_QUESTIONS
from src.orchestrator.ceo_rag import CEORagService
from src.orchestrator.chain_of_command import ROLE_LABELS, ChainOfCommandService
from src.orchestrator.persona_graph import PERSONA_META
from src.prompts.templates import PROMPT_TEMPLATES

# ─────────────────────────────────────────────────────────────────────────────
# Look & feel: warm paper background, serif headline, one centred column,
# one composer, one result card. Passed to gr.mount_gradio_app() in api.py.
# ─────────────────────────────────────────────────────────────────────────────
_CLAY = gr.themes.Color(
    c50="#FBF1EC", c100="#F6E0D6", c200="#EFC6B5", c300="#E7AB93", c400="#E09070", c500="#D97757",
    c600="#C6613F", c700="#A64F33", c800="#853F29", c900="#64301F", c950="#43200F",
)
_STONE = gr.themes.Color(
    c50="#FAF9F5", c100="#F3F1EA", c200="#E8E6DC", c300="#D6D3C7", c400="#B0AEA5", c500="#87867F",
    c600="#6B6A65", c700="#4A4944", c800="#30302E", c900="#1F1E1D", c950="#141413",
)

UI_THEME = gr.themes.Base(
    primary_hue=_CLAY,
    neutral_hue=_STONE,
    font=[gr.themes.GoogleFont("Inter"), "ui-sans-serif", "system-ui", "sans-serif"],
    font_mono=["ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
    radius_size=gr.themes.sizes.radius_lg,
).set(
    body_background_fill="#FAF9F5",
    body_background_fill_dark="#FAF9F5",
    body_text_color="#141413",
    body_text_color_dark="#141413",
    background_fill_primary="#FFFFFF",
    background_fill_primary_dark="#FFFFFF",
    background_fill_secondary="#FAF9F5",
    background_fill_secondary_dark="#FAF9F5",
    border_color_primary="#E8E6DC",
    border_color_primary_dark="#E8E6DC",
    block_background_fill="#FFFFFF",
    block_background_fill_dark="#FFFFFF",
    block_shadow="none",
    block_shadow_dark="none",
    input_background_fill="#FFFFFF",
    input_background_fill_dark="#FFFFFF",
    input_border_color="#E8E6DC",
    input_border_color_dark="#E8E6DC",
    input_border_color_focus="#D97757",
    input_border_color_focus_dark="#D97757",
    button_primary_background_fill="#D97757",
    button_primary_background_fill_dark="#D97757",
    button_primary_background_fill_hover="#C6613F",
    button_primary_background_fill_hover_dark="#C6613F",
    button_primary_text_color="#FFFFFF",
    button_primary_text_color_dark="#FFFFFF",
    button_secondary_background_fill="#FFFFFF",
    button_secondary_background_fill_dark="#FFFFFF",
    button_secondary_background_fill_hover="#F3F1EA",
    button_secondary_background_fill_hover_dark="#F3F1EA",
    button_secondary_text_color="#141413",
    button_secondary_text_color_dark="#141413",
)

UI_HEAD = """
<meta name="theme-color" content="#FAF9F5">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Source+Serif+4:opsz,wght@8..60,400;8..60,500&display=swap" rel="stylesheet">
<script>
  // Always the light paper theme, whatever the phone's dark-mode setting.
  (function () {
    try {
      var u = new URL(window.location.href);
      if (u.searchParams.get("__theme") !== "light") {
        u.searchParams.set("__theme", "light");
        window.location.replace(u.toString());
      }
    } catch (e) {}
  })();
</script>
"""

UI_CSS = """
:root {
  --paper: #FAF9F5; --card: #FFFFFF; --ink: #141413; --muted: #6B6A65; --line: #E8E6DC;
  --clay: #D97757; --clay-d: #C6613F; --ok: #2F6F4E; --ok-bg: #E9F3EC; --warn: #8A5A0B; --warn-bg: #FBF1DC;
  --stop: #A33A2B; --stop-bg: #FBE9E5;
  --serif: "Source Serif 4", "Iowan Old Style", Georgia, "Times New Roman", serif;
}
html, body, gradio-app, .gradio-container { background: var(--paper) !important; }
.gradio-container { max-width: 780px !important; margin: 0 auto !important; padding: 20px 16px 72px !important; width: 100% !important;
  min-width: 0 !important; box-sizing: border-box !important; }
#roles, #roles fieldset, .gradio-container main, .gradio-container .column { min-width: 0 !important; }
.gradio-container .main, .gradio-container main { padding: 0 !important; }
footer { display: none !important; }
.gradio-container .block, .gradio-container .form { border: 0 !important; box-shadow: none !important; }

/* Tabs: two quiet words at the top right */
.tab-wrapper, .tab-nav { border: 0 !important; justify-content: flex-end; }
.tab-container::after { display: none !important; }
.tab-nav button, .tab-container button { font-size: 13px !important; color: var(--muted) !important; border: 0 !important;
  background: transparent !important; padding: 6px 10px !important; }
.tab-nav button.selected, .tab-container button.selected { color: var(--ink) !important; font-weight: 600 !important; }
.tab-container button.selected::after { background: var(--clay) !important; }
.tabitem { border: 0 !important; padding: 0 !important; background: transparent !important; }

/* Hero */
#hero { text-align: center; padding: 30px 0 6px; background: transparent !important; }
#hero .bv-brand { font-size: 12px; letter-spacing: .14em; text-transform: uppercase; color: var(--muted); font-weight: 600; }
#hero .bv-brand i { color: var(--clay); font-style: normal; margin-right: 6px; }
#hero h1 { font-family: var(--serif); font-weight: 400; font-size: clamp(28px, 6vw, 40px); line-height: 1.15;
  letter-spacing: -.01em; margin: 14px 0 0; color: var(--ink); }

/* Role chips */
#roles { background: transparent !important; padding: 0 !important; margin-top: 6px; }
#roles .wrap { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; }
#roles label { border: 1px solid var(--line) !important; background: var(--card) !important; border-radius: 999px !important;
  padding: 8px 15px !important; box-shadow: none !important; cursor: pointer; transition: border-color .15s, background .15s; }
#roles label:hover { border-color: #CFCBBD !important; }
#roles label.selected { background: var(--ink) !important; border-color: var(--ink) !important; }
#roles label span { font-size: 14px !important; font-weight: 500; color: var(--ink) !important; margin: 0 !important; }
#roles label.selected span { color: #FFFFFF !important; }
#roles input[type="radio"] { position: absolute; opacity: 0; width: 0; height: 0; }
#lang-bar { justify-content: flex-end !important; margin-bottom: -8px !important; }
#lang-toggle { background: transparent !important; padding: 0 !important; width: auto !important; flex: 0 0 auto !important; }
#lang-toggle .wrap { display: flex; gap: 4px; justify-content: flex-end; }
#lang-toggle label { border: 1px solid var(--line) !important; background: var(--card) !important; border-radius: 999px !important;
  padding: 4px 10px !important; box-shadow: none !important; cursor: pointer; }
#lang-toggle label.selected { background: var(--ink) !important; border-color: var(--ink) !important; }
#lang-toggle label span { font-size: 12px !important; font-weight: 600; color: var(--ink) !important; margin: 0 !important; }
#lang-toggle label.selected span { color: #FFFFFF !important; }
#lang-toggle input[type="radio"] { position: absolute; opacity: 0; width: 0; height: 0; }
#hint { text-align: center; background: transparent !important; }
#hint p { color: var(--muted); font-size: 15px; line-height: 1.5; max-width: 560px; margin: 4px auto 2px; }

/* Composer */
#composer { background: var(--card) !important; border: 1px solid var(--line) !important; border-radius: 22px !important;
  box-shadow: 0 1px 2px rgba(20,20,19,.04), 0 10px 30px rgba(20,20,19,.06) !important; padding: 14px 14px 12px 18px !important;
  transition: border-color .15s; gap: 6px !important; }
#composer:focus-within { border-color: #CFCBBD !important; }
#composer #composer, #decision #decision { border: 0 !important; box-shadow: none !important; padding: 0 !important;
  background: transparent !important; border-radius: 0 !important; margin: 0 !important; }
.gradio-container .form { background: transparent !important; gap: 10px !important; }
#composer > *, #composer .styler { background: transparent !important; border: 0 !important; gap: 6px !important; }
#ask textarea { border: 0 !important; box-shadow: none !important; background: transparent !important; font-size: 16px !important;
  line-height: 1.55 !important; padding: 2px 0 !important; color: var(--ink) !important; }
#ask textarea::placeholder { color: #A9A79E; }
#composer-bar { align-items: center !important; flex-wrap: nowrap !important; }
#composer-note { background: transparent !important; min-width: 0 !important; }
#composer-note p { color: var(--muted); font-size: 12.5px; margin: 0; }
#send { border-radius: 999px !important; padding: 10px 18px !important; font-weight: 600 !important; font-size: 14.5px !important;
  min-width: 0 !important; flex: 0 0 auto !important; width: auto !important; box-shadow: none !important; border: 0 !important; }

/* Quiet accordions */
.quiet { background: transparent !important; border: 0 !important; padding: 0 4px !important; }
.quiet > button, .quiet .label-wrap { color: var(--muted) !important; font-size: 13.5px !important; font-weight: 500 !important;
  padding: 6px 0 !important; background: transparent !important; }
.quiet .label-wrap span { color: var(--muted) !important; font-size: 13.5px !important; font-weight: 500 !important; }
.quiet input, .quiet textarea, .quiet .wrap-inner { border-radius: 12px !important; }
.quiet label > span, .quiet .block-title, .quiet span[data-testid="block-info"] { color: var(--muted) !important; font-size: 12.5px !important; }

/* Result card */
#result { background: transparent !important; padding: 0 !important; scroll-margin-top: 16px; }
.bv-card { background: var(--card); border: 1px solid var(--line); border-radius: 20px; padding: 22px 22px 16px; margin-top: 6px;
  box-shadow: 0 1px 2px rgba(20,20,19,.03); color: var(--ink); animation: bv-in .25s ease-out; }
@keyframes bv-in { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
.bv-head { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.bv-pill { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 600; padding: 4px 10px; border-radius: 999px; }
.bv-pill::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.bv-wait { color: var(--warn); background: var(--warn-bg); }
.bv-done { color: var(--ok); background: var(--ok-bg); }
.bv-no { color: #9A3B22; background: #F6E3DE; }
.bv-ref { color: #A9A79E; font-size: 12px; font-variant-numeric: tabular-nums; }
.bv-title { font-family: var(--serif); font-weight: 500; font-size: 22px; line-height: 1.25; margin: 12px 0 4px; color: var(--ink); }
.bv-who { color: var(--muted); font-size: 14px; margin: 0 0 4px; }
.bv-who b { color: var(--ink); font-weight: 600; }
.bv-label { font-size: 11.5px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); font-weight: 600; margin: 18px 0 8px; }
.bv-draft { background: var(--paper); border-radius: 14px; padding: 14px 16px; font-size: 15.5px; line-height: 1.6; color: var(--ink); white-space: normal; }
.bv-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; }
.bv-card table.bv-table { width: 100%; border-collapse: collapse; font-size: 14px; border: 0 !important; margin: 0 !important; }
.bv-card table.bv-table tr, .bv-card table.bv-table thead, .bv-card table.bv-table tbody { border: 0 !important; background: transparent !important; }
.bv-card table.bv-table th, .bv-card table.bv-table td { border: 0 !important; background: transparent !important; }
.bv-card table.bv-table th { text-align: left; font-weight: 600; color: var(--muted); font-size: 12px; padding: 6px 10px 6px 0 !important; border-bottom: 1px solid var(--line) !important; white-space: nowrap; }
.bv-card table.bv-table td { padding: 8px 10px 8px 0 !important; border-bottom: 1px solid #F1EFE7 !important; color: var(--ink); vertical-align: top; }
.bv-card table.bv-table tr:last-child td { border-bottom: 0 !important; }
.bv-card table.bv-table td.num, .bv-card table.bv-table th.num { text-align: right; padding-right: 0 !important; padding-left: 16px !important; font-variant-numeric: tabular-nums; white-space: nowrap; }
.bv-card table.bv-table tr.total td { font-weight: 700; border-top: 1px solid var(--line) !important; border-bottom: 0 !important; padding-top: 10px !important; }
.bv-card table.bv-table tr.sub td { color: var(--muted); border-bottom: 0 !important; padding-top: 0 !important; }
.bv-more { color: var(--muted); font-size: 12.5px; margin: 6px 0 0; }
.bv-step { display: flex; align-items: center; gap: 8px; margin-top: 22px; }
.bv-step span { display: inline-flex; align-items: center; justify-content: center; width: 20px; height: 20px;
  border-radius: 50%; background: var(--ink); color: #fff; font-size: 11px; letter-spacing: 0; }
.bv-card table.bv-table.bv-kv td:first-child { color: var(--muted); width: 30%; min-width: 104px; }
.bv-quote { border: 1px solid var(--line); border-left: 3px solid var(--clay); border-radius: 12px; padding: 12px 14px; background: var(--paper); }
.bv-quote-title { font-weight: 600; font-size: 15px; }
.bv-quote-line { color: var(--muted); font-size: 13.5px; margin-top: 2px; }
.bv-quote-reason { margin-top: 8px; font-size: 14.5px; }
.bv-quote-status { margin-top: 10px; font-size: 13px; font-weight: 600; color: var(--warn); }
.bv-quote.ok .bv-quote-status { color: var(--ok); }
.bv-quote.stop { border-left-color: var(--stop); }
.bv-quote.stop .bv-quote-status { color: var(--stop); }
#example-audio { background: transparent !important; border: 1px dashed #CFCBBD !important; color: var(--ink) !important;
  border-radius: 999px !important; box-shadow: none !important; font-weight: 500 !important; }
ul.bv-checks { list-style: none; padding: 0; margin: 0; display: grid; gap: 6px; }
ul.bv-checks li { display: flex; gap: 10px; align-items: flex-start; font-size: 14px; line-height: 1.45; padding: 8px 12px; border-radius: 12px; }
ul.bv-checks li::before { content: ""; flex: 0 0 8px; height: 8px; border-radius: 50%; margin-top: 6px; background: currentColor; }
ul.bv-checks li.info { color: var(--ok); background: var(--ok-bg); }
ul.bv-checks li.warn { color: var(--warn); background: var(--warn-bg); }
ul.bv-checks li.stop { color: var(--stop); background: var(--stop-bg); }
.bv-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.bv-chip { font-size: 12px; color: var(--muted); border: 1px solid var(--line); border-radius: 999px; padding: 3px 9px; background: var(--paper);
  max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.bv-meta { color: #A9A79E; font-size: 12px; margin: 16px 0 0; padding-top: 12px; border-top: 1px solid #F1EFE7; }

/* Decision bar: stays at the bottom of the window while a request waits, so nobody scrolls to sign.
   (The container must not clip vertically, or "sticky" has nothing to stick to.) */
.gradio-container { overflow-x: clip !important; overflow-y: visible !important; }
#decision { background: var(--card) !important; border: 1px solid #CFCBBD !important; border-radius: 20px !important;
  padding: 12px 14px 12px !important; margin: 4px 12px 0 !important; gap: 8px !important; position: sticky !important; bottom: 12px; z-index: 40;
  width: auto !important;
  box-shadow: 0 10px 34px rgba(20,20,19,.16), 0 1px 2px rgba(20,20,19,.06) !important; overflow: visible !important; }
#decision-row { align-items: flex-end !important; gap: 8px !important; flex-wrap: nowrap !important; }
#btn-approve, #btn-edit, #btn-reject { min-width: 0 !important; flex: 0 0 auto !important; width: auto !important; }
#btn-approve { padding-left: 24px !important; padding-right: 24px !important; border: 0 !important; }
#new-request { border-radius: 999px !important; border: 1px solid var(--line) !important; background: var(--card) !important;
  color: var(--ink) !important; font-weight: 600 !important; box-shadow: none !important; width: auto !important; align-self: flex-start; }
#role-dd { display: none !important; }
.bv-card details.bv-fold > summary { font-size: 13.5px; }
.bv-static { animation: none !important; }
#decision > *, #decision .styler { background: transparent !important; border: 0 !important; }
#decision-title { background: transparent !important; }
#decision-title p { font-size: 15px; font-weight: 600; margin: 0; color: var(--ink); }
#decision input, #decision textarea { border-radius: 12px !important; border: 1px solid var(--line) !important;
  background: var(--paper) !important; padding: 9px 12px !important; }
#decision label > span, #decision span[data-testid="block-info"] { color: var(--muted) !important; font-size: 12.5px !important; }
#decision button { border-radius: 999px !important; font-weight: 600 !important; font-size: 14.5px !important; padding: 10px 16px !important; box-shadow: none !important; }
#btn-edit, #btn-reject { border: 1px solid var(--line) !important; background: var(--card) !important; color: var(--ink) !important; }
#btn-reject { color: var(--stop) !important; }
#btn-edit:hover, #btn-reject:hover { background: var(--paper) !important; }
#receipt { background: transparent !important; padding: 0 !important; }
.bv-receipt { border-radius: 14px; padding: 12px 14px; font-size: 14.5px; line-height: 1.5; }
.bv-receipt.ok { background: var(--ok-bg); color: var(--ok); }
.bv-receipt.edit { background: var(--warn-bg); color: var(--warn); }
.bv-receipt.no { background: var(--stop-bg); color: var(--stop); }
.bv-receipt.note { background: var(--paper); color: var(--muted); }
.bv-receipt b { font-weight: 700; }

/* Behind-the-scenes tab */
#backstage h3 { font-family: var(--serif); font-weight: 500; font-size: 20px; margin-top: 18px; }
#backstage a { color: var(--clay-d); }

@media (max-width: 560px) {
  .gradio-container { padding: 10px 12px 56px !important; }
  #hero { padding-top: 18px; }
  .bv-card { padding: 18px 16px 14px; border-radius: 18px; }
  #roles .wrap { gap: 6px; }
  #roles label { padding: 7px 12px !important; }
  #roles label span { font-size: 13.5px !important; }
  #composer-note { display: none !important; }
  #composer-bar { justify-content: flex-end !important; }
  /* Phones: seven chips wrap badly, the menu takes one line */
  #roles { display: none !important; }
  #role-dd { display: block !important; }
  /* Phones: the bar must stay small. Name and note share one line, the three buttons the next. */
  #decision { bottom: 8px; padding: 8px 10px 10px !important; margin: 4px 4px 0 !important; }
  #decision-row { flex-wrap: wrap !important; gap: 6px !important; }
  #decision-row > .form { flex: 1 1 100% !important; flex-wrap: nowrap !important; min-width: 0 !important; }
  #approver, #decision-note { flex: 1 1 0 !important; min-width: 0 !important; padding: 6px 8px !important; }
  #decision label > span, #decision [data-testid="block-info"] { font-size: 11.5px !important; margin-bottom: 2px !important; }
  #decision input, #decision textarea { padding: 7px 10px !important; font-size: 14px !important; }
  #btn-approve { flex: 1 1 auto !important; }
}
""" + CEO_CSS

# ─────────────────────────────────────────────────────────────────────────────
# One preset per role. Agency + client + text ALWAYS belong to the same branch
# and the same customer, so the one-click demo is coherent.
# ─────────────────────────────────────────────────────────────────────────────
EXAMPLE_AUDIO = Path(os.getenv("DATA_DIR", "data")) / "samples" / "compte_rendu_technicien.wav"

PERSONA_DEFAULTS: dict[str, dict[str, Any]] = {
    "sav": {
        "chip": "Service client",
        "cta": "Préparer la fiche",
        "hint": "Collez la demande du client. Je retrouve sa fiche, ses machines et son contrat, puis je prépare la fiche pour le planning.",
        "agency": "PARIS",
        "client": "CLI-10644",
        "part_ref": "COMP-KAL-114",
        "duration_min": 60,
        "job_date": "2026-12-01",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": (
            "[Appel SAV IDF · 01/12/2026 08:15] Bonjour, Pizzeria Fratelli Paris-15e (CLI-10644). "
            "Notre chambre froide positive est à +11°C avec toute la marchandise du midi. "
            "Il manquait le compresseur COMP-KAL-114 lors de la dernière visite. Besoin d'un passage urgent P1."
        ),
    },
    "planner": {
        "chip": "Planning",
        "cta": "Voir les interventions",
        "hint": "Je liste les interventions en attente dont la pièce est déjà en stock, pour les faire partir aujourd'hui.",
        "agency": "ALL",
        "client": "",
        "part_ref": "",
        "duration_min": 60,
        "job_date": "2026-12-01",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": "Quelles interventions en attente peuvent partir maintenant, avec la pièce déjà en stock au magasin ?",
    },
    "technician": {
        "chip": "Technicien",
        "cta": "Préparer le compte-rendu",
        "hint": "Écrivez le compte-rendu comme vous le diriez. Il devient le rapport, le brouillon de facture et, si besoin, la demande de devis.",
        "agency": "LYON",
        "client": "",
        "part_ref": "",
        "duration_min": 0,
        "job_date": "2026-11-30",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": (
            "Intervention chez Café des Amis Bis 73 à Tassin. Armoire réfrigérée Polarys qui ne tenait plus la "
            "température : sonde hors service. J'ai remplacé la sonde, référence SONDE-UNI-100, dégivrage complet, "
            "test à plus 3 degrés. Durée 1 heure 15, panne résolue. Compresseur bruyant, en fin de vie : prévoir un "
            "devis de remplacement de l'armoire."
        ),
    },
    "sales_admin": {
        "chip": "Devis",
        "cta": "Préparer le devis",
        "hint": "Je prépare les devis qui attendent et les renouvellements de contrat. Aucune offre ne part si une facture est impayée.",
        "agency": "PARIS",
        "client": "CLI-21562",
        "part_ref": "",
        "duration_min": 60,
        "job_date": "2026-10-02",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": (
            "[Devis DV26-01439 · 02/10/2026 · Agence Gennevilliers] "
            "Restaurant d'entreprise Campus Nord (CLI-21562) : demande de remplacement armoire réfrigérée non encore envoyée."
        ),
    },
    "qhse": {
        "chip": "Offres de suivi",
        "cta": "Préparer l'offre",
        "hint": "Je trouve ce qui est dû chez un client : contrôle d'étanchéité obligatoire en retard, contrat à renouveler. Je chiffre l'offre et je prépare le message. Vous validez.",
        "agency": "ALL",
        "client": "CLI-19491",
        "part_ref": "",
        "duration_min": 60,
        "job_date": "2026-12-01",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": "Prépare l'offre de suivi pour ce client : contrôle d'étanchéité en retard et renouvellement de contrat.",
    },
    "collections": {
        "chip": "Recouvrement",
        "cta": "Préparer la relance",
        "hint": "Je prépare la relance adaptée à chaque client. Les clients qui ne paient plus sont appelés par une personne, jamais relancés automatiquement.",
        "agency": "ALL",
        "client": "CLI-14292",
        "part_ref": "",
        "duration_min": 60,
        "job_date": "2026-12-01",
        "debtor_group": "GROUP_3_STRETCHED_EMI",
        "text": "Prépare la relance pour ce client, adaptée à ce qu'il a pu payer sur 12 mois, avec une proposition d'échéancier.",
    },
    "management": {
        "chip": "Direction",
        "cta": "Voir la capacité",
        "hint": "Lecture seule : les effectifs par agence et par service. Aucun jugement sur les personnes.",
        "agency": "ALL",
        "client": "",
        "part_ref": "",
        "duration_min": 60,
        "job_date": "2026-12-01",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": "Montre-moi les effectifs par agence et par service.",
    },
}

ROLE_CHOICES = [(PERSONA_DEFAULTS[key]["chip"], key) for key in PERSONA_META if key in PERSONA_DEFAULTS]

PERSONA_EN: dict[str, dict[str, str]] = {
    "sav": {
        "chip": "Customer Service",
        "dd": "Customer Service (Inbound SAV request)",
        "cta": "Prepare service ticket",
        "hint": "Paste the customer request. I look up their unified profile, machines, and contract, then prepare the dispatch ticket.",
    },
    "planner": {
        "chip": "Dispatch",
        "dd": "Planner / Dispatch (Slots & warehouse parts)",
        "cta": "View waiting jobs",
        "hint": "Waiting jobs whose spare part is already in warehouse stock, plus the recommended van kit.",
    },
    "technician": {
        "chip": "Technician",
        "dd": "Technician (Field voice job report)",
        "cta": "Prepare job report",
        "hint": "Write or dictate the job report as you would say it. It becomes the structured report, rate-card invoice draft, and quote request.",
    },
    "sales_admin": {
        "chip": "Quotes",
        "dd": "Sales Admin (Pending quotes & follow-ups)",
        "cta": "Prepare quote",
        "hint": "Pending quotes to send, oldest first, with a ready-to-send customer message (blocked automatically if unpaid bills exist).",
    },
    "qhse": {
        "chip": "Follow-up Sales",
        "dd": "Follow-up Sales (F-Gas checks & renewals)",
        "cta": "Prepare follow-up offer",
        "hint": "Finds what is due for a client: overdue mandatory F-Gas leak check and lapsed contract renewal. Priced strictly from the 2026 rate card.",
    },
    "collections": {
        "chip": "Collections",
        "dd": "Collections (4-Group smart payment chasing)",
        "cta": "Prepare payment follow-up",
        "hint": "Prepares a payment follow-up tailored to each client's 12-month payment capacity. Group 4 (stopped paying) is hard-locked to human calls only.",
    },
    "management": {
        "chip": "Management",
        "dd": "Management / HR (Capacity & court safeguard)",
        "cta": "View team capacity",
        "hint": "Read-only capacity view: headcount by branch and department. Zero individual scoring (court safeguard compliant).",
    },
}

SUGGESTED_QUESTIONS_EN = [
    "How many 2025 invoices are still unpaid?",
    "What is the current monthly burn rate?",
    "What revenue can we recover?",
    "How many completed jobs were never invoiced?",
    "Where do our open quotes stand?",
    "How many expired contracts were not renewed?",
]

ROLE_DD_FR = [
    ("Technicien (Compte-rendu terrain)", "technician"),
    ("Commercial / Sales Rep (Devis & relances)", "sales_admin"),
    ("RH / Direction (Capacité & sauvegarde)", "management"),
    ("Client / Service client (Demande SAV)", "sav"),
    ("Planificateur / Dispatch (Créneaux & pièces)", "planner"),
    ("Recouvrement (Paiements 4 groupes)", "collections"),
    ("QHSE / Offres de suivi (F-Gas & renouvellements)", "qhse"),
]


def _role_choices_for(lang: str) -> list[tuple[str, str]]:
    if lang == "en":
        return [(PERSONA_EN[k]["chip"], k) for k in PERSONA_META if k in PERSONA_DEFAULTS]
    return ROLE_CHOICES


def _role_dd_for(lang: str) -> list[tuple[str, str]]:
    if lang == "en":
        return [(PERSONA_EN[k]["dd"], k) for k in ["technician", "sales_admin", "management", "sav", "planner", "collections", "qhse"]]
    return ROLE_DD_FR

DEBTOR_GROUP_CHOICES = [
    ("Groupe 1 · petit montant, rappel simple", "GROUP_1_SMALL_AUTO_REMIND"),
    ("Groupe 2 · montant plus élevé, message personnel", "GROUP_2_BIGGER_PERSONAL_CALL"),
    ("Groupe 3 · en difficulté, échéancier proposé", "GROUP_3_STRETCHED_EMI"),
    ("Groupe 4 · ne paie plus, appel par une personne", "GROUP_4_STOPPED_HUMAN_CALL"),
]

# Which "Préciser" fields make sense for which role.
_SHOW_CLIENT = {"sav", "technician", "sales_admin", "qhse", "collections"}
_SHOW_PART = {"sav", "technician"}
_SHOW_JOB = {"technician"}
_SHOW_GROUP = {"collections"}

# Friendly list shown inside the result card: (title, [(column, header)]).
ROLE_LISTS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "planner": (
        "Prêtes à partir",
        [("operation_id", "Intervention"), ("client_name", "Client"), ("priority", "Priorité"),
         ("planned_date", "Date prévue"), ("part_label", "Pièce en stock")],
    ),
    "technician": (
        "Interventions récentes pas encore facturées",
        [("operation_id", "Intervention"), ("client_name", "Client"), ("request_date", "Date"),
         ("branch", "Agence"), ("report_mode", "Rapport")],
    ),
    "sales_admin": (
        "Devis à envoyer",
        [("quote_id", "Devis"), ("client_ref", "Client"), ("object_label", "Objet"), ("amount_ht_eur", "Montant HT")],
    ),
    "qhse": (
        "Machines à contrôler en priorité",
        [("client_name", "Client"), ("equipement_id", "Machine"), ("refrigerant", "Fluide"),
         ("charge_kg", "Charge (kg)"), ("tonnes_co2_eq", "t CO₂ éq.")],
    ),
    "collections": (
        "Clients de ce groupe",
        [("client_name", "Client"), ("branch", "Agence"), ("overdue_invoice_count", "Factures en retard"),
         ("overdue_ttc_eur", "Dû TTC"), ("max_days_overdue", "Jours de retard"), ("avg_monthly_paid_12m", "Payé / mois")],
    ),
    "management": (
        "Effectifs",
        [("branch", "Agence"), ("department", "Service"), ("active_staff", "Effectif"), ("technician_count", "dont techniciens")],
    ),
}

CHECK_LABELS: dict[str, tuple[str, str]] = {
    "HITL_APPROVAL_REQUIRED": ("info", "Rien ne part sans la validation d'une personne nommée"),
    "CLIENT_NOT_FOUND": ("warn", "Client introuvable : à vérifier"),
    "MACHINE_NOT_FOUND": ("warn", "Aucune machine trouvée pour ce client : à vérifier"),
    "PART_NOT_FOUND": ("warn", "Pièce introuvable au catalogue : à vérifier"),
    "OLD_JOB_OVER_6_WEEKS": ("warn", "Intervention de plus de 6 semaines : validation requise"),
    "UNPAID_BILL_NO_SALES_OFFER": ("stop", "Facture impayée : aucune offre commerciale n'est envoyée"),
    "GROUP_4_HUMAN_CALL_ONLY": ("stop", "Groupe 4 : appel par une personne, jamais de message automatique"),
    "CLIENT_TO_CONFIRM": ("warn", "Client à confirmer"),
    "CLIENT_OTHER_AGENCY": ("ok", "Client trouvé dans l'autre agence"),
    "PRICE_REMOVED_FROM_DRAFT": ("warn", "Un montant écrit par l'IA a été retiré du brouillon"),
    "MACHINE_TO_CONFIRM": ("warn", "Machine à confirmer"),
    "PART_REF_MISSING": ("warn", "Pièce remplacée sans référence reconnue : à préciser avant facturation"),
    "DURATION_DEFAULT_USED": ("warn", "Durée non dite : 1 heure comptée par défaut, à confirmer"),
    "DURATION_READ_BY_AI": ("warn", "Durée lue par l'IA, pas retrouvée mot pour mot : à confirmer"),
    "DURATION_TO_CONFIRM": ("warn", "Durée saisie de plus de 10 heures : à confirmer"),
    "PART_READ_BY_AI": ("warn", "Pièce proposée par l'IA, pas retrouvée dans le texte : non facturée"),
    "PART_TO_ORDER": ("warn", "Pièce à commander, pas posée : non facturée"),
    "QUOTE_REQUEST_READY": ("info", "Demande de devis prête pour l'assistante devis"),
    "QUOTE_REQUEST_HELD_UNPAID": ("stop", "Facture impayée : la demande de devis est retenue"),
    "QUOTE_ALREADY_OPEN": ("warn", "Un devis est déjà ouvert pour ce client"),
}

CONTRACT_LABELS = {"NONE": "hors contrat", "ESSENTIEL": "contrat Essentiel", "CONFORT": "contrat Confort", "PREMIUM": "contrat Premium"}


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _eur(value: Any) -> str:
    try:
        return f"{float(value):,.2f}".replace(",", "\u202f").replace(".", ",") + "\u00a0€"
    except (TypeError, ValueError):
        return _esc(value)


def _cell(column: str, value: Any) -> tuple[str, bool]:
    """Returns (html, is_number) for one table cell."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "–", False
    if column.endswith("_eur") or column == "avg_monthly_paid_12m":
        return _eur(value), True
    if isinstance(value, bool):
        return ("oui" if value else "non"), False
    if isinstance(value, float):
        return f"{value:,.1f}".replace(",", "\u202f").replace(".", ","), True
    if isinstance(value, int):
        return str(value), True
    text = str(value)
    iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
    if iso:
        return f"{iso.group(3)}/{iso.group(2)}/{iso.group(1)}", False
    return _esc(text[:60]), False


def _list_html(role_key: str, tbl: pd.DataFrame, max_rows: int = 6) -> str:
    if role_key not in ROLE_LISTS or tbl is None or tbl.empty:
        return ""
    title, wanted = ROLE_LISTS[role_key]
    cols: list[tuple[str, str]] = []
    seen_headers: set[str] = set()
    for col, header in wanted:
        if col in tbl.columns and header not in seen_headers:
            cols.append((col, header))
            seen_headers.add(header)
    if not cols:  # unknown shape: fall back to the first columns, as they are
        cols = [(c, c.replace("_", " ")) for c in list(tbl.columns)[:5]]
    rows = tbl.head(max_rows).to_dict(orient="records")
    numeric = {c: all(_cell(c, r.get(c))[1] for r in rows if r.get(c) is not None) for c, _ in cols}
    head = "".join(f'<th class="{"num" if numeric[c] else ""}">{_esc(h)}</th>' for c, h in cols)
    body = ""
    for r in rows:
        body += "<tr>" + "".join(
            f'<td class="{"num" if numeric[c] else ""}">{_cell(c, r.get(c))[0]}</td>' for c, _ in cols
        ) + "</tr>"
    more = f'<p class="bv-more">{len(tbl)} lignes au total, calculées en direct sur les données.</p>' if len(tbl) > max_rows else ""
    # Folded by default: the list is context, the decision is what the screen is for.
    return (
        f'<details class="bv-fold"><summary>{_esc(title)} · {len(tbl)} ligne{"s" if len(tbl) > 1 else ""}</summary>'
        f'<div class="bv-scroll"><table class="bv-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>{more}'
        "</details>"
    )


_LOWER = "a-zàâçéèêëîïôöùûü0-9"
_UPPER = "A-ZÀÂÇÉÈÊ"


def _draft_html(text: Any) -> str:
    """A drafted message as HTML. Some model answers arrive with the line breaks lost
    ("...en attente.Afin de..."): put the space or the line break back before showing it."""
    clean = str(text or "").replace("\\n", "\n")
    clean = re.sub(rf"(?<=[{_LOWER}][.!?])(?=[{_UPPER}])", " ", clean)
    clean = re.sub(rf"(?<=[{_LOWER}],)(?=[{_UPPER}])", "\n", clean)
    return _esc(clean).replace("\n", "<br>")


def _step_label(number: int, text: str) -> str:
    return f'<div class="bv-label bv-step"><span>{number}</span>{_esc(text)}</div>'


def _report_html(rep: dict[str, Any]) -> str:
    """Section 1 of the voice job report: what the technician said, checked against the data."""
    parts = ", ".join(f"{p.get('label') or p['part_ref']} ({p['part_ref']})" for p in rep.get("parts", []))
    hours, minutes = divmod(int(rep.get("duration_min") or 0), 60)
    how = {
        "dit": "dit par le technicien",
        "saisi": "saisi",
        "lu par l'IA": "lu par l'IA, à confirmer",
        "par défaut": "par défaut, à confirmer",
    }.get(
        str(rep.get("duration_source")), ""
    )
    duration = (f"{hours} h {minutes:02d}" if hours else f"{minutes} min") + (f" · {how}" if how else "")
    rows = [
        ("Machine", rep.get("machine")),
        ("Panne constatée", rep.get("fault")),
        ("Travail effectué", rep.get("work_done")),
        ("Pièces", parts or "aucune pièce reconnue au catalogue"),
        ("Durée sur place", duration),
        ("Résultat", rep.get("result")),
    ]
    if rep.get("follow_up"):
        rows.append(("Suite à donner", rep["follow_up"]))
    body = "".join(f"<tr><td>{_esc(k)}</td><td>{_esc(v or 'à confirmer')}</td></tr>" for k, v in rows)
    head = _step_label(1, "Rapport d'intervention")
    return f'{head}<table class="bv-table bv-kv"><tbody>{body}</tbody></table>'


def _quote_html(quote: dict[str, Any] | None) -> str:
    """Section 3: the quote request born from the technician's own words. No price: the sales desk prices it."""
    head = _step_label(3, "Demande de devis")
    if not quote:
        return f'{head}<p class="bv-more">Aucune demande : le technicien n\'a signalé aucun remplacement à prévoir.</p>'
    cls, status = {
        "a_chiffrer": ("ok", "Transmise à l'assistante devis dès votre validation"),
        "retenue_impaye": ("stop", quote.get("hold_reason", "")),
        "devis_deja_ouvert": ("warn", quote.get("hold_reason", "")),
        "client_a_confirmer": ("warn", quote.get("hold_reason", "")),
    }.get(str(quote.get("status")), ("warn", str(quote.get("status", ""))))
    bench = ""
    if quote.get("past_accepted_median_ht_eur"):
        median = f"{round(float(quote['past_accepted_median_ht_eur'])):,}".replace(",", "\u202f")
        bench = (
            f'<p class="bv-more">Repère tiré de l\'historique : {int(quote.get("past_accepted_count") or 0)} devis de ce type '
            f"acceptés, médiane {median}\u00a0€ HT. Ce n'est pas un prix : l'assistante devis chiffre.</p>"
        )
    return (
        f"{head}"
        f'<div class="bv-quote {cls}">'
        f'<div class="bv-quote-title">{_esc(quote.get("object_label"))}</div>'
        f'<div class="bv-quote-line">{_esc(quote.get("client_name"))} · {_esc(quote.get("machine"))}</div>'
        f'<div class="bv-quote-reason">«\u00a0{_esc(quote.get("reason"))}\u00a0»</div>'
        f'<div class="bv-quote-status">{_esc(status)}</div>'
        f"</div>{bench}"
    )


def _field_requests_html(audits: list[dict[str, Any]]) -> str:
    """For the sales desk: quote requests that came from validated voice job reports."""
    rows = []
    for a in audits or []:
        q = a.get("quote_request") or {}
        decision = (a.get("approval") or {}).get("decision")
        if not q or decision not in ("VALIDE", "CORRIGE") or q.get("status") != "a_chiffrer":
            continue
        reason = str(q.get("reason", ""))
        rows.append(
            f"<tr><td>{_esc(q.get('client_name'))}</td><td>{_esc(q.get('object_label'))}</td>"
            f"<td>{_esc(reason[:90] + ('…' if len(reason) > 90 else ''))}</td>"
            f"<td>{_esc((a.get('approval') or {}).get('approver', ''))}</td></tr>"
        )
    if not rows:
        return ""
    return (
        '<div class="bv-label">Demandes venues du terrain · à chiffrer</div>'
        '<table class="bv-table"><thead><tr><th>Client</th><th>Objet</th><th>Motif dit par le technicien</th>'
        f"<th>Validé par</th></tr></thead><tbody>{''.join(rows[:6])}</tbody></table>"
    )


def _invoice_html(inv: dict[str, Any] | None, step: int | None = None) -> str:
    if not inv:
        return ""
    tier = CONTRACT_LABELS.get(str(inv.get("contract_tier", "NONE")).upper(), str(inv.get("contract_tier", "")))
    title = f"Brouillon de facture · {tier}"
    head = _step_label(step, title) if step else f'<div class="bv-label">{_esc(title)}</div>'
    return (
        f"{head}"
        '<table class="bv-table"><tbody>'
        f'<tr><td>Déplacement</td><td class="num">{_eur(inv.get("travel_ht_eur"))}</td></tr>'
        f'<tr><td>Main-d\'œuvre</td><td class="num">{_eur(inv.get("labor_ht_eur"))}</td></tr>'
        f'<tr><td>Pièces</td><td class="num">{_eur(inv.get("parts_ht_eur"))}</td></tr>'
        f'<tr class="total"><td>Total HT</td><td class="num">{_eur(inv.get("total_ht_eur"))}</td></tr>'
        f'<tr class="sub"><td>Total TTC</td><td class="num">{_eur(inv.get("total_ttc_eur"))}</td></tr>'
        "</tbody></table>"
        '<p class="bv-more">Prix calculé par la grille tarifaire 2026. L\'IA ne calcule jamais un prix.</p>'
    )


def _client_html(c360: dict[str, Any] | None, debtors: list[dict[str, Any]] | None = None) -> str:
    if not c360 or not c360.get("name"):
        return ""
    late = next((d for d in debtors or [] if d.get("client_ref") == c360.get("client_ref") and d.get("overdue_ttc_eur")), None)
    bits = [f"<b>{_esc(c360['name'])}</b>", _esc(c360.get("client_ref", "")), _esc(c360.get("branch", ""))]
    stats = []
    if c360.get("contract_count") is not None:
        n = int(c360["contract_count"])
        stats.append("sans contrat" if n == 0 else f"{n} contrat{'s' if n > 1 else ''}")
    if c360.get("equipment_count") is not None:
        n = int(c360["equipment_count"])
        stats.append(f"{n} machine{'s' if n > 1 else ''}")
    unpaid = c360.get("unpaid_invoice_eur")
    if late:
        # Same measure as the reminder the client will read (overdue, tax included), not a second figure.
        n = int(late.get("overdue_invoice_count") or 0)
        count = f"{n} facture{'s' if n > 1 else ''} en retard" if n else "en retard"
        stats.append(f"{count} · {_eur(late['overdue_ttc_eur'])} TTC")
    elif unpaid:
        stats.append(f"{_eur(unpaid)} HT impayés")
    return f'<p class="bv-who">{" · ".join(b for b in bits if b)}<br>{" · ".join(stats)}</p>'


def _checks_html(checks: list[str]) -> str:
    items = []
    for raw in checks or []:
        code = (re.match(r"[A-Z0-9_]+", raw) or [""])[0]
        level, label = CHECK_LABELS.get(code, ("info", raw.split(":", 1)[-1].strip() or raw))
        detail = re.search(r"\(([^)]{1,40})\)", raw)
        if detail and code in ("CLIENT_NOT_FOUND", "PART_NOT_FOUND", "OLD_JOB_OVER_6_WEEKS", "PART_READ_BY_AI", "PART_TO_ORDER"):
            label = f"{label} ({detail.group(1)})"
        if code in ("CLIENT_TO_CONFIRM", "MACHINE_TO_CONFIRM") and ":" in raw:
            label = f"{label} : {raw.split(':', 1)[1].strip()[:140]}"
        items.append((level, label))
    if not items:
        items = [("info", "Aucun blocage détecté")]
    order = {"stop": 0, "warn": 1, "info": 2}
    items.sort(key=lambda it: order[it[0]])
    lis = "".join(f'<li class="{lvl}">{_esc(lbl)}</li>' for lvl, lbl in items)
    return f'<div class="bv-label">Vérifié par le code</div><ul class="bv-checks">{lis}</ul>'


def _sources_html(citations: list[Any]) -> str:
    chips = []
    for c in (citations or [])[:6]:
        text = re.sub(r"\s+", " ", str(c)).strip()
        chips.append(f'<span class="bv-chip" title="{_esc(text)}">{_esc(text[:56] + ("…" if len(text) > 56 else ""))}</span>')
    if not chips:
        chips = ['<span class="bv-chip">à vérifier</span>']
    return f'<div class="bv-label">Sources</div><div class="bv-chips">{"".join(chips)}</div>'


def build_result_html(role_key: str, tid: str, res: dict[str, Any], tbl: pd.DataFrame, extra_html: str = "") -> str:
    st = res.get("state", {}) or {}
    draft = st.get("draft", {}) or {}
    facts = st.get("facts", {}) or {}
    waiting = res.get("status") == "WAITING_HUMAN_APPROVAL"
    pill = '<span class="bv-pill bv-wait">À valider</span>' if waiting else '<span class="bv-pill bv-done">Terminé</span>'
    draft_txt = _draft_html(draft.get("draft_fr", ""))
    cost = st.get("estimated_cost_eur", 0) or 0
    cost_txt = f"{float(cost):.4f}".replace(".", ",")
    report = facts.get("job_report")
    if role_key == "technician" and report:
        # Voice job report: three numbered results from one spoken report.
        title = "Compte-rendu d'intervention"
        summary = ""
        if draft_txt and draft.get("tone") != "compte_rendu_terrain":
            summary = f'<div class="bv-label">Résumé rédigé par l\'IA</div><div class="bv-draft">{draft_txt}</div>'
        body = (
            f"{_report_html(report)}{summary}"
            f"{_invoice_html(facts.get('deterministic_invoice'), step=2)}"
            f"{_quote_html(facts.get('quote_request'))}"
        )
    elif role_key == "qhse" and facts.get("followup_offer"):
        # Follow-up sales: what is due, the priced offer, the ready message.
        offer = facts["followup_offer"]
        title = f"Offre de suivi · {offer['client_name']}" if offer.get("client_name") else "Offres de suivi"
        body = f"{followup_html(offer, facts.get('followup_summary'), draft)}{_list_html(role_key, tbl)}"
    else:
        title = draft.get("subject_fr", "Résultat")
        body = (
            f'<div class="bv-label">Proposition</div><div class="bv-draft">{draft_txt or "–"}</div>'
            f"{_invoice_html(facts.get('deterministic_invoice'))}"
            f"{extra_html}"
            f"{_list_html(role_key, tbl)}"
        )
    return (
        '<div class="bv-card">'
        f'<div class="bv-head">{pill}<span class="bv-ref">{_esc(tid)}</span></div>'
        f'<h2 class="bv-title">{_esc(title)}</h2>'
        f"{_client_html(facts.get('client_360'), facts.get('selected_group_debtors'))}"
        f"{body}"
        f"{_checks_html(st.get('checks', []))}"
        f"{_sources_html(draft.get('citations', []))}"
        f'<p class="bv-meta">Coût de l\'IA pour cette demande : {cost_txt}\u00a0€ · {float(st.get("latency_ms", 0) or 0):.0f}\u00a0ms</p>'
        "</div>"
    )


def build_receipt_html(decision: str, approver: str, record: dict[str, Any]) -> str:
    word, cls = {
        "VALIDE": ("Validé", "ok"),
        "CORRIGE": ("Corrigé", "edit"),
        "REFUSE": ("Refusé", "no"),
    }.get(decision, (decision, "note"))
    nxt = record.get("next_reminder_date")
    nxt_txt = ""
    if nxt and decision != "REFUSE":
        try:
            y, m, d = str(nxt).split("-")
            nxt_txt = f" Prochain rappel le {d}/{m}/{y}."
        except ValueError:
            nxt_txt = ""
    ref = record.get("request_id", "")
    quote = record.get("quote_request") or {}
    quote_txt = ""
    if quote and decision != "REFUSE":
        if quote.get("status") == "a_chiffrer":
            quote_txt = " La demande de devis est transmise à l'assistante devis."
        else:
            quote_txt = f" La demande de devis reste en attente : {_esc(quote.get('hold_reason', ''))}"
    if (record.get("followup_offer") or {}).get("status") == "pret" and decision != "REFUSE":
        quote_txt += " L'offre est prête à être envoyée au client."
    handoffs = record.get("handoffs") or []
    chain_txt = ""
    if handoffs:
        targets = ", ".join(ROLE_LABELS.get(str(h.get("to_role")), {}).get("fr", str(h.get("to_role"))) for h in handoffs)
        chain_txt = f" <b>→ Transmis automatiquement en mémoire unifiée à : {_esc(targets)}.</b>"
    return (
        f'<div class="bv-receipt {cls}"><b>{word}</b> par {_esc(approver)}. '
        f"Décision enregistrée{(' sous la référence ' + _esc(ref)) if ref else ''}.{quote_txt}{nxt_txt}{chain_txt}</div>"
    )


def build_gradio_app(
    crm: Any,
    orchestrator: Any,
    persistence: Any,
    config: dict[str, Any],
    orm: Any = None,
    vertex: Any = None,
    persona_graph: Any = None,
    prompt_cache: Any = None,
    ceo_rag: Any = None,
    chain_service: Any = None,
) -> gr.Blocks:
    """One calm screen: pick a role, say what you need, read one card, decide. Zero login."""
    ceo_rag = ceo_rag or CEORagService(orm=orm, prompt_cache=prompt_cache, vertex=vertex)
    chain_service = chain_service or ChainOfCommandService(orm=orm, persistence=persistence, crm=crm, persona_graph=persona_graph)

    def _inbox_update(role_key: str, lang: str = "fr") -> Any:
        try:
            items = chain_service.get_inbox(role_key, limit=5)
        except Exception:  # noqa: BLE001
            items = []
        content = inbox_banner_html(role_key, items, lang=lang)
        return gr.update(value=content, visible=bool(content))

    def _load_chain_html(lang: str = "fr") -> str:
        return chain_overview_html(chain_service.get_chain_overview(limit=25), lang=lang)

    def _run_chain_demo(lang: str = "fr", client_ref: str = "411LY2346") -> tuple[str, str]:
        out = chain_service.run_unified_chain_demo()
        c_html = client_memory_html(chain_service.get_client_memory(client_ref or "411LY2346"), lang=lang)
        return chain_overview_html(out["overview"], lang=lang, run_trace=out["chain_steps"]), c_html

    def _inspect_client_memory(client_ref: str, lang: str = "fr") -> str:
        return client_memory_html(chain_service.get_client_memory(client_ref), lang=lang)

    def _live_role_table(role_key: str, agency: str, debtor_group: str) -> pd.DataFrame:
        if orm is None:
            return pd.DataFrame()
        if role_key == "planner":
            return pd.DataFrame(orm.get_van_kit_and_waiting_in_stock(limit=15)["waiting_dec1_5_jobs_in_stock"])
        if role_key == "technician":
            return pd.DataFrame(orm.get_recent_unbilled_jobs(since_date="2026-11-10", limit=15))
        if role_key == "sales_admin":
            return pd.DataFrame([q.model_dump() for q in orm.get_sales_quote_pipeline(branch=agency, status="a_envoyer", limit=15)])
        if role_key == "qhse":
            return pd.DataFrame(orm.get_followup_sales_and_compliance(limit=15)["fgas_top_opportunities"])
        if role_key == "collections":
            return pd.DataFrame(orm.get_debtors_in_group(debtor_group, limit=15))
        if role_key == "management":
            return pd.DataFrame([h.model_dump() for h in orm.get_hr_workforce_metrics(branch=agency)])
        return pd.DataFrame()

    def on_persona_change(role_key: str, lang: str = "fr") -> tuple[Any, ...]:
        role_key = role_key if role_key in PERSONA_DEFAULTS else init_role
        d = PERSONA_DEFAULTS[role_key]
        meta = PERSONA_META[role_key]
        en = PERSONA_EN.get(role_key, {})
        hint = en["hint"] if lang == "en" and "hint" in en else d["hint"]
        cta = en["cta"] if lang == "en" and "cta" in en else d["cta"]
        return (
            gr.update(value=role_key),  # sync role_picker
            gr.update(value=role_key),  # sync role_dropdown
            hint,
            gr.update(value=d["agency"]),
            gr.update(value=d["client"], visible=role_key in _SHOW_CLIENT),
            gr.update(value=d["part_ref"], visible=role_key in _SHOW_PART),
            gr.update(value=d["duration_min"], visible=role_key in _SHOW_JOB),
            gr.update(value=d["job_date"], visible=role_key in _SHOW_JOB),
            gr.update(value=d["debtor_group"], visible=role_key in _SHOW_GROUP),
            d["text"],
            meta["approver_default"],
            gr.update(value=cta),
            gr.update(value="", visible=False),  # result card
            gr.update(visible=False),  # decision bar
            gr.update(value="", visible=False),  # receipt
            "",  # thread id
            gr.update(visible=False),  # technical details
            gr.update(visible=role_key == "technician"),  # recorded example
            "",  # note
            gr.update(visible=False),  # "new request" button
            _inbox_update(role_key, lang),  # incoming handoffs for this role
        )

    def on_lang_change(lang: str, role_key: str) -> tuple[Any, ...]:
        is_en = lang == "en"
        role_key = role_key if role_key in PERSONA_DEFAULTS else init_role
        d = PERSONA_DEFAULTS[role_key]
        en = PERSONA_EN.get(role_key, {})
        qs = SUGGESTED_QUESTIONS_EN if is_en else SUGGESTED_QUESTIONS
        return (
            '<div class="bv-brand"><i>❄</i>Brévane Froid &amp; Cuisine</div>'
            + ("<h1>Hello. What would you like to do?</h1>" if is_en else "<h1>Bonjour. Que voulez-vous faire&nbsp;?</h1>"),
            gr.update(choices=_role_choices_for(lang), value=role_key),
            gr.update(choices=_role_dd_for(lang), value=role_key, label="Role / Team" if is_en else "Rôle / Équipe"),
            en["hint"] if is_en and "hint" in en else d["hint"],
            "Nothing is sent without your approval." if is_en else "Rien n'est envoyé sans votre validation.",
            gr.update(value=en["cta"] if is_en and "cta" in en else d["cta"]),
            gr.update(
                value="▶ Try with a recorded voice job report (25 s)" if is_en else "▶ Essayer avec un compte-rendu vocal enregistré (25 s)",
                visible=role_key == "technician",
            ),
            gr.update(value="Approve" if is_en else "Valider"),
            gr.update(value="Edit" if is_en else "Corriger"),
            gr.update(value="Reject" if is_en else "Refuser"),
            gr.update(value="New request" if is_en else "Nouvelle demande"),
            '<div class="bv-brand"><i>❄</i>CEO · Transformation Strategy &amp; Live RAG</div>'
            + ("<h1>Real-Time Strategic Control Desk</h1>" if is_en else "<h1>Pilotage Stratégique Temps Réel</h1>"),
            gr.update(
                placeholder=(
                    "Ask a question: unpaid invoices, burn rate, quotes, contracts, jobs, headcount…"
                    if is_en
                    else "Posez votre question : impayés, pertes, devis, contrats, interventions, effectifs…"
                )
            ),
            "Every figure is computed by deterministic code over company data."
            if is_en
            else "Chaque chiffre est calculé par le code sur les données de l'entreprise.",
            gr.update(value="Ask" if is_en else "Interroger"),
            *[gr.update(value=q) for q in qs],
        )

    def run_for_persona(
        role_key: str,
        agency: str,
        client_id: str,
        part_ref: str,
        duration_min: int,
        job_date: str,
        debtor_group: str,
        transcript_text: str,
    ) -> tuple[Any, ...]:
        if not (transcript_text or "").strip():
            raise gr.Error("Écrivez d'abord votre demande.")
        tid = f"BG-{role_key.upper()[:4]}-{str(uuid.uuid4())[:5].upper()}"
        res = persona_graph.run_persona(
            {
                "request_id": tid,
                "role": role_key,
                "agency": agency,
                "client": client_id,
                "part_ref": part_ref,
                "duration_min": int(duration_min or 0),
                "job_date": job_date,
                "debtor_group": debtor_group,
                "text": transcript_text,
            }
        )
        st = res["state"]
        tbl = _live_role_table(role_key, agency, debtor_group)
        waiting = res["status"] == "WAITING_HUMAN_APPROVAL"
        extra = ""
        if role_key == "sales_admin":
            try:
                extra = _field_requests_html(persistence.list_audits(limit=50))
            except Exception:  # noqa: BLE001 - the list is a bonus, never a blocker
                extra = ""
        return (
            tid if waiting else "",
            gr.update(value=build_result_html(role_key, tid, res, tbl, extra), visible=True),
            json.dumps(st.get("fields", {}), indent=2, ensure_ascii=False),
            json.dumps(st.get("facts", {}), indent=2, ensure_ascii=False, default=str),
            tbl,
            gr.update(visible=waiting),
            gr.update(value="", visible=False),
            gr.update(visible=True),
            "",  # note: empty again for the new request
            gr.update(visible=not waiting),  # read-only result: offer a new request straight away
        )

    def submit_decision(tid: str, decision: str, approver: str, note: str, card: str) -> tuple[Any, ...]:
        """Record the decision; on success close the decision bar, mark the card and show the receipt above it."""

        def stay(message: str, cls: str = "edit") -> tuple[Any, ...]:
            gr.Warning(message, title="À compléter")  # shown on top of the screen, wherever the reader is
            return (
                gr.update(value=f'<div class="bv-receipt {cls}">{message}</div>', visible=True),
                tid,
                gr.update(),
                gr.update(),
                gr.update(),
                gr.update(),
            )

        if not (tid or "").strip():
            return stay("Cette demande a déjà reçu sa décision. Lancez une nouvelle demande.", "note")
        if not (approver or "").strip():
            return stay("Indiquez votre nom : une décision doit toujours être signée.")
        if decision == "CORRIGE" and not (note or "").strip():
            return stay("Écrivez votre correction dans la case « Note ou correction », puis appuyez de nouveau sur Corriger.")
        try:
            res = persona_graph.decide_persona(tid.strip(), decision=decision, approver=approver.strip(), note=note or "")
        except Exception:  # noqa: BLE001 - e.g. the server restarted and no longer holds this request
            return stay("Cette demande n'est plus en mémoire sur le serveur. Relancez-la, puis donnez votre décision.")
        record = res["state"].get("audit_record", {}) or {}
        done = {
            "VALIDE": '<span class="bv-pill bv-done">Validé</span>',
            "CORRIGE": '<span class="bv-pill bv-wait">Corrigé</span>',
            "REFUSE": '<span class="bv-pill bv-no">Refusé</span>',
        }[decision]
        new_card = (card or "").replace('<span class="bv-pill bv-wait">À valider</span>', done, 1)
        return (
            gr.update(value=build_receipt_html(decision, approver.strip(), record), visible=True),
            "",
            gr.update(visible=False),
            new_card,
            "",
            gr.update(visible=True),
        )

    def transcribe(audio_path: str | None, current_text: str) -> str:
        """Speech to French text. On failure the chain stops and the typed text is kept."""
        if not audio_path:
            raise gr.Error("Aucun son reçu. Réessayez, ou écrivez votre compte-rendu.")
        no_speech_to_text = getattr(vertex, "mock_mode", False) or getattr(vertex, "_client", None) is None
        if no_speech_to_text and Path(audio_path).resolve() != EXAMPLE_AUDIO.resolve():
            # Test mode has no speech-to-text: never show words nobody said.
            raise gr.Error("La dictée n'est pas active sur ce serveur (mode test). Écrivez votre compte-rendu.")
        try:
            spoken = (vertex.transcribe_audio_fr(audio_path) or "").strip() if vertex is not None else ""
        except Exception as exc:  # noqa: BLE001 - the user can always type instead
            raise gr.Error("La dictée n'a pas fonctionné. Vous pouvez écrire votre compte-rendu.") from exc
        if not spoken:
            raise gr.Error("Je n'ai rien entendu. Réessayez, ou écrivez votre compte-rendu.")
        return spoken

    def load_example_audio() -> str:
        """A recorded spoken report, transcribed on the server: the voice path without a microphone."""
        if not EXAMPLE_AUDIO.exists():
            raise gr.Error("L'exemple audio n'est pas disponible sur ce serveur.")
        try:
            return transcribe(str(EXAMPLE_AUDIO), "")
        except gr.Error:
            # Live speech-to-text is down: the demo still runs on the written copy of this recording, and says so.
            written = EXAMPLE_AUDIO.with_suffix(".txt")
            if not written.exists():
                raise
            gr.Warning("Transcription en direct indisponible : texte enregistré de l'exemple utilisé.")
            return written.read_text(encoding="utf-8").strip()

    def load_audits() -> str:
        return json.dumps(persistence.list_audits(limit=25), indent=2, ensure_ascii=False)

    def apply_override(cid: str, field: str, val: str, who: str, reason: str) -> str:
        parsed: Any = val
        if val.lower() in ("true", "false"):
            parsed = val.lower() == "true"
        elif val.isdigit():
            parsed = int(val)
        return json.dumps(
            crm.apply_memory_correction(
                MemoryCorrection(canonical_id=cid, field=field, corrected_value=parsed, corrected_by=who, reason=reason)
            ),
            indent=2,
            ensure_ascii=False,
        )

    def do_reset() -> str:
        crm.reset_demo_state()
        return "État de démonstration réinitialisé."

    def load_activity_html() -> str:
        """Live feed, re-read on every tick: what the assistants prepared and what people signed."""
        try:
            activity = ceo_rag.get_activity(limit=5)
        except Exception:  # noqa: BLE001 - the feed must never blank the screen
            activity = {"events": [], "counters": {}}
        return activity_html(activity, []).replace('class="bv-card"', 'class="bv-card bv-static"')

    def load_indicators_html() -> str:
        """Company indicators, computed from the data when the page opens (the data set does not move)."""
        try:
            return activity_html({}, ceo_rag.get_notifications_feed(), live=False)
        except Exception:  # noqa: BLE001
            return ""

    def ceo_ask(message: str, history: list[dict[str, str]] | None) -> tuple[Any, ...]:
        """One question -> answer cards (figures, chart, definitions). Earlier answers fold away below."""
        past = list(history or [])
        question = (message or "").strip()
        if not question:
            raise gr.Error("Écrivez d'abord votre question.")
        card = answer_html(ceo_rag.answer(question))
        older = "".join(
            f'<details class="bv-fold"><summary>«\u00a0{html.escape(item["question"])}\u00a0»</summary>{item["html"]}</details>'
            for item in reversed(past[-4:])
        )
        if older:
            older = f'<div class="bv-label" style="margin-top:22px">Questions précédentes</div>{older}'
        past.append({"question": question, "html": card})
        return "", past[-5:], gr.update(value=card + older, visible=True)

    init_role = "technician"
    init_d = PERSONA_DEFAULTS[init_role]
    templates_df = pd.DataFrame(
        [
            {"#": t.template_id, "Modèle de consigne": t.name, "Champs de sortie fixes": ", ".join(t.output_fields)}
            for t in PROMPT_TEMPLATES.values()
        ]
    )

    with gr.Blocks(title="Brévane · Assistant") as demo:
        thread_state = gr.State("")
        with gr.Row(elem_id="lang-bar"):
            lang_picker = gr.Radio(
                choices=[("FR", "fr"), ("EN", "en")],
                value="fr",
                show_label=False,
                container=False,
                elem_id="lang-toggle",
            )

        with gr.Tabs():
            # ── SCREEN 1: THE ASSISTANT ─────────────────────────────────────
            with gr.Tab("Assistant") as tab_assistant:
                assistant_hero = gr.HTML(
                    '<div class="bv-brand"><i>❄</i>Brévane Froid &amp; Cuisine</div>'
                    "<h1>Bonjour. Que voulez-vous faire&nbsp;?</h1>",
                    elem_id="hero",
                )
                role_picker = gr.Radio(
                    choices=ROLE_CHOICES, value=init_role, show_label=False, container=False, elem_id="roles"
                )
                role_dropdown = gr.Dropdown(
                    choices=ROLE_DD_FR,
                    value=init_role,
                    label="Rôle / Équipe",
                    elem_classes=["quiet"],
                    elem_id="role-dd",
                )
                hint_md = gr.Markdown(init_d["hint"], elem_id="hint")
                role_inbox = gr.HTML(value="", visible=False, elem_id="role-inbox")

                with gr.Group(elem_id="composer"):
                    text_in = gr.Textbox(
                        value=init_d["text"],
                        lines=3,
                        max_lines=10,
                        show_label=False,
                        container=False,
                        placeholder="Écrivez votre demande…",
                        elem_id="ask",
                    )
                    with gr.Row(elem_id="composer-bar"):
                        composer_note = gr.Markdown("Rien n'est envoyé sans votre validation.", elem_id="composer-note")
                        run_btn = gr.Button(init_d["cta"], variant="primary", elem_id="send", scale=0)

                example_btn = gr.Button(
                    "▶ Essayer avec un compte-rendu vocal enregistré (25 s)",
                    elem_id="example-audio",
                    size="sm",
                    visible=init_role == "technician",
                )

                # The answer lands right under the request: receipt, card, then the decision bar that stays in view.
                receipt = gr.HTML(elem_id="receipt", visible=False)
                result_card = gr.HTML(elem_id="result", visible=False)
                with gr.Group(visible=False, elem_id="decision") as decision_box:
                    with gr.Row(elem_id="decision-row"):
                        approver_in = gr.Textbox(
                            value=PERSONA_META[init_role]["approver_default"], label="Signé par", elem_id="approver",
                            scale=6, min_width=200, lines=1, max_lines=1,
                        )
                        note_in = gr.Textbox(
                            placeholder="Facultatif", label="Note ou correction", elem_id="decision-note",
                            scale=4, min_width=140, lines=1, max_lines=1,
                        )
                        btn_approve = gr.Button("Valider", variant="primary", elem_id="btn-approve", scale=0, min_width=0)
                        btn_edit = gr.Button("Corriger", elem_id="btn-edit", scale=0, min_width=0)
                        btn_reject = gr.Button("Refuser", elem_id="btn-reject", scale=0, min_width=0)
                new_btn = gr.Button("Nouvelle demande", elem_id="new-request", size="sm", visible=False)

                with gr.Accordion("Préciser (agence, client, pièce…)", open=False, elem_classes=["quiet"]):
                    with gr.Row():
                        agency_in = gr.Radio(
                            [("Paris", "PARIS"), ("Lyon", "LYON"), ("Les deux", "ALL")],
                            value=init_d["agency"],
                            label="Agence",
                        )
                        client_in = gr.Textbox(
                            value=init_d["client"],
                            label="Client (numéro ou nom)",
                            placeholder="Vide = lu dans le compte-rendu",
                            visible=init_role in _SHOW_CLIENT,
                        )
                    with gr.Row():
                        part_in = gr.Textbox(
                            value=init_d["part_ref"],
                            label="Référence de la pièce",
                            placeholder="Vide = lue dans le compte-rendu",
                            visible=init_role in _SHOW_PART,
                        )
                        dur_in = gr.Number(
                            value=init_d["duration_min"], label="Durée sur place en minutes (0 = lue dans le compte-rendu)", visible=init_role in _SHOW_JOB
                        )
                        date_in = gr.Textbox(
                            value=init_d["job_date"], label="Date (AAAA-MM-JJ)", visible=init_role in _SHOW_JOB
                        )
                    grp_in = gr.Dropdown(
                        choices=DEBTOR_GROUP_CHOICES,
                        value=init_d["debtor_group"],
                        label="Groupe de clients",
                        visible=init_role in _SHOW_GROUP,
                    )

                with gr.Accordion("Détails techniques", open=False, visible=False, elem_classes=["quiet"]) as details_box:
                    role_table = gr.Dataframe(label="Liste complète, calculée en direct sur les données", interactive=False)
                    fields_json = gr.Code(label="Champs lus par l'IA", language="json")
                    facts_json = gr.Code(label="Faits vérifiés dans les données", language="json")

            # ── SCREEN 2: CEO STRATEGY RAG CHAT & NOTIFICATIONS ─────────────
            with gr.Tab("CEO · Stratégie & Notifications") as tab_ceo:
                ceo_hero = gr.HTML(
                    '<div class="bv-brand"><i>❄</i>CEO · Transformation Strategy &amp; Live RAG</div>'
                    "<h1>Pilotage Stratégique Temps Réel</h1>",
                    elem_id="hero",
                )
                # Live: what the assistants prepared and what people signed, refreshed every few seconds.
                notif_html = gr.HTML(value=load_activity_html)
                # The feed is re-read every 4 seconds, but only while this tab is the one on screen:
                # an open Assistant tab must not keep polling the server.
                ceo_timer = gr.Timer(4, active=False)
                ceo_timer.tick(load_activity_html, None, notif_html, show_progress="hidden")

                ceo_history = gr.State([])
                with gr.Group(elem_id="composer"):
                    ceo_in = gr.Textbox(
                        lines=2,
                        show_label=False,
                        container=False,
                        placeholder="Posez votre question : impayés, pertes, devis, contrats, interventions, effectifs…",
                        elem_id="ask",
                    )
                    with gr.Row(elem_id="composer-bar"):
                        ceo_note = gr.Markdown("Chaque chiffre est calculé par le code sur les données de l'entreprise.", elem_id="composer-note")
                        ceo_send = gr.Button("Interroger", variant="primary", elem_id="send", scale=0)
                with gr.Row(elem_id="ceo-chips"):
                    ceo_chips = [gr.Button(question, size="sm") for question in SUGGESTED_QUESTIONS]
                ceo_answer = gr.HTML(elem_id="ceo-answer", visible=False)
                gr.HTML(value=load_indicators_html, elem_id="ceo-indicators")

                ceo_outputs = [ceo_in, ceo_history, ceo_answer]
                ceo_scroll = "() => { const el = document.querySelector('#ceo-answer'); if (el) el.scrollIntoView({behavior: 'smooth', block: 'start'}); }"
                ceo_send.click(ceo_ask, [ceo_in, ceo_history], ceo_outputs).then(None, None, None, js=ceo_scroll)
                ceo_in.submit(ceo_ask, [ceo_in, ceo_history], ceo_outputs).then(None, None, None, js=ceo_scroll)
                for idx, chip in enumerate(ceo_chips):
                    chip.click(
                        lambda h, lang, i=idx: ceo_ask((SUGGESTED_QUESTIONS_EN if lang == "en" else SUGGESTED_QUESTIONS)[i], h),
                        [ceo_history, lang_picker],
                        ceo_outputs,
                    ).then(None, None, None, js=ceo_scroll)

            # ── SCREEN 3: UNIFIED MEMORY BRAIN & CHAIN OF COMMAND ───────────
            with gr.Tab("Mémoire & Chaîne") as tab_brain:
                brain_hero = gr.HTML(
                    '<div class="bv-brand"><i>❄</i>Unified Memory Brain · Chain of Command</div>'
                    "<h1>Mémoire Unifiée &amp; Chaîne de Décision</h1>",
                    elem_id="hero",
                )
                with gr.Row():
                    run_chain_btn = gr.Button(
                        "▶ Lancer la chaîne complète (Technicien → Devis → Légal → Recouvrement → Direction)",
                        variant="primary",
                    )
                    refresh_chain_btn = gr.Button("Actualiser", scale=0)
                chain_html = gr.HTML(value=lambda: _load_chain_html("fr"), elem_id="chain-overview")

                with gr.Row():
                    mem_client_in = gr.Textbox(
                        value="411LY2346",
                        label="Inspecter la mémoire unifiée d'un client (ID)",
                        placeholder="ex: 411LY2346, CLI-19491, 411LY1350, CLI-14292",
                    )
                    mem_inspect_btn = gr.Button("Voir le dossier mémoire", scale=0)
                with gr.Row():
                    mem_quick_btns = [
                        gr.Button(ref, size="sm", scale=0)
                        for ref in ("411LY2346", "CLI-19491", "411LY1350", "CLI-14292")
                    ]
                client_mem_html = gr.HTML(
                    value=lambda: _inspect_client_memory("411LY2346", "fr"),
                    elem_id="client-memory",
                )

            # ── SCREEN 4: BEHIND THE SCENES (for the jury) ──────────────────
            with gr.Tab("Coulisses") as tab_back:
                with gr.Column(elem_id="backstage"):
                    gr.Markdown(
                        "### Comment ça marche\n"
                        "Chaque demande suit le même chemin en 8 étapes. Les prix, les listes et les règles sont du code. "
                        "L'IA lit le français et rédige. Une personne nommée décide.\n\n"
                        "`1. Rôle (code)` → `2. Lecture du texte (Vertex AI Gemini 2.5, UE)` → `3. Fiche client unifiée (DuckDB)` → "
                        "`4. Règles : prix, 6 semaines, impayés, 4 groupes (code)` → `5. Rédaction (Vertex AI)` → "
                        "`6. Contrôles (code)` → `7. Pause : décision humaine (LangGraph interrupt)` → "
                        "`8. Enregistrement et prochain rappel (Firestore)`\n\n"
                        "👉 **[Ouvrir le schéma interactif des 17 étapes](/workflow)**"
                    )
                    gr.Dataframe(value=templates_df, label="Les 7 modèles de consigne", interactive=False)

                    gr.Markdown("### Mémoire vivante et journal des décisions")
                    with gr.Row():
                        ov_cid = gr.Textbox(value="CAN-411LY0304", label="Identifiant client")
                        ov_fld = gr.Dropdown(
                            ["has_maintenance_contract", "unbilled_jobs_count"], value="has_maintenance_contract", label="Champ"
                        )
                        ov_val = gr.Textbox(value="true", label="Nouvelle valeur")
                    with gr.Row():
                        ov_who = gr.Textbox(value="Dispatch Lyon", label="Par")
                        ov_why = gr.Textbox(value="Contrat confirmé ce matin", label="Raison")
                    ov_btn = gr.Button("Enregistrer la correction")
                    ov_out = gr.Code(label="Correction enregistrée", language="json")
                    ov_btn.click(apply_override, [ov_cid, ov_fld, ov_val, ov_who, ov_why], ov_out)

                    with gr.Row():
                        aud_btn = gr.Button("Actualiser le journal des décisions")
                        rst_btn = gr.Button("Réinitialiser la démo")
                    aud_out = gr.Code(label="Journal des décisions", language="json")
                    rst_out = gr.Textbox(label="Statut")
                    aud_btn.click(load_audits, outputs=aud_out)
                    rst_btn.click(do_reset, outputs=rst_out)

        # ── WIRING ──────────────────────────────────────────────────────────
        # Use .input() (user-only) instead of bidirectional .change() to prevent
        # role_picker <-> role_dropdown feedback races when switching roles.
        persona_outputs = [
            role_picker, role_dropdown,
            hint_md, agency_in, client_in, part_in, dur_in, date_in, grp_in, text_in, approver_in, run_btn,
            result_card, decision_box, receipt, thread_state, details_box, example_btn, note_in, new_btn,
            role_inbox,
        ]
        role_picker.input(on_persona_change, [role_picker, lang_picker], persona_outputs)
        role_dropdown.input(on_persona_change, [role_dropdown, lang_picker], persona_outputs)
        lang_picker.input(
            on_lang_change,
            [lang_picker, role_picker],
            [
                assistant_hero, role_picker, role_dropdown, hint_md, composer_note, run_btn, example_btn,
                btn_approve, btn_edit, btn_reject, new_btn,
                ceo_hero, ceo_in, ceo_note, ceo_send,
                *ceo_chips,
            ],
        ).then(
            lambda lang, role, cref: (
                _inbox_update(role, lang),
                _load_chain_html(lang),
                _inspect_client_memory(cref, lang),
                gr.update(
                    value=(
                        "▶ Run Full 5-Role Chain (Technician → Quotes → Legal → Collections → Management)"
                        if lang == "en"
                        else "▶ Lancer la chaîne complète (Technicien → Devis → Légal → Recouvrement → Direction)"
                    )
                ),
            ),
            [lang_picker, role_picker, mem_client_in],
            [role_inbox, chain_html, client_mem_html, run_chain_btn],
        )

        run_chain_btn.click(_run_chain_demo, [lang_picker, mem_client_in], [chain_html, client_mem_html])
        refresh_chain_btn.click(_load_chain_html, [lang_picker], [chain_html])
        mem_inspect_btn.click(_inspect_client_memory, [mem_client_in, lang_picker], [client_mem_html])
        for btn, ref in zip(mem_quick_btns, ("411LY2346", "CLI-19491", "411LY1350", "CLI-14292"), strict=True):
            btn.click(
                lambda lang, r=ref: (r, _inspect_client_memory(r, lang)),
                [lang_picker],
                [mem_client_in, client_mem_html],
            )
        run_inputs = [role_picker, agency_in, client_in, part_in, dur_in, date_in, grp_in, text_in]
        run_outputs = [thread_state, result_card, fields_json, facts_json, role_table, decision_box, receipt, details_box,
                       note_in, new_btn]
        scroll_js = "() => { const el = document.querySelector('#result'); if (el) el.scrollIntoView({behavior: 'smooth', block: 'start'}); }"
        top_js = "() => { const el = document.querySelector('#receipt') || document.querySelector('#result'); if (el) el.scrollIntoView({behavior: 'smooth', block: 'start'}); }"
        run_btn.click(run_for_persona, run_inputs, run_outputs).then(None, None, None, js=scroll_js)
        text_in.submit(run_for_persona, run_inputs, run_outputs).then(None, None, None, js=scroll_js)
        # The recorded report is transcribed on the server, then everything follows: report, invoice draft, quote request.
        example_btn.click(load_example_audio, None, text_in).success(
            run_for_persona, run_inputs, run_outputs
        ).then(None, None, None, js=scroll_js)

        decision_inputs = [thread_state, approver_in, note_in, result_card]
        decision_outputs = [receipt, thread_state, decision_box, result_card, note_in, new_btn]
        for button, word in ((btn_approve, "VALIDE"), (btn_edit, "CORRIGE"), (btn_reject, "REFUSE")):
            button.click(
                lambda t, a, n, c, w=word: submit_decision(t, w, a, n, c), decision_inputs, decision_outputs
            ).then(None, None, None, js=top_js)
        # "Nouvelle demande": same role, clean slate, back to the top of the screen.
        new_btn.click(
            on_persona_change,
            [role_picker, lang_picker],
            persona_outputs,
        ).then(None, None, None, js="() => window.scrollTo({top: 0, behavior: 'smooth'})")

        tab_ceo.select(lambda: (load_activity_html(), gr.Timer(active=True)), None, [notif_html, ceo_timer], show_progress="hidden")
        tab_brain.select(
            lambda lang, cref: (_load_chain_html(lang), _inspect_client_memory(cref, lang), gr.Timer(active=False)),
            [lang_picker, mem_client_in],
            [chain_html, client_mem_html, ceo_timer],
            show_progress="hidden",
        )
        tab_assistant.select(
            lambda role, lang: (_inbox_update(role, lang), gr.Timer(active=False)),
            [role_picker, lang_picker],
            [role_inbox, ceo_timer],
            show_progress="hidden",
        )
        tab_back.select(lambda: gr.Timer(active=False), None, ceo_timer, show_progress="hidden")

    return demo
