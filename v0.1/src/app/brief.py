"""Technician job brief: one address and one small French page. No LLM call."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from src.ontology.orm import BrevaneOntologyORM
from src.ontology.parts_brief import common_complaints, job_parts_brief, planned_breakdowns


def build_brief_router(orm: BrevaneOntologyORM) -> APIRouter:
    router = APIRouter()

    @router.get("/ontology/job-brief")
    def ontology_job_brief(
        complaint: str = "",
        planned_id: str | None = None,
        equipment_id: str | None = None,
        client: str | None = None,
        machine_text: str | None = None,
        technician: str | None = None,
        n_parts: int = 5,
    ) -> dict[str, Any]:
        return job_parts_brief(
            orm.db_path,
            complaint=complaint,
            planned_id=planned_id,
            equipment_id=equipment_id,
            client=client,
            machine_text=machine_text,
            technician=technician,
            n_parts=n_parts,
        )

    @router.get("/ontology/job-brief/planned")
    def ontology_job_brief_planned(limit: int = 60) -> list[dict[str, Any]]:
        return planned_breakdowns(orm.db_path, limit=limit)

    @router.get("/ontology/job-brief/complaints")
    def ontology_job_brief_complaints(machine_type: str, limit: int = 6) -> list[dict[str, Any]]:
        return common_complaints(orm.db_path, machine_type, limit=limit)

    @router.get("/brief", response_class=HTMLResponse)
    def brief_page() -> str:
        return BRIEF_PAGE

    return router


BRIEF_PAGE = """<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Brévane · Fiche de départ technicien</title>
<style>
  :root { --ink:#1f1e1a; --muted:#6b6a63; --line:#e3e0d6; --card:#fff; --bg:#f7f5ee; --ok:#0f6e56; --okbg:#e1f5ee; --warn:#854f0b; --warnbg:#faeeda; --no:#791f1f; --nobg:#fcebeb; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--ink); font:16px/1.5 -apple-system, "Segoe UI", Roboto, sans-serif; }
  main { max-width: 760px; margin: 0 auto; padding: 20px 16px 60px; }
  h1 { font-size: 22px; font-weight: 600; margin: 8px 0 2px; }
  h2 { font-size: 16px; font-weight: 600; margin: 0 0 8px; }
  p.sub { color: var(--muted); margin: 0 0 16px; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 16px; margin-bottom: 14px; }
  label { display:block; font-size: 14px; font-weight: 600; margin: 10px 0 4px; }
  select, input[type=text] { width:100%; padding: 10px 12px; font-size: 16px; border:1px solid #cfcbbd; border-radius: 8px; background:#fff; color:var(--ink); }
  button { font-size: 16px; padding: 11px 18px; border-radius: 8px; border: 1px solid var(--ink); background: var(--ink); color:#fff; cursor:pointer; margin-top: 14px; }
  button.chip { background:#fff; color:var(--ink); border-color:#cfcbbd; font-size: 14px; padding: 6px 10px; margin: 6px 6px 0 0; border-radius: 999px; }
  details { margin-top: 10px; } summary { cursor:pointer; color: var(--muted); font-size: 14px; }
  table { width:100%; border-collapse: collapse; font-size: 15px; }
  td, th { text-align:left; padding: 8px 6px; border-top: 1px solid var(--line); vertical-align: top; }
  th { font-size: 13px; color: var(--muted); font-weight: 600; border-top: none; }
  .tag { display:inline-block; padding: 2px 8px; border-radius: 999px; font-size: 13px; font-weight: 600; }
  .own_warehouse, .van { background: var(--okbg); color: var(--ok); }
  .other_warehouse { background: var(--warnbg); color: var(--warn); }
  .none { background: var(--nobg); color: var(--no); }
  .flag { background: var(--warnbg); color: var(--warn); border:1px solid #efc98a; border-radius: 10px; padding: 10px 12px; margin-bottom: 12px; }
  .muted { color: var(--muted); font-size: 14px; }
  .kv { display:grid; grid-template-columns: 130px 1fr; gap: 4px 10px; font-size: 15px; }
  .kv div:nth-child(odd) { color: var(--muted); }
  .err { color: var(--no); margin-top: 10px; }
</style>
</head>
<body>
<main>
  <h1>Fiche de départ technicien</h1>
  <p class="sub">Pour un dépannage : la machine, son historique et les pièces à emporter, avec l'endroit où elles se trouvent.</p>

  <div class="card">
    <label for="job">1. Dépannage planifié</label>
    <select id="job"><option value="">Chargement…</option></select>

    <label for="complaint">2. Ce que dit le client</label>
    <input type="text" id="complaint" placeholder="ex. glaçons creux, ne chauffe plus, fuite d'eau…" autocomplete="off">
    <div id="chips"></div>

    <details>
      <summary>Pas dans la liste ? Chercher par client</summary>
      <label for="client">Client (code ou nom)</label>
      <input type="text" id="client" placeholder="ex. 411LY0100 ou Pausa Café Rungis" autocomplete="off">
      <label for="machine">Machine, avec les mots du client (facultatif)</label>
      <input type="text" id="machine" placeholder="ex. le frigo cuisine, la plonge" autocomplete="off">
      <label for="tech">Technicien (matricule, facultatif)</label>
      <input type="text" id="tech" placeholder="ex. E048" autocomplete="off">
    </details>

    <button id="go" type="button">Préparer la fiche</button>
    <div id="err" class="err" role="alert"></div>
  </div>

  <div id="out"></div>
</main>
<script>
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined && text !== null) e.textContent = text; return e; };
let jobs = [];

async function loadJobs() {
  const r = await fetch('/ontology/job-brief/planned');
  jobs = await r.json();
  const sel = $('job'); sel.textContent = '';
  sel.appendChild(new Option('— Choisir un dépannage —', ''));
  for (const j of jobs) {
    const t = `${j.planned_date} · ${j.priority} · ${j.client_name || j.client_ref} · ${j.equipment_type || '?'} ${j.brand || ''} · ${j.technician_name || j.technician_ref || ''}`;
    sel.appendChild(new Option(t, j.operation_id));
  }
}

async function loadChips() {
  const j = jobs.find((x) => x.operation_id === $('job').value);
  const box = $('chips'); box.textContent = '';
  if (!j || !j.equipment_type) return;
  const r = await fetch('/ontology/job-brief/complaints?machine_type=' + encodeURIComponent(j.equipment_type));
  for (const c of await r.json()) {
    const b = el('button', 'chip', c.example_text); b.type = 'button';
    b.onclick = () => { $('complaint').value = c.example_text; };
    box.appendChild(b);
  }
}

function kv(parent, rows) {
  const g = el('div', 'kv');
  for (const [k, v] of rows) { if (v === null || v === undefined || v === '') continue; g.appendChild(el('div', '', k)); g.appendChild(el('div', '', String(v))); }
  parent.appendChild(g);
}

function partsTable(parent, parts) {
  const t = el('table'); const h = el('tr');
  for (const x of ['Pièce', 'Chance', 'Où la trouver']) h.appendChild(el('th', '', x));
  t.appendChild(h);
  for (const p of parts) {
    const tr = el('tr');
    const a = el('td'); a.appendChild(el('div', '', p.label)); a.appendChild(el('div', 'muted', p.part_ref)); tr.appendChild(a);
    tr.appendChild(el('td', '', Math.round(p.likelihood_pct) + ' %'));
    const c = el('td'); c.appendChild(el('span', 'tag ' + p.where, p.action_fr)); tr.appendChild(c);
    t.appendChild(tr);
  }
  parent.appendChild(t);
}

function render(d) {
  const out = $('out'); out.textContent = '';
  if (d.status !== 'ok') {
    const c = el('div', 'card'); c.appendChild(el('div', 'flag', d.message_fr || 'Fiche impossible.'));
    for (const x of (d.candidates || [])) c.appendChild(el('div', '', `${x.client_ref} · ${x.name} · ${x.city || ''}`));
    out.appendChild(c); return;
  }
  const head = el('div', 'card');
  head.appendChild(el('h2', '', d.client.name));
  kv(head, [
    ['Adresse', [d.client.address, d.client.postal_code, d.client.city].filter(Boolean).join(' ')],
    ['Contact', [d.client.contact_name, d.client.phone].filter(Boolean).join(' · ')],
    ['Intervention', d.job ? `${d.job.operation_id} · ${d.job.planned_date} · ${d.job.priority}` : null],
    ['Technicien', d.technician ? (d.technician.full_name || d.technician.employee_id) : 'non précisé'],
    ['Plainte', d.complaint.text],
    ['Reconnue comme', d.complaint.seen_before_as ? `« ${d.complaint.seen_before_as} » · ${d.complaint.past_jobs_with_this_complaint} dépannages passés` : 'plainte non reconnue : liste selon le type de machine seulement'],
  ]);
  out.appendChild(head);

  if (d.needs_planner_confirmation) out.appendChild(el('div', 'flag', 'À confirmer par le planificateur : ' + d.confirmation_reason_fr));
  else if (d.confirmation_reason_fr) out.appendChild(el('div', 'muted', d.confirmation_reason_fr));

  for (const o of d.options) {
    const c = el('div', 'card'); const m = o.machine;
    c.appendChild(el('h2', '', `${m.equipment_type} ${m.brand || ''} · ${m.model || ''}`));
    kv(c, [
      ['Machine', m.equipement_id], ['Emplacement', m.location], ['Mise en service', m.commissioned_date],
      ['Fluide', m.refrigerant], ['Contrat', o.contract ? `${o.contract.tier} (${o.contract.status})` : 'aucun contrat'],
    ]);
    c.appendChild(el('h2', '', 'Pièces à emporter')).style.marginTop = '14px';
    if (o.parts_to_take.length) partsTable(c, o.parts_to_take); else c.appendChild(el('div', 'muted', 'Aucune pièce supplémentaire suggérée.'));
    if (o.already_in_van.length) {
      c.appendChild(el('h2', '', (d.technician && d.technician.van_stock_known) ? 'Déjà dans le camion' : 'Dans le kit standard')).style.marginTop = '14px';
      partsTable(c, o.already_in_van);
    }
    c.appendChild(el('h2', '', 'Dernières visites sur cette machine')).style.marginTop = '14px';
    if (!o.history.length) c.appendChild(el('div', 'muted', 'Aucune visite enregistrée.'));
    for (const h of o.history) c.appendChild(el('div', 'muted', `${h.request_date} · ${h.op_type} · ${h.result_fr} · ${h.report_text || ''}`));
    out.appendChild(c);
  }

  const t = d.method_test || {}; const foot = el('div', 'card');
  foot.appendChild(el('h2', '', 'Comment cette liste est faite'));
  foot.appendChild(el('div', '', d.how_fr));
  if (t.kit_2019 && t.kit_2019_plus_5) {
    foot.appendChild(el('div', 'muted', `Vérifié sur ${t.kit_2019.n_jobs} dépannages depuis le ${t.kit_2019.test_from}, non utilisés pour le calcul : le kit camion 2019 contenait la bonne pièce dans ${t.kit_2019.pct} % des cas ; le kit plus 5 pièces de cette liste, dans ${t.kit_2019_plus_5.pct} % des cas. Bon type de pièce dans les 3 premières : ${t.family_top3.pct} %.`));
  }
  out.appendChild(foot);
}

async function go() {
  $('err').textContent = '';
  const p = new URLSearchParams();
  const job = $('job').value, complaint = $('complaint').value.trim(), client = $('client').value.trim();
  if (!job && !client) { $('err').textContent = 'Choisissez un dépannage, ou donnez un client.'; return; }
  if (!complaint) { $('err').textContent = 'Écrivez ce que dit le client.'; return; }
  p.set('complaint', complaint);
  if (job) p.set('planned_id', job);
  else { p.set('client', client); if ($('machine').value.trim()) p.set('machine_text', $('machine').value.trim()); }
  if ($('tech').value.trim()) p.set('technician', $('tech').value.trim());
  $('go').disabled = true;
  try {
    const r = await fetch('/ontology/job-brief?' + p.toString());
    if (!r.ok) throw new Error('Erreur ' + r.status);
    render(await r.json());
  } catch (e) { $('err').textContent = 'La fiche n\\'a pas pu être préparée. ' + e.message; }
  finally { $('go').disabled = false; }
}

$('job').addEventListener('change', loadChips);
$('go').addEventListener('click', go);
loadJobs().catch(() => { $('err').textContent = 'Liste des dépannages indisponible.'; });
</script>
</body>
</html>
"""
