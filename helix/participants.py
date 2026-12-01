"""参与者注册：谁在场、以什么顺序上场、谁能消费或产出哪件工件。

内核不认识任何具体角色名，只按这里的声明调度。新增一个 agent 只需在
agents/ 下放一个目录，并在 AGENT.md / 技能里写好 order、decider 与 consumes。
"""

from __future__ import annotations


class Participants:
    def __init__(self, harness) -> None:
        self.harness = harness
        self.agents = harness.agents
        self._ordered = sorted(self.agents.values(), key=lambda agent: (agent.order, agent.id))

    def ordered(self) -> list[str]:
        """上场的固定顺序，只影响看板排序与工件广播的顺序。"""
        return [agent.id for agent in self._ordered]

    def get(self, agent_id: str):
        return self.agents[agent_id]

    def pause_targets(self) -> set[str]:
        """可以被暂停的角色由声明决定，内核不写死调度员。"""
        return {agent.id for agent in self._ordered if agent.pause_target}

    def model_agents(self) -> list[str]:
        """新委托里交给模型决策的角色；其余走声明里的脚本策略。"""
        return [agent.id for agent in self._ordered if agent.decider == "model"]

    def consumers_of(self, artifact: str) -> list[str]:
        """谁声明会消费这件工件，用来把移交信路由给下游。"""
        return [
            agent.id
            for agent in self._ordered
            if any(artifact in skill.consumes for skill in agent.skills)
        ]

    def producers_of(self, artifact: str) -> list[str]:
        """谁声明会产出这件工件，用来在冲突时找回负责人。"""
        return [
            agent.id
            for agent in self._ordered
            if any(artifact in skill.produces for skill in agent.skills)
        ]

    def tool_holders(self, tool: str) -> list[str]:
        return [agent.id for agent in self._ordered if tool in agent.tool_names]
