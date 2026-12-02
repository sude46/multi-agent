"""公共卷宗。大段原文留在这里，不自动进入每个角色的上下文。"""

from __future__ import annotations

import copy


class ArtifactStore:
    def __init__(self) -> None:
        self.items: dict[str, dict] = {}

    @classmethod
    def from_records(cls, records: list[dict]) -> "ArtifactStore":
        """从快照恢复卷宗；切片按正文重新算，不信任旧缓存。"""
        store = cls()
        for record in records:
            item = copy.deepcopy(record)
            item["slices"] = slices_of(item["body"])
            store.items[item["id"]] = item
        return store

    def publish(self, art_id: str, kind: str, title: str, body: object) -> dict:
        current = self.items.get(art_id)
        if current is None:
            record = {
                "id": art_id,
                "kind": kind,
                "title": title,
                "body": body,
                "rev": 1,
                "history": [],
            }
        else:
            record = {
                "id": art_id,
                "kind": kind,
                "title": title,
                "body": body,
                "rev": current["rev"] + 1,
                "history": current["history"]
                + [{"rev": current["rev"], "title": current["title"], "body": copy.deepcopy(current["body"])}],
            }
        record["slices"] = slices_of(body)
        self.items[art_id] = record
        return record

    def patch(self, art_id: str, fields: dict) -> dict:
        current = self.items.get(art_id)
        if current is None:
            raise KeyError(art_id)
        if not isinstance(current["body"], dict):
            raise TypeError("只能修订结构化卷宗")
        body = copy.deepcopy(current["body"])
        body.update(fields)
        return self.publish(art_id, current["kind"], current["title"], body)

    def read(self, art_id: str, slice_name: str | None = None) -> object:
        record = self.items[art_id]
        if not slice_name or slice_name == "full":
            return copy.deepcopy(record["body"])
        if slice_name not in record["slices"]:
            raise KeyError(slice_name)
        return copy.deepcopy(record["slices"][slice_name])

    def index(self) -> list[dict]:
        rows = []
        for record in self.items.values():
            rows.append(
                {
                    "id": record["id"],
                    "kind": record["kind"],
                    "title": record["title"],
                    "rev": record["rev"],
                    "slices": record["slices"],
                }
            )
        return rows


def slices_of(body: object) -> dict:
    if isinstance(body, dict):
        return {key: copy.deepcopy(value) for key, value in body.items()}
    return {"full": body}
