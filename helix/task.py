"""任务包与验收契约。

一个任务包只声明：目标、负责人、需要哪些工件、验收要看什么。
门禁不再绑死 prd/spec/adr 四件套，而是核对任务包自己的契约；当场景没有
声明任务包时，仍走原有的 evaluate_gate。
"""

from __future__ import annotations


def load_tasks(scenario) -> list[dict]:
    return [dict(item) for item in (scenario.data.get("tasks") or [])]


def evaluate_contract(task: dict, artifacts: list[dict]) -> dict:
    errors: list[str] = []
    by_id = {item["id"]: item for item in artifacts}
    for art_id in task.get("requires") or []:
        if art_id not in by_id:
            errors.append(f"缺少工件 {art_id}")
    for check in task.get("checks") or []:
        kind = check.get("kind")
        if kind == "artifact" and check.get("id") not in by_id:
            errors.append(check.get("message") or f"缺少工件 {check.get('id')}")
        elif kind == "slice":
            record = by_id.get(check.get("id"))
            if record is None or not (record.get("slices") or {}).get(check.get("slice")):
                errors.append(check.get("message") or f"{check.get('id')} 缺少切片 {check.get('slice')}")
    return {"ok": not errors, "errors": errors}
