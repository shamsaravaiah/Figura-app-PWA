#!/usr/bin/env bash
# Attach https://myfigura.app (+ www) to figura-dev-api with a managed certificate.
# Prerequisites: DNS at your registrar (Strato/rzone) must already have the records below.
set -euo pipefail

RG="${RG:-figura-dev-rg}"
APP="${APP:-figura-dev-api}"
ENV_NAME="${ENV_NAME:-figura-dev-env}"
APEX="myfigura.app"
WWW="www.myfigura.app"

STATIC_IP="$(az containerapp env show -g "$RG" -n "$ENV_NAME" --query properties.staticIp -o tsv)"
ASUID="$(az containerapp show -g "$RG" -n "$APP" --query properties.customDomainVerificationId -o tsv)"

echo "============================================================"
echo "Add these DNS records at Strato (rzone) for $APEX"
echo "============================================================"
echo ""
echo "1) TXT  host=asuid          value=${ASUID}"
echo "   (full name: asuid.${APEX})"
echo ""
echo "2) A    host=@              value=${STATIC_IP}"
echo "   (apex ${APEX} → Azure static IP)"
echo ""
echo "3) CNAME host=www           value=${APP}.$(az containerapp env show -g "$RG" -n "$ENV_NAME" --query properties.defaultDomain -o tsv)"
echo "   OR CNAME www → ${APEX}"
echo ""
echo "4) TXT  host=asuid.www      value=${ASUID}"
echo "   (needed if binding ${WWW})"
echo "============================================================"
echo ""

wait_txt() {
  local name="$1"
  local expect="$2"
  local got
  got="$(dig +short TXT "$name" | tr -d '"' | tr -d ' ' | head -1 || true)"
  [[ "$got" == "$expect" ]]
}

wait_a() {
  local name="$1"
  local expect="$2"
  dig +short A "$name" | grep -qx "$expect"
}

echo "==> Waiting for DNS (Ctrl+C to abort)…"
for i in $(seq 1 90); do
  apex_ok=false
  www_ok=false
  if wait_txt "asuid.${APEX}" "$ASUID" && wait_a "$APEX" "$STATIC_IP"; then
    apex_ok=true
  fi
  if wait_txt "asuid.${WWW}" "$ASUID" || wait_txt "asuid.www.${APEX}" "$ASUID"; then
    # www may CNAME to apex; asuid.www still recommended
    www_ok=true
  fi
  echo "  try $i: apex_dns=$apex_ok www_asuid=$www_ok (A=$(dig +short A "$APEX" | tr '\n' ' ') TXT=$(dig +short TXT asuid.${APEX} | tr '\n' ' '))"
  if $apex_ok; then
    break
  fi
  sleep 20
done

if ! wait_txt "asuid.${APEX}" "$ASUID"; then
  echo "ERROR: TXT asuid.${APEX} not found yet. Add the records above, then re-run."
  exit 1
fi
if ! wait_a "$APEX" "$STATIC_IP"; then
  echo "ERROR: A record for ${APEX} is not ${STATIC_IP} yet. Update apex A record, then re-run."
  exit 1
fi

echo "==> Adding hostname ${APEX}"
az containerapp hostname add -g "$RG" -n "$APP" --hostname "$APEX" -o none

echo "==> Binding managed certificate for ${APEX}"
az containerapp hostname bind -g "$RG" -n "$APP" \
  --hostname "$APEX" \
  --environment "$ENV_NAME" \
  --validation-method HTTP \
  -o none || \
az containerapp hostname bind -g "$RG" -n "$APP" \
  --hostname "$APEX" \
  --environment "$ENV_NAME" \
  --validation-method CNAME \
  -o none

if wait_txt "asuid.${WWW}" "$ASUID" || wait_txt "asuid.www.${APEX}" "$ASUID"; then
  echo "==> Adding hostname ${WWW}"
  az containerapp hostname add -g "$RG" -n "$APP" --hostname "$WWW" -o none || true
  echo "==> Binding managed certificate for ${WWW}"
  az containerapp hostname bind -g "$RG" -n "$APP" \
    --hostname "$WWW" \
    --environment "$ENV_NAME" \
    --validation-method CNAME \
    -o none || true
else
  echo "NOTE: skipping ${WWW} — add TXT asuid.www = ${ASUID} and re-run to bind www."
fi

echo "==> Set PUBLIC_API_URL=https://${APEX}"
az containerapp update -g "$RG" -n "$APP" \
  --set-env-vars "PUBLIC_API_URL=https://${APEX}" -o none
WORKER="${APP%-api}-worker"
WORKER="figura-dev-worker"
az containerapp update -g "$RG" -n "$WORKER" \
  --set-env-vars "PUBLIC_API_URL=https://${APEX}" -o none || true

echo "==> Hostnames"
az containerapp hostname list -g "$RG" -n "$APP" -o table
echo "==> Probe"
curl -sS -o /dev/null -w "https://${APEX}/health → %{http_code}\n" "https://${APEX}/health" || true
echo "Done."
