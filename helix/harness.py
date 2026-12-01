"""读取角色 harness：AGENT.md、技能、知识和工具允许名单必须互相一致。"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENTS = ROOT / "agents"


class HarnessError(Exception):
    pass


def split_frontmatter(text: str, path: Path) -> tuple[dict, str]:
    raw = text.lstrip("\ufeff")
    if not raw.startswith("---"):
        raise HarnessError(f"{path} 缺少 frontmatter")
    rest = raw[3:]
    if rest.startswith("\n"):
        rest = rest[1:]
    end = rest.find("\n---")
    if end < 0:
        raise HarnessError(f"{path} 的 frontmatter 未闭合")
    try:
        meta = json.loads(rest[:end].strip())
    except json.JSONDecodeError as exc:
        raise HarnessError(f"{path} 的 frontmatter 不是 JSON：{exc}") from exc
    body = rest[end + 4 :].strip()
    if not body:
        raise HarnessError(f"{path} 正文是空的")
    return meta, body


class Skill:
    def __init__(self, meta: dict, body: str, path: Path) -> None:
        self.meta = meta
        self.body = body
        self.path = path
        self.id = meta["id"]
        self.entry = meta["entry"]
        self.kinds = list(meta.get("kinds") or [])
        self.goals = list(meta.get("goals") or [])
        self.tools = list(meta.get("tools") or [])
        self.consumes = list(meta.get("consumes") or [])
        self.produces = list(meta.get("produces") or [])

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "entry": self.entry,
            "kinds": self.kinds,
            "goals": self.goals,
            "tools": self.tools,
            "consumes": self.consumes,
            "produces": self.produces,
            "body": self.body,
            "release_on_settle": self.meta.get("release_on_settle"),
            "raw_meta": self.meta,
        }


class Knowledge:
    def __init__(self, meta: dict, body: str, path: Path) -> None:
        self.id = meta["id"]
        self.title = meta["title"]
        self.tags = list(meta.get("tags") or [])
        self.body = body
        self.path = path

    def as_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "tags": self.tags, "body": self.body}


class Agent:
    def __init__(
        self,
        meta: dict,
        body: str,
        tools: list[dict],
        skills: list[Skill],
        knowledge: list[Knowledge],
        raw: str,
    ) -> None:
        self.id = meta["id"]
        self.name = meta["name"]
        self.voice = meta["voice"]
        self.budget = int(meta["budget"])
        self.fetch_cap = int(meta["fetch_cap"])
        self.order = int(meta.get("order") or 10000)
        self.decider = str(meta.get("decider") or "model")
        self.pause_target = bool(meta.get("pause_target"))
        self.tool_names = list(meta["tools"])
        self.tools = tools
        self.prefixes = {item["name"]: item.get("path_prefix") for item in tools}
        self.skills = skills
        self.knowledge = knowledge
        self.body = body
        self.raw = raw

    def match(self, env: dict) -> Skill | None:
        goal = (env.get("payload") or {}).get("goal")
        hits = []
        for skill in self.skills:
            if env["kind"] not in skill.kinds:
                continue
            if skill.goals and goal not in skill.goals:
                continue
            hits.append(skill)
        if len(hits) > 1:
            names = "、".join(skill.id for skill in hits)
            raise HarnessError(f"{self.id} 的技能冲突：{env['kind']} {goal} → {names}")
        return hits[0] if hits else None

    def public(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "voice": self.voice,
            "budget": self.budget,
            "fetch_cap": self.fetch_cap,
            "tools": self.tools,
            "agent_md": self.raw,
            "skills": [skill.as_dict() for skill in self.skills],
            "knowledge": [doc.as_dict() for doc in self.knowledge],
        }


class Harness:
    def __init__(self, agents: dict[str, Agent], catalog: list[dict]) -> None:
        self.agents = agents
        self.catalog = catalog

    def agent(self, agent_id: str) -> Agent:
        return self.agents[agent_id]


def load_harness(registry: dict[str, object], root: Path | None = None, agents: list[str] | None = None) -> Harness:
    base = (root or ROOT) / "agents"
    catalog = json.loads((base / "tool_catalog.json").read_text(encoding="utf-8"))["tools"]
    known = {item["name"] for item in catalog}
    folders = sorted(path for path in base.iterdir() if path.is_dir())
    if agents is not None:
        wanted = list(dict.fromkeys(agents))
        available = {path.name for path in folders}
        missing = [name for name in wanted if name not in available]
        if missing:
            raise HarnessError("场景声明的参与者不存在：" + "、".join(missing))
        folders = [path for path in folders if path.name in set(wanted)]
    found: dict[str, Agent] = {}
    for folder in folders:
        agent_path = folder / "AGENT.md"
        if not agent_path.exists():
            continue
        meta, body = split_frontmatter(agent_path.read_text(encoding="utf-8"), agent_path)
        if meta["id"] != folder.name:
            raise HarnessError(f"{agent_path} 的 id 与目录不一致")
        allow = json.loads((folder / "tools.json").read_text(encoding="utf-8"))["allow"]
        allow_names = [item["name"] for item in allow]
        if set(allow_names) != set(meta["tools"]) or len(allow_names) != len(meta["tools"]):
            raise HarnessError(f"{meta['id']} 的 AGENT.md 与 tools.json 不一致")
        unknown = [name for name in allow_names if name not in known]
        if unknown:
            raise HarnessError(f"{meta['id']} 使用了未登记的工具：{unknown}")
        skills = []
        for skill_path in sorted((folder / "skills").glob("*.md")):
            skill_meta, skill_body = split_frontmatter(skill_path.read_text(encoding="utf-8"), skill_path)
            if skill_meta["entry"] not in registry:
                raise HarnessError(f"{skill_path} 的入口 {skill_meta['entry']} 没有实现")
            extra = [name for name in skill_meta.get("tools") or [] if name not in allow_names]
            if extra:
                raise HarnessError(f"{skill_path} 申请了角色没有的工具：{extra}")
            skills.append(Skill(skill_meta, skill_body, skill_path))
        knowledge = []
        knowledge_dir = folder / "knowledge"
        if knowledge_dir.exists():
            for doc_path in sorted(knowledge_dir.glob("*.md")):
                doc_meta, doc_body = split_frontmatter(doc_path.read_text(encoding="utf-8"), doc_path)
                knowledge.append(Knowledge(doc_meta, doc_body, doc_path))
        found[meta["id"]] = Agent(meta, body, allow, skills, knowledge, agent_path.read_text(encoding="utf-8"))
    return Harness(found, catalog)
