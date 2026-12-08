#!/usr/bin/env bash
# Deploy Figura to Azure Container Apps in Sweden Central.
# Serves SPA + API on one public HTTPS URL.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

RG="${RG:-figura-dev-rg}"
LOC="${LOC:-swedencentral}"
ENV_NAME="${ENV_NAME:-dev}"
PREFIX="figura-${ENV_NAME}"

echo "==> Azure account"
az account show --query "{name:name,id:id,user:user.name}" -o table

echo "==> Resource group $RG ($LOC)"
az group create --name "$RG" --location "$LOC" -o none

SUFFIX="$(az group show -n "$RG" --query id -o tsv | shasum -a 256 | cut -c1-8)"
ACR_NAME="figacr${SUFFIX}"
STORAGE_NAME="figst${SUFFIX}"
CAE="${PREFIX}-env"
API_APP="${PREFIX}-api"
WORKER_APP="${PREFIX}-worker"
PG_APP="${PREFIX}-pg"
REDIS_APP="${PREFIX}-redis"
LAW="${PREFIX}-logs"
JOB="${PREFIX}-migrate"

echo "==> ACR: $ACR_NAME"
az acr show -g "$RG" -n "$ACR_NAME" &>/dev/null \
  || az acr create -g "$RG" -n "$ACR_NAME" --sku Basic --admin-enabled true -o none
ACR_SERVER="$(az acr show -g "$RG" -n "$ACR_NAME" --query loginServer -o tsv)"
ACR_USER="$(az acr credential show -n "$ACR_NAME" -g "$RG" --query username -o tsv)"
ACR_PASS="$(az acr credential show -n "$ACR_NAME" -g "$RG" --query passwords[0].value -o tsv)"
IMAGE="${ACR_SERVER}/figura-app:dev"

if [[ "${SKIP_ACR_BUILD:-}" == "1" ]]; then
  echo "==> Skipping ACR build (SKIP_ACR_BUILD=1) — using existing figura-app:dev"
else
  echo "==> Building image in ACR (several minutes)…"
  az acr build -r "$ACR_NAME" -g "$RG" -t figura-app:dev -f backend/Dockerfile.azure .
fi
# Tag-only updates are often no-ops on Container Apps — always roll by digest.
IMAGE_DIGEST="$(az acr manifest show-metadata -r "$ACR_NAME" -n figura-app:dev --query digest -o tsv 2>/dev/null \
  || az acr repository show -n "$ACR_NAME" --image figura-app:dev --query digest -o tsv)"
IMAGE_BY_DIGEST="${ACR_SERVER}/figura-app@${IMAGE_DIGEST}"
echo "    digest=$IMAGE_DIGEST"

echo "==> Storage: $STORAGE_NAME"
az storage account show -g "$RG" -n "$STORAGE_NAME" &>/dev/null \
  || az storage account create -g "$RG" -n "$STORAGE_NAME" -l "$LOC" \
       --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 -o none
STORAGE_CONN="$(az storage account show-connection-string -g "$RG" -n "$STORAGE_NAME" --query connectionString -o tsv)"
# Browser SAS PUTs from the SPA require Blob CORS (x-ms-blob-type preflight).
az storage cors clear --services b --account-name "$STORAGE_NAME" --connection-string "$STORAGE_CONN" -o none 2>/dev/null || true
az storage cors add --services b --account-name "$STORAGE_NAME" --connection-string "$STORAGE_CONN" \
  --methods PUT GET HEAD OPTIONS \
  --origins "*" \
  --allowed-headers "*" \
  --exposed-headers "*" \
  --max-age 3600 -o none
echo "    blob CORS enabled for browser uploads"

echo "==> Log Analytics"
az monitor log-analytics workspace show -g "$RG" -n "$LAW" &>/dev/null \
  || az monitor log-analytics workspace create -g "$RG" -n "$LAW" -l "$LOC" -o none
