import os
import unittest
from unittest.mock import patch

os.environ.setdefault("TRELLO_KEY", "test-key")
os.environ.setdefault("TRELLO_TOKEN", "test-token")

from app import CHECKLIST_TODO_CLIENT, CHECKLIST_TODO_LISTS, app


class ChecklistTodoWebhookTests(unittest.TestCase):
    action_id = "a" * 24
    dunaj_id = "6466543bbf50b83e3e3a1f1c"
    riverdale_id = "69c2c8feeaf34dde0a908a93"
    item_id = "b" * 24

    def make_action(self, board_id, action_type="updateCheckItem", name="!!! Stolová lampa", old="Stolová lampa"):
        return {
            "id": self.action_id,
            "type": action_type,
            "data": {
                "board": {"id": board_id},
                "card": {"id": "scene"},
                "checkItem": {"id": self.item_id, "name": name},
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
                item = {"name": "!!! Stolová lampa", "state": "incomplete"}
                with patch("app.trello_get", side_effect=[action, card, item, []]) as read:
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
                    "desc": description + f"<!-- checklist-todo:{self.item_id} -->",
                    "pos": "bottom",
                    **({"due": due, "dueReminder": -1} if due else {}),
                })

    def test_ignores_irrelevant_events(self):
        actions = (
            self.make_action(self.dunaj_id, name="Lampa [z]"),
            self.make_action(self.dunaj_id, name="Lampa !!! poznámka"),
            self.make_action(self.dunaj_id, name="Lampa !!!"),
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
        item = {"name": "!!! Stolová lampa", "state": "incomplete"}
        cards = [{"name": "Stolová lampa", "dueComplete": False,
                  "desc": f"Zdrojová karta\n\n<!-- checklist-todo:{self.item_id} -->"}]
        with patch("app.trello_get", side_effect=[action, card, item, cards]):
            with patch("app.trello_post_body") as write:
                response = app.test_client().post("/trello-webhook", json={"action": action})
                self.assertEqual(response.get_json(), {"status": "already_copied"})
                write.assert_not_called()

    def test_checklist_state_follows_widget_to_existing_card_on_both_boards(self):
        for board, complete in ((self.dunaj_id, True), (self.riverdale_id, False)):
            with self.subTest(board=board):
                action = self.make_action(board, "updateCheckItemStateOnCard")
                state = "complete" if complete else "incomplete"
                action["data"]["checkItem"]["state"] = state
                card = {"idBoard": board, "shortUrl": "https://trello.com/c/source"}
                item = {"name": "!!! Stolová lampa", "state": state}
                copies = [{"id": "copy", "dueComplete": not complete,
                           "desc": f"<!-- checklist-todo:{self.item_id} -->"}]
                with patch("app.trello_get", side_effect=[action, card, item, copies]), patch("app.trello_put_body") as write:
                    response = app.test_client().post("/trello-webhook", json={"action": action})
                self.assertEqual(response.status_code, 200)
                write.assert_called_once_with("/cards/copy", {"dueComplete": str(complete).lower()},
                                              client_identifier=CHECKLIST_TODO_CLIENT)

    def test_todo_card_check_and_reopen_updates_the_linked_checklist(self):
        for board in (self.dunaj_id, self.riverdale_id):
            for complete in (True, False):
                with self.subTest(board=board, complete=complete):
                    action = self.make_action(board, "updateCard")
                    action["data"]["card"] = {"id": "copy", "dueComplete": complete}
                    action["data"]["old"] = {"dueComplete": not complete}
                    todo = {"idBoard": board, "idList": CHECKLIST_TODO_LISTS[board], "dueComplete": complete,
                            "desc": f"Zdrojová karta: https://trello.com/c/source\r\n\r\n<!-- checklist-todo:{self.item_id} -->"}
                    source = {"id": "scene", "idBoard": board}
                    item = {"name": "!!! Stolová lampa", "state": "incomplete" if complete else "complete"}
                    with patch("app.trello_get", side_effect=[action, todo, source, item]), patch("app.trello_put_body") as write:
                        response = app.test_client().post("/trello-webhook", json={"action": action})
                    self.assertEqual(response.get_json(), {"status": "synced"})
                    write.assert_called_once_with(f"/cards/scene/checkItem/{self.item_id}",
                                                  {"state": "complete" if complete else "incomplete"},
                                                  client_identifier=CHECKLIST_TODO_CLIENT)

    def test_does_not_replay_a_stale_checkmark(self):
        action = self.make_action(self.dunaj_id, "updateCheckItemStateOnCard")
        action["data"]["checkItem"]["state"] = "complete"
        card = {"idBoard": self.dunaj_id}
        item = {"name": "!!! Stolová lampa", "state": "incomplete"}
        with patch("app.trello_get", side_effect=[action, card, item]), patch("app.trello_put_body") as write:
            response = app.test_client().post("/trello-webhook", json={"action": action})
        self.assertEqual(response.get_json(), {"status": "stale"})
        write.assert_not_called()

    def test_delayed_checklist_event_cannot_overwrite_a_newer_todo_click(self):
        action = self.make_action(self.riverdale_id, "updateCheckItemStateOnCard")
        action["date"] = "2026-11-28T18:43:13.800Z"
        action["data"]["checkItem"]["state"] = "incomplete"
        card = {"idBoard": self.riverdale_id}
        item = {"name": "!!! Stolová lampa", "state": "incomplete"}
        copies = [{"id": "copy", "dueComplete": True,
                   "desc": f"<!-- checklist-todo:{self.item_id} -->"}]
        recent = [{"date": "2026-11-28T18:43:16.784Z", "data": {"old": {"dueComplete": False}}}]
        with patch("app.trello_get", side_effect=[action, card, item, copies, recent]) as read:
            with patch("app.trello_put_body") as write:
                response = app.test_client().post("/trello-webhook", json={"action": action})
        self.assertEqual(response.status_code, 200)
        read.assert_called_with("/cards/copy/actions", {"filter": "updateCard:dueComplete", "limit": 1})
        write.assert_not_called()

    def test_ignores_loopback_delivery(self):
        action = self.make_action(self.dunaj_id)
        with patch("app.trello_get") as read:
            response = app.test_client().post("/trello-webhook", json={"action": action},
                                              headers={"X-Trello-Client-Identifier": CHECKLIST_TODO_CLIENT})
        self.assertEqual(response.get_json(), {"status": "ignored"})
        read.assert_not_called()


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
