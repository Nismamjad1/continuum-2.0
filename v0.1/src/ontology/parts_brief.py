"""Parts to take on a breakdown: plain counting over past jobs. No LLM, no invented part.

For one complaint on one machine, we count which catalogue part fixed the same complaint
on the same kind of machine in the past, keep only the machine's brand (or universal parts),
then look each part up in the technician's van and in the agency warehouse.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

import duckdb

REF_RE = re.compile(r"[A-Z]{4,5}-[A-Z]{3}-\d{3}")
TEST_FROM = "2026-09-01"  # jobs from this date are held out to measure the method
UNIVERSAL = "UNI"

# Longest first, so "lave vaisselle a capot" is removed before "lave vaisselle".
MACHINE_WORDS: dict[str, str] = {
    "machine a glacons": "Machine à glaçons",
    "machine a glacon": "Machine à glaçons",
    "machine a glace": "Machine à glaçons",
    "lave-vaisselle a capot": "Lave-vaisselle à capot",
    "lave vaisselle a capot": "Lave-vaisselle à capot",
    "lave-vaisselle": "Lave-vaisselle à capot",
    "lave vaisselle": "Lave-vaisselle à capot",
    "la plonge": "Lave-vaisselle à capot",
    "plonge": "Lave-vaisselle à capot",
    "vitrine refrigeree": "Vitrine réfrigérée",
    "vitrine patisserie": "Vitrine réfrigérée",
    "vitrine": "Vitrine réfrigérée",
    "armoire positive": "Armoire réfrigérée",
    "armoire negative": "Armoire réfrigérée",
    "armoire refrigeree": "Armoire réfrigérée",
    "armoire": "Armoire réfrigérée",
    "frigo": "Armoire réfrigérée",
    "four mixte": "Four mixte",
    "four": "Four mixte",
    "groupe sur le toit": "Groupe de condensation",
    "groupe de condensation": "Groupe de condensation",
    "groupe": "Groupe de condensation",
    "saladette": "Saladette / table réfrigérée",
    "table refrigeree": "Saladette / table réfrigérée",
    "table a pizza": "Saladette / table réfrigérée",
    "chambre froide positive": "Chambre froide positive",
    "chambre froide negative": "Chambre froide négative",
    "chambre froide": "Chambre froide positive",
    "chambre": "Chambre froide positive",
    "cellule de refroidissement": "Cellule de refroidissement",
    "cellule": "Cellule de refroidissement",
    "hotte": "Hotte d'extraction",
    "congelateur": "Armoire réfrigérée",
    "congel": "Armoire réfrigérée",
    "fourneau": "Fourneau / plaque",
    "plaque": "Fourneau / plaque",
    "piano": "Fourneau / plaque",
}
_WORDS = sorted(MACHINE_WORDS, key=len, reverse=True)
_STOP = {"le", "la", "les", "l", "de", "du", "des", "un", "une", "est", "a", "au", "on", "en", "et", "sur", "d", "ne", "n", "plus", "tres", "dans", "N"}

# (level, weight): how much each kind of evidence counts when ranking the kind of part.
_LEVELS = (("all", 0.02), ("m", 0.3), ("p", 2.0), ("pw", 5.0), ("pm", 8.0))


def _plain(text: Any) -> str:
    return unicodedata.normalize("NFD", str(text or "")).encode("ascii", "ignore").decode().lower()


def machine_word(text: Any) -> str:
    """The word the client used for the machine ("frigo", "plonge"), or ''."""
    s = _plain(text)
    for w in _WORDS:
        if w in s:
            return w
    return ""


def complaint_key(text: Any) -> str:
    """The complaint without the machine's name, numbers or accents: 'ne chauffe plus'."""
    s = _plain(text)
    for w in _WORDS:
        s = re.sub(r"(de |sur |a )?(la |le |l'|du |les |des )?\b" + re.escape(w) + r"\b", " ", s)
    s = re.sub(r"\d+", "N", s)
    return re.sub(r"[^a-zN]+", " ", s).strip()


def brand_code(brand: Any) -> str | None:
    """Catalogue brand code of a machine brand: 'Glacéo' -> 'GLA'."""
    b = re.sub(r"[^a-z]", "", _plain(brand))
    return b[:3].upper() if len(b) >= 3 else None


def _split_ref(ref: str) -> tuple[str, str]:
    bits = ref.split("-")
    return bits[0], bits[1]


