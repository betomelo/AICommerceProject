"""Regenerate the sample CSVs in /data with fresh timestamps: python -m src.sample_data

Run this right before a demo; fresh rows are stamped "now" so they pass the freshness check.
Each store has a few deliberately dirty rows (marked in build_rows).
"""
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import sample_catalog

DATA = Path(__file__).resolve().parent.parent / "data"
HEADER = ["store_id", "store_name", "zip", "sku", "name", "size", "price", "currency", "stock", "updated_at",
          "category", "attributes", "color", "gender", "brand"]

STORES = {
    "store_a": ("Boston Running Co", "02115"),
    "store_b": ("Back Bay Sports", "02116"),
    "store_c": ("Cambridge Outfitters", "02139"),
    "store_d": ("Green Grocer", "02118"),
}
# Demo pickup addresses (made up). Merchants who sign up on the web portal use the address they enter.
STORE_ADDRESSES = {
    "store_a": "120 Huntington Ave, Boston, MA 02115",
    "store_b": "310 Newbury St, Boston, MA 02116",
    "store_c": "45 Mass Ave, Cambridge, MA 02139",
    "store_d": "580 Tremont St, Boston, MA 02118",
}
# Eight more departments (electronics, home, toys and baby, health and beauty, pets, books and office,
# auto and garden, fashion) live in sample_catalog.py.
STORES.update(sample_catalog.STORES)
STORE_ADDRESSES.update(sample_catalog.ADDRESSES)


