"""Restaurant discovery through the Photon OpenStreetMap search API."""
import json
import math
import ssl
import sys
import urllib.parse
import urllib.request
from pathlib import Path


PHOTON_REVERSE_URL = "https://photon.komoot.io/reverse"
RESTAURANT_AMENITIES = ("restaurant", "fast_food", "cafe", "food_court")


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


def search_restaurants(lat, lon, radius_m, cuisines=None, vegetarian=False,
                       halal=False, open_now=False, weekday=None,
                       minute_of_day=None, timeout=20):
    """Find nearby OSM food places and normalize them for the app's deck."""
    features = []
    last_error = None
    for amenity in RESTAURANT_AMENITIES:
        params = [
            ("lon", lon),
            ("lat", lat),
            ("osm_tag", f"amenity:{amenity}"),
            ("radius", max(1, math.ceil(radius_m / 1000))),
            ("distance_sort", "true"),
            ("limit", 50),
            ("lang", "en"),
        ]
        url = f"{PHOTON_REVERSE_URL}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "LaWaynMVP/1.0 (restaurant discovery)", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=_ssl_context()) as response:
                features.extend(json.loads(response.read().decode("utf-8")).get("features", []))
        except Exception as exc:
            last_error = exc
    if not features and last_error:
        raise last_error
    payload = {"features": features}

    wanted = {item.lower() for item in (cuisines or [])}
    found, seen = [], set()
    for feature in payload.get("features", []):
        properties = feature.get("properties", {})
        point = feature.get("geometry", {}).get("coordinates", [])
        if len(point) < 2 or not properties.get("name"):
            continue

        rlon, rlat = float(point[0]), float(point[1])
        distance = round(_distance(lat, lon, rlat, rlon))
        if distance > radius_m:
            continue

        extra = properties.get("extra") or {}
        raw_cuisine = str(properties.get("cuisine") or extra.get("cuisine") or "")
        cuisine = raw_cuisine.replace(";", ", ").replace("_", " ")
        cuisine_parts = {part.strip().lower().replace(" ", "_")
                         for part in raw_cuisine.split(";") if part.strip()}
        if wanted and not wanted.intersection(cuisine_parts):
            continue

        vegetarian_tag = str(properties.get("diet:vegetarian") or extra.get("diet:vegetarian") or "")
        halal_tag = str(properties.get("diet:halal") or extra.get("diet:halal") or "")
        if vegetarian and vegetarian_tag not in ("yes", "only", "limited"):
            continue
        if halal and halal_tag not in ("yes", "only", "limited"):
            continue

        opening_hours = str(properties.get("opening_hours") or extra.get("opening_hours") or "")
        if open_now and not _is_open(opening_hours, weekday, minute_of_day):
            continue

        osm_type = str(properties.get("osm_type") or "N").lower()
        osm_id = properties.get("osm_id")
        key = f"osm-{osm_type}-{osm_id}" if osm_id is not None else f"photon-{rlat}-{rlon}"
        if key in seen:
            continue
        seen.add(key)

        amenity = properties.get("osm_value") or "restaurant"
        category = str(amenity).replace("_", " ").title()
        address = ", ".join(filter(None, [
            " ".join(filter(None, [properties.get("housenumber"), properties.get("street")])),
            properties.get("city") or properties.get("locality"),
        ]))
        found.append({
            "osm_id": key,
            "name": properties["name"],
            "cuisine": cuisine or "Local food",
            "category": category,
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