class PartsModel:
    """Counts of the parts that fixed past breakdowns, by complaint, machine type and brand."""

    def __init__(self) -> None:
        self.fam: dict[tuple[str, ...], Counter[str]] = defaultdict(Counter)
        self.var: dict[str, dict[str, Counter[str]]] = defaultdict(lambda: defaultdict(Counter))
        self.brand_tot: Counter[str] = Counter()
        self.jobs = 0

    def add(self, key: str, machine_type: str, word: str, ref: str, n: int = 1) -> None:
        fam, brand = _split_ref(ref)
        for k in (("all",), ("m", machine_type), ("p", key), ("pw", key, word), ("pm", key, machine_type)):
            self.fam[k][fam] += n
        self.var[fam][brand][ref] += n
        self.brand_tot[brand] += n
        self.jobs += n

    def rank(self, key: str, machine_type: str, word: str, brand: str | None, limit: int = 12) -> list[tuple[str, float]]:
        """Most likely catalogue references, best first, with a 0-1 score."""
        scores: Counter[str] = Counter()
        for level, weight in _LEVELS:
            if level == "pm" and not machine_type:
                continue
            k = {"all": ("all",), "m": ("m", machine_type), "p": ("p", key), "pw": ("pw", key, word), "pm": ("pm", key, machine_type)}[level]
            seen = self.fam.get(k)
            if not seen:
                continue
            total = sum(seen.values())
            w = weight * min(1.0, total / 10)
            for fam, n in seen.items():
                scores[fam] += w * n / total
        z = sum(scores.values()) or 1.0
        branded_total = sum(v for b, v in self.brand_tot.items() if b != UNIVERSAL) or 1
        out: Counter[str] = Counter()
        for fam, s in scores.items():
            for b, refs in self.var.get(fam, {}).items():
                if b == UNIVERSAL:
                    bw = 1.0
                elif brand:
                    bw = 1.0 if b == brand else 0.0
                else:
                    bw = self.brand_tot[b] / branded_total
                if not bw:
                    continue
                t = sum(refs.values())
                for ref, n in refs.items():
                    out[ref] += s / z * bw * n / t
        return out.most_common(limit)


def _labelled_jobs(con: duckdb.DuckDBPyConnection) -> list[tuple[Any, ...]]:
    """Past breakdowns where the part is known: (date, complaint key, machine type, word, ref, raw text, machine brand code)."""
    rows = con.execute(
        """
        WITH link AS (
            SELECT operation_id, MIN(equipement_id) AS equipement_id
            FROM operation_equipment_link GROUP BY operation_id
        ), used AS (
            SELECT operation_id, MIN(part_ref) AS part_ref FROM node_parts_used GROUP BY operation_id
        )
        SELECT CAST(o.request_date AS VARCHAR), o.symptom_text, o.report_text, o.machine_text,
               e.equipment_type, e.brand, u.part_ref
        FROM node_operation o
        LEFT JOIN link l ON l.operation_id = o.operation_id
        LEFT JOIN node_equipment e ON e.equipement_id = COALESCE(o.equipement_id, l.equipement_id)
        LEFT JOIN used u ON u.operation_id = o.operation_id
        WHERE o.op_type = 'depannage' AND o.result <> 'planned' AND o.symptom_text IS NOT NULL
        """
    ).fetchall()
    out = []
    for date, symptom, report, machine_text, mtype, mbrand, used in rows:
        refs = set(REF_RE.findall(report or ""))
        if used:
            refs.add(used)
        if not refs:
            continue
        ref = sorted(refs)[0]
        word = machine_word(symptom) or machine_word(machine_text)
        out.append((date or "", complaint_key(symptom), mtype or "", word, ref, symptom, brand_code(mbrand)))
    return out


def _kit_refs(con: duckdb.DuckDBPyConnection, kit_doc: Path | None) -> set[str]:
    """The 2019 standard van kit: from the company document, else parts carried by 9 vans in 10."""
    if kit_doc is not None and kit_doc.exists():
        refs = set(REF_RE.findall(kit_doc.read_text(encoding="utf-8")))
        if refs:
            return refs
    rows = con.execute(
        """
        SELECT part_ref FROM node_van_stock WHERE qty_target > 0 GROUP BY part_ref
        HAVING COUNT(DISTINCT employee_id) >= 0.9 * (SELECT COUNT(DISTINCT employee_id) FROM node_van_stock)
        """
    ).fetchall()
    return {r[0] for r in rows}


