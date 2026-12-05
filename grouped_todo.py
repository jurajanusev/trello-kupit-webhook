"""Grouped work items for the existing Trello webhook endpoints."""
import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from flask import current_app, jsonify, request

from app import (
    CHECKLIST_TODO_CLIENT,
    CHECKLIST_TODO_LISTS,
    CHECKLIST_TODO_MARKER,
    CHECKLIST_TODO_SOURCE,
    CHECKLIST_TODO_TAG,
    checklist_todo_lock,
    trello_get,
    trello_post_body,
    trello_put_body,
)


CHECKLIST_TODO_GROUP = re.compile(
    r"<!-- checklist-todo-group-start -->.*?<!-- checklist-todo-group-end -->", re.S
)
CHECKLIST_TODO_LINK = re.compile(r"<!-- checklist-todo-link:([A-Za-z0-9]+)/([a-f0-9]{24}) -->")


def trello_head():
    return "", 200, {"X-Checklist-ToDo-Sync": "grouped-v3", "X-Checklist-ToDo-Dates": "due"}


def trello_webhook():
    payload = request.get_json(silent=True)
    action = payload.get("action") if isinstance(payload, dict) else None
    if request.headers.get("X-Trello-Client-Identifier") == CHECKLIST_TODO_CLIENT:
        return jsonify({"status": "ignored"})
    if not checklist_todo_event(action):
        return jsonify({"status": "ignored"})

    action_id = action.get("id")
    if not isinstance(action_id, str) or not re.fullmatch(r"[a-f0-9]{24}", action_id):
        return jsonify({"status": "ignored"})

    try:
        # Read the action from Trello before trusting a public callback to make changes.
        action = trello_get(f"/actions/{action_id}")
        if not checklist_todo_event(action):
            return jsonify({"status": "ignored"})
        with checklist_todo_lock:
            result = (checklist_todo_from_card(action) if action["type"] == "updateCard"
                      else checklist_todo_from_item(action))
        return jsonify(result)
    except requests.RequestException as exc:
        if exc.response is not None and exc.response.status_code == 404:
            return jsonify({"status": "missing_source"})
        current_app.logger.warning("Checklist ToDo sync failed for action %s (%s)", action_id, type(exc).__name__)
        return jsonify({"status": "error"}), 502


def checklist_todo_event(action):
    if not isinstance(action, dict):
        return False
    data = action.get("data")
    if not isinstance(data, dict):
        return False
    board = data.get("board") or {}
    if not isinstance(board, dict) or (board and board.get("id") not in CHECKLIST_TODO_LISTS):
        return False
    kind = action.get("type")
    if kind == "updateCard":
        old, card = data.get("old"), data.get("card")
        return (isinstance(old, dict) and isinstance(card, dict)
                and ("due" in old or "closed" in old or "idList" in old
                     or "name" in old or "dueComplete" in old
                     and isinstance(card.get("dueComplete"), bool)))
    item = data.get("checkItem")
    if not isinstance(item, dict):
        return False
    if kind == "updateCheckItemStateOnCard":
        return item.get("state") in ("complete", "incomplete")
    if kind == "deleteCheckItem":
        return bool(item.get("id"))
    return kind in ("createCheckItem", "updateCheckItem") and (
        bool(checklist_todo_name(item)) or bool(checklist_todo_name(data.get("old") or {}))
    )


def checklist_todo_name(item):
    name = item.get("name")
    if isinstance(name, str) and name.lstrip().startswith(CHECKLIST_TODO_TAG):
        return name.lstrip()[len(CHECKLIST_TODO_TAG):].strip()
    return ""


def checklist_todo_update(path, changes):
    return trello_put_body(path, changes, client_identifier=CHECKLIST_TODO_CLIENT)


def checklist_todo_newer_card_completion(card_id, event_date):
    if not event_date:
        return False
    recent = trello_get(f"/cards/{card_id}/actions", {"filter": "updateCard:dueComplete", "limit": 1})
    return any(entry.get("date", "") > event_date and "dueComplete" in entry["data"].get("old", {})
               for entry in recent)


