# Brévane 2.0 — AI Agent Orchestrator (`app/v0.1`)

See the full Kaoly Hackathon submission overview and Mermaid AI Workflow Chart in [`../README.md`](../README.md).

## Live Staging Endpoints (`europe-west9`, Public, Zero Login)
- **6-Agent Transcript Desk:** https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/
- **17-Node No-Code Workflow Canvas:** https://brevane-orchestrator-v01-staging-761248109462.europe-west9.run.app/workflow
- **REST Endpoints:** `/health`, `/ontology/kpis`, `/ontology/tools`, `/ontology/debtor-groups`, `/ontology/van-kit`, `/ontology/followup-sales`, `/ontology/price-job`, `/run`, `/approve/{thread_id}`, `/memory/correct`, `/audit`, `/demo/reset`

## Local Verification & Rebuild
```bash
cd app/v0.1
uv sync
uv run python -m src.ontology.build_ontology_db --silver-dir data/curated/silver --ontology-dir data/ontologies
VERTEX_MOCK_MODE=true PERSISTENCE_BACKEND=sqlite uv run pytest -v
```

## Serverless Cloud Run Deploy
```bash
cd app/v0.1
GCP_PROJECT_ID=<your-gcp-project> bash deploy_cloud_run.sh
```