LAW_ID="$(az monitor log-analytics workspace show -g "$RG" -n "$LAW" --query customerId -o tsv)"
LAW_KEY="$(az monitor log-analytics workspace get-shared-keys -g "$RG" -n "$LAW" --query primarySharedKey -o tsv)"

echo "==> Container Apps Environment"
az containerapp env show -g "$RG" -n "$CAE" &>/dev/null \
  || az containerapp env create -g "$RG" -n "$CAE" -l "$LOC" \
       --logs-workspace-id "$LAW_ID" --logs-workspace-key "$LAW_KEY" -o none
DEFAULT_DOMAIN="$(az containerapp env show -g "$RG" -n "$CAE" --query properties.defaultDomain -o tsv)"

ensure_tcp_app() {
  local name="$1" image="$2" port="$3" cpu="$4" mem="$5"
  shift 5
  if az containerapp show -g "$RG" -n "$name" &>/dev/null; then
    echo "    $name exists — updating image + TCP exposed port"
    az containerapp update -g "$RG" -n "$name" --image "$image" -o none
    # Ensure TCP exposed port matches target (0 breaks clients)
    az containerapp ingress enable -g "$RG" -n "$name" \
      --type internal --target-port "$port" --exposed-port "$port" --transport tcp \
      -o none 2>/dev/null || true
  else
    echo "    creating $name"
    az containerapp create -g "$RG" -n "$name" --environment "$CAE" \
      --image "$image" --cpu "$cpu" --memory "$mem" \
      --min-replicas 1 --max-replicas 1 \
      --ingress internal --target-port "$port" --exposed-port "$port" --transport tcp \
      "$@" -o none
  fi
}

echo "==> Postgres (pgvector) + Redis"
ensure_tcp_app "$PG_APP" docker.io/pgvector/pgvector:pg16 5432 0.5 1.0Gi \
  --env-vars POSTGRES_USER=figura POSTGRES_PASSWORD=figura POSTGRES_DB=figura
ensure_tcp_app "$REDIS_APP" docker.io/redis:7-alpine 6379 0.25 0.5Gi

# Use short in-environment DNS names — the *.internal.<domain> FQDN times out via Envoy TCP proxy
PG_HOST="${PG_APP}"
REDIS_HOST="${REDIS_APP}"
DATABASE_URL="postgresql+asyncpg://figura:figura@${PG_HOST}:5432/figura"
REDIS_URL="redis://${REDIS_HOST}:6379/0"

echo "==> JWT keys (reuse stable keys so sessions survive redeploys)"
# Prefer JWT_* from environment / backend/.env; only generate once if missing.
if [[ -z "${JWT_PRIVATE_KEY:-}" || -z "${JWT_PUBLIC_KEY:-}" ]]; then
  if [[ -f backend/.env ]]; then
    # shellcheck disable=SC1091
    set -a
    # Extract just JWT lines without sourcing secrets wholesale into the shell script's logic
    eval "$(python3 - <<'PY'
from pathlib import Path
for line in Path("backend/.env").read_text().splitlines():
    if line.startswith("JWT_PRIVATE_KEY=") or line.startswith("JWT_PUBLIC_KEY="):
        k, _, v = line.partition("=")
        v = v.strip()
        if (v.startswith("'") and v.endswith("'")) or (v.startswith('"') and v.endswith('"')):
            v = v[1:-1]
        v = v.replace("\\n", "\n")
        print(f"export {k}={v!r}")
PY
)"
    set +a
  fi
fi
if [[ -z "${JWT_PRIVATE_KEY:-}" || -z "${JWT_PUBLIC_KEY:-}" ]]; then
  TMP="$(mktemp -d)"
  openssl genrsa -out "$TMP/private.pem" 2048 >/dev/null 2>&1
  openssl rsa -in "$TMP/private.pem" -pubout -out "$TMP/public.pem" >/dev/null 2>&1
  JWT_PRIVATE_KEY="$(python3 -c "from pathlib import Path; print(Path('$TMP/private.pem').read_text())")"
  JWT_PUBLIC_KEY="$(python3 -c "from pathlib import Path; print(Path('$TMP/public.pem').read_text())")"
  rm -rf "$TMP"
  echo "WARNING: generated new JWT keys — persist JWT_PRIVATE_KEY/JWT_PUBLIC_KEY to backend/.env"
