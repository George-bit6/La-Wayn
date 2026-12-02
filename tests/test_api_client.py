import io
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import api_client


class SearchRestaurantsTests(unittest.TestCase):
    @patch("api_client._ssl_context", return_value=None)
    @patch("api_client.urllib.request.urlopen")
    def test_open_now_keeps_places_without_listed_hours(self, urlopen, _ssl_context):
        response = io.BytesIO(json.dumps({
            "features": [{
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [0.01, 0.01]},
                "properties": {
                    "name": "Test Cafe",
                    "osm_type": "N",
                    "osm_id": 123,
                    "osm_value": "cafe",
                },
            }],
        }).encode("utf-8"))
        urlopen.return_value = response

        places = api_client.search_restaurants(0, 0, 3000, open_now=True, weekday=2, minute_of_day=720)

        urlopen.assert_called_once()
        request = urlopen.call_args.args[0]
        params = parse_qs(urlparse(request.full_url).query)
        self.assertEqual(params["osm_tag"], [
            "amenity:restaurant",
            "amenity:fast_food",
            "amenity:cafe",
            "amenity:food_court",
        ])
        self.assertEqual(params["radius"], ["3"])
        self.assertEqual(places[0]["name"], "Test Cafe")
        self.assertEqual(places[0]["opening_hours"], "")


if __name__ == "__main__":
    unittest.main()
