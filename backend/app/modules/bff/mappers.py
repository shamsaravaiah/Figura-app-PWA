"""Map backend entities ↔ figura-web Product / me payloads."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from app.modules.catalog.models import CatalogItem
from app.modules.sizing.fit_logic import DEFAULT_SIZE_LABELS

# Retail facet labels + wardrobe taxonomy → frontend outfit roles.
ROLE_FROM_CATEGORY = {
    # Retail feed facets
    "Coats": "outerwear",
    "Jackets": "outerwear",
    "Parkas": "outerwear",
    "Trousers": "bottom",
    "Jeans": "bottom",
    "Pants": "bottom",
    "Shorts": "bottom",
    "Skirts": "bottom",
    "Shirts": "base_top",
    "Tops": "base_top",
    "T-Shirts": "base_top",
    "Tees": "base_top",
    "Knitwear": "mid_top",
    "Hoodies": "mid_top",
    "Sweatshirts": "mid_top",
    "Sweaters": "mid_top",
    "Cardigans": "mid_top",
    "Dresses": "one_piece",
    "Jumpsuits": "one_piece",
    "Tracksuits": "one_piece",
    "Shoes": "shoes",
    "Footwear": "shoes",
    "Bags": "bag",
    "Accessories": "accessory",
    # Wardrobe / tagging taxonomy
    "top": "base_top",
    "bottom": "bottom",
    "dress": "one_piece",
    "set": "one_piece",
    "outerwear": "outerwear",
    "footwear": "shoes",
    "bag": "bag",
    "accessory": "accessory",
    "jewellery": "accessory",
    "swimwear": "one_piece",
    "underwear": "base_top",
    "activewear": "mid_top",
}

_LAYERING_TO_ROLE = {
    "base": "base_top",
    "mid": "mid_top",
    "outer": "outerwear",
    "standalone": "one_piece",
}

# Heuristic keywords → wardrobe category (used by ingest + soft tagging).
_CATEGORY_KEYWORDS: list[tuple[str, str]] = [
    ("parka", "outerwear"),
    ("coat", "outerwear"),
    ("jacket", "outerwear"),
    ("blazer", "outerwear"),
    ("trench", "outerwear"),
    ("windbreaker", "outerwear"),
    ("puffer", "outerwear"),
    ("bomber", "outerwear"),
    ("hoodie", "top"),
    ("sweatshirt", "top"),
    ("sweater", "top"),
    ("jumper", "top"),
    ("cardigan", "top"),
    ("knit", "top"),
    ("t-shirt", "top"),
    ("tshirt", "top"),
    ("tee", "top"),
    ("shirt", "top"),
    ("blouse", "top"),
    ("polo", "top"),
    ("tank", "top"),
    ("top", "top"),
    ("jeans", "bottom"),
    ("trousers", "bottom"),
    ("pants", "bottom"),
    ("chinos", "bottom"),
    ("shorts", "bottom"),
    ("skirt", "bottom"),
    ("leggings", "bottom"),
    ("dress", "dress"),
    ("jumpsuit", "set"),
    ("romper", "set"),
    ("sneaker", "footwear"),
    ("boot", "footwear"),
    ("shoe", "footwear"),
    ("loafer", "footwear"),
    ("sandal", "footwear"),
    ("bag", "bag"),
    ("tote", "bag"),
]


def normalize_category_label(raw: str | None) -> str | None:
    """Coerce free-form / retail / LLM category strings toward wardrobe taxonomy."""
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    low = text.lower().replace("_", " ").replace("-", " ")
    aliases = {
        "tops": "top",
        "t shirt": "top",
        "tshirt": "top",
        "tee": "top",
        "shirts": "top",
        "shirt": "top",
        "blouse": "top",
        "hoodie": "top",
        "hoodies": "top",
        "sweatshirt": "top",
        "sweatshirts": "top",
        "sweater": "top",
        "jumpers": "top",
        "jumper": "top",
        "knitwear": "top",
        "cardigan": "top",
        "bottoms": "bottom",
        "trousers": "bottom",
        "pants": "bottom",
        "jeans": "bottom",
        "shorts": "bottom",
        "skirt": "bottom",
        "skirts": "bottom",
        "dresses": "dress",
        "jumpsuit": "set",
        "coats": "outerwear",
        "coat": "outerwear",
        "jackets": "outerwear",
        "jacket": "outerwear",
        "parkas": "outerwear",
        "parka": "outerwear",
        "shoes": "footwear",
        "shoe": "footwear",
        "sneakers": "footwear",
        "boots": "footwear",
        "bags": "bag",
        "accessories": "accessory",
        "jewelry": "jewellery",
        "jewelrye": "jewellery",
        "active": "activewear",
    }
    if low in aliases:
        return aliases[low]
    if low in {
        "top",
        "bottom",
        "dress",
        "outerwear",
        "footwear",
        "bag",
        "accessory",
        "jewellery",
        "swimwear",
        "underwear",
        "activewear",
        "set",
    }:
        return low
    # Title-case retail labels kept as-is for ROLE_FROM_CATEGORY
    return text


def infer_category_from_text(*parts: str | None) -> str | None:
    blob = " ".join(p for p in parts if p).lower()
    if not blob:
        return None
    for needle, category in _CATEGORY_KEYWORDS:
        if needle in blob:
            return category
    return None


def role_from_tags_and_category(
    *,
    tags: dict[str, Any] | None = None,
    category: str | None = None,
    name: str | None = None,
    default: str = "base_top",
) -> str:
    """Resolve frontend outfit role without defaulting everything to outerwear."""
    tags = tags if isinstance(tags, dict) else {}

    name_blob = " ".join(
        str(x)
        for x in (name, tags.get("name"), tags.get("subcategory"), tags.get("category"), category)
        if x
    ).lower()

    def _from_name() -> str | None:
        if any(
            k in name_blob
            for k in ("hoodie", "sweatshirt", "sweater", "jumper", "cardigan", "knit")
        ):
            return "mid_top"
        if any(k in name_blob for k in ("coat", "parka", "blazer", "puffer", "trench", "bomber")):
            return "outerwear"
        if "jacket" in name_blob and "track" not in name_blob:
            return "outerwear"
        if any(k in name_blob for k in ("jeans", "trousers", "pants", "shorts", "skirt", "chino")):
            return "bottom"
        if any(k in name_blob for k in ("dress", "jumpsuit", "romper")):
            return "one_piece"
        if any(k in name_blob for k in ("t-shirt", "tshirt", " tee", "shirt", "blouse", "polo", "tank")):
            return "base_top"
        if any(k in name_blob for k in ("sneaker", "boot", "shoe", "loafer", "sandal")):
            return "shoes"
        return None

    # Prefer evidence from name/category over a stale baked "outerwear" role.
    from_name = _from_name()
    layering = tags.get("layering_role")
    if isinstance(layering, str) and layering in _LAYERING_TO_ROLE:
        return _LAYERING_TO_ROLE[layering]

    for candidate in (
        tags.get("category"),
        category,
        normalize_category_label(tags.get("subcategory")),
        normalize_category_label(category),
    ):
        if not candidate:
            continue
        mapped = ROLE_FROM_CATEGORY.get(str(candidate)) or ROLE_FROM_CATEGORY.get(
            normalize_category_label(str(candidate)) or ""
        )
        if mapped:
            # If taxonomy says top but name screams jacket, trust name.
            if mapped != "outerwear" and from_name == "outerwear":
                return from_name
            if mapped == "outerwear" and from_name and from_name != "outerwear":
                return from_name
            return mapped

    if from_name:
        return from_name

    explicit = tags.get("role")
    if isinstance(explicit, str) and explicit.strip():
        # Ignore legacy default outerwear when we have no confirming signal.
        if explicit.strip() != "outerwear" or not name_blob:
            return explicit.strip()
        if any(k in name_blob for k in ("coat", "jacket", "parka", "blazer", "outer")):
            return "outerwear"

    inferred = infer_category_from_text(name, tags.get("name"), tags.get("subcategory"))
    if inferred:
        mapped = ROLE_FROM_CATEGORY.get(inferred)
        if mapped:
            return mapped

    return default

_COLOR_FAMILY_KEYS: list[tuple[str, str]] = [
    ("navy", "Navy"),
    ("black", "Black"),
    ("white", "White"),
    ("cream", "White"),
    ("off-white", "White"),
    ("grey", "Grey"),
    ("gray", "Grey"),
    ("beige", "Beige"),
    ("camel", "Beige"),
    ("tan", "Beige"),
    ("brown", "Brown"),
    ("olive", "Green"),
    ("green", "Green"),
    ("blue", "Blue"),
]

_MATERIAL_KEYS = ("cotton", "wool", "merino", "down", "nylon", "polyester", "fleece", "linen", "silk")


def host_of_url(url: str | None) -> str | None:
    if not url:
        return None
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return None
    if not host:
        return None
    return host.removeprefix("www.") or None


def color_family(name: str | None) -> str:
    raw = (name or "Default").strip()
    low = raw.lower()
    for key, family in _COLOR_FAMILY_KEYS:
        if key in low:
            return family
    return raw[:1].upper() + raw[1:] if raw else "Default"


def material_tags_from(tags: dict[str, Any] | None, materials: Any = None) -> list[str]:
    out: list[str] = []
    if isinstance(tags, dict):
        raw = tags.get("materialTags") or tags.get("materials") or []
        if isinstance(raw, list):
            out.extend(str(x) for x in raw if x)
        elif isinstance(raw, str):
            out.append(raw)
    if isinstance(materials, list):
        out.extend(str(x) for x in materials if x)
    elif isinstance(materials, str):
        out.append(materials)
    # Normalize to facet-friendly labels
    normalized: list[str] = []
    for item in out:
        low = item.lower()
        hit = next((m.title() for m in _MATERIAL_KEYS if m in low), None)
        if hit and hit not in normalized:
            normalized.append(hit)
        elif item and item not in normalized and not hit:
            normalized.append(item)
    return normalized


def _ts_ms(value: datetime | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value.timestamp() * 1000)
    except Exception:
        return None


def product_from_item(item: CatalogItem) -> dict[str, Any]:
    """Return the figura-web Product shape for a catalog row."""
    tags = item.tags or {}
    web = tags.get("web_product")
    store_domain = host_of_url(item.product_url)
    added_at = _ts_ms(getattr(item, "created_at", None)) or _ts_ms(
        getattr(item, "updated_at", None)
    )

    if isinstance(web, dict) and web.get("id"):
        out = dict(web)
        out["id"] = item.external_id
        if item.product_url:
            out["url"] = item.product_url
        out.setdefault("storeDomain", store_domain)
        if not out.get("storeDomain"):
            out["storeDomain"] = store_domain
        if added_at is not None:
            out["addedAt"] = out.get("addedAt") or added_at
        # Recompute role/category so stale baked web_product (old outerwear default)
        # does not stick forever.
        out["role"] = role_from_tags_and_category(
            tags=tags if isinstance(tags, dict) else None,
            category=item.category or out.get("category"),
            name=item.name or out.get("name"),
        )
        if item.category:
            out["category"] = item.category
        elif not out.get("category") or out.get("category") == "Other":
            inferred = infer_category_from_text(item.name or out.get("name"))
            if inferred:
                out["category"] = inferred
        # Normalize colors for filters
        colors = out.get("colors") or []
        if colors and isinstance(colors, list):
            fixed = []
            for c in colors:
                if not isinstance(c, dict):
                    continue
                name = c.get("name") or item.primary_color or "Default"
                fixed.append(
                    {
                        **c,
                        "name": name,
                        "family": c.get("family")
                        if c.get("family") in {f for _, f in _COLOR_FAMILY_KEYS}
                        else color_family(name),
                    }
                )
            out["colors"] = fixed
        mats = out.get("materialTags")
        if not mats:
            out["materialTags"] = material_tags_from(
                tags if isinstance(tags, dict) else None, out.get("materials")
            )
        out.setdefault("yourSize", None)
        return out

    images = [item.image_url] if item.image_url else []
    color_name = item.primary_color or "Default"
    family = color_family(color_name)
    sizes = [{"label": s, "stock": "unknown"} for s in (item.sizes or DEFAULT_SIZE_LABELS)]
    price = None
    if item.price is not None:
        price = {"amount": item.price, "currency": item.currency or "SEK"}
    materials = tags.get("materials") if isinstance(tags, dict) else None
    host_tag = tags.get("host") if isinstance(tags, dict) else None
    brand_fallback = None
    raw_host = str(host_tag or store_domain or "").strip()
    if raw_host:
        label = raw_host.lower()
        if "://" in label:
            label = label.split("://", 1)[1]
        label = label.split("/", 1)[0]
        if label.startswith("www."):
            label = label[4:]
        label = label.split(".", 1)[0].replace("-", " ").replace("_", " ").strip()
        if label:
            brand_fallback = label.title()
    brand = (item.brand or "").strip() or brand_fallback or "Store"
    return {
        "id": item.external_id,
        "name": item.name or "Untitled",
        "brand": brand,
        "store": brand,
        "storeDomain": store_domain,
        "url": item.product_url,
        "category": item.category
        or (tags.get("category") if isinstance(tags, dict) else None)
        or "Other",
        "role": role_from_tags_and_category(
            tags=tags if isinstance(tags, dict) else None,
            category=item.category,
            name=item.name,
        ),
        "price": price,
        "images": images,
        "colors": [
            {
                "name": color_name,
                "swatch": "#888",
                "family": family,
                "images": images or None,
            }
        ],
        "sizes": sizes,
        "description": tags.get("description") if isinstance(tags, dict) else None,
        "materials": materials,
        "care": tags.get("care") if isinstance(tags, dict) else None,
        "sizeGuideUrl": tags.get("sizeGuideUrl") if isinstance(tags, dict) else None,
        "materialTags": material_tags_from(
            tags if isinstance(tags, dict) else None, materials
        ),
        "imported": bool(tags.get("imported")) if isinstance(tags, dict) else False,
        "yourSize": None,
        "addedAt": added_at,
        "hidden": False,
    }


def product_from_link(
    link: Any,
    *,
    external_id: str | None = None,
) -> dict[str, Any]:
    """Map an ingest LinkItem to the web Product shape."""
    url = getattr(link, "canonical_url", None) or ""
    images = list(getattr(link, "images", None) or [])
    color_name = None
    tags = getattr(link, "tags", None) or {}
    if isinstance(tags, dict):
        color_name = tags.get("primary_color") or tags.get("color")
    color_name = color_name or "Default"
    sizes_raw = getattr(link, "sizes", None) or DEFAULT_SIZE_LABELS
    sizes = [{"label": s, "stock": "unknown"} for s in sizes_raw]
    price = None
    if getattr(link, "price", None) is not None:
        price = {
            "amount": float(link.price),
            "currency": getattr(link, "currency", None) or "SEK",
        }
    pid = external_id or f"link-{getattr(link, 'id', new_fallback_id())}"
    name = getattr(link, "name", None) or "Imported item"
    category = None
    if isinstance(tags, dict):
        category = tags.get("category")
    if not category:
        category = infer_category_from_text(name, getattr(link, "description", None))
    return {
        "id": pid,
        "name": name,
        "brand": getattr(link, "brand", None) or getattr(link, "retailer", None) or "Store",
        "store": getattr(link, "retailer", None)
        or getattr(link, "brand", None)
        or "Store",
        "storeDomain": host_of_url(url),
        "url": url,
        "category": category or "Other",
        "role": role_from_tags_and_category(
            tags=tags if isinstance(tags, dict) else None,
            category=category,
            name=name,
        ),
        "price": price,
        "images": images,
        "colors": [
            {
                "name": color_name,
                "swatch": "#888",
                "family": color_family(str(color_name)),
                "images": images or None,
            }
        ],
        "sizes": sizes,
        "description": getattr(link, "description", None),
        "materialTags": material_tags_from(tags if isinstance(tags, dict) else None),
        "imported": True,
        "importedFrom": url,
        "yourSize": None,
        "addedAt": int(__import__("time").time() * 1000),
        "hidden": False,
    }


def new_fallback_id() -> str:
    from app.core.ids import new_id

    return str(new_id())


def facets_from_products(products: list[dict[str, Any]]) -> dict[str, Any]:
    def uniq(values: list[str]) -> list[str]:
        return sorted({v for v in values if v})

    colors = uniq(
        [
            (c.get("family") or c.get("name") or "")
            for p in products
            for c in (p.get("colors") or [])
            if isinstance(c, dict)
        ]
    )
    materials = uniq(
        [m for p in products for m in (p.get("materialTags") or []) if m]
    )
    return {
        "category": uniq([p.get("category") or "" for p in products]),
        "brand": uniq([p.get("brand") or "" for p in products]),
        "store": uniq([p.get("store") or "" for p in products]),
        "color": colors
        or ["Black", "White", "Grey", "Beige", "Brown", "Green", "Blue", "Navy"],
        "material": materials
        or ["Cotton", "Wool", "Down", "Nylon", "Polyester", "Fleece"],
        "colorSwatch": {
            "Black": "#111",
            "White": "#f4f4f2",
            "Grey": "#8d9096",
            "Beige": "#cdb894",
            "Brown": "#5a4334",
            "Green": "#56604a",
            "Blue": "#3a4f6a",
            "Navy": "#1c2740",
        },
    }


def slot_from_role(role: str | None) -> str:
    """Map frontend outfit roles → outfits module slots (VALID_SLOTS)."""
    mapping = {
        "outerwear": "outerwear",
        "mid_top": "top",
        "base_top": "top",
        "top": "top",
        "mid": "top",
        "base": "top",
        "bottom": "bottom",
        "one_piece": "top",
        "dress": "top",
        "shoes": "shoes",
        "footwear": "shoes",
        "bag": "bag",
        "accessory": "accessory",
    }
    return mapping.get((role or "").strip(), "top")