def build_parts_brief_tables(con: duckdb.DuckDBPyConnection, kit_doc: Path | None = None) -> dict[str, Any]:
    """Create the counting tables and measure the method on held-out jobs. Called by the ontology build."""
    jobs = _labelled_jobs(con)
    kit = _kit_refs(con, kit_doc)

    # 1. Honest test: learn before TEST_FROM, check on the jobs after it.
    train = PartsModel()
    for date, key, mtype, word, ref, _, _ in jobs:
        if date < TEST_FROM:
            train.add(key, mtype, word, ref)
    test = [j for j in jobs if j[0] >= TEST_FROM]
    hits = Counter()
    for _, key, mtype, word, ref, _, mbrand in test:
        fam, _ = _split_ref(ref)
        ranked = [r for r, _ in train.rank(key, mtype, word, mbrand, limit=40)]
        fams = list(dict.fromkeys(_split_ref(r)[0] for r in ranked))
        extras = [r for r in ranked if r not in kit][:5]
        hits["exact_top1"] += ref in ranked[:1]
        hits["exact_top3"] += ref in ranked[:3]
        hits["exact_top5"] += ref in ranked[:5]
        hits["family_top3"] += fam in fams[:3]
        hits["kit_2019"] += ref in kit
        hits["kit_2019_plus_5"] += ref in kit or ref in extras
    n_test = len(test)
    con.execute("CREATE OR REPLACE TABLE part_brief_backtest (metric VARCHAR, hits INTEGER, n_jobs INTEGER, pct DOUBLE, test_from VARCHAR)")
    for metric in ("exact_top1", "exact_top3", "exact_top5", "family_top3", "kit_2019", "kit_2019_plus_5"):
        pct = round(100.0 * hits[metric] / n_test, 1) if n_test else 0.0
        con.execute("INSERT INTO part_brief_backtest VALUES (?, ?, ?, ?, ?)", [metric, int(hits[metric]), n_test, pct, TEST_FROM])

    # 2. Live tables: learn from every past job.
    full = PartsModel()
    examples: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for _, key, mtype, word, ref, raw, _ in jobs:
        full.add(key, mtype, word, ref)
        examples[(key, mtype)][raw] += 1
    con.execute("CREATE OR REPLACE TABLE part_stat_family (level VARCHAR, k1 VARCHAR, k2 VARCHAR, family VARCHAR, n INTEGER)")
    fam_rows = [(k[0], k[1] if len(k) > 1 else "", k[2] if len(k) > 2 else "", fam, n) for k, c in full.fam.items() for fam, n in c.items()]
    if fam_rows:
        con.executemany("INSERT INTO part_stat_family VALUES (?, ?, ?, ?, ?)", fam_rows)
    con.execute("CREATE OR REPLACE TABLE part_stat_variant (family VARCHAR, brand_code VARCHAR, part_ref VARCHAR, n INTEGER)")
    var_rows = [(fam, b, ref, n) for fam, brands in full.var.items() for b, refs in brands.items() for ref, n in refs.items()]
    if var_rows:
        con.executemany("INSERT INTO part_stat_variant VALUES (?, ?, ?, ?)", var_rows)
    con.execute("CREATE OR REPLACE TABLE part_complaint (complaint_key VARCHAR, machine_type VARCHAR, n_jobs INTEGER, example_text VARCHAR)")
    ex_rows = [(key, mtype, sum(c.values()), c.most_common(1)[0][0]) for (key, mtype), c in examples.items()]
    if ex_rows:
        con.executemany("INSERT INTO part_complaint VALUES (?, ?, ?, ?)", ex_rows)
    con.execute("CREATE OR REPLACE TABLE part_kit_2019 (part_ref VARCHAR)")
    if kit:
        con.executemany("INSERT INTO part_kit_2019 VALUES (?)", [(r,) for r in sorted(kit)])
    return {"labelled_jobs": len(jobs), "test_jobs": n_test, "kit_refs": len(kit)}


@lru_cache(maxsize=4)
def _load(db_path: str, mtime: float) -> tuple[PartsModel, dict[str, int], set[str]]:
    con = duckdb.connect(db_path, read_only=True)
    try:
        model = PartsModel()
        for level, k1, k2, fam, n in con.execute("SELECT level, k1, k2, family, n FROM part_stat_family").fetchall():
            key = (level,) if level == "all" else (level, k1) if level in ("m", "p") else (level, k1, k2)
            model.fam[key][fam] += n
        for fam, b, ref, n in con.execute("SELECT family, brand_code, part_ref, n FROM part_stat_variant").fetchall():
            model.var[fam][b][ref] += n
            model.brand_tot[b] += n
            model.jobs += n
        known: Counter[str] = Counter()
        for key, n in con.execute("SELECT complaint_key, SUM(n_jobs) FROM part_complaint GROUP BY 1").fetchall():
            known[key] = int(n)
        kit = {r[0] for r in con.execute("SELECT part_ref FROM part_kit_2019").fetchall()}
    finally:
        con.close()
    return model, dict(known), kit


