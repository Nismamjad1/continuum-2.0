from __future__ import annotations

import argparse
import json
import sys
import urllib.request


def _get_json(url: str) -> dict | list:
    req = urllib.request.Request(url, headers={"User-Agent": "Continuum-CICD-Smoke/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        assert resp.getcode() == 200, f"GET {url} returned {resp.getcode()}"
        return json.loads(resp.read().decode("utf-8"))


def _get_status(url: str) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": "Continuum-CICD-Smoke/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return int(resp.getcode())


def _post_json(url: str, payload: dict) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "Continuum-CICD-Smoke/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        assert resp.getcode() == 200, f"POST {url} returned {resp.getcode()}"
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Live Cloud Run + Vertex AI + Ontology E2E Smoke Test")
    parser.add_argument("--url", required=True, help="Deployed Cloud Run base URL")
    args = parser.parse_args()
    base = args.url.rstrip("/")

    # 1. Health & container modules
    health = _get_json(f"{base}/health")
    assert isinstance(health, dict) and health.get("status") == "ok", f"Bad /health: {health}"
    print("[PASS] /health:", health.get("version"), "| tools:", health.get("ontology_tools_count"))

    # 2. Frontend UI ("Je suis..." App + No-Code /workflow canvas)
    assert _get_status(f"{base}/") == 200
    assert _get_status(f"{base}/workflows/?ui=canvas") == 200
    print("[PASS] Frontend UI (/ and /workflows/?ui=canvas) HTTP 200")

    # 3. DuckDB Fused CRM & Ontology KPIs
    kpis = _get_json(f"{base}/ontology/kpis")
    assert isinstance(kpis, dict) and kpis.get("active_headcount", 0) > 0
    print("[PASS] /ontology/kpis active_headcount:", kpis["active_headcount"])

    # 4. LangChain + LangGraph + Vertex AI EU Integration Test
    persona = _post_json(
        f"{base}/persona/run",
        {
            "role": "technician",
            "agency": "LYON",
            "client": "411LY0304",
            "part_ref": "SONDE-UNI-100",
            "duration_min": 75,
            "job_date": "2026-11-30",
            "text": "Remplacement sonde SONDE-UNI-100 sur armoire positive, 75 min, hors contrat.",
        },
    )
    assert persona.get("status") == "WAITING_HUMAN_APPROVAL"
    inv = persona["state"]["facts"]["deterministic_invoice"]
    assert inv["total_ht_eur"] > 0
    print("[PASS] /persona/run (LangGraph + Vertex AI + Deterministic Invoice):", inv["total_ht_eur"], "EUR HT")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[FAIL] Smoke test failed: {exc}", file=sys.stderr)
        sys.exit(1)
