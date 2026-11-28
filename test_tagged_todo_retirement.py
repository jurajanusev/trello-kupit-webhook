import os
import unittest
from unittest.mock import patch

os.environ.setdefault("TRELLO_KEY", "test-key")
os.environ.setdefault("TRELLO_TOKEN", "test-token")

from app import app


class TaggedTodoRetirementTests(unittest.TestCase):
    def test_webhook_acknowledges_tagged_items_without_contacting_upstream(self):
        client = app.test_client()
        self.assertEqual(client.head("/trello-webhook").status_code, 200)
        with patch("requests.sessions.Session.request") as upstream:
            for action, tag in (("createCheckItem", "[z]"), ("updateCheckItem", "[Z]")):
                with self.subTest(action=action):
                    response = client.post("/trello-webhook", json={
                        "action": {
                            "id": action,
                            "type": action,
                            "data": {
                                "card": {"id": "scene"},
                                "checkItem": {"name": f"Lampa {tag}"},
                                "old": {"name": "Lampa"},
                            },
                        },
                    })
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.get_json()["status"], "ignored")
            upstream.assert_not_called()

    def test_retired_sync_routes_cannot_run_in_any_mode(self):
        client = app.test_client()
        with patch("requests.sessions.Session.request") as upstream:
            for project in ("dunaj", "dok4", "riverdale"):
                for target in ("prop-cards", "microsoft-todo"):
                    for mode in ("dry-run", "apply", "archive-unmatched-auto"):
                        with self.subTest(project=project, target=target, mode=mode):
                            route = f"/api/sync-{project}-{target}?mode={mode}"
                            self.assertEqual(client.post(route).status_code, 410)
            upstream.assert_not_called()