def load_model(db_path: Path) -> tuple[PartsModel, dict[str, int], set[str]]:
    return _load(str(db_path), db_path.stat().st_mtime)


def match_complaint(text: str, known: dict[str, int]) -> dict[str, Any]:
    """Match free words to a complaint already seen. Keyword overlap only: it cannot invent one."""
    key = complaint_key(text)
    if not key:
        return {"key": "", "method": "none", "score": 0.0}
    if key in known:
        return {"key": key, "method": "exact", "score": 1.0}
    words = {w for w in key.split() if w not in _STOP}
    best, best_score = "", 0.0
    for cand, n in known.items():
        if n < 20:
            continue
        cw = {w for w in cand.split() if w not in _STOP}
        if not cw or not words:
            continue
        score = len(words & cw) / len(words | cw)
        if score > best_score or (score == best_score and score > 0 and n > known.get(best, 0)):
            best, best_score = cand, score
    if best_score >= 0.34:
        return {"key": best, "method": "close", "score": round(best_score, 2)}
    return {"key": "", "method": "none", "score": round(best_score, 2)}


# ---------------------------------------------------------------------------
# The job brief itself
# ---------------------------------------------------------------------------

_RESULT_FR = {
    "resolved": "résolu",
    "part_to_order": "pièce à commander",
    "unresolved": "non résolu",
    "quote_required": "devis à faire",
    "unknown": "non renseigné",
}


