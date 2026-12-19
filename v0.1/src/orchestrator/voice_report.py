"""Voice job report: a technician's spoken French becomes three things.

1. the job report            (who, which machine, what was wrong, what was done)
2. the inputs of the invoice (client, minutes on site, parts) for the price rule
3. a quote request           (when the technician says something must be replaced)

Everything in this file is plain code, no AI. The AI may propose fields, but every
key fact (client, machine, part, minutes) is looked up in the company data here.
Nothing is guessed: what cannot be found is marked "à confirmer".
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from datetime import date
from typing import Any

from pydantic import BaseModel, Field
from src.ontology.orm import BrevaneOntologyORM


class JobReportFields(BaseModel):
    """What is read from the technician's words (by the AI, or by code as fallback)."""

    who: str = "à vérifier"
    machine: str = "à vérifier"
    fault: str = "à vérifier"
    work_done: str = ""
    availability_or_result: str = "à vérifier"
    part_ref: str = ""
    part_refs: list[str] = Field(default_factory=list)
    minutes: int = 0
    urgency: str = "P2"
    follow_up: str = ""
    quote_needed: bool = False


JOB_REPORT_PROMPT_SUFFIX = (
    "\n[CHAMPS DU COMPTE-RENDU VOCAL]\n"
    "who = nom du client tel que dit ; machine = type et marque ; fault = panne constatée ; "
    "work_done = travail effectué ; part_refs = toutes les références de pièces dites (liste) ; "
    "minutes = durée sur place en minutes (0 si non dite) ; availability_or_result = resolu / non_resolu ; "
    "follow_up = phrase du technicien sur la suite à donner (vide sinon) ; "
    "quote_needed = true seulement si le technicien demande un devis ou annonce un remplacement à prévoir.\n"
    "N'invente rien : laisse vide ce qui n'est pas dit.\n"
)


# --------------------------------------------------------------------------- #
# Text normalisation (speech-to-text writes numbers and accents in many ways)
# --------------------------------------------------------------------------- #

_UNITS = [
    "zero", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix",
    "onze", "douze", "treize", "quatorze", "quinze", "seize", "dix sept", "dix huit", "dix neuf",
]  # fmt: skip
_TENS = {20: "vingt", 30: "trente", 40: "quarante", 50: "cinquante", 60: "soixante"}


def _fr_number(n: int) -> list[str]:
    """French spellings of n (0-199), accents and hyphens already removed."""
    if n < 20:
        return [_UNITS[n]]
    if n < 70:
        ten, unit = n // 10 * 10, n % 10
        if unit == 0:
            return [_TENS[ten]]
        if unit == 1:
            return [f"{_TENS[ten]} et un", f"{_TENS[ten]} et une", f"{_TENS[ten]} un"]
        return [f"{_TENS[ten]} {_UNITS[unit]}"]
    if n < 80:
        rest = n - 60
        return ["soixante et onze", "soixante onze"] if rest == 11 else [f"soixante {_UNITS[rest]}"]
    if n < 100:
        rest = n - 80
        return ["quatre vingts", "quatre vingt"] if rest == 0 else [f"quatre vingt {_UNITS[rest]}"]
    if n == 100:
        return ["cent"]
    return [f"cent {w}" for w in _fr_number(n - 100)]


_WORD_TO_NUM: dict[str, str] = {"une": "1"}
for _n in range(1, 200):
    for _w in _fr_number(_n):
        _WORD_TO_NUM.setdefault(_w, str(_n))
_NUMBER_RE = re.compile(r"\b(" + "|".join(re.escape(w) for w in sorted(_WORD_TO_NUM, key=len, reverse=True)) + r")\b")


