from __future__ import annotations

import os

os.environ["VERTEX_MOCK_MODE"] = "true"
os.environ["PERSISTENCE_BACKEND"] = "sqlite"

import duckdb
from fastapi.testclient import TestClient
from src.app.api import ORM, app
from src.ontology.parts_brief import brand_code, complaint_key, job_parts_brief, load_model, match_complaint

client = TestClient(app)


def _one(sql: str, params: list | None = None):
    con = duckdb.connect(str(ORM.db_path), read_only=True)
    try:
        return con.execute(sql, params or []).fetchone()
    finally:
        con.close()


def test_job_table_keeps_complaint_and_report_text() -> None:
    n, with_symptom, with_report = _one(
        "SELECT COUNT(*), COUNT(symptom_text), COUNT(report_text) FROM node_operation WHERE op_type = 'depannage' AND result <> 'planned'"
    )
    assert n > 30000
    assert with_symptom == n
    assert with_report > 0.9 * n
    lyon_machine = _one("SELECT COUNT(machine_text) FROM node_operation WHERE branch = 'Vénissieux' AND result <> 'planned'")[0]
    assert lyon_machine > 12000


def test_complaint_key_and_brand_code() -> None:
    assert complaint_key("le lave vaisselle à capot ne chauffe plus") == "ne chauffe plus"
    assert complaint_key("La vitrine pâtisserie est à 12° depuis ce matin !!") == "est a N depuis ce matin"
    assert brand_code("Glacéo") == "GLA"
    assert brand_code(None) is None


def test_free_words_match_a_known_complaint_or_nothing() -> None:
    _, known, kit = load_model(ORM.db_path)
    assert len(kit) == 36
    assert match_complaint("glaçons creux / petits sur la machine à glaçons", known)["method"] == "exact"
    close = match_complaint("glaçons creux et petits depuis hier", known)
    assert close["method"] == "close" and close["key"] == "glacons creux petits"
    assert match_complaint("bonjour, merci de me rappeler", known)["method"] == "none"


def test_method_is_measured_on_held_out_jobs() -> None:
    rows = {r["metric"]: r for r in ORM._query_dicts("SELECT * FROM part_brief_backtest")}
    assert rows["kit_2019"]["n_jobs"] > 1000
    assert rows["family_top3"]["pct"] > 85
    assert rows["kit_2019_plus_5"]["pct"] > rows["kit_2019"]["pct"] + 30
    assert rows["exact_top3"]["pct"] > 55


def test_brief_for_a_planned_breakdown_only_lists_parts_of_the_machine_brand() -> None:
    planned = client.get("/ontology/job-brief/planned").json()
    assert len(planned) == 50
    job = next(p for p in planned if p["equipment_type"] == "Machine à glaçons")
    chips = client.get("/ontology/job-brief/complaints", params={"machine_type": job["equipment_type"]}).json()
    assert len(chips) >= 3
    brief = client.get(
        "/ontology/job-brief", params={"planned_id": job["operation_id"], "complaint": chips[0]["example_text"]}
    ).json()
    assert brief["status"] == "ok"
    assert brief["needs_planner_confirmation"] is False
    assert brief["technician"]["employee_id"] == job["technician_ref"]
    option = brief["options"][0]
    parts = option["parts_to_take"] + option["already_in_van"]
    assert 1 <= len(option["parts_to_take"]) <= 5
    code = brand_code(job["brand"])
    assert all(p["part_ref"].split("-")[1] in (code, "UNI") for p in parts)
    assert all(_one("SELECT COUNT(*) FROM node_part WHERE part_ref = ?", [p["part_ref"]])[0] == 1 for p in parts)
    assert all(p["where"] in ("van", "own_warehouse", "other_warehouse", "none") for p in parts)


def test_brand_is_never_asked_and_several_brands_go_to_the_planner() -> None:
    # A Lyon client with one dishwasher: the brand is read from the machine, nobody is asked.
    one = _one(
        """
        SELECT client_ref FROM node_equipment WHERE branch = 'Vénissieux' AND equipment_type = 'Lave-vaisselle à capot'
        GROUP BY client_ref HAVING COUNT(*) = 1 ORDER BY client_ref LIMIT 1
        """
    )[0]
    brief = job_parts_brief(ORM.db_path, complaint="la plonge ne chauffe plus", client=one, machine_text="la plonge")
    assert brief["status"] == "ok" and brief["needs_planner_confirmation"] is False
    assert len(brief["options"]) == 1 and brief["options"][0]["machine"]["brand"]

    # A client with the same kind of machine in two brands: one list per brand, flagged for the planner.
    several = _one(
        """
        SELECT client_ref FROM node_equipment WHERE equipment_type = 'Armoire réfrigérée'
        GROUP BY client_ref HAVING COUNT(DISTINCT brand) >= 2 ORDER BY client_ref LIMIT 1
        """
    )[0]
    brief = job_parts_brief(ORM.db_path, complaint="le frigo ne démarre plus", client=several, machine_text="le frigo")
    assert brief["status"] == "ok" and brief["needs_planner_confirmation"] is True
    assert len(brief["options"]) >= 2
    for option in brief["options"]:
        code = brand_code(option["machine"]["brand"])
        assert all(p["part_ref"].split("-")[1] in (code, "UNI") for p in option["parts_to_take"])


def test_unknown_inputs_are_refused_not_guessed() -> None:
    assert client.get("/ontology/job-brief", params={"planned_id": "PLAN-0000-0000", "complaint": "x"}).json()["status"] == "job_not_found"
    assert client.get("/ontology/job-brief", params={"client": "zzz-inconnu", "complaint": "x"}).json()["status"] == "client_not_found"
    page = client.get("/brief")
    assert page.status_code == 200 and "Fiche de départ technicien" in page.text
