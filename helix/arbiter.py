"""冲突仲裁：检测冲突、写卷宗、把裁决送回流程。

角色不能直接写这份记录；只有运行时和页面上的裁决能改。
"""

from __future__ import annotations

ARTIFACT = "disputes"


def config(engine) -> dict:
    return getattr(engine.scenario, "collaboration", None) or {}


def _dispute_cfg(engine) -> dict:
    return config(engine).get("dispute") or {}


def items(engine) -> list[dict]:
    record = engine.store.items.get(ARTIFACT)
    if not record or not isinstance(record.get("body"), dict):
        return []
    return [dict(item) for item in record["body"].get("items") or []]


def open_items(engine) -> list[dict]:
    return [item for item in items(engine) if item.get("status") == "open"]


def _save(engine, records: list[dict]) -> None:
    engine.store.publish(ARTIFACT, ARTIFACT, "冲突仲裁记录", {"items": records})


def open_dispute(
    engine,
    *,
    kind: str,
    topic: str,
    parties: list[str],
    summary: str,
    evidence: dict | None = None,
    owner: str | None = None,
) -> dict:
    """同一冲突只开一份。打开后相关角色停手，等裁决。"""
    existing = items(engine)
    for item in existing:
        if item.get("status") == "open" and item.get("kind") == kind and item.get("topic") == topic:
            return item
    dispute = {
        "id": f"X-{len(existing) + 1:03d}",
        "kind": kind,
        "topic": topic,
        "parties": list(parties),
        "owner": owner or (parties[-1] if parties else None),
        "summary": summary,
        "evidence": evidence or {},
        "status": "open",
        "attempts": 0,
        "created_beat": engine.beat_no,
        "resolution": None,
    }
    existing.append(dispute)
    _save(engine, existing)
    engine.timeline.append(
        {
            "type": "notice",
            "beat": engine.beat_no,
            "message": {"id": f"n-{dispute['id']}", "intent": f"待仲裁：{summary}", "kind": "notice", "to": "*", "payload": {}},
        }
    )
    return dispute


def resolve(engine, dispute_id: str, choice: str, label: str, rationale: str) -> dict:
    """人工裁决。写一条裁决，重置相关配额，把任务送回负责人。"""
    choice = str(choice or "").strip()
    label = str(label or "").strip()
    rationale = str(rationale or "").strip()
    if not dispute_id or not choice or not label or not rationale:
        raise ValueError("裁决要写明冲突、选择、口径和理由")
    records = items(engine)
    target = next((item for item in records if item["id"] == dispute_id), None)
    if target is None:
        raise ValueError(f"没有这份冲突 {dispute_id}")
    if target.get("status") != "open":
        raise ValueError(f"{dispute_id} 已经处理过")
    max_attempts = int(_dispute_cfg(engine).get("max_attempts") or 2)
    decision_id = f"A-{dispute_id}"
    engine.decisions.append(
        {
            "id": decision_id,
            "topic": target["topic"],
            "question_id": dispute_id,
            "choice": choice,
            "label": label,
            "rationale": rationale,
        }
    )
    target["attempts"] = int(target.get("attempts") or 0) + 1
    target["resolution"] = {
        "by": "human",
        "decision_id": decision_id,
        "choice": choice,
        "label": label,
        "rationale": rationale,
    }
    target["status"] = "resolved" if target["attempts"] < max_attempts else "failed"
    _save(engine, records)
    if target["status"] == "failed":
        engine.status = "failed"
        engine.reason = "仲裁未收敛"
        return target
    for value in engine.scratch.values():
        if isinstance(value, dict):
            value.pop("failure_signatures", None)
            value.pop("spec_rebuilt", None)
    owner = target.get("owner") or (target.get("parties") or [None])[-1]
    sender = _facilitator(engine, exclude=owner)
    if owner:
        engine.scratch.setdefault(owner, {})["repairs"] = 0
        engine.scratch.setdefault(owner, {})["dispute_id"] = None
    message = engine.new_message(
        frm=sender,
        to=owner,
        kind="task",
        intent="仲裁已裁决，继续推进",
        payload={"goal": target["kind"], "arbitrated": True, "decision_id": decision_id, "label": label},
        caused_by=dispute_id,
        refs=[{"decision": decision_id}],
        expects=None,
        bootstrap=False,
    )
    engine.mailbox.deliver(message)
    engine.timeline.append(
        {
            "type": "message",
            "id": message["id"],
            "beat": engine.beat_no,
            "agent": sender,
            "action": "arbitrate",
            "message": message,
            "skill": "arbiter",
            "trace": [],
            "emitted": [message["id"]],
        }
    )
    return target


def _facilitator(engine, *, exclude: str | None = None) -> str:
    """仲裁信的发信人由声明决定：优先可暂停的协调者，其次在场第一人。"""
    candidates = [
        agent_id for agent_id in engine.participants.ordered() if agent_id != exclude
    ]
    preferred = [agent_id for agent_id in candidates if agent_id in engine.participants.pause_targets()]
    return (preferred or candidates)[0]


def note_failure(
    engine,
    failures: list[str],
    evidence: dict | None = None,
    *,
    agent_id: str | None = None,
    owner: str | None = None,
) -> bool:
    """同一组失败重复出现就转仲裁，而不是无限复核。返回是否已开仲裁。"""
    cfg = config(engine)
    if cfg.get("level") != "L2" or not _dispute_cfg(engine).get("enabled"):
        return False
    tester = agent_id or _first_tool_holder(engine, "test.run")
    if tester is None:
        return False
    owner = owner or next(iter(engine.participants.producers_of("code")), tester)
    signature = ",".join(sorted(failures)) or "pytest"
    scratch = engine.scratch.setdefault(tester, {})
    seen = list(scratch.get("failure_signatures") or [])
    limit = int(cfg.get("critique_round_limit") or 2)
    if seen.count(signature) + 1 < limit:
        seen.append(signature)
        scratch["failure_signatures"] = seen
        return False
    open_dispute(
        engine,
        kind="critique_loop",
        topic=signature,
        parties=[tester, owner],
        owner=owner,
        summary=f"同一组失败已经出现 {limit} 次：{signature}",
        evidence=evidence or {"failures": list(failures)},
    )
    scratch["dispute_id"] = next(
        item["id"]
        for item in items(engine)
        if item.get("status") == "open" and item.get("topic") == signature
    )
    return True


def _first_tool_holder(engine, tool: str) -> str | None:
    for agent_id in engine.participants.ordered():
        if tool in engine.harness.agents[agent_id].tool_names:
            return agent_id
    return None
