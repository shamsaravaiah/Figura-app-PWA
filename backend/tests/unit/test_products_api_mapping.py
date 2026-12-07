from app.modules.catalog.service import gender_from_category_path, map_product_to_import_item


def test_gender_from_category_path():
    assert gender_from_category_path("Man / Till erbjudandet") == "men"
    assert gender_from_category_path("Kvinna / Klänningar") == "women"
    assert gender_from_category_path("Dam / Skor") == "women"
    assert gender_from_category_path("Herr / Jackor") == "men"
    assert gender_from_category_path("Kids / Shoes") == "unisex"
    assert gender_from_category_path(None) is None


def test_map_product_uses_source_url_not_blob():
    product = {
        "id": 1,
        "sku": "DS04",
        "name": "Matio",
        "description": "A jacket",
        "brand": "Acme",
        "currency": "SEK",
        "price": "749.00",
        "availability": None,
        "product_url": "https://www.johnells.se/p/matio",
        "category_id": 12,
        "category_path": "Man / Till erbjudandet",
        "images": [
            {
                "source_url": "https://cdn.example/public.jpg",
                "blob_url": "https://private.blob/secret.jpg",
                "position": 0,
            }
        ],
        "variants": [
            {"sku": "a", "size": "M"},
            {"sku": "b", "size": "L"},
            {"sku": "c", "size": "M"},
        ],
    }
    item = map_product_to_import_item(product, host="www.johnells.se", prefix=None)
    assert item is not None
    assert item.external_id == "www.johnells.se:1"
    assert item.name == "Matio"
    assert item.brand == "Acme"
    assert item.price == 749.0
    assert item.currency == "SEK"
    assert item.gender_target == "men"
    assert item.image_url == "https://cdn.example/public.jpg"
    assert item.sizes == ["M", "L"]
    assert item.in_stock is True
    assert item.tags is not None
    assert item.tags["sku"] == "DS04"
    assert item.tags["host"] == "www.johnells.se"
    assert item.tags["category"] == "Man"
    assert item.tags.get("outlet") is True


def test_map_product_brand_fallback_from_host():
    product = {
        "id": 2,
        "name": "Logo T-Shirt",
        "brand": None,
        "currency": "SEK",
        "price": "199",
        "product_url": "https://www.johnells.se/p/logo",
        "category_path": "Man / T-shirts",
        "images": [{"source_url": "https://cdn.example/tee.jpg"}],
        "variants": [],
    }
    item = map_product_to_import_item(product, host="www.johnells.se", prefix=None)
    assert item is not None
    assert item.brand == "Johnells"


def test_map_product_skips_outlet_placeholder_image():
    product = {
        "id": 3,
        "name": "Sale Tee",
        "brand": None,
        "currency": "SEK",
        "price": "99",
        "product_url": "https://www.johnells.se/p/sale",
        "category_path": "Man / Outlet",
        "images": [
            {"source_url": "https://cdn.example/outlet/placeholder.jpg"},
            {"source_url": "https://cdn.example/products/real-tee.jpg"},
        ],
        "variants": [],
    }
    item = map_product_to_import_item(product, host="www.johnells.se", prefix=None)
    assert item is not None
    assert item.image_url == "https://cdn.example/products/real-tee.jpg"
    assert item.brand == "Johnells"
    assert not item.tags.get("hidden")


def test_map_product_skips_overlay_uses_blob():
    product = {
        "id": 5,
        "name": "Logo T-Shirt",
        "brand": "Boss",
        "currency": "SEK",
        "price": "599",
        "product_url": "https://www.johnells.se/p/logo",
        "category_path": "Man / T-shirts",
        "images": [
            {
                "source_url": "https://www.johnells.se/M1/production/images/overlay/overlay6_sv-SE.png",
                "blob_url": "https://ingimg.example/catalog/real-logo.jpg",
            }
        ],
        "variants": [],
    }
    item = map_product_to_import_item(product, host="www.johnells.se", prefix=None)
    assert item is not None
    assert item.image_url == "https://ingimg.example/catalog/real-logo.jpg"
    assert not item.tags.get("hidden")


def test_map_product_hides_when_only_outlet_image():
    product = {
        "id": 4,
        "name": "Bad Sale",
        "brand": "X",
        "currency": "SEK",
        "price": "49",
        "product_url": "https://www.johnells.se/p/bad",
        "category_path": "Man / Outlet",
        "images": [{"source_url": "https://cdn.example/media/OUTLET.png"}],
        "variants": [],
    }
    item = map_product_to_import_item(product, host="www.johnells.se", prefix=None)
    assert item is not None
    assert item.tags.get("hidden") is True
    assert item.tags.get("hidden_reason") == "outlet_placeholder_image"
