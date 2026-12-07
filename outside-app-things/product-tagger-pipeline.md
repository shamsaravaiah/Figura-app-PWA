# Product Tagger Pipeline — PRD

**Status:** Draft  
**Owner:** Figura platform  
**Scope:** Outside the Figura app backend  
**Date:** 2026-11-11  

---

## 1. Summary

The product catalog is a **separate system**. Figura’s stylist agent and discovery feed should not search the raw catalog. They need an **enrichment layer** that:

1. Reads products from the Products API  
2. Tags each product from its image (+ text)  
3. Creates an embedding vector  
4. Stores **product id + image + tags + vector in one row**  
5. Lets the agent search by vector and immediately get the matching image and metadata  

This pipeline lives **outside** the Figura app backend. The app only **reads** the enrichment store (or a synced copy).

---

## 2. Problem

- The Products API returns name, price, images, variants, category path — not rich fashion tags or embeddings.  
- Semantic retrieval (“navy wool blazer for a wedding”) needs tags + vectors.  
- Without enrichment, the agent cannot reliably find the right garments or their images.

---

## 3. Goals

| Goal | Done when |
|------|-----------|
| Enrich products | Each processed product has tags + embedding + image URL |
| Agent retrieval | Vector search returns product rows that include image URLs |
| Decoupled | Catalog and Figura app stay independent; this pipeline owns enrichment |
| Controllable scale | Can run one site, one category, or a batch — not forced “all at once” |
| Idempotent | Re-running the same product updates the same row, no duplicates |

### Non-goals

- Replacing the Products API  
- Building the Figura PWA frontend  
- Hosting try-on / sizing (stays in app backend)  
- Separate vector DB + separate image-link table (overkill for v1)  
- Admin UI for tagging (CLI / jobs / simple API is enough for v1)

---

## 4. Architecture (chosen)

**One enrichment store. One row per product (per image primary).** No separate vector database and no extra link table for v1.

```
Products API                    Product Tagger Pipeline                 Consumers
─────────────                   ───────────────────────                 ─────────
GET /v1/sites/{host}/products  →  fetch → tag → embed → upsert  →  Figura agent / feed
                                                                   (read enrichment DB
                                                                    or sync API)
```

```mermaid
flowchart LR
  Catalog[Products_API] --> Worker[Tagger_worker]
  Worker --> Store[Enrichment_DB]
  Store --> Agent[Figura_stylist]
  Store --> Feed[Figura_feed]
```

### Why this shape

| Approach | Verdict |
|----------|---------|
| Tagger + Pinecone + image↔vector link table | Works, but more moving parts than needed |
| **One Postgres (+ pgvector) row: product + image + tags + vector** | Preferred for v1 — search hits the same row that holds the image |

---

## 5. Source: Products API

**Base URL:** `http://4.223.119.47:8080` (configurable)

| Endpoint | Use |
|----------|-----|
| `GET /v1/sites/{host}/products` | Paginated product list (`limit` / `offset`) |
| `GET /v1/sites/{host}/categories` | Optional: drive Men / Women / Kids batches |

**Important**

- Images: use `images[0].source_url` (never private `blob_url`).  
- Gender / section: filter with `category` (e.g. `Man`), not a `gender` query param.  
- Locale: `prefix` when needed (`/sv`, `/se`).  
- Stable identity: `{host}:{product.id}` as `external_product_id`.

---

## 6. Data model (enrichment DB)

Schema suggestion: `enrichment` (or dedicated DB).

### Table: `product_embeddings`

| Column | Type | Notes |
|--------|------|-------|
| `id` | UUID | Primary key |
| `external_product_id` | text | `{host}:{id}` — unique |
| `host` | text | Vendor host |
| `locale_prefix` | text | e.g. `/sv` or empty |
| `source_product_id` | text/int | Raw catalog id |
| `sku` | text | Optional |
| `name` | text | From catalog |
| `brand` | text | From catalog |
| `product_url` | text | From catalog |
| `image_url` | text | `images[0].source_url` |
| `cutout_url` | text | Optional after rembg |
| `price` | numeric | |
| `currency` | text | Default SEK |
| `gender_target` | text | men / women / unisex (from category path +/or model) |
| `category_path` | text | From catalog |
| `sizes` | text[] | From variants |
| `tags` | jsonb | Rich fashion tags (see §7) |
| `embedding` | vector(1536) | Same space as app taste vectors if possible |
| `tag_version` | text | e.g. `v1` |
| `status` | text | `pending` / `processing` / `ready` / `failed` |
| `error` | text | Last failure |
| `source_updated_at` | timestamptz | Optional |
| `created_at` / `updated_at` | timestamptz | |

**Indexes**

- Unique on `external_product_id`  
- HNSW (or IVFFlat) on `embedding`  
- Indexes on `host`, `gender_target`, `status`

**Multi-image (later)**  
If needed: `product_embedding_images (product_id, image_url, embedding, position)`. v1 = one primary image per product.

---

## 7. Tag schema (v1)