CHECKLIST_TODO_CAR = re.compile(
    r"(?<![a-z0-9])(?:auto|auta|automobil(?:y|ov[ey])?|vozidl[oa]|dodavk[ay]|"
    r"taxi(?:k|ky)?|pickup|limuzin[ay]|mikrobus|minivan|kamion|nakladak|sanitk[ay]|"
    r"skoda|mercedes|bmw|audi|dacia|fiat|ford|opel|renault|volkswagen|volvo|wartburg|"
    r"trabant|lada|ziguli|tatra|octavia|fabia|felicia)(?![a-z0-9])"
)
CHECKLIST_TODO_CAR_ACCESSORY = re.compile(
    r"^(?:kluc\w*|fotk\w*|fotograf\w*|doklad\w*|technick\w* preukaz|"
    r"poznavac\w* znack\w*|spz|ecv|majak|placht\w*|model|hrack\w*|"
    r"pneumatik\w*|volant|koles\w*)\b"
)


def checklist_todo_car(name):
    title = re.split(r"\s+[–—-]\s+|[;|]", name, maxsplit=1)[0].strip("* ").lower()
    title = "".join(char for char in unicodedata.normalize("NFKD", title)
                    if not unicodedata.combining(char))
    return bool(CHECKLIST_TODO_CAR.search(title)) and not CHECKLIST_TODO_CAR_ACCESSORY.match(title)


def checklist_todo_key(name, link=None):
    if checklist_todo_car(name):
        return "car:" + "/".join(link) if link else ""
    reference = re.search(r"\|\s*KARTA\s*:\s*https?://(?:www\.)?trello\.com/c/([A-Za-z0-9]+)",
                          name, re.I)
    if reference:
        return "trello:" + reference[1]
    return "name:" + " ".join(unicodedata.normalize("NFC", name).lower().split()) if name else ""


def checklist_todo_links(desc):
    group = CHECKLIST_TODO_GROUP.search(desc)
    if group:
        return set(CHECKLIST_TODO_LINK.findall(group[0]))
    items, sources = CHECKLIST_TODO_MARKER.findall(desc), CHECKLIST_TODO_SOURCE.findall(desc)
    return {(sources[0], items[0])} if len(items) == len(sources) == 1 else set()


def checklist_todo_notes(desc):
    if CHECKLIST_TODO_GROUP.search(desc):
        return CHECKLIST_TODO_GROUP.sub("", desc).strip()
    return re.sub(r"^\*\*Termín natáčania:\*\* [^\r\n]*", "",
                  CHECKLIST_TODO_MARKER.sub("", CHECKLIST_TODO_SOURCE.sub("", desc)), flags=re.M).strip()


def checklist_todo_optional_get(path, fields):
    try:
        return trello_get(path, {"fields": fields})
    except requests.RequestException as exc:
        if exc.response is None or exc.response.status_code != 404:
            raise
        return None