# Sized/colored products:
# (sku, name, brand, gender, color, price, {size: stock}, category, attributes)
PRODUCTS = {
    "store_a": [
        ("SH100-BLU", "Nimbus Running Shoes", "Nimbus", "women", "blue", 129.99, {"7": 3, "8": 4, "9": 6, "10": 0}, "footwear", "running"),
        ("SH100-BLK", "Nimbus Running Shoes", "Nimbus", "men", "black", 129.99, {"9": 6, "10": 5, "11": 2, "12": 0}, "footwear", "running"),
        ("SH200-GRN", "Trail Blazer Running Shoes", "Trailhead", "men", "green", 99.5, {"9": 3, "10": 4, "11": 2}, "footwear", "waterproof,trail"),
        ("SH200-PNK", "Trail Blazer Running Shoes", "Trailhead", "women", "pink", 99.5, {"7": 2, "8": 3, "9": 4}, "footwear", "waterproof,trail"),
        ("SH310-PNK", "Kids Court Sneakers", "Courtline", "kids", "pink", 49.0, {"11": 3, "12": 4, "13": 2}, "footwear", ""),
        ("SH300-WHT", "Court Classic Sneakers", "Courtline", "unisex", "white", 74.0, {"8": 5, "9": 5, "10": 3}, "footwear", ""),
        ("AP100-RED", "Dri-Fit Running Shirt", "Nimbus", "women", "red", 34.0, {"S": 6, "M": 12, "L": 0}, "apparel", "moisture-wicking"),
        ("AP100-GRY", "Dri-Fit Running Shirt", "Nimbus", "men", "gray", 34.0, {"M": 10, "L": 8, "XL": 3}, "apparel", "moisture-wicking"),
        ("AP200-BLK", "Windbreaker Jacket", "Trailhead", "men", "black", 89.0, {"M": 3, "L": 2}, "apparel", "wind-resistant"),
        ("AP300-PRP", "Compression Tights", "Nimbus", "women", "purple", 49.0, {"S": 7, "M": 5}, "apparel", ""),
        ("AC100-BLU", "Insulated Water Bottle", "Hydra", "unisex", "blue", 22.0, {"": 30}, "accessories", "bpa-free,recycled"),
        ("AC200-BLK", "Running Cap", "Nimbus", "unisex", "black", 18.0, {"": 15}, "accessories", ""),
        ("AC300-YLW", "Reflective Armband", "Lumen", "unisex", "yellow", 12.5, {"": 0}, "accessories", "reflective"),
        ("AC400-WHT", "Sport Socks 3-Pack", "Courtline", "unisex", "white", 16.0, {"M": 25, "L": 20}, "accessories", ""),
        ("AC500-GRY", "Hydration Belt", "Hydra", "unisex", "gray", 28.0, {"": 8}, "accessories", "recycled"),
    ],
    "store_b": [
        ("SH100-BLU", "Nimbus Running Shoes", "Nimbus", "women", "blue", 134.99, {"7": 2, "8": 2, "9": 2, "10": 0}, "footwear", "running"),
        ("SH100-BLK", "Nimbus Running Shoes", "Nimbus", "men", "black", 134.99, {"9": 2, "10": 5, "11": 3}, "footwear", "running"),
        ("SH400-RED", "Road Racer Running Shoes", "Velo", "women", "red", 119.0, {"8": 4, "9": 4, "10": 0}, "footwear", "lightweight"),
        ("SH400-BLK", "Road Racer Running Shoes", "Velo", "men", "black", 119.0, {"9": 4, "10": 3, "11": 0}, "footwear", "lightweight"),
        ("SH500-BRN", "Hiking Boots", "Trailhead", "men", "brown", 149.0, {"10": 3, "11": 1}, "footwear", "waterproof"),
        ("SH500-TAN", "Hiking Boots", "Trailhead", "women", "tan", 149.0, {"7": 2, "8": 3, "9": 0}, "footwear", "waterproof"),
        ("AP100-BLU", "Dri-Fit Running Shirt", "Nimbus", "women", "blue", 36.0, {"S": 9, "M": 6}, "apparel", "moisture-wicking"),
        ("AP400-GRY", "Fleece Hoodie", "Courtline", "unisex", "gray", 64.0, {"M": 6, "L": 6, "XL": 0}, "apparel", ""),
        ("AP500-BLK", "Yoga Pants", "Zenfit", "women", "black", 52.0, {"S": 5, "M": 10, "L": 4}, "apparel", "stretch"),
        ("AP600-GRN", "Rain Jacket", "Trailhead", "women", "green", 95.0, {"M": 3, "L": 0}, "apparel", "waterproof"),
        ("AP650-NVY", "Rain Jacket", "Trailhead", "men", "navy", 95.0, {"M": 2, "L": 5, "XL": 3}, "apparel", "waterproof"),
        ("AC100-SLV", "Insulated Water Bottle", "Hydra", "unisex", "silver", 24.0, {"": 20}, "accessories", "bpa-free"),
        ("AC600-BLK", "Gym Duffel Bag", "Courtline", "unisex", "black", 45.0, {"": 5}, "accessories", ""),
        ("AC700-PRP", "Yoga Mat", "Zenfit", "unisex", "purple", 30.0, {"": 11}, "accessories", "non-slip"),
        ("AC800-BLK", "Fitness Tracker Band", "Pulse", "unisex", "black", 59.0, {"": 4}, "accessories", ""),
        ("AC900-BLK", "Sport Sunglasses", "Velo", "unisex", "black", 39.0, {"": 7}, "accessories", "polarized"),
    ],
    "store_c": [
        ("SH600-GRN", "Summit Trail Running Shoes", "Trailhead", "men", "green", 109.0, {"9": 5, "10": 3, "11": 2}, "footwear", "waterproof,trail"),
        ("SH600-BLU", "Summit Trail Running Shoes", "Trailhead", "women", "blue", 109.0, {"7": 3, "8": 4, "9": 5}, "footwear", "waterproof,trail"),
        ("SH700-GRY", "Everyday Walking Shoes", "Courtline", "unisex", "gray", 79.0, {"8": 8, "9": 0, "10": 4}, "footwear", "cushioned"),
        ("SH800-YLW", "Kids Trail Running Shoes", "Trailhead", "kids", "yellow", 55.0, {"10": 3, "11": 4, "12": 2, "13": 3, "2": 4, "3": 0}, "footwear", ""),
        ("AP700-OLV", "Merino Base Layer", "Trailhead", "men", "olive", 72.0, {"M": 4, "L": 3}, "apparel", "merino,organic"),
        ("AP700-PRP", "Merino Base Layer", "Trailhead", "women", "purple", 72.0, {"S": 3, "M": 4}, "apparel", "merino,organic"),
        ("AP800-KHK", "Hiking Shorts", "Trailhead", "men", "khaki", 44.0, {"M": 6, "L": 6, "XL": 2}, "apparel", "quick-dry"),
        ("AP900-BLK", "Puffer Vest", "Trailhead", "women", "black", 98.0, {"S": 2, "M": 3, "L": 0}, "apparel", "insulated"),
        ("AP900-NVY", "Puffer Vest", "Trailhead", "men", "navy", 98.0, {"M": 2, "L": 4}, "apparel", "insulated"),
        ("AC100-GRN", "Insulated Water Bottle", "Hydra", "unisex", "green", 26.0, {"": 14}, "accessories", "bpa-free,recycled"),
        ("AC1000-BLK", "Trekking Poles", "Trailhead", "unisex", "black", 65.0, {"": 6}, "accessories", "lightweight"),
        ("AC1100-BLK", "Headlamp", "Lumen", "unisex", "black", 32.0, {"": 9}, "accessories", "rechargeable"),
        ("AC1200-GRY", "Wool Beanie", "Trailhead", "unisex", "gray", 21.0, {"": 18}, "accessories", "merino"),
        ("AC1300-BLU", "Daypack 20L", "Trailhead", "unisex", "blue", 55.0, {"": 5}, "accessories", "recycled"),
        ("AC1400-GRN", "Trail Gaiters", "Trailhead", "unisex", "green", 27.0, {"": 0}, "accessories", "waterproof"),
    ],
    **sample_catalog.PRODUCTS,
}

