"""LangGraph 适配层：把弦枢内核包成一张标准的 StateGraph。

图的形状（以港记五个角色为例）：

    START → open_beat → agent_conductor → agent_analyst → agent_architect
                          → agent_verifier → agent_implementer → close_beat
                                ↑                                   │
                                └──── 未验收，继续开下一拍 ──────────┘
                                                                     │
                                            accepted / failed  →  END

要点：
- 每个 Agent 是独立节点，节点名 `agent_<id>`，顺序来自 participants 的 order。
- 一拍 = open_beat + 所有 Agent 节点 + close_beat；开拍时量一次代码版本，
  与直接用 Engine.beat() 完全一致，所以同一份场景两边的拍数和动作相同。
- 状态交给 LangGraph 托管，断点存在 MemorySaver；Engine 仍是唯一事实源。
"""

from __future__ import annotations

from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from helix.engine import Engine
from helix.scheduler import order

# 一个 run 一份引擎：节点函数通过 run_id 取回自己的实例。
RUNS: dict[str, Engine] = {}


class BeatState(TypedDict, total=False):
    """图里流动的状态。业务细节仍在 Engine，这里只放路由需要的字段。"""

    run_id: str
    status: str
    stage: str
    beat: int
    current: str | None
    lane: dict | None
    trigger: dict | None
    reason: str


def _initial(engine: Engine) -> BeatState:
    return {
        "run_id": engine.id,
        "status": engine.status,
        "stage": engine.stage,
        "beat": 0,
        "current": None,
        "lane": None,
        "trigger": None,
        "reason": "",
    }


def build_graph(engine: Engine, checkpointer=None):
    """按参战名单搭图：每个 Agent 一个节点，收拍后决定继续还是结束。"""
    RUNS[engine.id] = engine
    roster = [agent_id for agent_id in order(engine) if agent_id in engine.harness.agents]
    entry_paths = {roster[0]: f"agent_{roster[0]}", "close_beat": "close_beat", END: END} if roster else {"close_beat": "close_beat", END: END}

    graph = StateGraph(BeatState)

    def open_beat(state: BeatState) -> BeatState:
        result = engine.begin_beat()
        if not result["stepped"]:
            return {
                "status": engine.status,
                "stage": engine.stage,
                "beat": engine.beat_no,
                "current": None,
                "lane": None,
                "reason": engine.reason,
            }
        return {
            "status": engine.status,
            "stage": engine.stage,
            "beat": engine.beat_no,
            "current": roster[0] if roster else None,
            "lane": None,
            "trigger": None,
            "reason": "",
        }

    def close_beat(state: BeatState) -> BeatState:
        engine.end_beat()
        if engine.status not in ("accepted", "failed") and engine.beat_no >= engine.scenario.max_beats:
            engine.status = "failed"
            engine.reason = "超过最大节拍"
        return {
            "status": engine.status,
            "stage": engine.stage,
            "beat": engine.beat_no,
            "current": None,
            "reason": engine.reason,
        }

    def after_open(state: BeatState) -> str:
        if state.get("status") in ("accepted", "failed"):
            return END
        return state.get("current") or "close_beat"

    def after_agent(state: BeatState) -> str:
        # 一拍一旦开拍就要走完并收拍；中途变成 accepted 也不跳拍，
        # 这样拍数与直接用 Engine.beat() 完全一致。
        return state.get("current") or "close_beat"

    def after_close(state: BeatState) -> str:
        if state.get("status") in ("accepted", "failed"):
            return END
        return "open_beat"

    graph.add_node("open_beat", open_beat)
    graph.add_node("close_beat", close_beat)
    graph.add_edge(START, "open_beat")
    graph.add_conditional_edges("open_beat", after_open, entry_paths)
    graph.add_conditional_edges("close_beat", after_close, {END: END, "open_beat": "open_beat"})

    for index, agent_id in enumerate(roster):
        following = roster[index + 1] if index + 1 < len(roster) else None
        step = (
            {following: f"agent_{following}", "close_beat": "close_beat"}
            if following
            else {"close_beat": "close_beat"}
        )

        def make_node(agent_id=agent_id, following=following):
            def run_agent(state: BeatState) -> BeatState:
                lane = engine.tick_in_beat(agent_id)
                return {
                    "lane": lane,
                    "current": following,
                    "status": engine.status,
                    "stage": engine.stage,
                }

            return run_agent

        graph.add_node(f"agent_{agent_id}", make_node())
        graph.add_conditional_edges(f"agent_{agent_id}", after_agent, step)

    if checkpointer is None:
        checkpointer = MemorySaver()
    return graph.compile(checkpointer=checkpointer)


def _recursion_limit(engine: Engine) -> int:
    """每拍要经过 1 个开拍 + N 个角色 + 1 个收拍。"""
    return max(25, engine.scenario.max_beats * (len(engine.harness.agents) + 2) + 10)


def run_scenario(
    scenario: str = "harbor",
    workdir: Path | None = None,
    engine: Engine | None = None,
    clean: bool = False,
    on_step=None,
) -> dict:
    """用 LangGraph 跑完一场，返回引擎与图上的最终状态。"""
    engine = engine or Engine.start(scenario, workdir=workdir, clean=clean)
    graph = build_graph(engine)
    config = {"configurable": {"thread_id": engine.id}, "recursion_limit": _recursion_limit(engine)}
    state: BeatState = _initial(engine)
    for update in graph.stream(state, config=config, stream_mode="updates"):
        for node, delta in update.items():
            if on_step is not None:
                on_step(node, delta)
            if delta:
                state = {**state, **delta}
    return {"engine": engine, "state": graph.get_state(config).values, "graph": graph}


def describe_graph(engine: Engine) -> str:
    """给人看的拓扑：节点清单与连边，不依赖额外的绘图库。"""
    drawn = build_graph(engine).get_graph()
    lines = ["节点：" + "、".join(node.name for node in drawn.nodes.values())]
    for edge in drawn.edges:
        lines.append(f"  {edge.source} → {edge.target}")
    return "\n".join(lines)