def normalize(text: str, keep_periods: bool = True) -> str:
    """lowercase, no accents, number words as digits, sentence ends kept as ' . '."""
    t = unicodedata.normalize("NFD", (text or "").lower().replace("œ", "oe"))
    t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
    t = re.sub(r"(\d)\s*h\s*(\d)", r"\1 h \2", t)  # 1h15 -> 1 h 15
    t = re.sub(r"(\d)\s*h\b", r"\1 h", t)
    t = re.sub(r"(?<=\d)[.,](?=\d)", " ", t)  # 15,39 stays one clause
    t = re.sub(r"[.,;:!?\n]+", " . ", t)  # clause ends: number words must not merge across them
    t = re.sub(r"[^a-z0-9.]+", " ", t)
    t = _NUMBER_RE.sub(lambda m: _WORD_TO_NUM[m.group(1)], t)
    if not keep_periods:
        t = t.replace(".", " ")
    return re.sub(r"\s+", " ", t).strip()


_HOURS_RE = re.compile(
    r"(?<!\ba )(?<!vers )(?<!depuis )(?<!jusqu a )(?<!avant )(?<!apres )(?<!entre )(?<!bout de )(?<!bout d )"
    r"\b(\d{1,2}) (?:heures?|h)\b(?!(?: \d{1,2})? (?:a|et) \d{1,2} (?:h|heures?)\b)(?! du )"
    r"(?: et)?(?: (quart|demie?|\d{1,2})\b(?! (?:degres|pieces?|kg|bar|h|heures?|minutes? (?:apres|plus tard))\b))?"
)
# "de 9 h 30 à 11 h", "entre 8 h et 10 h": a time slot, never read as a duration
_SLOT_RE = re.compile(r"\b(?:entre|de) \d{1,2} (?:h|heures?)(?: \d{1,2})? (?:a|et) \d{1,2} (?:h|heures?)(?: \d{1,2})?\b")
# "1,5 heure" -> 90 minutes (otherwise the comma would leave "5 heure")
_DECIMAL_HOURS_RE = re.compile(r"(\d+)[.,](\d{1,2})\s*(?:heures?|h)\b", re.IGNORECASE)
_MINUTES_RE = re.compile(
    r"(?<!bout de )(?<!depuis )(?<!toutes les )(?<!tous les )(?<!apres )(?<!pendant )\b(\d{1,3}) (?:minutes?|min|mn)\b"
)
_FIXED_SPANS = ((r"\b3 quarts d heure\b", 45), (r"\bdemi heure\b", 30), (r"\bquart d heure\b", 15))


def _minutes_in(norm: str, pick_last: bool = False) -> int | None:
    """Every duration written in this piece of text; the first one (or the last) is returned."""
    found: list[tuple[int, int]] = []
    hour_spans: list[tuple[int, int]] = []
    for m in _HOURS_RE.finditer(norm):
        if int(m.group(1)) > 12:
            continue
        extra = {"quart": 15, "demi": 30, "demie": 30}.get(m.group(2) or "")
        if extra is None:
            extra = int(m.group(2)) if (m.group(2) or "").isdigit() and int(m.group(2)) < 60 else 0
        found.append((m.start(), int(m.group(1)) * 60 + extra))
        hour_spans.append(m.span())
    for pattern, value in _FIXED_SPANS:
        found.extend((m.start(), value) for m in re.finditer(pattern, norm))
    for m in _MINUTES_RE.finditer(norm):
        if not any(a <= m.start() < b for a, b in hour_spans):  # the "15" of "1 heure 15 minutes"
            found.append((m.start(), int(m.group(1))))
    found = sorted(f for f in found if 5 <= f[1] <= 600)
    if not found:
        return None
    return found[-1][1] if pick_last else found[0][1]


def parse_minutes(text: str) -> int | None:
    """Minutes on site as said by the technician, or None. Never a guess."""
    text = _DECIMAL_HOURS_RE.sub(lambda m: f"{round(float(m.group(1) + '.' + m.group(2)) * 60)} minutes", text or "")
    norm = _SLOT_RE.sub(" ", normalize(text))
    # Each keyword only looks inside its own clause: " . " marks a clause end.
    for m in re.finditer(r"\b(?:duree|dure|temps passe)\b(.{0,40})", norm):
        value = _minutes_in(m.group(1).lstrip(" .").split(" . ", 1)[0])
        if value is not None:
            return value
    for m in re.finditer(r"(.{0,40})\bsur place\b(.{0,40})", norm):
        before = m.group(1).rsplit(" . ", 1)[-1].replace("apres ", "")
        after = m.group(2).split(" . ", 1)[0]
        value = _minutes_in(before, pick_last=True) or _minutes_in(after)
        if value is not None:
            return value
    return _minutes_in(norm)


