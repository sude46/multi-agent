"""方案门禁：没有映射的需求不能进入实现。"""

from __future__ import annotations


def evaluate_gate(
    requirements: list[dict],
    spec: dict | None,
    adr: dict | None,
    decisions: list[dict],
    *,
    questions: list[dict] | None = None,
) -> dict:
    errors: list[str] = []
    if not requirements:
        errors.append("还没有需求")
    if not spec:
        errors.append("还没有领域模型")
    if not adr:
        errors.append("还没有架构裁决")
    if errors:
        return {"ok": False, "errors": errors}

    req_ids = [req["id"] for req in requirements]
    for req in requirements:
        if req.get("status") != "confirmed" or req.get("blocks"):
            errors.append(f"{req.get('id')} 仍是待裁决状态")
    for question in questions or []:
        if question.get("resolved"):
            continue
        if set(question.get("blocks") or []) & set(req_ids):
            errors.append(f"{question.get('id')} 仍未被委托方裁决")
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
    topics = {item["topic"] for item in decisions}
    policy_topics = set((spec.get("policies") or {}).keys())
    if topics - policy_topics:
        errors.append("方案没有覆盖裁决：" + "、".join(sorted(topics - policy_topics)))
    decision_ids = {item["id"] for item in decisions}
    adr_ids = set(adr.get("decision_ids") or [])
    if adr_ids != decision_ids:
        errors.append("ADR 没有写全裁决编号")
    citation = adr.get("citation")
    if not citation or citation not in (spec.get("knowledge_ids") or []):
        errors.append("ADR 没有引用知识")
    if not adr.get("rejected"):
        errors.append("ADR 没有写明被放弃的做法")
    return {"ok": not errors, "errors": errors}
