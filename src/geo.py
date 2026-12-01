"""Simulated geolocation: a small built-in table of Greater Boston zips/cities. No geocoding API.

Coordinates are approximate centroids, good enough for a demo. To go beyond Boston, extend the
tables below (or replace resolve_location with a real geocoder / the chat platform's location).
"""
import math
import re

ZIP_COORDS = {  # zip -> (lat, lon)
    "02108": (42.3570, -71.0640), "02110": (42.3568, -71.0516), "02111": (42.3503, -71.0603),
    "02114": (42.3626, -71.0689), "02115": (42.3427, -71.0925), "02116": (42.3503, -71.0743),
    "02118": (42.3396, -71.0728), "02127": (42.3380, -71.0450), "02134": (42.3562, -71.1318),
    "02138": (42.3814, -71.1338), "02139": (42.3625, -71.1030), "02144": (42.3996, -71.1224),
    "02215": (42.3470, -71.1000), "02446": (42.3418, -71.1212),
}

CITY_COORDS = {  # city -> (lat, lon)
    "boston": (42.3601, -71.0589), "cambridge": (42.3736, -71.1097),
    "brookline": (42.3318, -71.1212), "somerville": (42.3876, -71.0995),
}


def resolve_location(text: str):
    """'Boston, MA' / 'cambridge' / '02118' -> (lat, lon), or None if unknown."""
    t = text.strip().lower()
    m = re.search(r"\b\d{5}\b", t)
    if m:
        return ZIP_COORDS.get(m.group())
    city = re.sub(r"[,\s]*(ma|mass|massachusetts)\.?$", "", t).strip()
    return CITY_COORDS.get(city)


def zip_coords(zip_code: str):
    return ZIP_COORDS.get((zip_code or "").strip())


def miles_between(a: tuple, b: tuple) -> float:
    """Haversine distance in miles."""
    (lat1, lon1), (lat2, lon2) = a, b
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 3958.8 * 2 * math.asin(math.sqrt(h))
