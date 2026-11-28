import os
import unittest
from unittest.mock import patch

os.environ.setdefault("TRELLO_KEY", "test-key")
os.environ.setdefault("TRELLO_TOKEN", "test-token")

from app import app


class ChecklistTodoWebhookTests(unittest.TestCase):
    action_id = "a" * 24
    dunaj_id = "6466543bbf50b83e3e3a1f1c"
    riverdale_id = "69c2c8feeaf34dde0a908a93"

    def make_action(self, board_id, action_type="updateCheckItem", name="!!! Stolová lampa", old="Stolová lampa"):
        return {
            "id": self.action_id,
            "type": action_type,
            "data": {
                "board": {"id": board_id},
                "card": {"id": "scene"},
                "checkItem": {"id": "item", "name": name},
                "old": {"name": old},
            },
        }

    def test_copy_for_rename_on_dunaj_and_creation_on_riverdale(self):
        for board_id, list_id, action_type, due in (
            (self.dunaj_id, "69e53446a823be00f2e5e837", "updateCheckItem", "2026-11-28T23:30:00.000Z"),
            (self.riverdale_id, "6a4776f530468dee7ea5fbfc", "createCheckItem", None),
        ):
            with self.subTest(board_id=board_id):
                action = self.make_action(board_id, action_type)
                card = {"idBoard": board_id, "shortUrl": "https://trello.com/c/source", "due": due}
                with patch("app.trello_get", side_effect=[action, card, []]) as read:
                    with patch("app.trello_post_body", return_value={"id": "copy"}) as write:
                        response = app.test_client().post("/trello-webhook", json={"action": action})
                self.assertEqual(response.get_json(), {"status": "copied", "card_id": "copy"})
                self.assertEqual(read.call_args_list[0].args, (f"/actions/{self.action_id}",))
                self.assertIn("due", read.call_args_list[1].args[1]["fields"].split(","))
                description = "Zdrojová karta: https://trello.com/c/source\n\n"
                if due:
                    description += "**Termín natáčania:** 29.11.2026\n\n"
                write.assert_called_once_with("/cards", {
                    "idList": list_id,
                    "name": "Stolová lampa",
                    "desc": description + "<!-- checklist-todo:item -->",
                    "pos": "bottom",
                })

    def test_ignores_events_without_a_new_marker_on_a_supported_board(self):
        actions = (
            self.make_action(self.dunaj_id, name="Lampa [z]"),
            self.make_action(self.dunaj_id, name="Lampa !!! poznámka"),
            self.make_action(self.dunaj_id, name="Lampa !!!"),
            self.make_action(self.dunaj_id, name="!!! Druhá lampa", old="!!! Lampa"),
            self.make_action(self.dunaj_id, name="!!!"),
            self.make_action(self.dunaj_id, action_type="updateCheckItemStateOnCard"),
            self.make_action("other-board"),
        )
        with patch("app.trello_get") as read, patch("app.trello_post_body") as write:
            for action in actions:
                with self.subTest(action=action):
                    response = app.test_client().post("/trello-webhook", json={"action": action})
                    self.assertEqual(response.get_json(), {"status": "ignored"})
            read.assert_not_called()
            write.assert_not_called()

    def test_uses_verified_action_instead_of_callback_text(self):
        callback = self.make_action(self.dunaj_id)
        original = self.make_action(self.dunaj_id, name="Stolová lampa")
        with patch("app.trello_get", return_value=original), patch("app.trello_post_body") as write:
            response = app.test_client().post("/trello-webhook", json={"action": callback})
            self.assertEqual(response.get_json(), {"status": "ignored"})
            write.assert_not_called()

    def test_repeated_delivery_does_not_create_another_copy(self):
        action = self.make_action(self.dunaj_id, old="Stolová lampa !!!")
        card = {"idBoard": self.dunaj_id, "shortUrl": "https://trello.com/c/source"}
        cards = [{"desc": "Zdrojová karta\n\n<!-- checklist-todo:item -->"}]
        with patch("app.trello_get", side_effect=[action, card, cards]):
            with patch("app.trello_post_body") as write:
                response = app.test_client().post("/trello-webhook", json={"action": action})
                self.assertEqual(response.get_json(), {"status": "already_copied"})
                write.assert_not_called()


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