# --------------------------------------------------------------------------- #
# Sentence sorting (what was wrong / what was done / what comes next)
# --------------------------------------------------------------------------- #

_FOLLOW_RE = re.compile(
    r"\bdevis\b|\bprevoir\b|fin de vie|vetuste|\ba remplacer\b|\ba changer\b|conseill|recommand|\ba envisager\b|\ba surveiller\b"
    r"|\ba revoir\b"
)
# "pas de devis", "aucun devis à prévoir", "rien à prévoir": the technician says no follow-up is needed.
_NO_FOLLOW_RE = re.compile(
    r"\b(?:pas|aucun) (?:besoin )?(?:de |d )?(?:1 )?(?:nouveau )?devis\b|rien a prevoir|rien a signaler|aucune suite"
)
_QUOTE_RE = re.compile(
    r"\bdevis\b|fin de vie|vetuste|\ba remplacer\b|\ba changer\b|remplacement a prevoir|prevoir (?:1 |le |son |leur )?remplacement"
)
_RESULT_RE = re.compile(r"resolu|\brepare\b|remis en service|refonctionne|retabli|\bduree\b|en attente de piece")
_UNRESOLVED_RE = re.compile(
    r"(?:non|pas)(?: encore| ete)? (?:resolu|repare|retabli|remis en service)|pas pu (?:reparer|resoudre|depanner)"
    r"|en attente de piece|piece (?:a commander|en commande|commandee)|reste en panne|toujours en panne"
    r"|\ba commander\b|\ben commande\b"
)
_RESOLVED_RE = re.compile(
    r"resolu|\brepare\b|remis en service|refonctionne|retabli|fonctionne de nouveau|\bessais? ok\b|\btests? ok\b|\bt ok\b"
)
_WORK_RE = re.compile(
    r"remplac|\bchange\b|\bchangee?s?\b|nettoy|degivr|recharg|regl|\btest|controle|remis|repar|resserr|purg|\bpose\b|recoll|debouch"
)
_SEEN_RE = re.compile(r"constat|trouv|relev|observ|remarqu")  # "j'ai constaté une fuite" is a fault, not work
# A part named as missing or to order was not fitted today: it must never be billed.
_NOT_FITTED_RE = re.compile(
    r"\ba commander\b|\ben commande\b|pas la piece|pas dans l|pas en stock|pas sur moi|non dispo|indisponible|manquant"
    r"|\bbesoin\b|rupture|\ba prevoir\b|\ba remplacer\b|\ba changer\b|\ba poser\b|\bil faut\b|\bil faudra\b"
)
_FIT_WORD_RE = re.compile(r"remplac|\bchange|\bposee?s?\b|\bmontee?s?\b|install|echang")
_DIAG_RE = re.compile(r"\bdiag")
_NO_STOCK_RE = re.compile(r"pas en stock|pas dans l|non dispo|indisponible|rupture|\ba commander\b|\ben commande\b|\bcder\b|\bcde\b")
_FITTED_RE = re.compile(r"\bremplacee?s?\b|\bchangee?s?\b")  # a part was fitted today ("à remplacer" is not)
_FAULT_RE = re.compile(
    r"panne|hors service|\bhs\b|defaut|fuite|ne fonctionn|ne tenait|ne tient|ne refroidi|ne descend|bruit|givre|alarme|bloque|casse"
    r"|disjonct|ne demarr|trop chaud|temperature trop"
)
_REPLACED_RE = re.compile(r"remplac|\bchange\b|\bchangee?s?\b|\bpose\b|\bmonte\b")

