"""Consolidate existing webhook-created ToDo duplicates. Defaults to preview."""
import argparse
import json
from collections import Counter

from grouped_todo import CHECKLIST_TODO_LISTS, ChecklistTodoSync, checklist_todo_key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Update survivors and archive redundant cards.")
    args = parser.parse_args()
    for board, target_list in CHECKLIST_TODO_LISTS.items():
        sync = ChecklistTodoSync(board, target_list)
        counts = Counter(checklist_todo_key(card["name"]) for card, links in sync.copies if links)
        duplicate_keys = {key for key, count in counts.items() if key and count > 1}
        # Process groups independently so a retry never recreates completed changes.
        for key in sorted(duplicate_keys):
            result = sync.reconcile({key}, apply=args.apply)
            print(json.dumps({"board": board, "prop": key, "apply": args.apply, **result}, ensure_ascii=False))


if __name__ == "__main__":
    main()
