import unittest
from unittest.mock import patch

import app


class SearchRouteTests(unittest.TestCase):
    def test_creates_session_with_five_restaurants(self):
        place = {
            "osm_id": "osm-N-123",
            "name": "Available Restaurant",
            "cuisine": "Local food",
            "category": "Restaurant",
            "lat": 33.89,
            "lon": 35.50,
            "distance_m": 500,
            "address": "",
            "opening_hours": "",
            "is_vegetarian": "",
            "is_halal": "",
            "osm_url": "https://www.openstreetmap.org/node/123",
        }
        data = {
            "title": "Dinner test",
            "lat": 33.8938,
            "lon": 35.5018,
            "radius_m": 3000,
            "cuisines": [],
        }
        places = [
            {**place, "osm_id": f"osm-N-{index}", "name": f"Available Restaurant {index}"}
            for index in range(5)
        ]

        with patch("app.models.init_db"), \
                patch("app.models.group_for_user", return_value={"id": 8}), \
                patch("app.api_client.search_restaurants", return_value=places), \
                patch("app.models.create_session", return_value=73) as create_session:
            client = app.app.test_client()
            with client.session_transaction() as user_session:
                user_session["user_id"] = 5

            response = client.post("/groups/8/search", json=data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {
            "count": 5,
            "redirect": "/sessions/73",
        })
        self.assertEqual(create_session.call_args.args[-1], places)

    def test_does_not_start_session_with_fewer_than_five_restaurants(self):
        places = [{"name": f"Restaurant {index}"} for index in range(4)]
        data = {
            "title": "Dinner test",
            "lat": 33.8938,
            "lon": 35.5018,
            "radius_m": 3000,
            "cuisines": [],
        }

        with patch("app.models.init_db"), \
                patch("app.models.group_for_user", return_value={"id": 8}), \
                patch("app.api_client.search_restaurants", return_value=places), \
                patch("app.models.create_session") as create_session:
            client = app.app.test_client()
            with client.session_transaction() as user_session:
                user_session["user_id"] = 5

            response = client.post("/groups/8/search", json=data)

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json(), {
            "error": "At least 5 restaurants must match to play. Try a larger radius or fewer filters.",
        })
        create_session.assert_not_called()

    def test_caps_generated_deck_at_fifty_restaurants(self):
        places = [{"name": f"Restaurant {index}"} for index in range(60)]
        data = {
            "title": "Dinner test",
            "lat": 33.8938,
            "lon": 35.5018,
            "radius_m": 3000,
            "cuisines": [],
        }

        with patch("app.models.init_db"), \
                patch("app.models.group_for_user", return_value={"id": 8}), \
                patch("app.api_client.search_restaurants", return_value=places), \
                patch("app.models.create_session", return_value=73) as create_session:
            client = app.app.test_client()
            with client.session_transaction() as user_session:
                user_session["user_id"] = 5

            response = client.post("/groups/8/search", json=data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {
            "count": 50,
            "redirect": "/sessions/73",
        })
        deck = create_session.call_args.args[-1]
        self.assertEqual(len(deck), 50)
        self.assertTrue(set(place["name"] for place in deck).issubset(
            set(place["name"] for place in places)
        ))


if __name__ == "__main__":
    unittest.main()
