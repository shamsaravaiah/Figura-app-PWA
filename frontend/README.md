# MyFigura — web frontend (React + JavaScript)

Frontend for the MyFigura virtual try-on app, built from **"MyFigura app flow" (12 Nov 2026)** and its design-system appendix, with `Figura App.html` used as visual reference.
It is a static single-page app built for **Azure Static Web Apps** (serverless) with an **Azure Functions** API behind `/api`.

- React 18, JavaScript (no TypeScript), Vite 5, React Router 6. No UI framework, and DM Sans is self-hosted (no Google Fonts call, which keeps it GDPR-friendly).
- Responsive: phone first (320–430 px) with tablet and desktop layouts (2→5 column grid; sheets become centred dialogs; product detail goes two-column).
- Works in all evergreen browsers and Safari/iOS 14+.
- Initial load is about 80 KB gzipped JS; every secondary screen and sheet is lazy-loaded.

## Run it

```bash
npm install
npm run dev        # http://localhost:5173
npm run build      # → dist/
npm run preview    # serve the build on :4173
```

By default `VITE_USE_MOCKS=true`, so the whole app runs in the browser with **dev-only sample data**. A small "Demo · sample data" label is shown in this mode, and try-on images are labelled "Sample image".
To connect the real backend, set `VITE_USE_MOCKS=false` (see `.env.example`).

### QA switches (mock mode only)
Add `?sim=` to the URL to force failure states: `photo-fail`, `tryon-fail`, `save-fail`, `chat-fail`, `auth-fail`.
Demo product links for the paste-a-link flow:
- `https://www.boozt.com/…` → new product preview → **Import to MyFigura**
- `jaysonstore.com/…` → **This product is already in Figura**
- anything else → import failure with reason and retry

## What's implemented (by PDF section)

| § | Screen / behaviour | Where |
|---|---|---|
| 1 | Intro (once, ~3 s, skippable, honours reduced motion), guest lands in Discover, profile **icon** instead of "J", Fits you'll like locked for guests | `screens/Intro.jsx`, `screens/Feed.jsx` |
| 2 | One photo-upload sheet for Try on and Create account; path A (Create account) and path B (Show my results); sign-in sheet (Apple, Google, Not now) | `sheets/PhotoSheet.jsx`, `sheets/SignInSheet.jsx` |
| 3 | Guest rule: 1 free try-on with one garment; account needed for the next try-on, Save, Like, Wardrobe, Create outfit and colour change; failed try-on is not counted; **resumes the exact action after sign-in** (also across the OAuth redirect) | `state/flows.jsx` |
| 3 | Loading: guests see a photo scan, signed-in users see a loading bar with rotating tips | `sheets/ResultSheet.jsx` |
| 4 | Filter (natural-language field, price, category, brand search, store, colour, material), Sort, Search. One shared filter applies everywhere | `sheets/FilterSheet.jsx`, `lib/filters.js` |
| 5 | Product card to spec (186 px tile, glass heart, store link, imported badge, Try on) | `components/ProductCard.jsx` |
| 6 | Product detail: snapping gallery, counter, thumbnails, zoom, brand · sold by, Visit store, converted ≈ price with the original, colour swaps images, size, description accordion, size guide, sticky Try on; closing returns to the same spot in the grid | `screens/ProductDetail.jsx` |
| 7 | Paste a link: already in Figura / preview + Import / loading / failure | `screens/Search.jsx` |
| 8 | Result, How it fits, Add garments / Create outfit with roles (base_top, mid_top, outerwear, bottom, one_piece; replace + Undo), Shop this outfit (Already owned, partial subtotal, disclaimer) | `sheets/*`, `lib/roles.js` |
| 9 | MyFigura, Liked, Saved outfits ("Your fits"), saved outfit, Added, Wardrobe, My profile with editable measurements, currency, empty states | `screens/MyFigura.jsx`, `Collection.jsx`, `Profile.jsx` |
| 10 | Save outfit: name dialog, default name, saving/saved/failed with retry, filled Save icon, Update outfit vs Save as new | `sheets/SaveDialog.jsx` |
| 11 | Figura Stylist, general and context modes, typing indicator, unsent text kept on failure, **body photo never sent** | `sheets/StylistSheet.jsx` |
| 25–27 | Currency (SEK and INR first, auto-detected), brand menu, About, Connected stores (request a store), Privacy & terms, account and photo deletion | |

Items the spec flags as needing real data are hidden. For example, "Most shoppers with your body kept M" is not shown, and no green size badge appears when no recommendation exists.

## Project layout

