"""分人信箱。侧记不进任何收件箱。"""

from __future__ import annotations


class Mailbox:
    def __init__(self, agents: list[str]) -> None:
        self.boxes: dict[str, list[dict]] = {agent: [] for agent in agents}

    def deliver(self, message: dict) -> None:
        target = message["to"]
        if target == "*":
            return
        if target not in self.boxes:
            raise KeyError(target)
        self.boxes[target].append(message)

    def take(self, agent_id: str, message_id: str) -> dict:
        box = self.boxes[agent_id]
        for index, message in enumerate(box):
            if message["id"] == message_id:
                return box.pop(index)
        raise KeyError(message_id)

    def snapshot(self) -> dict[str, list[dict]]:
        return {agent: list(items) for agent, items in self.boxes.items()}
