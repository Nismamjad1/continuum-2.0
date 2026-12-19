#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="${GCP_PROJECT_ID:?Set GCP_PROJECT_ID before deploying}"
VERTEX_PROJECT_ID="${VERTEX_PROJECT_ID:-${PROJECT_ID}}"
REGION="${GCP_REGION:-europe-west9}"
VERTEX_REGION="${VERTEX_REGION:-europe-west1}"
SERVICE_NAME="${SERVICE_NAME:-brevane-orchestrator-v01-staging}"
FIRESTORE_DB="${FIRESTORE_DATABASE:-brevane-v01}"

DRY_RUN=false
if [[ "${1:-}" == "--dry-run" ]]; then
  DRY_RUN=true
fi

run_cmd() {
  if [[ "$DRY_RUN" == "true" ]]; then
    echo "[DRY-RUN] $*"
  else
    echo "[RUN] $*"
    eval "$@"
  fi
}

echo "=== Brévane 2.0 Serverless Deploy (Cloud Run + Vertex AI EU + Firestore) ==="
echo "Cloud Run Region: $REGION | Vertex AI Region: $VERTEX_REGION | Firestore DB: $FIRESTORE_DB"

run_cmd "gcloud services enable run.googleapis.com aiplatform.googleapis.com firestore.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com --project=${PROJECT_ID}"

if [[ "$DRY_RUN" == "true" ]]; then
  echo "[DRY-RUN] gcloud firestore databases create --database=${FIRESTORE_DB} --location=eur3 --type=firestore-native --project=${PROJECT_ID} (if missing)"
else
  gcloud firestore databases describe --database="${FIRESTORE_DB}" --project="${PROJECT_ID}" >/dev/null 2>&1 || \
    gcloud firestore databases create --database="${FIRESTORE_DB}" --location=eur3 --type=firestore-native --project="${PROJECT_ID}"
fi

run_cmd "gcloud run deploy ${SERVICE_NAME} \
  --source . \
  --project ${PROJECT_ID} \
  --region ${REGION} \
  --memory 2Gi \
  --cpu 2 \
  --min-instances 0 \
  --allow-unauthenticated \
  --set-env-vars='GCP_PROJECT_ID=${PROJECT_ID},VERTEX_PROJECT_ID=${VERTEX_PROJECT_ID},GCP_REGION=${REGION},VERTEX_REGION=${VERTEX_REGION},CRM_BACKEND=duckdb,PERSISTENCE_BACKEND=firestore,FIRESTORE_DATABASE=${FIRESTORE_DB},DATA_DIR=data,ONTOLOGY_DB_PATH=data/ontologies/brevane_ontology.duckdb,VERTEX_MOCK_MODE=false'"

if [[ "$DRY_RUN" == "false" ]]; then
  URL=$(gcloud run services describe "${SERVICE_NAME}" --project="${PROJECT_ID}" --region="${REGION}" --format="value(status.url)")
  echo "Live Cloud Run URL: ${URL}"
  curl -sf "${URL}/health" && echo ""
fi
