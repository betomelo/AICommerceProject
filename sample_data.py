"""Regenerate the sample CSVs in /data with fresh timestamps: python -m src.sample_data

Run this right before a demo; fresh rows are stamped "now" so they pass the 60-minute check.
Each store has a few deliberately dirty rows (marked in the comments below).
"""
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
HEADER = ["store_id", "store_name", "zip", "sku", "name", "size", "price", "currency", "stock", "updated_at",
          "category", "attributes"]

CATEGORY = {"SH": "footwear", "AP": "apparel", "AC": "accessories"}
ATTRS = {"SH200": "waterproof,trail", "SH600": "waterproof,trail", "SH500": "waterproof", "AP100": "moisture-wicking",
         "AP700": "merino,organic", "AC100": "bpa-free,recycled", "AC500": "recycled"}


ORG = "organic,non-gmo"
GROCERY = {  # sku: (category, attributes)
    "GR100": ("fruit", ORG), "GR110": ("fruit", ORG), "GR120": ("fruit", "non-gmo"), "GR130": ("fruit", ORG),
    "GR140": ("fruit", "non-gmo"), "GR150": ("fruit", "local"), "GR200": ("vegetables", ORG),
    "GR210": ("vegetables", ORG), "GR220": ("vegetables", "non-gmo"), "GR230": ("vegetables", "local"),
    "GR300": ("dairy", "organic"), "GR310": ("dairy", "free-range,organic"), "GR400": ("bakery", "vegan"),
    "GR410": ("bakery", ""), "GR500": ("pantry", "non-gmo,gluten-free"), "GR510": ("pantry", "non-gmo"),
}


def extra(sku: str) -> list:
    if sku in GROCERY:
        return list(GROCERY[sku])
    return [CATEGORY.get(sku[:2], ""), ATTRS.get(sku, "")]


STORES = {
    "store_a": ("Boston Running Co", "02115"),
    "store_b": ("Back Bay Sports", "02116"),
    "store_c": ("Cambridge Outfitters", "02139"),
    "store_d": ("Green Grocer", "02118"),
}

# (sku, name, size, price, stock) clean-ish inventory per store
INVENTORY = {
    "store_a": [
        ("SH100", "Nimbus Running Shoes", "8", 129.99, 4), ("SH100", "Nimbus Running Shoes", "9", 129.99, 6),
        ("SH100", "Nimbus Running Shoes", "10", 129.99, 0), ("SH200", "Trail Blazer Running Shoes", "9", 99.5, 3),
        ("SH200", "Trail Blazer Running Shoes", "11", 99.5, 2), ("SH300", "Court Classic Sneakers", "9", 74.0, 5),
        ("AP100", "Dri-Fit Running Shirt", "M", 34.0, 12), ("AP100", "Dri-Fit Running Shirt", "L", 34.0, 0),
        ("AP200", "Windbreaker Jacket", "M", 89.0, 3), ("AP300", "Compression Tights", "S", 49.0, 7),
        ("AC100", "Insulated Water Bottle", "", 22.0, 30), ("AC200", "Running Cap", "", 18.0, 15),
        ("AC300", "Reflective Armband", "", 12.5, 0), ("AC400", "Sport Socks 3-Pack", "L", 16.0, 25),
        ("AC500", "Hydration Belt", "", 28.0, 8),
    ],
    "store_b": [
        ("SH100", "Nimbus Running Shoes", "9", 134.99, 2), ("SH100", "Nimbus Running Shoes", "10", 134.99, 5),
        ("SH400", "Road Racer Running Shoes", "9", 119.0, 4), ("SH400", "Road Racer Running Shoes", "8", 119.0, 0),
        ("SH500", "Hiking Boots", "10", 149.0, 3), ("SH500", "Hiking Boots", "11", 149.0, 1),
        ("AP100", "Dri-Fit Running Shirt", "S", 36.0, 9), ("AP400", "Fleece Hoodie", "L", 64.0, 6),
        ("AP500", "Yoga Pants", "M", 52.0, 10), ("AP600", "Rain Jacket", "L", 95.0, 0),
        ("AC100", "Insulated Water Bottle", "", 24.0, 20), ("AC600", "Gym Duffel Bag", "", 45.0, 5),
        ("AC700", "Yoga Mat", "", 30.0, 11), ("AC800", "Fitness Tracker Band", "", 59.0, 4),
        ("AC900", "Sport Sunglasses", "", 39.0, 7),
    ],
    "store_c": [
        ("SH600", "Summit Trail Running Shoes", "9", 109.0, 5), ("SH600", "Summit Trail Running Shoes", "10", 109.0, 3),
        ("SH700", "Everyday Walking Shoes", "8", 79.0, 8), ("SH700", "Everyday Walking Shoes", "9", 79.0, 0),
        ("AP700", "Merino Base Layer", "M", 72.0, 4), ("AP800", "Hiking Shorts", "L", 44.0, 6),
        ("AP900", "Puffer Vest", "M", 98.0, 2), ("AP900", "Puffer Vest", "L", 98.0, 0),
        ("AC100", "Insulated Water Bottle", "", 26.0, 14), ("AC1000", "Trekking Poles", "", 65.0, 6),
        ("AC1100", "Headlamp", "", 32.0, 9), ("AC1200", "Wool Beanie", "", 21.0, 18),
        ("AC1300", "Daypack 20L", "", 55.0, 5), ("AC1400", "Trail Gaiters", "", 27.0, 0),
    ],
    "store_d": [  # grocery: no sizes
        ("GR100", "Organic Apples", "", 4.99, 12), ("GR110", "Organic Bananas", "", 2.49, 30),
        ("GR120", "Seedless Grapes", "", 5.49, 9), ("GR130", "Organic Strawberries", "", 6.99, 0),
        ("GR140", "Navel Oranges", "", 3.99, 20), ("GR150", "Local Pears", "", 3.49, 14),
        ("GR200", "Organic Kale", "", 3.29, 11), ("GR210", "Organic Carrots", "", 2.79, 25),
        ("GR220", "Roma Tomatoes", "", 2.99, 18), ("GR230", "Local Spinach", "", 3.99, 0),
        ("GR300", "Organic Whole Milk", "", 5.29, 16), ("GR310", "Free-Range Eggs", "", 6.49, 22),
        ("GR400", "Vegan Sourdough Loaf", "", 7.5, 6), ("GR410", "Blueberry Muffins 4-Pack", "", 8.0, 0),
        ("GR500", "Non-GMO Corn Chips", "", 4.5, 40), ("GR510", "Non-GMO Popcorn Kernels", "", 3.75, 15),
    ],
}