fi
# Escape newlines for az --set-env-vars
JWT_PRIVATE="$(python3 -c "import os; print(os.environ['JWT_PRIVATE_KEY'].replace(chr(10), chr(92)+'n'))")"
JWT_PUBLIC="$(python3 -c "import os; print(os.environ['JWT_PUBLIC_KEY'].replace(chr(10), chr(92)+'n'))")"
export JWT_PRIVATE_KEY JWT_PUBLIC_KEY

# Shared env for API / worker / migrate job (passed as repeated KEY=VAL)
ENV_COMMON=(
  "APP_ENV=dev"
  "DEBUG=true"
  "CORS_ORIGINS=*"
  "OTP_STUB=true"
  "OPENAI_STUB=${OPENAI_STUB:-false}"
  "TRYON_STUB=${TRYON_STUB:-false}"
  "TRYON_PROVIDER=${TRYON_PROVIDER:-fashn}"
  "FASHN_API_KEY=${FASHN_API_KEY:?Set FASHN_API_KEY before deploy}"
  "FASHN_API_BASE_URL=${FASHN_API_BASE_URL:-https://api.fashn.ai/v1}"
  "BRIA_API_TOKEN=${BRIA_API_TOKEN:-}"
  "BRIA_VTO_ENDPOINT=${BRIA_VTO_ENDPOINT:-https://engine.prod.bria-api.com/v2/image/edit/product/virtual-tryon}"
  "BRIA_VTO_USE_INSTRUCTION=${BRIA_VTO_USE_INSTRUCTION:-true}"
  "SIZE_API_BASE_URL=${SIZE_API_BASE_URL:-https://figura-size-api.icydune-449f5173.northeurope.azurecontainerapps.io}"
  "SIZE_API_KEYS=${SIZE_API_KEYS:?Set SIZE_API_KEYS before deploy}"
  "SIZE_API_STUB=${SIZE_API_STUB:-false}"
  "GOOGLE_OAUTH_CLIENT_ID=${GOOGLE_OAUTH_CLIENT_ID:-}"
  "GOOGLE_OAUTH_CLIENT_SECRET=${GOOGLE_OAUTH_CLIENT_SECRET:-}"
  "AZURE_OPENAI_ENDPOINT=${AZURE_OPENAI_ENDPOINT:-https://oai-catalog-product-description-vision-embed.openai.azure.com/}"
  "AZURE_OPENAI_API_KEY=${AZURE_OPENAI_API_KEY:-}"
  "AZURE_OPENAI_DEPLOYMENT=${AZURE_OPENAI_DEPLOYMENT:-deploy-gpt-4.1-mini-catalog-agent}"
  "AZURE_OPENAI_MINI_DEPLOYMENT=${AZURE_OPENAI_MINI_DEPLOYMENT:-deploy-gpt-4.1-mini-catalog-agent}"
  "AZURE_OPENAI_EMBEDDING_DEPLOYMENT=${AZURE_OPENAI_EMBEDDING_DEPLOYMENT:-deploy-text-embedding-3-small-product-vectors}"
  "FOUNDRY_ENDPOINT=${FOUNDRY_ENDPOINT:-}"
  "FOUNDRY_API_KEY=${FOUNDRY_API_KEY:-}"
  "FOUNDRY_API_VERSION=${FOUNDRY_API_VERSION:-2024-08-01-preview}"
  "FOUNDRY_DEPLOYMENT=${FOUNDRY_DEPLOYMENT:-mistral-small-2503}"
  "FOUNDRY_FALLBACK_ENDPOINT=${FOUNDRY_FALLBACK_ENDPOINT:-}"
  "FOUNDRY_FALLBACK_API_KEY=${FOUNDRY_FALLBACK_API_KEY:-}"
  "FOUNDRY_FALLBACK_API_VERSION=${FOUNDRY_FALLBACK_API_VERSION:-2024-08-01-preview}"
  "FOUNDRY_FALLBACK_DEPLOYMENT=${FOUNDRY_FALLBACK_DEPLOYMENT:-DeepSeek-V4-Pro}"
  "GEMINI_API_KEY=${GEMINI_API_KEY:-}"
  "PRODUCTS_API_BASE_URL=${PRODUCTS_API_BASE_URL:-http://4.223.119.47:8080}"
  "CATALOG_SITES=${CATALOG_SITES:-www.johnells.se,www.na-kd.com|/sv,www.dedicatedbrand.com|/se}"
  "AZURE_SEARCH_ENDPOINT=${AZURE_SEARCH_ENDPOINT:-https://search-catalog-product-description-vectors.search.windows.net}"
  "AZURE_SEARCH_API_KEY=${AZURE_SEARCH_API_KEY:-}"
  "AZURE_SEARCH_INDEX=${AZURE_SEARCH_INDEX:-products-vectors}"
  "CATALOG_SHOPPING_AGENT_URL=${CATALOG_SHOPPING_AGENT_URL:-https://ca-catalog-shopping-agent.redstone-093c1968.swedencentral.azurecontainerapps.io}"
  "CATALOG_SEARCH_MIN_HITS=${CATALOG_SEARCH_MIN_HITS:-3}"
  "PUBLIC_API_URL=${PUBLIC_API_URL:-https://myfigura.app}"
  "SERVICE_BUS_CONNECTION_STRING="
  "DATABASE_URL=${DATABASE_URL}"
  "REDIS_URL=${REDIS_URL}"
  "AZURE_STORAGE_CONNECTION_STRING=${STORAGE_CONN}"
  "JWT_PRIVATE_KEY=${JWT_PRIVATE}"
  "JWT_PUBLIC_KEY=${JWT_PUBLIC}"
  "JWT_ISSUER=figura"
  "REFRESH_COOKIE_SECURE=true"
)