```
src/
  api/          http.js (timeouts, retry + jitter, Retry-After, GET de-dup) · index.js (one API surface)
  api/mock/     dev-only sample catalogue, fit model and stylist (same contract as the backend)
  state/        store.jsx (app state + persistence) · ui.jsx (sheet stack, toasts) · flows.jsx (guest rules, gating, try-on jobs)
  components/   Sheet/Dialog (focus trap, Esc, drag-to-close), ProductCard, Img, Icon, Header, …
  screens/      routed pages        sheets/   overlay sheets (lazy)
  lib/          currency, filters, roles, url, image downscale
  styles/       tokens.css (design system) · global.css · screens.css
public/
  staticwebapp.config.json   SPA fallback, security headers/CSP, cache rules, Apple + Google OIDC auth
  assets/                    optimised WebP images from the reference
```

## Deploying on Azure (serverless)

1. Create **two Static Web Apps (Standard plan)**: one in *Sweden Central / West Europe* and one in *Central India*. Standard is needed for custom auth providers. Put **Azure Front Door** in front, with geo routing, to serve Sweden and India from the nearest region.
2. Link each to an **Azure Functions** app (Flex Consumption) as its backend: SWA → *APIs* → *Link*. The API is then served at `/api` on the same origin, with no CORS.
3. App settings for auth: `APPLE_CLIENT_ID`, `APPLE_CLIENT_SECRET`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (Sign in with Apple and Google OAuth clients; redirect URI `https://<host>/.auth/login/<provider>/callback`).
4. Add the deployment tokens as GitHub secrets `AZURE_STATIC_WEB_APPS_API_TOKEN_SE` / `_IN`, and set the repo variable `VITE_USE_MOCKS=false` once the API is live. The workflow in `.github/workflows/` lints, builds and deploys to both regions.

Static assets are served from the SWA global CDN with immutable caching (hashed filenames); `index.html` is `no-cache`. Under high traffic the frontend has no server to scale: load lands on the CDN and the Functions API. The client retries 429/503 responses with exponential backoff and jitter and de-duplicates identical in-flight GETs.

Suggested backend services: Cosmos DB (serverless) for users, outfits and catalogue; Blob Storage for photos and try-on images (photos uploaded with SAS URLs, region-pinned for GDPR/DPDP); Service Bus or Durable Functions for try-on jobs; Azure OpenAI for the stylist; Application Insights (the error boundary already calls `window.appInsights` if present).

## API contract (what `src/api/index.js` calls when `VITE_USE_MOCKS=false`)

All JSON, same origin, auth via the SWA session cookie. `/api/me/*` requires the `authenticated` role.

| Method | Path | Body → Response |
|---|---|---|
| GET | `/products?limit=200` | → `{ items: Product[], facets }` |
| GET | `/products/{id}` | → `Product` |
| GET | `/me/recommendations` | → `{ items: Product[] }` (Fits you'll like) |
| GET | `/rates` | → `{ base:'SEK', rates:{ SEK:1, INR:0.125, … } }` (SEK per unit) |
| POST | `/import/preview` | `{url}` → `{status:'existing', product}` \| `{status:'preview', preview:{url,host,store,brand,name,price,color,image}}`; error `{code:'import_failed', message}` |
| POST | `/import` | `{url}` → `Product` (imported) |
| POST | `/photos/upload-url` | `{contentType,size}` → `{uploadUrl (Blob SAS), photoId}` |
| POST | `/photos/{id}/validate` | → `{status:'accepted'|'rejected', reason?, url, measurements?}` |
| POST | `/tryon` | `{photoId, garments:[{productId,color,size}]}` → `{jobId}` |
| GET | `/tryon/{jobId}` | → `{status:'queued'|'running'|'succeeded'|'failed', stage?, images?:[{view:'Front'|'Side'|'Back',url}], sizes?:{[productId]:{recommended,confidence}}, reason?}` |
| POST | `/fit` | `{productId, preference:'slim'|'regular'|'relaxed'}` → `{recommended, headline, detail, uncertainty?, confidence}` |
| POST | `/stylist` | `{mode:'general'|'context', context?:{productIds,colors,sizes}, messages:[{role,text}]}` → `{text, products?:Product[]}`. The photo is never included |
| GET | `/me` | → `{photo, measurements, measurementsEdited, liked, added, wardrobe, outfits, currency, products?}` |
| PATCH | `/me/profile` | `{measurements?, currency?}` |
| PUT/DELETE | `/me/likes/{productId}` | |
| POST / PUT / DELETE | `/me/outfits[/{id}]` | `{name, garments, image, images}` → outfit |
| POST / DELETE | `/me/wardrobe[/{id}]` | `{productId, size}` → item |
| DELETE | `/me/photo`, `/me` | photo / account deletion |
| POST | `/stores/requests` | `{store}` |

`Product`: `{ id, name, brand, store, storeDomain, url, category, role, price:{amount,currency}|null, images[], colors:[{name,swatch,family,images|null}], sizes:[{label,stock:'in_stock'|'out_of_stock'|'unknown'}], description?, materials?, care?, sizeGuideUrl?, materialTags[], imported?, yourSize? }`. Unknown fields are `null`, never guessed. An unknown price is not 0.