def build_rows(store_id: str, now: datetime) -> list[list]:
    name, zip_ = STORES[store_id]
    fresh = (now - timedelta(minutes=5)).isoformat(timespec="seconds")
    rows = [[store_id, name, zip_, sku, n, size, price, "USD", stock, fresh, *extra(sku)]
            for sku, n, size, price, stock in INVENTORY[store_id]]

    def row(sku, n, size, price, currency, stock, ts):
        return [store_id, name, zip_, sku, n, size, price, currency, stock, ts, *extra(sku)]

    stale = (now - timedelta(days=3)).isoformat(timespec="seconds")
    # --- deliberately dirty rows ---
    if store_id == "store_a":
        rows += [
            row("BAD1", "Negative Price Socks", "M", -5.0, "USD", 10, fresh),       # negative price
            row("BAD2", "No Currency Cap", "", 15.0, "", 10, fresh),                 # missing currency
            row("BAD3", "Fake Currency Belt", "", 20.0, "XYZ", 10, fresh),           # invalid currency
            row("SH100", "Nimbus Running Shoes", "9", 129.99, "USD", 99, fresh),     # duplicate SKU+size
        ]
    elif store_id == "store_b":
        rows += [
            row("BAD4", "Fractional Stock Mat", "", 20.0, "USD", "2.5", fresh),      # non-integer stock
            row("BAD5", "Negative Stock Hat", "", 20.0, "USD", -3, fresh),           # negative stock
            row("BAD6", "Stale Old Stock Shoes", "9", 89.0, "USD", 5, stale),        # stale updated_at
            row("AP100", "Dri-Fit Running Shirt", "S", 36.0, "USD", 50, fresh),      # duplicate SKU+size
        ]
    elif store_id == "store_d":
        rows += [
            row("BAD10", "Negative Price Melon", "", -2.0, "USD", 5, fresh),        # negative price
            row("BAD11", "Euro-ish Cheese", "", 9.0, "EURO", 5, fresh),              # invalid currency
            row("GR100", "Organic Apples", "", 4.99, "USD", 70, fresh),              # duplicate SKU+size
            row("GR900", "Old Peaches", "", 3.5, "USD", 8, stale),                   # stale updated_at
        ]
    else:
        rows += [
            row("BAD7", "Zero Price Gloves", "M", 0, "USD", 4, fresh),               # price not > 0
            row("BAD8", "Word Stock Scarf", "", 19.0, "USD", "lots", fresh),         # non-integer stock
            row("BAD9", "Stale Trail Shoes", "10", 99.0, "USD", 3, stale),           # stale updated_at
            row("", "Missing SKU Item", "", 10.0, "USD", 1, fresh),                  # missing required field
        ]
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


if __name__ == "__main__":
    main()