echo "==> API Container App"
if az containerapp show -g "$RG" -n "$API_APP" &>/dev/null; then
  az containerapp registry set -g "$RG" -n "$API_APP" \
    --server "$ACR_SERVER" --username "$ACR_USER" --password "$ACR_PASS" -o none || true
  az containerapp update -g "$RG" -n "$API_APP" --image "$IMAGE_BY_DIGEST" \
    --set-env-vars "${ENV_COMMON[@]}" "OTEL_SERVICE_NAME=figura-api" -o none
  az containerapp ingress enable -g "$RG" -n "$API_APP" \
    --type external --target-port 8000 --transport auto -o none 2>/dev/null || true
else
  az containerapp create -g "$RG" -n "$API_APP" --environment "$CAE" \
    --image "$IMAGE_BY_DIGEST" \
    --registry-server "$ACR_SERVER" --registry-username "$ACR_USER" --registry-password "$ACR_PASS" \
    --cpu 1 --memory 2Gi --min-replicas 1 --max-replicas 3 \
    --ingress external --target-port 8000 \
    --env-vars "${ENV_COMMON[@]}" "OTEL_SERVICE_NAME=figura-api" \
    -o none
fi

# az CLI eats dash-prefixed --args; deploy worker/migrate via YAML instead
ENV_ID="$(az containerapp env show -g "$RG" -n "$CAE" --query id -o tsv)"
ENVVARS_FILE="$(mktemp)"
printf '%s\n' "${ENV_COMMON[@]}" > "$ENVVARS_FILE"

