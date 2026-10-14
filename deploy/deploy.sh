#!/usr/bin/env bash
# Deploy Cert Ver as a scheduled Cloud Run Job (Phase 2). Safe to re-run.
#
# Creates (billable, but small): a Cloud Run Job, a Cloud Scheduler trigger, two Secret
# Manager secrets, two service accounts, an email alert on failed runs.
#
# Usage:  ALERT_EMAIL=you@umuzi.org ./deploy/deploy.sh
#         RUN_CHECK_MEMBERS="user:a@umuzi.org,group:markers@umuzi.org" to let those people
#         use the tracker's "Run check now" button (Cloud Run Invoker on the job only).
# Needs:  gcloud signed in as a project owner/editor, billing enabled on the project,
#         and a local `certver auth login` (secrets/token.json) plus .env.
set -euo pipefail

PROJECT_ID="${PROJECT_ID:-certification-verifier-511612}"
REGION="${REGION:-africa-south1}"           # Johannesburg; use europe-west1 if unavailable
SCHEDULE="${SCHEDULE:-0 7,13 * * 1-5}"      # weekdays 07:00 and 13:00
TIME_ZONE="${TIME_ZONE:-Africa/Johannesburg}"
ALERT_EMAIL="${ALERT_EMAIL:?Set ALERT_EMAIL to the address that should get failure alerts}"
RUN_CHECK_MEMBERS="${RUN_CHECK_MEMBERS:-}"

JOB="certver-scan"
RUNNER_SA="certver-runner@${PROJECT_ID}.iam.gserviceaccount.com"
SCHEDULER_SA="certver-scheduler@${PROJECT_ID}.iam.gserviceaccount.com"
TOKEN_SECRET="certver-google-token"
GEMINI_SECRET="certver-gemini-key"

cd "$(dirname "$0")/.."
env_value() { grep -E "^$1=" .env | head -1 | cut -d= -f2-; }
TRACKER_SPREADSHEET_ID="$(env_value TRACKER_SPREADSHEET_ID)"
[[ -n "$TRACKER_SPREADSHEET_ID" ]] || { echo "TRACKER_SPREADSHEET_ID missing in .env"; exit 1; }
[[ -f secrets/token.json ]] || { echo "secrets/token.json missing: run certver auth login"; exit 1; }

gcloud config set project "$PROJECT_ID" >/dev/null

echo "==> Enabling APIs"
gcloud services enable run.googleapis.com cloudscheduler.googleapis.com \
  secretmanager.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  monitoring.googleapis.com

echo "==> Service accounts"
for sa in certver-runner certver-scheduler; do
  gcloud iam service-accounts describe "${sa}@${PROJECT_ID}.iam.gserviceaccount.com" >/dev/null 2>&1 \
    || gcloud iam service-accounts create "$sa" --display-name "Cert Ver ${sa#certver-}"
done

echo "==> Secrets (new versions each run)"
upsert_secret() {  # name, file
  gcloud secrets describe "$1" >/dev/null 2>&1 \
    || gcloud secrets create "$1" --replication-policy=automatic
  gcloud secrets versions add "$1" --data-file="$2" >/dev/null
  gcloud secrets add-iam-policy-binding "$1" \
    --member="serviceAccount:${RUNNER_SA}" --role=roles/secretmanager.secretAccessor >/dev/null
}
upsert_secret "$TOKEN_SECRET" secrets/token.json
GEMINI_TMP="$(mktemp)"; trap 'rm -f "$GEMINI_TMP"' EXIT
printf '%s' "$(env_value GEMINI_API_KEY)" > "$GEMINI_TMP"
upsert_secret "$GEMINI_SECRET" "$GEMINI_TMP"

echo "==> Cloud Run Job (builds the Dockerfile with Cloud Build)"
gcloud run jobs deploy "$JOB" --source . --region "$REGION" \
  --service-account "$RUNNER_SA" \
  --set-env-vars "TRACKER_SPREADSHEET_ID=${TRACKER_SPREADSHEET_ID}" \
  --set-secrets "GEMINI_API_KEY=${GEMINI_SECRET}:latest,/secrets/google/token.json=${TOKEN_SECRET}:latest" \
  --tasks 1 --parallelism 1 --max-retries 0 --task-timeout 3600 --memory 1Gi

echo "==> Scheduler: ${SCHEDULE} (${TIME_ZONE})"
gcloud run jobs add-iam-policy-binding "$JOB" --region "$REGION" \
  --member="serviceAccount:${SCHEDULER_SA}" --role=roles/run.invoker >/dev/null
RUN_URI="https://run.googleapis.com/v2/projects/${PROJECT_ID}/locations/${REGION}/jobs/${JOB}:run"
if gcloud scheduler jobs describe "${JOB}-weekdays" --location "$REGION" >/dev/null 2>&1; then
  verb=update
else
  verb=create
fi
gcloud scheduler jobs "$verb" http "${JOB}-weekdays" --location "$REGION" \
  --schedule "$SCHEDULE" --time-zone "$TIME_ZONE" --uri "$RUN_URI" --http-method POST \
  --oauth-service-account-email "$SCHEDULER_SA"

if [[ -n "$RUN_CHECK_MEMBERS" ]]; then
  echo "==> \"Run check now\" access"
  IFS=',' read -ra members <<< "$RUN_CHECK_MEMBERS"
  for member in "${members[@]}"; do
    gcloud run jobs add-iam-policy-binding "$JOB" --region "$REGION" \
      --member="$member" --role=roles/run.invoker >/dev/null
    echo "    $member"
  done
fi

echo "==> Failure alert to ${ALERT_EMAIL}"
CHANNEL="$(gcloud beta monitoring channels list \
  --filter="type=\"email\" AND labels.email_address=\"${ALERT_EMAIL}\"" --format='value(name)' | head -1)"
if [[ -z "$CHANNEL" ]]; then
  CHANNEL="$(gcloud beta monitoring channels create --type=email \
    --display-name="Cert Ver alerts" --channel-labels="email_address=${ALERT_EMAIL}" \
    --format='value(name)')"
fi
if ! gcloud alpha monitoring policies list --filter='displayName="Cert Ver scan failed"' \
     --format='value(name)' | grep -q .; then
  POLICY_TMP="$(mktemp)"
  sed -e "s|__CHANNEL__|${CHANNEL}|" -e "s|__JOB__|${JOB}|" deploy/alert-policy.json > "$POLICY_TMP"
  gcloud alpha monitoring policies create --policy-from-file="$POLICY_TMP"
  rm -f "$POLICY_TMP"
fi

echo
echo "Done. Run once now with:  gcloud run jobs execute ${JOB} --region ${REGION} --wait"
