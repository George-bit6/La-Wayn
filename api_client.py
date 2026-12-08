"""Restaurant discovery from OpenStreetMap: Overpass first, Photon as a fallback.

Overpass returns full OSM tags (cuisine, diet, opening hours) and searches an exact
meter radius. Its public servers are often busy, so several mirrors are tried with
short timeouts before falling back to Photon, which is fast but returns no cuisine
or diet tags and at most 50 places.
"""
import json
import logging
import math
import os
import ssl
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

PHOTON_REVERSE_URL = "https://photon.komoot.io/reverse"
OVERPASS_URLS = tuple(filter(None, os.environ.get("OVERPASS_URLS", "").split(","))) or (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)
OVERPASS_TIMEOUT = 12  # seconds per mirror
USER_AGENT = "LaWaynMVP/1.0 (restaurant discovery)"

RESTAURANT_AMENITIES = ("restaurant", "fast_food", "cafe", "food_court")
# Photon returns at most this many features per request, nearest first.
PHOTON_MAX_RESULTS = 50
OSM_TYPES = {"n": "node", "w": "way", "r": "relation", "node": "node", "way": "way", "relation": "relation"}

# Raw Overpass results per pin, reused for any radius up to the one fetched.
CACHE_TTL = 600
_cache, _cache_lock = {}, threading.Lock()
# Mirrors that just failed are skipped for a while so a busy Overpass doesn't stall every request.
MIRROR_COOLDOWN = 120
_failed_at = {}


def _ssl_context():
    """Use system trust roots, with the MSYS2 CA bundle as a Windows fallback."""
    context = ssl.create_default_context()
    if context.get_ca_certs():
        return context

    # MSYS2's UCRT Python can have an empty OpenSSL trust store even when the
    # distribution CA bundle is installed at the MSYS root.
    msys_bundle = Path(sys.base_prefix).parent / "usr" / "ssl" / "cert.pem"
    if msys_bundle.is_file():
        return ssl.create_default_context(cafile=str(msys_bundle))
    return context


def _get_json(request, timeout):
    with urllib.request.urlopen(request, timeout=timeout, context=_ssl_context()) as response:
        return json.loads(response.read().decode("utf-8"))


# ── Sources: each returns raw records {osm_type, osm_id, lat, lon, tags} ──

def _overpass_raw(lat, lon, radius_m):
    key = (round(lat, 5), round(lon, 5))
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] >= radius_m and time.time() - hit[2] < CACHE_TTL:
            return hit[1]
    amenities = "|".join(RESTAURANT_AMENITIES)
    query = (f'[out:json][timeout:{OVERPASS_TIMEOUT}];'
             f'nwr(around:{int(radius_m)},{lat},{lon})["amenity"~"^({amenities})$"]["name"];'
             'out center tags;')
    body = urllib.parse.urlencode({"data": query}).encode()
    errors = []
    now = time.time()
    for url in OVERPASS_URLS:
        if now - _failed_at.get(url, 0) < MIRROR_COOLDOWN:
            errors.append(f"{url}: cooling down after a recent failure")
            continue
        request = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            payload = _get_json(request, OVERPASS_TIMEOUT + 3)
        except Exception as exc:  # timeouts, 429/504 from busy mirrors, HTML error pages
            _failed_at[url] = time.time()
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
            continue
        if "elements" not in payload or payload.get("remark", "").startswith("runtime error"):
            _failed_at[url] = time.time()
            errors.append(f"{url}: {payload.get('remark', 'no elements in response')}")
            continue
        _failed_at.pop(url, None)
        records = []
        for element in payload["elements"]:
            point = element.get("center") or element
            if "lat" not in point or "lon" not in point:
                continue
            records.append({"osm_type": element["type"], "osm_id": element["id"],
                            "lat": float(point["lat"]), "lon": float(point["lon"]), "tags": element.get("tags", {})})
        with _cache_lock:
            _cache[key] = (radius_m, records, time.time())
        return records
    raise RuntimeError("All Overpass servers failed: " + " | ".join(errors))


def _photon_raw(lat, lon, radius_m, timeout=20):
    params = [
        ("lon", lon),
        ("lat", lat),
        ("radius", max(1, math.ceil(radius_m / 1000))),
        ("distance_sort", "true"),
        ("limit", 100),
        ("lang", "en"),
    ]
    params.extend(("osm_tag", f"amenity:{amenity}") for amenity in RESTAURANT_AMENITIES)
    url = f"{PHOTON_REVERSE_URL}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    payload = _get_json(request, timeout)
    records = []
    for feature in payload.get("features", []):
        properties = feature.get("properties", {})
        point = feature.get("geometry", {}).get("coordinates", [])
        if len(point) < 2:
            continue
        extra = properties.get("extra") or {}
        tags = {**extra, "name": properties.get("name"), "amenity": properties.get("osm_value") or "restaurant",
                "addr:housenumber": properties.get("housenumber"), "addr:street": properties.get("street"),
                "addr:city": properties.get("city") or properties.get("locality")}
        for key in ("cuisine", "diet:vegetarian", "diet:halal", "opening_hours"):
            if properties.get(key):
                tags[key] = properties[key]
        records.append({"osm_type": properties.get("osm_type") or "N", "osm_id": properties.get("osm_id"),
                        "lat": float(point[1]), "lon": float(point[0]), "tags": tags})
    return records


