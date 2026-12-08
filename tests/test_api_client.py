import io
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import api_client


def _response(payload):
    return io.BytesIO(json.dumps(payload).encode("utf-8"))


OVERPASS_PAYLOAD = {"elements": [
    {"type": "node", "id": 1, "lat": 0.001, "lon": 0.001,
     "tags": {"name": "Falafel Spot", "amenity": "fast_food", "cuisine": "lebanese;middle_eastern",
              "diet:vegetarian": "yes", "opening_hours": "Mo-Su 08:00-23:00"}},
    {"type": "way", "id": 2, "center": {"lat": 0.002, "lon": 0.0},
     "tags": {"name": "Pizza Place", "amenity": "restaurant", "cuisine": "pizza"}},
    {"type": "node", "id": 3, "lat": 0.5, "lon": 0.5,  # ~78 km away, outside any radius
     "tags": {"name": "Far Away", "amenity": "restaurant", "cuisine": "pizza"}},
    {"type": "node", "id": 4, "lat": 0.0, "lon": 0.0, "tags": {"amenity": "cafe"}},  # no name
]}


class OverpassTests(unittest.TestCase):
    def setUp(self):
        api_client._cache.clear()
        api_client._failed_at.clear()

    @patch("api_client._ssl_context", return_value=None)
    @patch("api_client.urllib.request.urlopen")
    def test_parses_tags_cuisines_and_exact_radius(self, urlopen, _ssl):
        urlopen.return_value = _response(OVERPASS_PAYLOAD)

        places, source = api_client.find_restaurants(0, 0, 3000)

        self.assertEqual(source, "overpass")
        self.assertEqual([p["name"] for p in places], ["Falafel Spot", "Pizza Place"])
        falafel, pizza = places
        self.assertEqual(falafel["cuisine_keys"], ["lebanese", "middle_eastern"])
        self.assertEqual(falafel["category"], "Fast Food")
        self.assertEqual(falafel["is_vegetarian"], "yes")
        self.assertEqual(falafel["osm_id"], "osm-n-1")
        self.assertEqual(pizza["osm_url"], "https://www.openstreetmap.org/way/2")
        query = parse_qs(urlopen.call_args.args[0].data.decode())["data"][0]
        self.assertIn("around:3000,0,0", query)

    @patch("api_client._ssl_context", return_value=None)
    @patch("api_client.urllib.request.urlopen")
    def test_filters_by_cuisine_and_diet(self, urlopen, _ssl):
        urlopen.return_value = _response(OVERPASS_PAYLOAD)
        self.assertEqual([p["name"] for p in api_client.search_restaurants(0, 0, 3000, cuisines=["pizza"])], ["Pizza Place"])
        self.assertEqual([p["name"] for p in api_client.search_restaurants(0, 0, 3000, vegetarian=True)], ["Falafel Spot"])

    @patch("api_client._ssl_context", return_value=None)
    @patch("api_client.urllib.request.urlopen")
    def test_tries_next_mirror_and_caches_for_smaller_radius(self, urlopen, _ssl):
        urlopen.side_effect = [TimeoutError("busy"), _response(OVERPASS_PAYLOAD)]

        api_client.find_restaurants(0, 0, 3000)
        self.assertEqual(urlopen.call_count, 2)
        self.assertIn(api_client.OVERPASS_URLS[0], api_client._failed_at)

        places, source = api_client.find_restaurants(0, 0, 200)  # served from cache
        self.assertEqual(urlopen.call_count, 2)
        # Falafel Spot is ~157 m away, Pizza Place ~222 m: the cached set is re-filtered to the new radius.
        self.assertEqual((source, [p["name"] for p in places]), ("overpass", ["Falafel Spot"]))


class PhotonFallbackTests(unittest.TestCase):
    @patch("api_client._overpass_raw", side_effect=RuntimeError("all mirrors down"))
    @patch("api_client._ssl_context", return_value=None)
    @patch("api_client.urllib.request.urlopen")
    def test_falls_back_to_photon_and_keeps_places_without_hours(self, urlopen, _ssl, _overpass):
        urlopen.return_value = _response({
            "features": [{
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [0.01, 0.01]},
                "properties": {"name": "Test Cafe", "osm_type": "N", "osm_id": 123, "osm_value": "cafe"},
            }],
        })

        places, source = api_client.find_restaurants(0, 0, 3000, open_now=True, weekday=2, minute_of_day=720)

        self.assertEqual(source, "photon")
        params = parse_qs(urlparse(urlopen.call_args.args[0].full_url).query)
        self.assertEqual(params["osm_tag"], [
            "amenity:restaurant",
            "amenity:fast_food",
            "amenity:cafe",
            "amenity:food_court",
        ])
        self.assertEqual(params["radius"], ["3"])
        self.assertEqual(places[0]["name"], "Test Cafe")
        self.assertEqual(places[0]["category"], "Cafe")
        self.assertEqual(places[0]["opening_hours"], "")
        self.assertEqual(places[0]["osm_id"], "osm-n-123")
        self.assertEqual(places[0]["osm_url"], "https://www.openstreetmap.org/node/123")

    @patch("api_client._overpass_raw", side_effect=RuntimeError("all mirrors down"))
    @patch("api_client._ssl_context", return_value=None)
    @patch("api_client.urllib.request.urlopen")
    def test_retries_photon_timeout_with_longer_timeout(self, urlopen, _ssl, _overpass):
        urlopen.side_effect = [
            TimeoutError("read timed out"),
            _response({"features": []}),
        ]

        places, source = api_client.find_restaurants(0, 0, 3000, timeout=5)

        self.assertEqual((places, source), ([], "photon"))
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(
            [call.kwargs["timeout"] for call in urlopen.call_args_list],
            [5, 10],
        )


if __name__ == "__main__":
    unittest.main()
