import copy
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("TRELLO_KEY", "test-key")
os.environ.setdefault("TRELLO_TOKEN", "test-token")

from app import CHECKLIST_TODO_CLIENT, CHECKLIST_TODO_LISTS, app
from grouped_todo import checklist_todo_links, install

install(app)


class ChecklistTodoWebhookTests(unittest.TestCase):
    board = "6466543bbf50b83e3e3a1f1c"
    action_id = "a" * 24
    first_item = "b" * 24
    second_item = "c" * 24

    def setUp(self):
        self.target = CHECKLIST_TODO_LISTS[self.board]
        self.cards = {
            "early": self.source("early", "S2-4/12", "2026-12-06T23:30:00.000Z"),
            "late": self.source("late", "S2-4/23", "2026-12-09T08:30:00.000Z"),
        }
        self.items = {
            f"early/{self.first_item}": {"name": "!!! Stolová lampa", "state": "incomplete"},
            f"late/{self.second_item}": {"name": "!!! STOLOVÁ  LAMPA", "state": "incomplete"},
        }
        self.calls = []
        self.pending_action = {}
        self.recent_actions = []
        for method, handler in (("get", self.get), ("post_body", self.create), ("put_body", self.update)):
            mocks = patch(f"grouped_todo.trello_{method}", side_effect=handler)
            mocks.start()
            self.addCleanup(mocks.stop)

    def source(self, ident, name, due):
        return {"id": ident, "idBoard": self.board, "idList": "shooting", "shortUrl": f"https://trello.com/c/{ident}",
                "name": name, "due": due, "closed": False}

    def get(self, path, params=None):
        if path.startswith("/actions/"):
            return copy.deepcopy(self.pending_action)
        if path.startswith("/lists/"):
            return [copy.deepcopy(card) for card in self.cards.values() if card["idList"] == self.target and not card["closed"]]
        ids = path.split("/")
        if path.endswith("/actions"):
            return copy.deepcopy(self.recent_actions)
        if len(ids) == 5:
            return copy.deepcopy(self.items[f"{ids[2]}/{ids[4]}"])
        return copy.deepcopy(self.cards[ids[2]])

    def create(self, path, changes):
        ident = f"copy{len(self.cards)}"
        self.cards[ident] = {"id": ident, "idBoard": self.board, "closed": False, **changes}
        self.cards[ident]["dueComplete"] = changes["dueComplete"] == "true"
        self.calls.append(("create", ident))
        return copy.deepcopy(self.cards[ident])

    def update(self, path, changes, *, client_identifier=None):
        self.assertEqual(client_identifier, CHECKLIST_TODO_CLIENT)
        ids = path.split("/")
        if len(ids) == 5:
            self.items[f"{ids[2]}/{ids[4]}"].update(changes)
        else:
            record = self.cards[ids[2]]
            record.update(changes)
            if "dueComplete" in changes:
                record["dueComplete"] = changes["dueComplete"] == "true"
            if changes.get("closed") == "true":
                record["closed"] = True
        self.calls.append(("update", path, copy.deepcopy(changes)))

    def dispatch(self, kind, card, item=None, old=None, date=None, callback=None):
        data = {"card": {"id": card}, "board": {"id": self.board}, "old": old or {}}
        if item:
            data["checkItem"] = {"id": item, **self.items[f"{card}/{item}"]}
        elif old and "dueComplete" in old:
            data["card"]["dueComplete"] = self.cards[card]["dueComplete"]
        self.pending_action = {"id": self.action_id, "type": kind, "data": data, "date": date}
        response = app.test_client().post("/trello-webhook", json={"action": callback or self.pending_action})
        self.assertEqual(response.status_code, 200)
        return response.get_json()["status"]

    def copies(self):
        return self.get(f"/lists/{self.target}/cards")

    def legacy(self, ident, source, item, name="Stolová lampa", notes=""):
        self.cards[ident] = {"id": ident, "idBoard": self.board, "idList": self.target, "name": name,
                             "closed": False, "dueComplete": False, "due": self.cards[source]["due"],
                             "desc": f"Zdrojová karta: https://trello.com/c/{source}\n\n<!-- checklist-todo:{item} -->{notes}"}

    def test_incoming_duplicates_choose_earliest_date_and_add_continuity(self):
        self.dispatch("createCheckItem", "late", self.second_item)
        self.dispatch("createCheckItem", "early", self.first_item)
        self.dispatch("createCheckItem", "early", self.first_item)
        todo, = self.copies()
        self.assertEqual(todo["due"], self.cards["early"]["due"])
        self.assertIn("07.12.2026", todo["desc"])
        self.assertIn("[S2-4/23](https://trello.com/c/late)", todo["desc"])
        self.assertEqual(checklist_todo_links(todo["desc"]), {("early", self.first_item), ("late", self.second_item)})
        self.assertEqual(sum(call[0] == "create" for call in self.calls), 1)

    def test_merges_legacy_copies_and_preserves_manual_cards_and_notes(self):
        self.legacy("copyA", "early", self.first_item)
        self.legacy("copyB", "late", self.second_item, notes="\n\nTelefonovať dodávateľovi.")
        self.cards["manual"] = {**self.cards["copyA"], "id": "manual", "desc": "Ručná úloha"}
        self.dispatch("updateCheckItem", "early", self.first_item)
        managed = [card for card in self.copies() if checklist_todo_links(card["desc"])]
        self.assertEqual(len(managed), 1)
        self.assertIn("Telefonovať dodávateľovi.", managed[0]["desc"])
        self.assertFalse(self.cards["manual"]["closed"])
        self.assertTrue(self.cards["copyB"]["closed"])

    def test_reschedule_and_remove_marker_recompute_earliest(self):
        self.dispatch("createCheckItem", "early", self.first_item)
        self.dispatch("createCheckItem", "late", self.second_item)
        original = self.cards["early"]["due"]
        self.cards["early"]["due"] = "2026-12-10T08:30:00.000Z"
        self.dispatch("updateCard", "early", old={"due": original})
        todo, = self.copies()
        self.assertEqual(todo["due"], self.cards["late"]["due"])
        self.items[f"late/{self.second_item}"]["name"] = "Stolová lampa"
        self.dispatch("updateCheckItem", "late", self.second_item, old={"name": "!!! STOLOVÁ  LAMPA"})
        todo, = self.copies()
        self.assertEqual(todo["due"], self.cards["early"]["due"])
        self.assertNotIn("Nadväznosť", todo["desc"])

    def test_explicit_prop_link_can_group_different_checklist_wording(self):
        self.items[f"early/{self.first_item}"]["name"] = "!!! Rodinná fotka | KARTA: https://trello.com/c/Prop123"
        self.items[f"late/{self.second_item}"]["name"] = "!!! Fotka na stole | KARTA: https://trello.com/c/Prop123"
        self.dispatch("createCheckItem", "early", self.first_item)
        self.dispatch("createCheckItem", "late", self.second_item)
        self.assertEqual(len(self.copies()), 1)

    def test_cars_remain_separate_even_with_same_name_and_prop_link(self):
        car = "Čierne auto | KARTA: https://trello.com/c/Prop123"
        self.items[f"early/{self.first_item}"]["name"] = f"!!! {car}"
        self.items[f"late/{self.second_item}"]["name"] = f"!!! {car}"
        self.legacy("oldCar", "early", self.first_item, name=car)
        self.dispatch("createCheckItem", "late", self.second_item)
        self.dispatch("createCheckItem", "early", self.first_item)
        self.dispatch("createCheckItem", "late", self.second_item)
        self.assertEqual(len(self.copies()), 2)
        self.assertTrue(all(len(checklist_todo_links(card["desc"])) == 1 for card in self.copies()))
        self.assertEqual({card["due"] for card in self.copies()}, {card["due"] for key, card in self.cards.items()
                                                                  if key in {"early", "late"}})
        self.cards["oldCar"]["dueComplete"] = True
        self.dispatch("updateCard", "oldCar", old={"dueComplete": False})
        self.assertEqual(self.items[f"early/{self.first_item}"]["state"], "complete")
        self.assertEqual(self.items[f"late/{self.second_item}"]["state"], "incomplete")

    def test_car_accessories_and_automat_still_group(self):
        for name in ("Kľúče od auta Škoda", "Telefón – automat na chodbe"):
            with self.subTest(name=name):
                self.set_names_and_clear_copies(name)
                self.dispatch("createCheckItem", "early", self.first_item)
                self.dispatch("createCheckItem", "late", self.second_item)
                self.assertEqual(len(self.copies()), 1)

    def set_names_and_clear_copies(self, name):
        self.items[f"early/{self.first_item}"]["name"] = f"!!! {name}"
        self.items[f"late/{self.second_item}"]["name"] = f"!!! {name}"
        for card in self.copies():
            del self.cards[card["id"]]

    def test_completion_and_reopening_follow_all_linked_occurrences(self):
        self.dispatch("createCheckItem", "early", self.first_item)
        self.dispatch("createCheckItem", "late", self.second_item)
        todo, = self.copies()
        self.cards[todo["id"]]["dueComplete"] = True
        self.dispatch("updateCard", todo["id"], old={"dueComplete": False})
        self.assertTrue(all(item["state"] == "complete" for item in self.items.values()))
        self.cards[todo["id"]]["dueComplete"] = False
        self.dispatch("updateCard", todo["id"], old={"dueComplete": True})
        self.assertTrue(all(item["state"] == "incomplete" for item in self.items.values()))

    def test_single_source_completion_does_not_hide_unfinished_occurrences(self):
        self.dispatch("createCheckItem", "early", self.first_item)
        self.dispatch("createCheckItem", "late", self.second_item)
        self.items[f"early/{self.first_item}"]["state"] = "complete"
        self.dispatch("updateCheckItemStateOnCard", "early", self.first_item)
        todo, = self.copies()
        self.assertFalse(todo["dueComplete"])
        self.assertEqual(todo["due"], self.cards["late"]["due"])

    def test_newer_manual_completion_is_not_overwritten(self):
        self.dispatch("createCheckItem", "early", self.first_item)
        todo, = self.copies()
        self.cards[todo["id"]]["dueComplete"] = True
        self.recent_actions = [{"date": "2026-12-05T18:43:16.784Z", "data": {"old": {"dueComplete": False}}}]
        self.assertEqual(self.dispatch("updateCheckItemStateOnCard", "early", self.first_item,
                                       date="2026-12-05T18:43:13.800Z"), "stale")
        self.assertTrue(self.cards[todo["id"]]["dueComplete"])

    def test_ignores_non_prefix_marker_and_loopback(self):
        self.items[f"early/{self.first_item}"]["name"] = "Stolová lampa !!!"
        self.assertEqual(self.dispatch("createCheckItem", "early", self.first_item), "ignored")
        response = app.test_client().post("/trello-webhook", json={"action": self.pending_action},
                                          headers={"X-Trello-Client-Identifier": CHECKLIST_TODO_CLIENT})
        self.assertEqual(response.get_json()["status"], "ignored")
        self.assertEqual(self.calls, [])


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
