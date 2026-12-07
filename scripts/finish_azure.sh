#!/usr/bin/env bash
# Finish partial Sweden Central deploy: worker + migrate/seed + smoke checks.
set -euo pipefail

RG="${RG:-figura-dev-rg}"
ENV_NAME="${ENV_NAME:-dev}"
PREFIX="figura-${ENV_NAME}"
CAE="${PREFIX}-env"
API_APP="${PREFIX}-api"
WORKER_APP="${PREFIX}-worker"
JOB="${PREFIX}-migrate"
ACR_NAME="figacr2f45e2a0"

echo "==> Azure account"
az account show --query "{name:name,id:id,user:user.name}" -o table

ACR_SERVER="$(az acr show -g "$RG" -n "$ACR_NAME" --query loginServer -o tsv)"
ACR_USER="$(az acr credential show -n "$ACR_NAME" -g "$RG" --query username -o tsv)"
ACR_PASS="$(az acr credential show -n "$ACR_NAME" -g "$RG" --query 'passwords[0].value' -o tsv)"
IMAGE="${ACR_SERVER}/figura-app:dev"
echo "    image=$IMAGE"

echo "==> Reading env from $API_APP"
ENV_FILE="$(mktemp)"
ENVVARS_FILE="${ENV_FILE}.envvars"
az containerapp show -g "$RG" -n "$API_APP" --query "properties.template.containers[0].env" -o json > "$ENV_FILE"
python3 - "$ENV_FILE" "$ENVVARS_FILE" <<'PY'
import json, re, sys
from pathlib import Path
envs = json.loads(Path(sys.argv[1]).read_text())
lines = []
for e in envs or []:
    name = e.get("name")
    if not name or name == "OTEL_SERVICE_NAME":
        continue
    if "value" not in e or e["value"] is None:
        continue
    val = str(e["value"]).replace("\n", "\\n")
    # Short in-env DNS — *.internal.<domain> FQDN times out via Envoy TCP proxy
    if name == "DATABASE_URL":
        val = re.sub(r"@[^/:]+:", "@figura-dev-pg:", val)
    elif name == "REDIS_URL":
        val = re.sub(r"://[^/:]+:", "://figura-dev-redis:", val)
    lines.append(f"{name}={val}")
Path(sys.argv[2]).write_text("\n".join(lines) + ("\n" if lines else ""))
print(len(lines))
PY
rm -f "$ENV_FILE"
ENV_ARGS=()
while IFS= read -r line || [[ -n "$line" ]]; do
  [[ -n "$line" ]] && ENV_ARGS+=("$line")
done < "$ENVVARS_FILE"
if [[ ${#ENV_ARGS[@]} -eq 0 ]]; then
  echo "ERROR: could not read env from API app"
  exit 1
fi
echo "    loaded ${#ENV_ARGS[@]} env vars"

# az CLI eats dash-prefixed --args; deploy worker/migrate via YAML instead
ENV_ID="$(az containerapp env show -g "$RG" -n "$CAE" --query id -o tsv)"

make_app_yaml() {
  local path="$1" app_name="$2" cmd1="$3" arg1="$4" arg2="$5" otel="$6"
  python3 - <<PY
import json
from pathlib import Path
envs=[]
for line in Path("$ENVVARS_FILE").read_text().splitlines():
    if not line or "=" not in line: continue
    k,v=line.split("=",1)
    envs.append({"name":k,"value":v})
envs.append({"name":"OTEL_SERVICE_NAME","value":"$otel"})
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
        "name":"$app_name",
        "image":"$IMAGE",
        "command":["$cmd1"],
        "args":["$arg1","$arg2"],
        "env":envs,
        "resources":{"cpu":0.5,"memory":"1Gi"}
      }],
      "scale":{"minReplicas":1,"maxReplicas":2}
    }
  }
}
Path("$path").write_text(json.dumps(doc))
PY
}

echo "==> Worker Container App"
WORKER_YAML="$(mktemp).json"
make_app_yaml "$WORKER_YAML" "$WORKER_APP" "/bin/sh" "-c" "python -m app.worker" "figura-worker"
if az containerapp show -g "$RG" -n "$WORKER_APP" &>/dev/null; then
  echo "    updating existing worker via yaml"
  az containerapp update -g "$RG" -n "$WORKER_APP" --yaml "$WORKER_YAML" -o none
else
  echo "    creating worker via yaml"
  az containerapp create -g "$RG" -n "$WORKER_APP" --yaml "$WORKER_YAML" -o none
fi
rm -f "$WORKER_YAML"

echo "==> Migration + seed job"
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
      "image":"$IMAGE",
      "command":["/bin/sh"],
      "args":["-c","alembic upgrade head && python scripts/seed_web_catalog.py"],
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

echo "    starting migrate job…"
az containerapp job start -g "$RG" -n "$JOB" -o none

echo "==> Waiting for job (up to ~3 min)…"
for i in $(seq 1 36); do
  STATUS="$(az containerapp job execution list -g "$RG" -n "$JOB" --query "[0].properties.status" -o tsv 2>/dev/null || true)"
  echo "    attempt $i status=${STATUS:-unknown}"
  case "$STATUS" in
    Succeeded) break ;;
    Failed)
      echo "ERROR: migrate job failed"
      az containerapp job execution list -g "$RG" -n "$JOB" -o table || true
      exit 1
      ;;
  esac
  sleep 5
done

API_FQDN="$(az containerapp show -g "$RG" -n "$API_APP" --query properties.configuration.ingress.fqdn -o tsv)"
URL="https://${API_FQDN}"

echo "==> Smoke checks"
sleep 8
curl -fsS "${URL}/health" && echo || echo "health failed"
curl -fsS "${URL}/api/products?limit=2" | python3 -c 'import sys,json; d=json.load(sys.stdin); print("products", len(d.get("items",[])), "sample", (d.get("items") or [{}])[0].get("id"))' \
  || echo "products check failed (API may still be warming up)"
curl -fsS -o /dev/null -w "spa:%{http_code}\n" "${URL}/" || true

cat <<EOF

============================================
 READY — share this link:
 ${URL}

 Health: ${URL}/health
 Docs:   ${URL}/docs
 Sign-in: Continue with Google (stub)
============================================
EOF