# Grocery (no size/color/gender): (sku, name, price, stock, category, attributes)
GROCERY = [
    ("GR100", "Organic Apples", 4.99, 12, "fruit", "organic,non-gmo"),
    ("GR110", "Organic Bananas", 2.49, 30, "fruit", "organic,non-gmo"),
    ("GR120", "Seedless Grapes", 5.49, 9, "fruit", "non-gmo"),
    ("GR130", "Organic Strawberries", 6.99, 0, "fruit", "organic,non-gmo"),
    ("GR140", "Navel Oranges", 3.99, 20, "fruit", "non-gmo"),
    ("GR150", "Local Pears", 3.49, 14, "fruit", "local"),
    ("GR160", "Organic Blueberries", 5.99, 8, "fruit", "organic,non-gmo"),
    ("GR170", "Hass Avocados", 1.99, 24, "fruit", "non-gmo"),
    ("GR180", "Lemons", 0.99, 40, "fruit", "non-gmo"),
    ("GR190", "Ripe Mangoes", 2.49, 10, "fruit", "non-gmo"),
    ("GR195", "Local Watermelon", 6.5, 0, "fruit", "local"),
    ("GR200", "Organic Kale", 3.29, 11, "vegetables", "organic,non-gmo"),
    ("GR210", "Organic Carrots", 2.79, 25, "vegetables", "organic,non-gmo"),
    ("GR220", "Roma Tomatoes", 2.99, 18, "vegetables", "non-gmo"),
    ("GR230", "Local Spinach", 3.99, 0, "vegetables", "local"),
    ("GR240", "Local Cucumbers", 1.5, 20, "vegetables", "local"),
    ("GR250", "Bell Peppers", 2.5, 15, "vegetables", "non-gmo"),
    ("GR260", "Organic Broccoli", 2.99, 12, "vegetables", "organic,non-gmo"),
    ("GR300", "Organic Whole Milk", 5.29, 16, "dairy", "organic"),
    ("GR310", "Free-Range Eggs", 6.49, 22, "dairy", "free-range,organic"),
    ("GR320", "Greek Yogurt", 5.0, 9, "dairy", "high-protein"),
    ("GR330", "Sharp Cheddar Cheese", 6.5, 7, "dairy", ""),
    ("GR340", "Almond Milk", 4.5, 14, "dairy", "dairy-free,vegan,non-gmo"),
    ("GR350", "Oat Milk", 4.25, 0, "dairy", "dairy-free,vegan"),
    ("GR400", "Vegan Sourdough Loaf", 7.5, 6, "bakery", "vegan"),
    ("GR410", "Blueberry Muffins 4-Pack", 8.0, 0, "bakery", ""),
    ("GR420", "Gluten-Free Bread", 8.0, 5, "bakery", "gluten-free,vegan"),
    ("GR500", "Non-GMO Corn Chips", 4.5, 40, "pantry", "non-gmo,gluten-free"),
    ("GR510", "Non-GMO Popcorn Kernels", 3.75, 15, "pantry", "non-gmo"),
    ("GR520", "Organic Tofu", 3.5, 13, "pantry", "organic,vegan,non-gmo"),
    ("GR530", "Brown Rice", 4.0, 20, "pantry", "gluten-free,organic"),
    ("GR540", "Roasted Almonds", 7.5, 10, "pantry", "non-gmo,gluten-free"),
]


