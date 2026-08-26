# Cloud Run, Firestore & Authenticated Pub/Sub automated deployment script
# Usage: .\scripts\deploy_cloud_run.ps1 -ProjectId "continuum-506708" -Region "us-central1"

param (
    [string]$ProjectId = "continuum-506708",
    [string]$Region = "us-central1",
    [string]$ServiceName = "continuum-backend",
    [string]$TopicName = "continuum-gmail-topic",
    [string]$SubscriptionName = "continuum-gmail-push-sub",
    [string]$InvokerSaName = "continuum-pubsub-invoker",
    [string]$SecretName = "continuum-oauth-token"
)

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "CONTINUUM CLOUD RUN, FIRESTORE & PUB/SUB DEPLOYMENT" -ForegroundColor Cyan
Write-Host "Project: $ProjectId | Region: $Region" -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Set Active Project
Write-Host "`n1. Setting GCP project to $ProjectId..." -ForegroundColor Yellow
gcloud config set project $ProjectId

# 2. Enable Required APIs
Write-Host "`n2. Enabling required Google Cloud APIs..." -ForegroundColor Yellow
gcloud services enable `
    run.googleapis.com `
    pubsub.googleapis.com `
    gmail.googleapis.com `
    calendar-json.googleapis.com `
    secretmanager.googleapis.com `
    firestore.googleapis.com

# 3. Create Pub/Sub Topic
Write-Host "`n3. Creating Pub/Sub topic '$TopicName'..." -ForegroundColor Yellow
gcloud pubsub topics create $TopicName --project=$ProjectId 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Host "Topic created successfully." -ForegroundColor Green
} else {
    Write-Host "Topic already exists or verified." -ForegroundColor DarkGray
}

# 4. Grant Gmail Push Service Publisher Role
Write-Host "`n4. Granting publish permissions to official Gmail push service identity..." -ForegroundColor Yellow
gcloud pubsub topics add-iam-policy-binding $TopicName `
    --member="serviceAccount:gmail-api-push@system.gserviceaccount.com" `
    --role="roles/pubsub.publisher" `
    --project=$ProjectId

# 5. Create Dedicated Pub/Sub Invoker Service Account
Write-Host "`n5. Configuring Pub/Sub authenticated push service account..." -ForegroundColor Yellow
$InvokerEmail = "$InvokerSaName@$ProjectId.iam.gserviceaccount.com"
gcloud iam service-accounts create $InvokerSaName `
    --display-name="Continuum Pub/Sub Push Invoker" `
    --project=$ProjectId 2>$null

# 6. Ensure Cloud Run Compute Service Account has Secret Access & Firestore permissions
$ProjectNumber = (gcloud projects describe $ProjectId --format='value(projectNumber)').Trim()
$ComputeSa = "$ProjectNumber-compute@developer.gserviceaccount.com"

Write-Host "`n6. Granting Datastore User role to Cloud Run identity ($ComputeSa)..." -ForegroundColor Yellow
gcloud projects add-iam-policy-binding $ProjectId `
    --member="serviceAccount:$ComputeSa" `
    --role="roles/datastore.user" 2>$null

# 7. Build and Deploy Continuum to Cloud Run
Write-Host "`n7. Building and deploying Continuum backend container to Cloud Run..." -ForegroundColor Yellow

$SecretExists = gcloud secrets describe $SecretName --project=$ProjectId 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Host "Found '$SecretName' in Secret Manager. Injecting into Cloud Run..." -ForegroundColor Green
    gcloud secrets add-iam-policy-binding $SecretName `
        --member="serviceAccount:$ComputeSa" `
        --role="roles/secretmanager.secretAccessor" `
        --project=$ProjectId 2>$null

    gcloud run deploy $ServiceName `
        --source . `
        --platform managed `
        --region $Region `
        --no-allow-unauthenticated `
        --set-secrets="GOOGLE_OAUTH_TOKEN_JSON=${SecretName}:latest" `
        --set-env-vars="CONTINUUM_MODE=live,GOOGLE_CLOUD_PROJECT=$ProjectId,GMAIL_PUBSUB_TOPIC=projects/$ProjectId/topics/$TopicName" `
        --project=$ProjectId
} else {
    Write-Host "[NOTE] Secret '$SecretName' not yet in Secret Manager. Deploying live configuration..." -ForegroundColor DarkGray
    gcloud run deploy $ServiceName `
        --source . `
        --platform managed `
        --region $Region `
        --no-allow-unauthenticated `
        --set-env-vars="CONTINUUM_MODE=live,GOOGLE_CLOUD_PROJECT=$ProjectId,GMAIL_PUBSUB_TOPIC=projects/$ProjectId/topics/$TopicName" `
        --project=$ProjectId
}

# 8. Retrieve Service URL
$ServiceUrl = (gcloud run services describe $ServiceName --platform managed --region $Region --format 'value(status.url)' --project=$ProjectId).Trim()
Write-Host "`nCloud Run Service deployed at: $ServiceUrl" -ForegroundColor Green

# 9. Grant Cloud Run Invoker Role to the Pub/Sub Service Account
Write-Host "`n9. Granting Cloud Run invoker permission to $InvokerEmail..." -ForegroundColor Yellow
gcloud run services add-iam-policy-binding $ServiceName `
    --member="serviceAccount:$InvokerEmail" `
    --role="roles/run.invoker" `
    --region=$Region `
    --project=$ProjectId

# 10. Create / Update Authenticated Pub/Sub Push Subscription
$PushEndpoint = "$ServiceUrl/api/v1/ingress/gmail/pubsub"
Write-Host "`n10. Binding authenticated Pub/Sub push subscription to $PushEndpoint..." -ForegroundColor Yellow

gcloud pubsub subscriptions create $SubscriptionName `
    --topic=$TopicName `
    --push-endpoint=$PushEndpoint `
    --push-auth-service-account=$InvokerEmail `
    --project=$ProjectId 2>$null

if ($LASTEXITCODE -eq 0) {
    Write-Host "Authenticated push subscription '$SubscriptionName' created successfully." -ForegroundColor Green
} else {
    Write-Host "Updating push endpoint and authentication on subscription '$SubscriptionName'..." -ForegroundColor DarkGray
    gcloud pubsub subscriptions update $SubscriptionName `
        --push-endpoint=$PushEndpoint `
        --push-auth-service-account=$InvokerEmail `
        --project=$ProjectId
}

Write-Host "`n==========================================================" -ForegroundColor Green
Write-Host "DEPLOYMENT COMPLETE (AUTHENTICATED & SECURE)!" -ForegroundColor Green
Write-Host "Cloud Run URL:            $ServiceUrl" -ForegroundColor Green
Write-Host "Pub/Sub Push Endpoint:    $PushEndpoint" -ForegroundColor Green
Write-Host "Pub/Sub Invoker Identity: $InvokerEmail" -ForegroundColor Green
Write-Host "Firestore Backend:        Enabled (Project: $ProjectId)" -ForegroundColor Green
Write-Host "Pub/Sub Topic:            projects/$ProjectId/topics/$TopicName" -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Green
