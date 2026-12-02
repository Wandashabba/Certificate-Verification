#!/usr/bin/env bash
# Deploy the XA Tracker web app as a Cloud Run service. Safe to re-run.
#
# Creates (billable, small): a Cloud Run service, three Secret Manager secrets, an image in
# Artifact Registry (via Cloud Build). Uses the Cert Ver project and runner account from
# deploy.sh. The Google Sheet tracker keeps working as before; the app reads it.
#
# Needs, before running:
#   - gcloud installed and signed in as a project owner/editor (gcloud auth login)
#   - secrets/token.json (certver auth login) and .env with COHORT_SPREADSHEET_ID
#   - .streamlit/secrets.toml with the Google sign-in [auth] section (docs/APP.md)
#   - secrets/access.yaml listing coordinators and facilitators
# Sign-in is required: the script stops if either sign-in file is missing, so learner data
# is never online without it.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-certification-verifier-511612}"
REGION="${REGION:-africa-south1}"
SERVICE="xa-tracker"
RUNNER_SA="certver-runner@${PROJECT_ID}.iam.gserviceaccount.com"
TOKEN_SECRET="certver-google-token"
AUTH_SECRET="xa-tracker-signin"
ACCESS_SECRET="xa-tracker-access"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/certver/${SERVICE}:latest"

cd "$(dirname "$0")/.."
env_value() { grep -E "^$1=" .env | head -1 | cut -d= -f2-; }
COHORT_ID="$(env_value COHORT_SPREADSHEET_ID)"
GIG_ID="$(env_value GIG_MANAGEMENT_SPREADSHEET_ID || true)"
[[ -n "$COHORT_ID" ]] || { echo "COHORT_SPREADSHEET_ID missing in .env"; exit 1; }
[[ -f secrets/token.json ]] || { echo "secrets/token.json missing: run certver auth login"; exit 1; }
[[ -f .streamlit/secrets.toml ]] || { echo ".streamlit/secrets.toml missing (sign-in)"; exit 1; }
grep -q '^\[auth\]' .streamlit/secrets.toml || { echo "No [auth] in .streamlit/secrets.toml"; exit 1; }
[[ -f secrets/access.yaml ]] || { echo "secrets/access.yaml missing (who may use the app)"; exit 1; }

gcloud config set project "$PROJECT_ID" >/dev/null

echo "==> Enabling APIs"
gcloud services enable run.googleapis.com secretmanager.googleapis.com \
  cloudbuild.googleapis.com artifactregistry.googleapis.com

echo "==> Runner service account"
gcloud iam service-accounts describe "$RUNNER_SA" >/dev/null 2>&1 \
  || gcloud iam service-accounts create certver-runner --display-name "Cert Ver runner"

echo "==> Secrets (new versions each run)"
upsert_secret() {  # name, file
  gcloud secrets describe "$1" >/dev/null 2>&1 \
    || gcloud secrets create "$1" --replication-policy=automatic
  gcloud secrets versions add "$1" --data-file="$2" >/dev/null
  gcloud secrets add-iam-policy-binding "$1" \
    --member="serviceAccount:${RUNNER_SA}" --role=roles/secretmanager.secretAccessor >/dev/null
}
upsert_secret "$TOKEN_SECRET" secrets/token.json
upsert_secret "$AUTH_SECRET" .streamlit/secrets.toml
upsert_secret "$ACCESS_SECRET" secrets/access.yaml

echo "==> Image (Cloud Build, Dockerfile.app)"
gcloud artifacts repositories describe certver --location "$REGION" >/dev/null 2>&1 \
  || gcloud artifacts repositories create certver --repository-format=docker --location "$REGION"
gcloud builds submit --config deploy/cloudbuild-app.yaml --substitutions "_IMAGE=${IMAGE}" .

echo "==> Cloud Run service"
ENV_VARS="COHORT_SPREADSHEET_ID=${COHORT_ID}"
[[ -n "$GIG_ID" ]] && ENV_VARS="${ENV_VARS},GIG_MANAGEMENT_SPREADSHEET_ID=${GIG_ID}"
# The app does its own Google sign-in, so Cloud Run lets the request through; one instance
# with session affinity keeps each person's live connection on the same server.
gcloud run deploy "$SERVICE" --image "$IMAGE" --region "$REGION" \
  --service-account "$RUNNER_SA" \
  --set-env-vars "$ENV_VARS" \
  --set-secrets "/secrets/google/token.json=${TOKEN_SECRET}:latest,/home/certver/.streamlit/secrets.toml=${AUTH_SECRET}:latest,/app/secrets/access.yaml=${ACCESS_SECRET}:latest" \
  --allow-unauthenticated --session-affinity --timeout 3600 \
  --min-instances 0 --max-instances 1 --memory 1Gi --port 8080

URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --format='value(status.url)')"
echo
echo "Done: ${URL}"
echo "In the Google sign-in client, the redirect URI must be ${URL}/oauth2callback"