class ChecklistTodoSync:
    def __init__(self, board, target_list):
        self.board = board
        self.target_list = target_list
        self.copies = [(card, checklist_todo_links(card.get("desc") or ""))
                       for card in trello_get(f"/lists/{target_list}/cards", {
                           "filter": "open", "fields": "name,desc,due,dueComplete,closed",
                       }) if not card.get("closed")]
        self.sources = {}

    def source(self, ref):
        if ref not in self.sources:
            self.sources[ref] = checklist_todo_optional_get(
                f"/cards/{ref}", "idBoard,idList,name,shortUrl,closed,due"
            )
        card = self.sources[ref]
        if (card and card.get("idBoard") == self.board and not card.get("closed")
                and card.get("idList") != self.target_list):
            return card
        return None

    def occurrence(self, link):
        card = self.source(link[0])
        if not card:
            return None
        path = f"/cards/{card['id']}/checkItem/{link[1]}"
        item = checklist_todo_optional_get(path, "name,state")
        name = checklist_todo_name(item or {})
        if name and item["state"] in ("complete", "incomplete"):
            return card, name, item["state"] == "complete", path
        return None

    def reconcile(self, keys, extra_links=(), event_date=None, apply=True):
        keys = set(keys) - {""}
        candidates = [(card, links) for card, links in self.copies if links and (
            checklist_todo_key(card["name"]) in keys or links.intersection(extra_links)
        )]
        refs = set(extra_links).union(*(links for _, links in candidates))
        groups = {}
        for link in sorted(refs):
            if occurrence := self.occurrence(link):
                key = checklist_todo_key(occurrence[1], link)
                groups.setdefault(key, []).append((link, *occurrence))
        if event_date and any(checklist_todo_newer_card_completion(card["id"], event_date)
                              for card, _ in candidates):
            return {"status": "stale"}
        # Reuse an existing card with the same prop name, including a legacy copy.
        # Write every surviving group before archiving redundant copies.
        survivors = set()
        result = {"status": "reconciled", "groups": len(groups), "created": 0, "updated": 0, "archived": 0}
        for key, occurrences in groups.items():
            matching = [(card, links) for card, links in candidates
                        if checklist_todo_key(card["name"]) == key]
            if not matching:
                matching = [(card, links) for card, links in candidates
                            if len(links) == 1 and links.intersection(row[0] for row in occurrences)]
            matching = [(card, links) for card, links in matching if card["id"] not in survivors]
            matching.sort(key=lambda pair: (bool(pair[0].get("dueComplete")), pair[0]["id"]))
            existing = matching[0][0] if matching else None
            notes = list(dict.fromkeys(filter(None, (checklist_todo_notes(card.get("desc") or "")
                                                  for card, _ in matching))))
            fields = checklist_todo_fields(occurrences, notes)
            if existing is None:
                result["created"] += 1
                if apply:
                    trello_post_body("/cards", {"idList": self.target_list, "pos": "bottom",
                                                **fields, "dueComplete": str(fields["dueComplete"]).lower(),
                                                **({"dueReminder": -1} if fields["due"] else {})})
                continue
            survivors.add(existing["id"])
            changes = {field: value for field, value in fields.items()
                       if value != existing.get(field, "" if field == "due" else None)
                       and not (field == "due" and not value and not existing.get(field))}
            if changes:
                result["updated"] += 1
                if apply:
                    if "dueComplete" in changes:
                        changes["dueComplete"] = str(changes["dueComplete"]).lower()
                    checklist_todo_update(f"/cards/{existing['id']}", changes)
        for card, _ in candidates:
            if card["id"] not in survivors:
                result["archived"] += 1
                if apply:
                    checklist_todo_update(f"/cards/{card['id']}", {"closed": "true"})
        return result


def checklist_todo_date(card):
    if not card.get("due"):
        return None
    return datetime.fromisoformat(card["due"].replace("Z", "+00:00")).astimezone(
        ZoneInfo("Europe/Bratislava")
    )


def checklist_todo_fields(occurrences, notes):
    occurrences = sorted(occurrences, key=lambda row: (not bool(row[1].get("due")),
                                                        row[1].get("due") or "", row[0]))
    pending = [row for row in occurrences if not row[3]]
    visible = pending or occurrences
    _, source, name, _, _ = visible[0]
    title = " ".join(name.split())[:512]
    date = checklist_todo_date(source)
    parts = ["<!-- checklist-todo-group-start -->", f"Zdrojová karta: {source['shortUrl']}",
             f"**Najbližší obraz:** {source['name']}",
             f"**Termín natáčania:** {date:%d.%m.%Y}" if date else "**Termín natáčania:** Bez termínu"]
    seen = {source["shortUrl"]}
    continuity = []
    for _, card, _, _, _ in visible[1:]:
        if card["shortUrl"] not in seen:
            seen.add(card["shortUrl"])
            date = checklist_todo_date(card)
            label = f"{date:%d.%m.%Y}" if date else "Bez termínu"
            continuity.append(f"- {label} · [{card['name']}]({card['shortUrl']})")
    if continuity:
        parts.append("**Nadväznosť na ďalšie obrazy**\n" + "\n".join(continuity))
    parts.extend(f"<!-- checklist-todo-link:{ref}/{item_id} -->" for (ref, item_id), *_ in occurrences)
    parts.append("<!-- checklist-todo-group-end -->")
    return {"name": title, "desc": "\n\n".join([*notes, *parts]), "due": source.get("due") or "",
            "dueComplete": not pending}