def _dicts(con: duckdb.DuckDBPyConnection, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
    cur = con.execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


def _iso(row: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()}


def _find_client(con: duckdb.DuckDBPyConnection, query: str) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        return []
    cols = "client_ref, branch, name, address, postal_code, city, contact_name, phone"
    rows = _dicts(con, f"SELECT {cols} FROM node_client WHERE UPPER(client_ref) = UPPER(?)", [q])
    if rows:
        return rows
    return _dicts(con, f"SELECT {cols} FROM node_client WHERE name ILIKE ? ORDER BY name LIMIT 5", [f"%{q}%"])


def _candidate_machines(con: duckdb.DuckDBPyConnection, client_ref: str, machine_text: str) -> list[dict[str, Any]]:
    machines = _dicts(
        con,
        """
        SELECT equipement_id, client_ref, branch, equipment_type, brand, model, commissioned_date,
               sold_by_brevane, refrigerant, contrat_id, location
        FROM node_equipment WHERE client_ref = ? ORDER BY equipement_id
        """,
        [client_ref],
    )
    text = _plain(machine_text)
    if not text.strip():
        return machines
    wanted = MACHINE_WORDS.get(machine_word(text), "")
    hits = [
        m
        for m in machines
        if m["equipment_type"] == wanted or _plain(m["equipment_type"]).split(" ")[0] in text
    ]
    return hits


def _history(con: duckdb.DuckDBPyConnection, equipment_id: str, limit: int = 3) -> list[dict[str, Any]]:
    rows = _dicts(
        con,
        """
        SELECT o.operation_id, o.request_date, o.op_type, o.result, o.report_text
        FROM node_operation o
        LEFT JOIN (SELECT operation_id, MIN(equipement_id) AS equipement_id
                   FROM operation_equipment_link GROUP BY operation_id) l ON l.operation_id = o.operation_id
        WHERE COALESCE(o.equipement_id, l.equipement_id) = ? AND o.result <> 'planned'
        ORDER BY o.request_date DESC NULLS LAST LIMIT ?
        """,
        [equipment_id, limit],
    )
    for r in rows:
        r["result_fr"] = _RESULT_FR.get(r["result"], r["result"])
    return [_iso(r) for r in rows]


def _contract(con: duckdb.DuckDBPyConnection, contrat_id: str | None) -> dict[str, Any] | None:
    if not contrat_id:
        return None
    rows = _dicts(con, "SELECT contrat_id, tier, status, end_date FROM node_contract WHERE contrat_id = ?", [contrat_id])
    return _iso(rows[0]) if rows else None


def _parts_for(
    con: duckdb.DuckDBPyConnection,
    model: PartsModel,
    kit: set[str],
    key: str,
    machine_type: str,
    word: str,
    brand: str | None,
    branch: str,
    van: dict[str, int] | None,
    n_parts: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    ranked = model.rank(key, machine_type, word, brand_code(brand), limit=14)
    if not ranked:
        return [], []
    refs = [r for r, _ in ranked]
    marks = ",".join("?" for _ in refs)
    cat = {r["part_ref"]: r for r in _dicts(con, f"SELECT part_ref, label, stock_idf, stock_lyon FROM node_part WHERE part_ref IN ({marks})", refs)}
    paris = branch == "Gennevilliers"
    to_take: list[dict[str, Any]] = []
    in_van: list[dict[str, Any]] = []
    for pos, (ref, score) in enumerate(ranked):
        c = cat.get(ref, {})
        own = int((c.get("stock_idf") if paris else c.get("stock_lyon")) or 0)
        other = int((c.get("stock_lyon") if paris else c.get("stock_idf")) or 0)
        van_qty = (van.get(ref, 0) if van is not None else None)
        carried = (van_qty or 0) > 0 if van is not None else ref in kit
        if carried:
            where, action = "van", ("Déjà dans le camion" if van is not None else "Dans le kit standard 2019")
        elif own > 0:
            where, action = "own_warehouse", f"À prendre au magasin ({own} en stock)"
        elif other > 0:
            where, action = "other_warehouse", f"Disponible à l'autre agence ({other} en stock)"
        else:
            where, action = "none", "Pas en stock : à commander si le diagnostic le confirme"
        item = {
            "part_ref": ref,
            "label": c.get("label") or ref,
            "likelihood_pct": round(100 * score, 1),
            "van_qty": van_qty,
            "own_warehouse_qty": own,
            "other_warehouse_qty": other,
            "where": where,
            "action_fr": action,
        }
        if carried:
            if pos < 8:
                in_van.append(item)
        elif len(to_take) < n_parts:
            to_take.append(item)
    return to_take, in_van


def job_parts_brief(
    db_path: Path,
    complaint: str = "",
    equipment_id: str | None = None,
    client: str | None = None,
    machine_text: str | None = None,
    technician: str | None = None,
    planned_id: str | None = None,
    n_parts: int = 5,
) -> dict[str, Any]:
    """One brief for one breakdown: machine, contract, history and the parts to take.

    The machine is never asked from the client: it comes from the planned job, the machine
    number, or the client's own machine list. If several brands are possible, the brief lists
    each case and is flagged for the planner to confirm.
    """
    model, known, kit = load_model(db_path)
    n_parts = max(1, min(int(n_parts), 8))
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        job: dict[str, Any] | None = None
        if planned_id:
            rows = _dicts(
                con,
                """
                SELECT operation_id, branch, client_ref, equipement_id, technician_ref, op_type, priority,
                       status, request_date AS planned_date, report_text AS dispatch_note
                FROM node_operation WHERE operation_id = ? AND result = 'planned'
                """,
                [planned_id.strip()],
            )
            if not rows:
                return {"status": "job_not_found", "message_fr": f"Intervention planifiée introuvable : {planned_id}"}
            job = _iso(rows[0])
            equipment_id = equipment_id or job["equipement_id"]
            technician = technician or job["technician_ref"]
            client = client or job["client_ref"]

        machines: list[dict[str, Any]] = []
        if equipment_id:
            machines = _dicts(
                con,
                """
                SELECT equipement_id, client_ref, branch, equipment_type, brand, model, commissioned_date,
                       sold_by_brevane, refrigerant, contrat_id, location
                FROM node_equipment WHERE UPPER(equipement_id) = UPPER(?)
                """,
                [equipment_id.strip()],
            )
            if not machines:
                return {"status": "machine_not_found", "message_fr": f"Machine introuvable : {equipment_id}"}
            client = machines[0]["client_ref"]

        clients = _find_client(con, client or "")
        if not clients:
            return {"status": "client_not_found", "message_fr": "Client introuvable. Donnez son code ou son nom."}
        if len(clients) > 1:
            return {
                "status": "several_clients",
                "message_fr": "Plusieurs clients portent ce nom. Le planificateur choisit le bon.",
                "needs_planner_confirmation": True,
                "candidates": clients,
            }
        client_row = clients[0]

        reason = ""
        if not machines:
            machines = _candidate_machines(con, client_row["client_ref"], machine_text or machine_word(complaint))
            if not machines:
                return {
                    "status": "machine_not_found",
                    "message_fr": "Aucune machine de ce type chez ce client. Le planificateur vérifie le parc.",
                    "needs_planner_confirmation": True,
                    "client": client_row,
                }

        tech_row: dict[str, Any] | None = None
        van: dict[str, int] | None = None
        if technician:
            rows = _dicts(
                con,
                "SELECT employee_id, full_name, initials, branch, role FROM node_employee WHERE UPPER(employee_id) = UPPER(?)",
                [technician.strip()],
            )
            tech_row = rows[0] if rows else {"employee_id": technician.strip()}
            stock = con.execute(
                "SELECT part_ref, qty_on_hand FROM node_van_stock WHERE UPPER(employee_id) = UPPER(?)", [technician.strip()]
            ).fetchall()
            if stock:
                van = {ref: int(q or 0) for ref, q in stock}
            tech_row["van_stock_known"] = van is not None

        matched = match_complaint(complaint, known)
        word = machine_word(complaint) or machine_word(machine_text)

        groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for m in machines:
            groups[(m["equipment_type"] or "", m["brand"] or "")].append(m)
        needs_confirmation = len(groups) > 1
        if needs_confirmation:
            reason = f"{len(machines)} machines possibles chez ce client, de marques ou de types différents."
        elif len(machines) > 1:
            reason = f"{len(machines)} machines identiques chez ce client : même liste de pièces pour toutes."

        options = []
        for (mtype, brand), ms in list(groups.items())[:4]:
            first = ms[0]
            to_take, in_van = _parts_for(
                con, model, kit, matched["key"], mtype, word, brand, first["branch"] or client_row["branch"], van, n_parts
            )
            options.append(
                {
                    "machine": _iso(first),
                    "same_kind_machine_ids": [m["equipement_id"] for m in ms],
                    "contract": _contract(con, first.get("contrat_id")),
                    "history": _history(con, first["equipement_id"]),
                    "parts_to_take": to_take,
                    "already_in_van": in_van,
                }
            )

        test = {r["metric"]: r for r in _dicts(con, "SELECT metric, hits, n_jobs, pct, test_from FROM part_brief_backtest")}
        example = con.execute(
            "SELECT example_text FROM part_complaint WHERE complaint_key = ? ORDER BY n_jobs DESC LIMIT 1", [matched["key"]]
        ).fetchone()
    finally:
        con.close()

    return {
        "status": "ok",
        "needs_planner_confirmation": needs_confirmation,
        "confirmation_reason_fr": reason,
        "job": job,
        "client": client_row,
        "technician": tech_row,
        "complaint": {
            "text": complaint,
            "matched_key": matched["key"],
            "match_method": matched["method"],
            "match_score": matched["score"],
            "seen_before_as": example[0] if example else None,
            "past_jobs_with_this_complaint": known.get(matched["key"], 0),
        },
        "options": options,
        "method_test": test,
        "how_fr": "Pièces choisies par comptage des dépannages passés (même plainte, même type de machine, même marque). Aucune IA ne choisit la pièce.",
        "sources": ["node_operation", "node_parts_used", "node_equipment", "node_van_stock", "node_part", "node_contract"],
    }


def planned_breakdowns(db_path: Path, limit: int = 60) -> list[dict[str, Any]]:
    """Breakdowns already on the planning, to pick one and prepare its brief."""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        rows = _dicts(
            con,
            """
            SELECT o.operation_id, o.request_date AS planned_date, o.branch, o.priority, o.status,
                   o.technician_ref, emp.full_name AS technician_name, o.client_ref, c.name AS client_name,
                   o.equipement_id, e.equipment_type, e.brand, e.model
            FROM node_operation o
            LEFT JOIN node_client c ON c.client_ref = o.client_ref
            LEFT JOIN node_equipment e ON e.equipement_id = o.equipement_id
            LEFT JOIN node_employee emp ON emp.employee_id = o.technician_ref
            WHERE o.result = 'planned' AND o.op_type = 'depannage'
            ORDER BY o.request_date, o.operation_id LIMIT ?
            """,
            [int(limit)],
        )
    finally:
        con.close()
    return [_iso(r) for r in rows]


def common_complaints(db_path: Path, machine_type: str, limit: int = 6) -> list[dict[str, Any]]:
    """The complaints most often heard for one kind of machine, in the clients' own words."""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return _dicts(
            con,
            "SELECT complaint_key, example_text, n_jobs FROM part_complaint WHERE machine_type = ? ORDER BY n_jobs DESC LIMIT ?",
            [machine_type, int(limit)],
        )
    finally:
        con.close()