Aligned with Figura garment tags so closet and catalog are comparable.

Groups (enums / short text unless noted):

- **Identity:** category, subcategory, gender_target, brand, name  
- **Colour:** primary_color, secondary_colors[], color_family, undertone  
- **Pattern / material / construction:** pattern, materials[], fit, length, …  
- **Style:** styles[], formality (1–5), occasions[], seasons[]  
- **Meta:** confidence{field}, source{field}, tag_version  

Store full object in `tags` jsonb; mirror heavily filtered fields as columns where useful (`gender_target`, etc.).

---

## 8. Pipeline stages

Each product job is **idempotent**. Retry 3× with backoff; on persistent failure set `status=failed`.

1. **Fetch** — Load product page(s) from Products API (or a single product if API supports it later).  
2. **Normalize image** — Download `source_url`; validate type; strip EXIF; max edge ~2048; WebP/JPEG.  
3. **Cutout (optional but recommended)** — rembg / BiRefNet; store cutout URL if blob storage is available.  
4. **Tag** — Vision LLM (Azure OpenAI GPT-4.1 class) with JSON schema; input = image + name/brand/description/category_path.  
5. **Describe + embed** — Canonical text from tags → `text-embedding-3-large` (1536-d).  
6. **Upsert** — Write row `status=ready`; publish event optional (`product.enriched`).

### Worker / queue

- Queue names: `product_tag` (and optional `product_retag`).  
- Scale workers by queue depth.  
- Rate-limit LLM calls; support stub mode for local tests.

---

## 9. API (this service exposes)

Minimal so Figura (or ops) can drive it:

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/v1/enrich/run` | Start batch: `{ hosts?, prefix?, category?, limit? }` → job id |
| `GET` | `/v1/enrich/jobs/{id}` | Job progress |
| `POST` | `/v1/enrich/products/{external_product_id}/retag` | Force one product |
| `GET` | `/v1/products/search?q=` | Hybrid / vector search for agents |
| `GET` | `/v1/products/{external_product_id}` | Full enriched row |
| `GET` | `/health` | Liveness |

Search response must include at least: `external_product_id`, `name`, `brand`, `image_url`, `cutout_url`, `tags`, `score`.

---

## 10. How the agent uses it

1. User asks for an outfit / product idea.  
2. Agent embeds the query (or tool call with filters).  
3. Calls enrichment **search** (vector ± tag filters).  
4. Top hits already contain `image_url` / `cutout_url` — no second lookup table.  
5. Agent returns outfit cards with real catalog images.

Figura app backend may:

- Call this search API live, **or**  
- Periodically sync `product_embeddings` into its own `catalog_items`  

Either is fine; **this PRD owns enrichment**, not the app’s sync choice.

---

## 11. Batching & scale

Do **not** require tagging the entire catalog on day one.

| Mode | Example |
|------|---------|
| Site | `www.johnells.se` only |
| Category | `category=Man` |
| Cap | First N products / run |
| Backfill | Nightly until `status=ready` coverage target |

**Demo target (suggested):** enough ready items that stylist search always returns ≥20 strong hits for common queries (navy blazer, white sneakers, black trousers, etc.).

---

## 12. Config / secrets

| Env | Meaning |
|-----|---------|
| `PRODUCTS_API_BASE_URL` | Catalog base |
| `CATALOG_SITES` | `host` or `host\|/prefix` list |
| `DATABASE_URL` | Enrichment Postgres (+ pgvector) |
| `AZURE_OPENAI_*` | Tag + embed |
| `OPENAI_STUB` | Local stub tags/embeddings |
| `BLOB_*` | Optional cutout storage |
| `QUEUE_*` | Redis / Service Bus |

---

## 13. Success metrics

- % products `status=ready` per host  
- Tag job p95 latency  
- Embedding search p95  
- Zero duplicate `external_product_id`  
- Agent search: share of queries with ≥1 relevant result in top 10 (manual eval set)

---

## 14. Open questions

1. Does Figura sync enrichment into app DB, or call this search API at runtime?  
2. Cutout storage: same Azurite/Azure Blob as app, or pipeline-owned container?  
3. Embedding model lock: must match app taste-vector space (`text-embedding-3-large` @ 1536)?  
4. Full catalog size per host (for backfill ETA)?  
5. Who triggers runs — cron, admin button in Figura, or only this service’s `/enrich/run`?

---

## 15. Build phases

| Phase | Deliverable |
|-------|-------------|
| P0 | DB + worker: fetch → tag (stub/real) → embed → upsert; search by vector |
| P0 | Batch run by host/category with pagination |
| P1 | rembg cutouts + blob URLs |
| P1 | Retag + version bump; coverage dashboard metrics |
| P2 | Multi-image embeddings; incremental sync on catalog changes |

---

## 16. One-line decision

**Outside the app:** a product-tagger pipeline that writes one enrichment row per catalog product (`image + tags + vector`). The agent searches vectors and gets the image from that same row — no separate vector DB or image-link table for v1.
