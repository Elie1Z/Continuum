#!/usr/bin/env bash
# Cloud Run, Firestore & Authenticated Pub/Sub automated deployment script (Linux / Cloud Shell / WSL)
# Usage: ./scripts/deploy_cloud_run.sh [PROJECT_ID] [REGION]

set -euo pipefail

PROJECT_ID="${1:-continuum-506708}"
REGION="${2:-us-central1}"
SERVICE_NAME="continuum-backend"
TOPIC_NAME="continuum-gmail-topic"
SUBSCRIPTION_NAME="continuum-gmail-push-sub"
INVOKER_SA_NAME="continuum-pubsub-invoker"
SECRET_NAME="continuum-oauth-token"

echo "=========================================================="
echo "CONTINUUM CLOUD RUN, FIRESTORE & PUB/SUB DEPLOYMENT"
echo "Project: ${PROJECT_ID} | Region: ${REGION}"
echo "=========================================================="

# 1. Set Active Project
echo -e "\n1. Setting GCP project..."
gcloud config set project "${PROJECT_ID}"

# 2. Enable Required APIs
echo -e "\n2. Enabling required Google Cloud APIs..."
gcloud services enable \
    run.googleapis.com \
    pubsub.googleapis.com \
    gmail.googleapis.com \
    calendar-json.googleapis.com \
    secretmanager.googleapis.com \
    firestore.googleapis.com

# 2b. Ensure Firestore Database Exists
echo -e "\n2b. Ensuring Firestore native database is initialized..."
gcloud firestore databases create --location="${REGION}" --type=firestore-native --project="${PROJECT_ID}" 2>/dev/null || true

# 3. Create Pub/Sub Topic
echo -e "\n3. Creating Pub/Sub topic '${TOPIC_NAME}'..."
gcloud pubsub topics create "${TOPIC_NAME}" --project="${PROJECT_ID}" || true

# 4. Grant Gmail Push Service Publisher Role
echo -e "\n4. Granting publish permissions to official Gmail push service identity..."
gcloud pubsub topics add-iam-policy-binding "${TOPIC_NAME}" \
    --member="serviceAccount:gmail-api-push@system.gserviceaccount.com" \
    --role="roles/pubsub.publisher" \
    --project="${PROJECT_ID}"

# 5. Create Dedicated Pub/Sub Invoker Service Account
echo -e "\n5. Configuring Pub/Sub authenticated push service account..."
INVOKER_EMAIL="${INVOKER_SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
gcloud iam service-accounts create "${INVOKER_SA_NAME}" \
    --display-name="Continuum Pub/Sub Push Invoker" \
    --project="${PROJECT_ID}" || true

# 6. Ensure Cloud Run Compute Service Account has Secret Access & Firestore permissions
PROJECT_NUMBER=$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')
COMPUTE_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

echo -e "\n6. Granting Datastore User role to Cloud Run identity (${COMPUTE_SA})..."
gcloud projects add-iam-policy-binding "${PROJECT_ID}" \
    --member="serviceAccount:${COMPUTE_SA}" \
    --role="roles/datastore.user" || true

# 7. Build and Deploy Continuum to Cloud Run
echo -e "\n7. Building and deploying Continuum backend container to Cloud Run..."
ENV_VARS="CONTINUUM_MODE=live,GOOGLE_CLOUD_PROJECT=${PROJECT_ID},GMAIL_PUBSUB_TOPIC=projects/${PROJECT_ID}/topics/${TOPIC_NAME}"
if [ -n "${GEMINI_API_KEY:-}" ]; then
    ENV_VARS="${ENV_VARS},GEMINI_API_KEY=${GEMINI_API_KEY}"
fi

# Check if secret exists in Secret Manager
if gcloud secrets describe "${SECRET_NAME}" --project="${PROJECT_ID}" >/dev/null 2>&1; then
    echo "Found '${SECRET_NAME}' in Secret Manager. Injecting into Cloud Run..."
    gcloud secrets add-iam-policy-binding "${SECRET_NAME}" \
        --member="serviceAccount:${COMPUTE_SA}" \
        --role="roles/secretmanager.secretAccessor" \
        --project="${PROJECT_ID}" || true

    gcloud run deploy "${SERVICE_NAME}" \
        --source . \
        --platform managed \
        --region "${REGION}" \
        --no-allow-unauthenticated \
        --set-secrets="GOOGLE_OAUTH_TOKEN_JSON=${SECRET_NAME}:latest" \
        --set-env-vars="${ENV_VARS}" \
        --project="${PROJECT_ID}"
else
    echo "[NOTE] Secret '${SECRET_NAME}' not yet created in Secret Manager."
    echo "Deploying Cloud Run with live configuration..."
    gcloud run deploy "${SERVICE_NAME}" \
        --source . \
        --platform managed \
        --region "${REGION}" \
        --no-allow-unauthenticated \
        --set-env-vars="${ENV_VARS}" \
        --project="${PROJECT_ID}"
fi

# 8. Retrieve Service URL
SERVICE_URL=$(gcloud run services describe "${SERVICE_NAME}" --platform managed --region "${REGION}" --format 'value(status.url)' --project="${PROJECT_ID}")
echo -e "\nCloud Run Service deployed at: ${SERVICE_URL}"

# 9. Grant Cloud Run Invoker Role to the Pub/Sub Service Account
echo -e "\n9. Granting Cloud Run invoker permission to ${INVOKER_EMAIL}..."
gcloud run services add-iam-policy-binding "${SERVICE_NAME}" \
    --member="serviceAccount:${INVOKER_EMAIL}" \
    --role="roles/run.invoker" \
    --region="${REGION}" \
    --project="${PROJECT_ID}"

# 10. Create / Update Authenticated Pub/Sub Push Subscription
PUSH_ENDPOINT="${SERVICE_URL}/api/v1/ingress/gmail/pubsub"
echo -e "\n10. Binding authenticated Pub/Sub push subscription to ${PUSH_ENDPOINT}..."

gcloud pubsub subscriptions create "${SUBSCRIPTION_NAME}" \
    --topic="${TOPIC_NAME}" \
    --push-endpoint="${PUSH_ENDPOINT}" \
    --push-auth-service-account="${INVOKER_EMAIL}" \
    --project="${PROJECT_ID}" || \
gcloud pubsub subscriptions update "${SUBSCRIPTION_NAME}" \
    --push-endpoint="${PUSH_ENDPOINT}" \
    --push-auth-service-account="${INVOKER_EMAIL}" \
    --project="${PROJECT_ID}"

echo -e "\n=========================================================="
echo "DEPLOYMENT COMPLETE (AUTHENTICATED & SECURE)!"
echo "Cloud Run URL:            ${SERVICE_URL}"
echo "Pub/Sub Push Endpoint:    ${PUSH_ENDPOINT}"
echo "Pub/Sub Invoker Identity: ${INVOKER_EMAIL}"
echo "Firestore Backend:        Enabled (Project: ${PROJECT_ID})"
echo "Pub/Sub Topic:            projects/${PROJECT_ID}/topics/${TOPIC_NAME}"
echo "=========================================================="
