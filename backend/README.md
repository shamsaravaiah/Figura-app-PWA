# Figura Backend

FastAPI modular monolith (`figura-api`) + background worker (`figura-worker`).

Local stack uses Docker Compose for **Postgres 16 + pgvector**, **Redis**, and **Azurite** (Blob emulator). Leave `SERVICE_BUS_CONNECTION_STRING` empty to use Redis list queues. Point the same env vars at Azure for Service Bus / Blob / Flexible Server.

## Quick start

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env
python scripts/gen_jwt_keys.py   # paste JWT_* into .env (or use Makefile keys)

# Start infra (requires Docker Desktop)
docker compose up -d postgres redis azurite

alembic upgrade head
uvicorn app.main:app --reload --port 8000
# other terminal
python -m app.worker
```

Or: `make up && make migrate && make api` / `make worker`.

- API: http://localhost:8000  
- OpenAPI: http://localhost:8000/docs  
- Health: http://localhost:8000/health  

## Auth stubs (local)

- Email OTP: set `OTP_STUB=true` (default). Codes are logged by the API.  
- Google: real JWKS verify when `GOOGLE_OAUTH_CLIENT_ID` is set; in debug you can also send `id_token` as `stub:you@example.com:google-sub-123`.  
- AI / Size / Try-on: `OPENAI_STUB` may default true; `SIZE_API_STUB` defaults false (needs `SIZE_API_KEYS`). Try-on uses FASHN when `TRYON_STUB=false` + `FASHN_API_KEY` (`TRYON_PROVIDER=fashn`).

## Layout

```
app/core/       config, db, auth, blob, queue, jobs, sse, providers
app/modules/    identity, consent, profile, media, wardrobe, ingest,
                catalog, feed, sizing, tryon, outfits, stylist,
                notifications, privacy, admin
app/workers/    tagging, ingest, tryon, sizing, privacy, notify, taste
app/main.py     API process
app/worker.py   worker process
migrations/     Alembic (multi-schema)
infra/          Bicep + azd params (dev/demo)
tests/          unit + Locust
```

## Catalog import (Products API)

`POST /v1/admin/catalog/import` (admin JWT) syncs vendors from the Products API:

- Base URL: `PRODUCTS_API_BASE_URL` (default `http://4.223.119.47:8080`)
- Sites: `CATALOG_SITES` as `host` or `host|/prefix`, comma-separated  
  Example: `www.johnells.se,www.na-kd.com|/sv,www.dedicatedbrand.com|/se`
- Pagination (`limit`/`offset`) is handled server-side until a short page
- Images use `images[0].source_url` (never private `blob_url`)
- Gender/section filter: optional body `{ "category": "Man" }` or `hosts` / `prefix`

Manual override still works: `{ "items": [ ... ] }` with no live pull when you only send items.

## Azure

See `infra/bicep/main.bicep` and `infra/params/{dev,demo}.json`. Fill secrets via Key Vault / Container Apps env after `azd` / `az deployment`.