def build_rows(store_id: str, now: datetime) -> list[list]:
    name, zip_ = STORES[store_id]
    fresh = (now - timedelta(minutes=5)).isoformat(timespec="seconds")
    stale = (now - timedelta(days=3)).isoformat(timespec="seconds")

    def row(sku, n, size, price, currency, stock, ts, category="", attrs="", color="", gender="", brand=""):
        return [store_id, name, zip_, sku, n, size, price, currency, stock, ts, category, attrs, color, gender, brand]

    rows = []
    if store_id == "store_d":
        rows = [row(sku, n, "", price, "USD", stock, fresh, cat, attrs) for sku, n, price, stock, cat, attrs in GROCERY]
    else:
        for sku, n, brand, gender, color, price, sizes, cat, attrs in PRODUCTS[store_id]:
            rows += [row(sku, n, size, price, "USD", stock, fresh, cat, attrs, color, gender, brand)
                     for size, stock in sizes.items()]

    # --- deliberately dirty rows ---
    if store_id == "store_a":
        rows += [
            row("BAD1", "Negative Price Socks", "M", -5.0, "USD", 10, fresh),                          # negative price
            row("BAD2", "No Currency Cap", "", 15.0, "", 10, fresh),                                    # missing currency
            row("BAD3", "Fake Currency Belt", "", 20.0, "XYZ", 10, fresh),                              # invalid currency
            row("SH100-BLU", "Nimbus Running Shoes", "8", 129.99, "USD", 99, fresh, "footwear", "", "blue", "women", "Nimbus"),  # duplicate SKU+size
        ]
    elif store_id == "store_b":
        rows += [
            row("BAD4", "Fractional Stock Mat", "", 20.0, "USD", "2.5", fresh),                         # non-integer stock
            row("BAD5", "Negative Stock Hat", "", 20.0, "USD", -3, fresh),                              # negative stock
            row("BAD6", "Stale Old Stock Shoes", "9", 89.0, "USD", 5, stale, "footwear", "", "white", "men", "Velo"),  # stale updated_at
            row("AP100-BLU", "Dri-Fit Running Shirt", "S", 36.0, "USD", 50, fresh, "apparel", "", "blue", "women", "Nimbus"),  # duplicate
            row("BAD12", "Mystery Hoodie", "M", 40.0, "USD", 3, fresh, "apparel", "", "gray", "robot"),  # invalid gender
        ]
    elif store_id == "store_c":
        rows += [
            row("BAD7", "Zero Price Gloves", "M", 0, "USD", 4, fresh),                                  # price not > 0
            row("BAD8", "Word Stock Scarf", "", 19.0, "USD", "lots", fresh),                            # non-integer stock
            row("BAD9", "Stale Trail Shoes", "10", 99.0, "USD", 3, stale, "footwear", "", "brown", "men", "Trailhead"),  # stale
            row("", "Missing SKU Item", "", 10.0, "USD", 1, fresh),                                     # missing required field
        ]
    elif store_id == "store_d":
        rows += [
            row("BAD10", "Negative Price Melon", "", -2.0, "USD", 5, fresh),                            # negative price
            row("BAD11", "Euro-ish Cheese", "", 9.0, "EURO", 5, fresh),                                 # invalid currency
            row("GR100", "Organic Apples", "", 4.99, "USD", 70, fresh),                                 # duplicate SKU+size
            row("GR900", "Old Peaches", "", 3.5, "USD", 8, stale, "fruit", "non-gmo"),                  # stale updated_at
        ]
    else:
        rows += sample_catalog.dirty_rows(row, store_id, fresh, stale)
    return rows


def build_demo_upload(now: datetime) -> list[list]:
    """Catalog for the live web-portal upload demo (not preloaded). The portal overrides store_id/store_name."""
    d = sample_catalog.DEMO_UPLOAD
    fresh = (now - timedelta(minutes=5)).isoformat(timespec="seconds")

    def row(sku, n, size, price, currency, stock, ts, category="", attrs="", color="", gender="", brand=""):
        return [d["store_id"], d["store_name"], d["zip"], sku, n, size, price, currency, stock, ts,
                category, attrs, color, gender, brand]

    rows = []
    for sku, n, brand, gender, color, price, sizes, cat, attrs in d["products"]:
        rows += [row(sku, n, size, price, "USD", stock, fresh, cat, attrs, color, gender, brand)
                 for size, stock in sizes.items()]
    rows[6:6] = sample_catalog.demo_upload_dirty(row, fresh)[:2]   # mix the bad rows in, like a real export
    rows += sample_catalog.demo_upload_dirty(row, fresh)[2:]
    return rows


def main() -> None:
    now = datetime.now(timezone.utc)
    DATA.mkdir(exist_ok=True)
    for store_id in STORES:
        path = DATA / f"{store_id}.csv"
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            w.writerows(build_rows(store_id, now))
        print(f"wrote {path}")
    path = DATA / sample_catalog.DEMO_UPLOAD["file"]
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(build_demo_upload(now))
    print(f"wrote {path} (for the live upload demo; not preloaded)")


if __name__ == "__main__":
    main()
