"""模型场：每一拍由同一个模型在允许的动作里选一个。"""

from __future__ import annotations


def tick(engine, agent, memory: dict, inbox: list[dict]) -> dict:
    from helix.live import live_tick

    return live_tick(engine, agent, memory, inbox)
