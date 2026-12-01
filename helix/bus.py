"""消息总线：投递、取信、因果链。信箱是它的最小实现。"""

from __future__ import annotations

from helix.mailbox import Mailbox


class MessageBus(Mailbox):
    def pending(self, agent_id: str) -> list[dict]:
        return list(self.boxes.get(agent_id) or [])

    def pending_ids(self, agent_id: str) -> list[str]:
        return [message["id"] for message in self.pending(agent_id)]

    def causal(self, timeline: list[dict], message_id: str) -> list[str]:
        """沿 caused_by 回溯一条信的因果链，供回放与仲裁取证。"""
        by_id = {
            item["message"]["id"]: item["message"]
            for item in timeline
            if item.get("message") and item["message"].get("id")
        }
        chain: list[str] = []
        cursor = message_id
        while cursor and cursor in by_id and cursor not in chain:
            chain.append(cursor)
            cursor = by_id[cursor].get("caused_by")
        return list(reversed(chain))