def checklist_todo_from_item(action):
    data = action["data"]
    source_id = (data.get("card") or {}).get("id")
    item_id = data["checkItem"].get("id")
    if not source_id or not item_id:
        return {"status": "ignored"}
    card = trello_get(f"/cards/{source_id}", {"fields": "idBoard,idList,name,shortUrl,closed,due"})
    board = card.get("idBoard")
    target_list = CHECKLIST_TODO_LISTS.get(board)
    if not target_list or card.get("closed") or card.get("idList") == target_list:
        return {"status": "ignored"}
    ref = card["shortUrl"].rsplit("/", 1)[-1]
    sync = ChecklistTodoSync(board, target_list)
    sync.sources[ref] = card
    link = (ref, item_id)
    occurrence = sync.occurrence(link)
    if action["type"] == "updateCheckItemStateOnCard" and occurrence:
        if (data["checkItem"]["state"] == "complete") != occurrence[2]:
            return {"status": "stale"}
    keys = {checklist_todo_key(checklist_todo_name(data["checkItem"])),
            checklist_todo_key(checklist_todo_name(data.get("old") or {}))}
    if occurrence:
        keys.add(checklist_todo_key(occurrence[1]))
    return sync.reconcile(keys - {""}, {link},
                          action.get("date") if action["type"] == "updateCheckItemStateOnCard" else None)


def checklist_todo_from_card(action):
    data = action["data"]
    card_id = data["card"].get("id")
    if not card_id:
        return {"status": "ignored"}
    card = trello_get(f"/cards/{card_id}", {"fields": "idBoard,idList,closed,dueComplete,desc,shortUrl"})
    board = card.get("idBoard")
    target_list = CHECKLIST_TODO_LISTS.get(board)
    if not target_list:
        return {"status": "ignored"}
    if card.get("idList") != target_list:
        if {"due", "closed", "idList", "name"}.intersection(data["old"]):
            ref = card["shortUrl"].rsplit("/", 1)[-1]
            sync = ChecklistTodoSync(board, target_list)
            links = {link for _, refs in sync.copies for link in refs if link[0] == ref}
            if links:
                keys = {checklist_todo_key(entry["name"]) for entry, refs in sync.copies
                        if refs.intersection(links)}
                return sync.reconcile(keys, links)
        return {"status": "ignored"}
    if card.get("closed") or "dueComplete" not in data["old"]:
        return {"status": "ignored"}
    complete = data["card"]["dueComplete"]
    if card.get("dueComplete") != complete:
        return {"status": "stale"}
    links = checklist_todo_links(card.get("desc") or "")
    if not links:
        return {"status": "ignored"}
    sync = ChecklistTodoSync(board, target_list)
    for link in sorted(links):
        occurrence = sync.occurrence(link)
        if occurrence and occurrence[2] != complete:
            checklist_todo_update(occurrence[3], {"state": "complete" if complete else "incomplete"})
    keys = {checklist_todo_key(entry["name"]) for entry, refs in sync.copies if refs.intersection(links)}
    return sync.reconcile(keys, links)


def install(web_app):
    """Use the grouped handlers on the existing callback URL."""
    web_app.view_functions["trello_head"] = trello_head
    web_app.view_functions["trello_webhook"] = trello_webhook