_MACHINE_WORDS: list[tuple[str, list[str]]] = [
    ("chambre froide negative", ["Chambre froide négative"]),
    ("chambre negative", ["Chambre froide négative"]),
    ("chambre froide positive", ["Chambre froide positive"]),
    ("chambre positive", ["Chambre froide positive"]),
    ("chambre froide", ["Chambre froide positive", "Chambre froide négative"]),
    ("armoire", ["Armoire réfrigérée"]),
    ("cellule", ["Cellule de refroidissement"]),
    ("vitrine", ["Vitrine réfrigérée"]),
    ("saladette", ["Saladette / table réfrigérée"]),
    ("table refrigeree", ["Saladette / table réfrigérée"]),
    ("machine a glacons", ["Machine à glaçons"]),
    ("lave vaisselle", ["Lave-vaisselle à capot"]),
    ("four", ["Four mixte"]),
    ("fourneau", ["Fourneau / plaque"]),
    ("hotte", ["Hotte d'extraction"]),
    ("groupe de condensation", ["Groupe de condensation"]),
    ("groupe froid", ["Groupe de condensation"]),
]

_MACHINE_NOUN = r"(?:armoire|vitrine|chambre|cellule|saladette|machine|equipement|meuble|groupe|four|hotte)"
# A whole machine to replace (not just one of its parts): "remplacement de l'armoire", "machine vétuste, à remplacer".
_REPLACE_MACHINE_RE = re.compile(
    rf"remplacement (?:de |d )?(?:l |la |le |du |1 |cette |cet )?{_MACHINE_NOUN}"
    # not "ventilateur de l'armoire en fin de vie": there the worn thing is a part of the machine
    rf"|remplacement complet|(?<!de l )(?<!de la )(?<!du )(?<!de cette )\b{_MACHINE_NOUN}\b.{{0,30}}(?:a remplacer|a changer|vetuste|fin de vie)"
)

def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<!\d)[.;:!?\n]+|[.;:!?\n]+(?!\d)", text or "")
    return [p.strip(" ,-–") for p in parts if len(p.strip(" ,-–")) > 2]


def _join(sentences: list[str]) -> str:
    return ". ".join(s[:1].upper() + s[1:] for s in sentences)


def _year(value: Any) -> int | None:
    if not isinstance(value, date):
        return None
    year = value.year
    if year < 100:  # two-digit years in the source file
        year += 2000 if year <= 26 else 1900
    return year


