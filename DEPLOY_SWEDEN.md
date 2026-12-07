# Deploy Figura to Azure (Sweden Central)

**Why Container Apps (not a VM):** less OS patching, scales API/worker independently, matches the existing Bicep layout, and gives you HTTPS out of the box.

This deploy puts **SPA + API on one public URL**, plus a worker, Postgres (pgvector), Redis, Storage, and ACR — all in `swedencentral`.

## Prerequisites

- Azure CLI logged in (`az login --tenant …`) with an active subscription
- OpenSSL + Python 3 available locally (for JWT key generation)

## One command

From the repo root in **your** Terminal (not the agent sandbox):

```bash
cd /Users/sham_sara/Desktop/figura-PWA
chmod +x scripts/deploy_sweden.sh
./scripts/deploy_sweden.sh 2>&1 | tee deploy.log
```

Takes ~15–25 minutes (ACR image build is the long step).

When it finishes it prints:

```
App:    https://figura-dev-api.<random>.swedencentral.azurecontainerapps.io
Health: https://…/health
Docs:   https://…/docs
```

Sign-in with **Continue with Google** uses the built-in stub (same as local).

## What gets created

| Resource | Name pattern |
|---|---|
| Resource group | `figura-dev-rg` |
| ACR | `figacr********` |
| Storage | `figst********` |
| Container Apps env | `figura-dev-env` |
| API (+ frontend) | `figura-dev-api` |
| Worker | `figura-dev-worker` |
| Postgres | `figura-dev-pg` (pgvector) |
| Redis | `figura-dev-redis` |
| Migrate/seed job | `figura-dev-migrate` |

## Tear down

```bash
az group delete -n figura-dev-rg --yes --no-wait
```
