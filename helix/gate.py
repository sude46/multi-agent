"""方案门禁：门禁规则由场景声明，内核只提供谓词库。

场景在 scenario.json 的 `gate` 里写 `requires`（需要哪些工件）与
`predicates`（跑哪些检查）。没有声明时退回默认四件套，供新委托使用。
"""

from __future__ import annotations

DEFAULT_GATE = {
    "requires": [],
    "predicates": [
        "requirements_present",
        "spec_present",
        "adr_present",
        "requirements_confirmed",
        "questions_resolved",
        "spec_covers_requirements",
        "spec_covers_decisions",
        "adr_complete",
    ],
}


def _requirements_present(ctx: dict) -> list[str]:
    return [] if ctx["requirements"] else ["还没有需求"]


def _spec_present(ctx: dict) -> list[str]:
    return [] if ctx["spec"] else ["还没有领域模型"]


def _adr_present(ctx: dict) -> list[str]:
    return [] if ctx["adr"] else ["还没有架构裁决"]


def _requirements_confirmed(ctx: dict) -> list[str]:
    if not ctx["requirements"]:
        return []
    return [
        f"{req.get('id')} 仍是待裁决状态"
        for req in ctx["requirements"]
        if req.get("status") != "confirmed" or req.get("blocks")
    ]


def _questions_resolved(ctx: dict) -> list[str]:
    req_ids = {req["id"] for req in ctx["requirements"]}
    errors: list[str] = []
    for question in ctx["questions"]:
        if question.get("resolved"):
            continue
        if set(question.get("blocks") or []) & req_ids:
            errors.append(f"{question.get('id')} 仍未被委托方裁决")
    return errors


def _spec_covers_requirements(ctx: dict) -> list[str]:
    spec = ctx["spec"]
    if not spec:
        return []
    req_ids = [req["id"] for req in ctx["requirements"]]
    errors: list[str] = []
    mappings = spec.get("mappings") or []
    mapped = [item.get("req") for item in mappings]
    if sorted(mapped) != sorted(req_ids) or len(mapped) != len(set(mapped)):
        missing = [rid for rid in req_ids if rid not in mapped]
        extra = [rid for rid in mapped if rid not in req_ids]
        if missing:
            errors.append("缺少组件映射：" + "、".join(missing))
        if extra:
            errors.append("出现未知需求的映射：" + "、".join(str(item) for item in extra))
        if len(mapped) != len(set(mapped)):
            errors.append("测试映射有重复")
    for item in mappings:
        if not item.get("component") or not str(item.get("test", "")).startswith("test_"):
            errors.append(f"{item.get('req')} 的映射不完整")
    return errors


def _spec_covers_decisions(ctx: dict) -> list[str]:
    spec = ctx["spec"]
    if not spec:
        return []
    topics = {item["topic"] for item in ctx["decisions"]}
    covered = set((spec.get("policies") or {}).keys())
    if topics - covered:
        return ["方案没有覆盖裁决：" + "、".join(sorted(topics - covered))]
    return []


def _adr_complete(ctx: dict) -> list[str]:
    adr = ctx["adr"]
    if not adr:
        return []
    errors: list[str] = []
    decision_ids = {item["id"] for item in ctx["decisions"]}
    adr_ids = set(adr.get("decision_ids") or [])
    if adr_ids != decision_ids:
        errors.append("ADR 没有写全裁决编号")
    citation = adr.get("citation")
    if not citation or citation not in ((ctx["spec"] or {}).get("knowledge_ids") or []):
        errors.append("ADR 没有引用知识")
    if not adr.get("rejected"):
        errors.append("ADR 没有写明被放弃的做法")
    return errors


PREDICATES = {
    "requirements_present": _requirements_present,
    "spec_present": _spec_present,
    "adr_present": _adr_present,
    "requirements_confirmed": _requirements_confirmed,
    "questions_resolved": _questions_resolved,
    "spec_covers_requirements": _spec_covers_requirements,
    "spec_covers_decisions": _spec_covers_decisions,
    "adr_complete": _adr_complete,
}


def evaluate_gate_spec(
    gate_spec: dict,
    *,
    requirements: list[dict],
    spec: dict | None,
    adr: dict | None,
    decisions: list[dict],
    questions: list[dict] | None = None,
    artifacts: set[str] | None = None,
) -> dict:
    errors: list[str] = []
    for art_id in gate_spec.get("requires") or []:
        if artifacts is None or art_id not in artifacts:
            errors.append(f"缺少工件 {art_id}")
    ctx = {
        "requirements": requirements,
        "spec": spec,
        "adr": adr,
        "decisions": decisions,
        "questions": questions or [],
    }
    for name in gate_spec.get("predicates") or []:
        predicate = PREDICATES.get(name)
        if predicate is None:
            errors.append(f"未知门禁规则 {name}")
            continue
        errors.extend(predicate(ctx))
    return {"ok": not errors, "errors": errors}


def evaluate_gate(
    requirements: list[dict],
    spec: dict | None,
    adr: dict | None,
    decisions: list[dict],
    *,
    questions: list[dict] | None = None,
) -> dict:
    return evaluate_gate_spec(
        DEFAULT_GATE,
        requirements=requirements,
        spec=spec,
        adr=adr,
        decisions=decisions,
        questions=questions,
    )