def find_restaurants(lat, lon, radius_m, cuisines=None, vegetarian=False,
                     halal=False, open_now=False, weekday=None,
                     minute_of_day=None, timeout=20):
    """Return (places, source) where source is "overpass" or "photon"."""
    try:
        records, source = _overpass_raw(lat, lon, radius_m), "overpass"
    except Exception as exc:
        log.warning("Falling back to Photon: %s", exc)
        try:
            records = _photon_raw(lat, lon, radius_m, timeout)
        except TimeoutError:
            log.warning("Photon request timed out; retrying with a longer timeout")
            records = _photon_raw(lat, lon, radius_m, timeout * 2)
        source = "photon"
    places = _normalize(records, lat, lon, radius_m, cuisines, vegetarian, halal, open_now, weekday, minute_of_day)
    return places, source


def search_restaurants(lat, lon, radius_m, cuisines=None, vegetarian=False,
                       halal=False, open_now=False, weekday=None,
                       minute_of_day=None, timeout=20):
    """Find nearby OSM food places and normalize them for the app's deck."""
    return find_restaurants(lat, lon, radius_m, cuisines, vegetarian, halal, open_now,
                            weekday, minute_of_day, timeout)[0]


def _normalize(records, lat, lon, radius_m, cuisines, vegetarian, halal, open_now, weekday, minute_of_day):
    wanted = {item.lower() for item in (cuisines or [])}
    found, seen = [], set()
    for record in records:
        tags = record["tags"]
        if not tags.get("name"):
            continue
        rlat, rlon = record["lat"], record["lon"]
        distance = round(_distance(lat, lon, rlat, rlon))
        if distance > radius_m:
            continue

        raw_cuisine = str(tags.get("cuisine") or "")
        cuisine = raw_cuisine.replace(";", ", ").replace("_", " ")
        cuisine_parts = {part.strip().lower().replace(" ", "_")
                         for part in raw_cuisine.split(";") if part.strip()}
        if wanted and not wanted.intersection(cuisine_parts):
            continue

        vegetarian_tag = str(tags.get("diet:vegetarian") or "")
        halal_tag = str(tags.get("diet:halal") or "")
        if vegetarian and vegetarian_tag not in ("yes", "only", "limited"):
            continue
        if halal and halal_tag not in ("yes", "only", "limited"):
            continue

        opening_hours = str(tags.get("opening_hours") or "")
        if open_now and opening_hours and not _is_open(opening_hours, weekday, minute_of_day):
            continue

        osm_type = OSM_TYPES.get(str(record["osm_type"] or "n").lower(), "node")
        osm_id = record["osm_id"]
        # Keep the key format stable ("osm-n-123") so places dedupe across sources.
        key = f"osm-{osm_type[0]}-{osm_id}" if osm_id is not None else f"osm-{rlat}-{rlon}"
        if key in seen:
            continue
        seen.add(key)

        address = ", ".join(filter(None, [
            " ".join(filter(None, [tags.get("addr:housenumber"), tags.get("addr:street")])),
            tags.get("addr:city"),
        ]))
        found.append({
            "osm_id": key,
            "name": tags["name"],
            "cuisine": cuisine or "Local food",
            "cuisine_keys": sorted(cuisine_parts),
            "category": str(tags.get("amenity") or "restaurant").replace("_", " ").title(),
            "lat": rlat,
            "lon": rlon,
            "distance_m": distance,
            "address": address,
            "opening_hours": opening_hours,
            "is_vegetarian": vegetarian_tag,
            "is_halal": halal_tag,
            "osm_url": f"https://www.openstreetmap.org/{osm_type}/{osm_id}" if osm_id is not None else "",
        })
    return sorted(found, key=lambda item: (item["distance_m"], item["name"].lower()))


def _distance(lat1, lon1, lat2, lon2):
    radius = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return radius * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _is_open(hours, weekday, minute):
    """Best-effort evaluator for common OSM weekday and HH:MM ranges."""
    if weekday not in range(7) or minute not in range(1440) or not hours:
        return False
    if hours.strip() == "24/7":
        return True
    day_names = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
    today = day_names[weekday]
    for rule in hours.split(";"):
        rule = rule.strip()
        if not rule or "off" in rule.lower() or "closed" in rule.lower():
            continue
        day_part, time_part = "", rule
        if " " in rule:
            day_part, time_part = rule.split(None, 1)
        days = set(day_names)
        if day_part:
            days = set()
            for span in day_part.split(","):
                span = span.strip()
                if "-" in span:
                    first, last = span.split("-", 1)
                    if first not in day_names or last not in day_names:
                        continue
                    i, end = day_names.index(first), day_names.index(last)
                    while True:
                        days.add(day_names[i])
                        if i == end:
                            break
                        i = (i + 1) % 7
                elif span in day_names:
                    days.add(span)
        if today not in days:
            continue
        for interval in time_part.split(","):
            if "-" not in interval:
                continue
            start, end = interval.strip().split("-", 1)
            try:
                a = int(start[:2]) * 60 + int(start[3:5])
                b = int(end[:2]) * 60 + int(end[3:5])
            except (ValueError, IndexError):
                continue
            if a <= minute < b or (b < a and minute >= a):
                return True
    return False