class JobReportReader:
    """Reads a technician's report text and checks it against the company data."""

    def __init__(self, orm: BrevaneOntologyORM) -> None:
        self.orm = orm
        self._clients: list[tuple[str, dict[str, Any]]] | None = None
        self._parts: list[tuple[str, dict[str, Any]]] | None = None
        self._brands: list[str] | None = None

    # -- data, loaded once ------------------------------------------------- #
    def _client_index(self) -> list[tuple[str, dict[str, Any]]]:
        if self._clients is None:
            rows = self.orm._query_dicts("SELECT client_ref, name, branch, city FROM node_client WHERE name IS NOT NULL")
            self._clients = [(normalize(r["name"], keep_periods=False), r) for r in rows]
        return self._clients

    def _part_index(self) -> list[tuple[str, dict[str, Any]]]:
        if self._parts is None:
            rows = self.orm._query_dicts("SELECT part_ref, label, sell_ht_eur, stock_idf, stock_lyon FROM node_part")
            self._parts = [(normalize(r["part_ref"], keep_periods=False), r) for r in rows]
        return self._parts

    def _brand_index(self) -> list[str]:
        if self._brands is None:
            rows = self.orm._query_dicts("SELECT DISTINCT brand FROM node_equipment WHERE brand IS NOT NULL")
            self._brands = [r["brand"] for r in rows]
        return self._brands

    # -- client ------------------------------------------------------------ #
    def resolve_client(self, text: str, agency: str = "ALL", explicit: str = "", ai_who: str = "") -> dict[str, Any]:
        """Find the client. Order: typed by the user > code in the text > name in the text > AI's reading."""
        explicit = (explicit or "").strip()
        if explicit:
            return {"client_ref": None, "query": explicit, "match": "saisi", "candidates": []}

        code = re.search(r"\b(CLI-\d{4,6}|411[A-Z]{2}\d{3,5})\b", (text or "").upper())
        if code:
            rows = self.orm._query_dicts("SELECT client_ref, name FROM node_client WHERE client_ref = ?", [code.group(1)])
            if rows:
                return {"client_ref": rows[0]["client_ref"], "name": rows[0]["name"], "match": "code", "candidates": []}

        branch = {"PARIS": "Gennevilliers", "LYON": "Vénissieux"}.get((agency or "ALL").upper())
        padded = f" {normalize(text, keep_periods=False)} "
        hits = [
            (norm, row)
            for norm, row in self._client_index()
            if len(norm) >= 6 and " " in norm and f" {norm} " in padded
        ]
        if hits:
            longest = max(len(n) for n, _ in hits)
            best = [row for n, row in hits if len(n) == longest]
            in_branch = [r for r in best if r["branch"] == branch] or best
            if len({r["client_ref"] for r in in_branch}) == 1:
                # Other clients whose name starts the same way ("Café des Amis" / "Café des Amis Bis 73"):
                # the match is kept, but the user is told to check.
                stem = next(n for n, r in hits if len(n) == longest) + " "
                similar = sum(1 for n, _ in self._client_index() if n.startswith(stem))
                return {
                    "client_ref": in_branch[0]["client_ref"],
                    "name": in_branch[0]["name"],
                    # "Chez Marcel", "La Mamma": two short words with no number can be ordinary speech.
                    "match": "nom" if (any(ch.isdigit() for ch in stem) or len(stem.split()) > 2 or len(stem) > 12) else "proche",
                    "similar_count": similar,
                    "also_named": sorted({r["name"] for n, r in hits if n not in stem and r["client_ref"] != in_branch[0]["client_ref"]})[:2],
                    "candidates": [],
                }
            return {"client_ref": None, "match": "plusieurs", "candidates": [f"{r['name']} ({r['client_ref']})" for r in in_branch[:3]]}

        # Nothing exact: offer close names, never choose silently between several.
        who = normalize(ai_who, keep_periods=False) if ai_who and ai_who != "à vérifier" else ""
        text_tokens = set(padded.split())
        close: list[tuple[float, dict[str, Any]]] = []
        for norm, row in self._client_index():
            words = [w for w in norm.split() if not w.isdigit() and len(w) >= 3]
            if len(words) >= 2 and all(w in text_tokens for w in words):
                close.append((0.9, row))
            elif who and difflib.SequenceMatcher(None, who, norm).ratio() >= 0.88:
                close.append((0.88, row))
        if branch:
            close = [c for c in close if c[1]["branch"] == branch] or close
        if len(close) == 1:
            row = close[0][1]
            return {"client_ref": row["client_ref"], "name": row["name"], "match": "proche", "candidates": [f"{row['name']} ({row['client_ref']})"]}
        return {
            "client_ref": None,
            "match": "plusieurs" if close else "aucun",
            "candidates": [f"{r['name']} ({r['client_ref']})" for _, r in close[:3]],
        }

    # -- parts ------------------------------------------------------------- #
    def find_parts(self, text: str, extra_refs: list[str] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
        """Parts named in the text that exist in the catalogue, and references that do not."""
        padded = f" {normalize(text, keep_periods=False)} "
        index = self._part_index()
        found: dict[str, dict[str, Any]] = {r["part_ref"]: r for norm, r in index if f" {norm} " in padded}
        for ref in self._needed_refs(text, found):  # named as missing or to order: not fitted, not billed
            found.pop(ref, None)
        unknown: list[str] = []
        by_ref = {r["part_ref"].upper(): r for _, r in index}
        by_norm = {norm: r for norm, r in index}
        for ref in extra_refs or []:
            ref = (ref or "").strip()
            if not ref:
                continue
            row = by_ref.get(ref.upper()) or by_norm.get(normalize(ref, keep_periods=False))
            if row:
                found.setdefault(row["part_ref"], row)
            elif ref not in unknown:
                unknown.append(ref)
        # Every catalogue reference has the shape LETTERS-LETTERS-DIGITS: one said in the report
        # that the catalogue does not know is reported, never dropped in silence.
        for said in re.findall(r"\b[A-Za-z]{2,}-[A-Za-z]{2,}-\d{2,}\b", text if isinstance(text, str) else ""):
            if said.upper() not in by_ref and said.upper() not in unknown:
                unknown.append(said.upper())
        return list(found.values()), unknown

    def _needed_refs(self, text: str, candidates: dict[str, dict[str, Any]]) -> list[str]:
        """References named as missing, to order or only diagnosed: not fitted today.

        Rule, clause by clause (checked on the 40,951 real job notes against the parts recorded as used):
        a clause that says the part is missing -> not fitted; a fitting word in the clause or the one
        before -> fitted; a diagnosis, or a stock problem in the next clause -> not fitted; otherwise fitted.
        """
        if not candidates or not isinstance(text, str):
            return []
        norms = {ref: normalize(ref, keep_periods=False) for ref in candidates}
        clauses = normalize(text).split(" . ")  # " . " ends every clause, commas included
        fitted: set[str] = set()
        needed: set[str] = set()
        for i, clause in enumerate(clauses):
            here = [ref for ref, n in norms.items() if f" {n} " in f" {clause} "]
            if not here:
                continue
            before = clauses[i - 1] if i else ""
            after = clauses[i + 1] if i + 1 < len(clauses) else ""
            if _NOT_FITTED_RE.search(clause):
                needed.update(here)
            elif _FIT_WORD_RE.search(clause) or _FIT_WORD_RE.search(before):
                fitted.update(here)
            elif _DIAG_RE.search(clause) or _NO_STOCK_RE.search(after):
                needed.update(here)
            else:
                fitted.update(here)
        return sorted(needed - fitted)

    def parts_not_fitted(self, text: str) -> list[dict[str, Any]]:
        """Catalogue parts the report names as missing or to order (never billed)."""
        padded = f" {normalize(text, keep_periods=False)} "
        named = {r["part_ref"]: r for norm, r in self._part_index() if f" {norm} " in padded}
        return [named[ref] for ref in self._needed_refs(text, named)]

    # -- machine ----------------------------------------------------------- #
    def find_machine(self, text: str, client_ref: str | None) -> dict[str, Any]:
        norm = f" {normalize(text, keep_periods=False)} "
        best: tuple[int, list[str]] | None = None
        for word, types in _MACHINE_WORDS:
            pos = norm.find(f" {word} ")
            if pos >= 0 and (best is None or pos < best[0]):
                best = (pos, types)
        if best is None:
            return {"label": "à confirmer", "types": []}
        types = best[1]
        brands = [b for b in self._brand_index() if f" {normalize(b, keep_periods=False)} " in norm]
        label = types[0] if len(types) == 1 else "Chambre froide"
        out: dict[str, Any] = {"label": f"{label} {brands[0]}" if brands else label, "types": types}
        if not client_ref:
            return out
        marks = ",".join("?" for _ in types)
        rows = self.orm._query_dicts(
            f"SELECT equipement_id, equipment_type, brand, model, commissioned_date, refrigerant, source_ref "
            f"FROM node_equipment WHERE client_ref = ? AND equipment_type IN ({marks})",
            [client_ref, *types],
        )
        if brands:
            rows = [r for r in rows if r["brand"] in brands] or rows
        elif len(rows) > 1:
            # Speech-to-text often mishears a brand ("Polari" for "Polarys"). Only among this client's own
            # machines of that type, and only in the few words after the machine word, accept a close word.
            nearby = norm[best[0] :].split()[:6]
            heard = {
                r["brand"]
                for r in rows
                for b in [normalize(r["brand"] or "", keep_periods=False)]
                if b
                and any(len(w) >= 5 and w[0] == b[0] and difflib.SequenceMatcher(None, w, b).ratio() >= 0.75 for w in nearby)
            }
            if len(heard) == 1:
                rows = [r for r in rows if r["brand"] in heard]
        out["candidates_count"] = len(rows)
        if len(rows) == 1:
            r = rows[0]
            year = _year(r["commissioned_date"])
            bits = [f"{r['equipment_type']} {r['brand'] or ''} {r['model'] or ''}".strip()]
            if year:
                bits.append(f"mise en service {year}")
            if r["refrigerant"]:
                bits.append(f"fluide {r['refrigerant']}")
            out.update(
                {
                    "label": " · ".join(bits),
                    "equipment_id": r["equipement_id"],
                    "equipment_type": r["equipment_type"],
                    "year": year,
                    "refrigerant": r["refrigerant"],
                    "source_ref": r["source_ref"],
                }
            )
        return out

    # -- first reading, with no database lookups beyond the catalogue ------- #
    def read(self, text: str) -> JobReportFields:
        """Code-only reading of the transcript. Used as is when the AI is off or fails."""
        fault: list[str] = []
        work: list[str] = []
        follow: list[str] = []
        resolved = unresolved = quote = False
        for sentence in _sentences(text):
            norm = normalize(sentence, keep_periods=False)
            if _UNRESOLVED_RE.search(norm):
                unresolved = True
            elif _RESOLVED_RE.search(norm):
                resolved = True
            if _FOLLOW_RE.search(norm) and not _NO_FOLLOW_RE.search(norm):
                follow.append(sentence)
                quote = quote or bool(_QUOTE_RE.search(norm))
            elif _RESULT_RE.search(norm) and not _WORK_RE.search(norm):
                continue
            elif _SEEN_RE.search(norm) and _FAULT_RE.search(norm):
                fault.append(sentence)
                if _WORK_RE.search(norm):  # "j'ai constaté que la sonde était HS et je l'ai remplacée"
                    work.append(sentence)
            elif _WORK_RE.search(norm) or (re.search(r"\bj ai\b", norm) and not _SEEN_RE.search(norm)):
                work.append(sentence)
            elif _FAULT_RE.search(norm):
                fault.append(sentence)
        parts, _ = self.find_parts(text)
        machine = self.find_machine(text, None)
        return JobReportFields(
            who="à vérifier",
            machine=machine["label"],
            fault=_join(fault) or "à vérifier",
            work_done=_join(work),
            availability_or_result="non_resolu" if unresolved else ("resolu" if resolved else "à confirmer"),
            part_ref=parts[0]["part_ref"] if parts else "",
            part_refs=[p["part_ref"] for p in parts],
            minutes=parse_minutes(text) or 0,
            urgency="P1" if re.search(r"\bP1\b|URGENT", (text or "").upper()) else "P2",
            follow_up=_join(follow),
            quote_needed=quote,
        )

    # -- final assembly, after the client lookup and the price rule --------- #
    def assemble(
        self,
        *,
        text: str,
        fields: dict[str, Any],
        facts: dict[str, Any],
        minutes: int,
        minutes_source: str,
        request_id: str,
        job_date: str,
    ) -> tuple[dict[str, Any], dict[str, Any] | None, list[str]]:
        """Build the report and, when asked for, the quote request. Returns (report, quote, checks)."""
        checks: list[str] = []
        c360 = facts.get("client_360") or {}
        client_ref = c360.get("client_ref")
        code_read = self.read(text)

        def pick(key: str) -> str:
            value = str(fields.get(key) or "").strip()
            return value if value and value != "à vérifier" else str(getattr(code_read, key) or "").strip()

        machine = self.find_machine(text, client_ref)
        if machine.get("candidates_count", 1) > 1:
            checks.append(f"MACHINE_TO_CONFIRM: {machine['candidates_count']} machines de ce type chez ce client")
        if machine.get("source_ref"):
            facts.setdefault("citations", []).append(machine["source_ref"])

        parts = [p for p in facts.get("parts_verified", []) if p.get("sell_ht_eur") is not None]
        work_done = pick("work_done")
        # A part fitted today ("remplacée", "changé") with no known reference; "à remplacer" is a follow-up.
        if not parts and _FITTED_RE.search(normalize(f"{work_done} {text}", keep_periods=False)):
            checks.append("PART_REF_MISSING: pièce remplacée sans référence reconnue — à préciser avant facturation")
        if minutes_source == "par défaut":
            checks.append("DURATION_DEFAULT_USED: durée non dite — 1 heure comptée par défaut, à confirmer")

        # Result: what the technician said (code reading) wins; the AI's wording is only read, never copied.
        result = code_read.availability_or_result
        ai_result = normalize(str(fields.get("availability_or_result") or ""), keep_periods=False)
        ai_unresolved = ai_result.startswith(("non resolu", "pas resolu", "piece a commander"))
        if result not in ("resolu", "non_resolu"):
            result = "resolu" if ai_result.startswith("resolu") else ("non_resolu" if ai_unresolved else result)
        elif result == "resolu" and ai_unresolved:
            result = ""  # the words say solved, the AI reads unsolved: shown as "À confirmer"
        # Follow-up: the technician's own sentences, never the AI's shorter wording. On staging the AI kept
        # "compresseur en fin de vie" and dropped "remplacement de l'armoire", which changed the quote type.
        follow_up = code_read.follow_up
        follow_up = _join([x for x in _sentences(follow_up) if not _NO_FOLLOW_RE.search(normalize(x, keep_periods=False))])
        report = {
            "client_name": c360.get("name") or "à confirmer",
            "client_ref": client_ref or "",
            "branch": c360.get("branch") or "",
            "job_date": job_date or "",
            "machine": machine["label"],
            "equipment_id": machine.get("equipment_id", ""),
            "fault": pick("fault") or "à confirmer",
            "work_done": work_done or "à confirmer",
            "parts": [{"part_ref": p["part_ref"], "label": (p.get("label") or "").strip(), "sell_ht_eur": p["sell_ht_eur"]} for p in parts],
            "duration_min": minutes,
            "duration_source": minutes_source,
            "result": {"resolu": "Panne résolue", "non_resolu": "Non résolu — à revoir"}.get(result, "À confirmer"),
            "follow_up": follow_up,
        }

        # A quote request needs the technician's own words behind it: the AI alone cannot create one.
        quote_needed = code_read.quote_needed
        if not quote_needed or not follow_up:
            return report, None, checks

        norm_follow = normalize(follow_up, keep_periods=False)
        kind = machine.get("equipment_type") or (machine["types"][0] if len(machine.get("types", [])) == 1 else "")
        object_label = "Réparation lourde"
        if _REPLACE_MACHINE_RE.search(norm_follow):
            wanted = f"Remplacement {kind[:1].lower() + kind[1:]}" if kind else "Remplacement équipement"
            known = self.orm._query_dicts("SELECT COUNT(*) AS n FROM node_quote WHERE object_label = ?", [wanted])
            object_label = wanted if known and known[0]["n"] else "Remplacement équipement"
        bench = self.orm._query_dicts(
            "SELECT COUNT(*) AS n, MEDIAN(amount_ht_eur) AS median_ht FROM node_quote WHERE object_label = ? AND status = 'accepte'",
            [object_label],
        )
        quote: dict[str, Any] = {
            "object_label": object_label,
            "reason": follow_up,
            "client_ref": client_ref or "",
            "client_name": c360.get("name") or "à confirmer",
            "machine": machine["label"],
            "equipment_id": machine.get("equipment_id", ""),
            "origin": "intervention",
            "for_role": "Assistante ADV Devis",
            "linked_request": request_id,
            "status": "a_chiffrer",
            "hold_reason": "",
            "past_accepted_count": int(bench[0]["n"]) if bench else 0,
            "past_accepted_median_ht_eur": round(float(bench[0]["median_ht"]), 2) if bench and bench[0]["median_ht"] else None,
        }
        unpaid = float(c360.get("unpaid_invoice_eur") or 0.0)
        if not client_ref:
            quote["status"] = "client_a_confirmer"
            quote["hold_reason"] = "Client à confirmer avant de transmettre la demande."
        elif unpaid > 0:
            quote["status"] = "retenue_impaye"
            quote["hold_reason"] = "Facture impayée : la demande est gardée, aucun devis n'est envoyé avant règlement."
            checks.append(f"QUOTE_REQUEST_HELD_UNPAID: client doit {unpaid:,.2f} € HT — demande de devis retenue")
        elif int(c360.get("open_quote_count") or 0) > 0:
            quote["status"] = "devis_deja_ouvert"
            quote["hold_reason"] = "Un devis est déjà ouvert pour ce client : à rapprocher avant d'en créer un autre."
            checks.append("QUOTE_ALREADY_OPEN: un devis est déjà en cours pour ce client")
        else:
            checks.append("QUOTE_REQUEST_READY: demande de devis prête pour l'ADV")
        return report, quote, checks