make_worker_yaml() {
  local path="$1"
  python3 - <<PY
import json
from pathlib import Path
envs=[]
for line in Path("$ENVVARS_FILE").read_text().splitlines():
    if not line or "=" not in line: continue
    k,v=line.split("=",1)
    envs.append({"name":k,"value":v})
envs.append({"name":"OTEL_SERVICE_NAME","value":"figura-worker"})
doc={
  "location":"Sweden Central",
  "properties":{
    "managedEnvironmentId":"$ENV_ID",
    "configuration":{
      "activeRevisionsMode":"Single",
      "registries":[{"server":"$ACR_SERVER","username":"$ACR_USER","passwordSecretRef":"acr-password"}],
      "secrets":[{"name":"acr-password","value":"$ACR_PASS"}]
    },
    "template":{
      "containers":[{
        "name":"$WORKER_APP",
        "image":"$IMAGE_BY_DIGEST",
        "command":["/bin/sh"],
        "args":["-c","python -m app.worker"],
        "env":envs,
        "resources":{"cpu":0.5,"memory":"1Gi"}
      }],
      "scale":{"minReplicas":1,"maxReplicas":5}
    }
  }
}
Path("$path").write_text(json.dumps(doc))
PY
}

echo "==> Worker Container App"
WORKER_YAML="$(mktemp).json"
make_worker_yaml "$WORKER_YAML"
if az containerapp show -g "$RG" -n "$WORKER_APP" &>/dev/null; then
  echo "    updating existing worker via yaml"
  az containerapp update -g "$RG" -n "$WORKER_APP" --yaml "$WORKER_YAML" -o none
else
  echo "    creating worker via yaml"
  az containerapp create -g "$RG" -n "$WORKER_APP" --yaml "$WORKER_YAML" -o none
fi
rm -f "$WORKER_YAML"

API_FQDN="$(az containerapp show -g "$RG" -n "$API_APP" --query properties.configuration.ingress.fqdn -o tsv)"

echo "==> Wait for Postgres…"
sleep 50

echo "==> Migration job"
MIG_YAML="$(mktemp).json"
python3 - <<PY
import json
from pathlib import Path
envs=[]
for line in Path("$ENVVARS_FILE").read_text().splitlines():
    if not line or "=" not in line: continue
    k,v=line.split("=",1)
    envs.append({"name":k,"value":v})
doc={
  "location":"Sweden Central",
  "properties":{
    "managedEnvironmentId":"$ENV_ID",
    "configuration":{
      "triggerType":"Manual",
      "replicaTimeout":900,
      "replicaRetryLimit":2,
      "manualTriggerConfig":{"replicaCompletionCount":1,"parallelism":1},
      "registries":[{"server":"$ACR_SERVER","username":"$ACR_USER","passwordSecretRef":"acr-password"}],
      "secrets":[{"name":"acr-password","value":"$ACR_PASS"}]
    },
    "template":{"containers":[{
      "name":"migrate",
      "image":"$IMAGE_BY_DIGEST",
      "command":["/bin/sh"],
      "args":["-c","alembic upgrade head && python scripts/seed_web_catalog.py && python scripts/import_products_catalog.py"],
      "env":envs,
      "resources":{"cpu":0.5,"memory":"1Gi"}
    }]}
  }
}
Path("$MIG_YAML").write_text(json.dumps(doc))
PY
az containerapp job delete -g "$RG" -n "$JOB" --yes 2>/dev/null || true
az containerapp job create -g "$RG" -n "$JOB" --yaml "$MIG_YAML" -o none
rm -f "$MIG_YAML" "$ENVVARS_FILE"
az containerapp job start -g "$RG" -n "$JOB" -o none

cat <<EOF

============================================
 Deployed in Sweden Central (Container Apps)
 App:    https://${API_FQDN}
 Health: https://${API_FQDN}/health
 Docs:   https://${API_FQDN}/docs
 Image:  ${IMAGE_BY_DIGEST}
 Sign-in: Continue with Google (stub)
============================================
EOF
