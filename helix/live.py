"""新委托的一拍：模型选一个动作，循环检查后再执行。"""

from __future__ import annotations

import json

from helix.model_client import MISSING, ModelError
from helix.protocol import KIND_LABELS, ProtocolError

ACTIONS = {"idle", "tool", "emit"}
EMIT_KINDS = {"task", "handoff", "clarify", "clarify_reply", "critique", "escalate"}
SYSTEM = """你是弦枢里的一个角色。这一拍只做一件事。
只回复一个 JSON 对象，不要写 markdown。action 只能是 idle、tool、emit 三者之一，拼写必须一致。
空转：{"action":"idle","because":"原因"}
调用工具：{"action":"tool","tool":"工具名","args":{},"because":"原因"}
发信：{"action":"emit","to":"角色id","kind":"handoff","intent":"一句话","payload":{},"because":"原因"}
kind 只能是 task、handoff、clarify、clarify_reply、critique、escalate。
工件正文至少这些字段：
prd: {"requirements":[{"id":"R1","title":"...","status":"confirmed 或 blocked","blocks":[]}],"open_questions":[{"id":"Q1","topic":"...","prompt":"...","blocks":["R1"]}]}
spec: {"policies":{},"mappings":[{"req":"R1","component":"...","test":"test_..."}],"knowledge_ids":["splitting"]}
adr: {"title":"...","decision_ids":[],"citation":"splitting","rejected":["放弃的做法"]}，citation 必须在 spec.knowledge_ids 里。
验收前 tests 和 src 都要有文件；gate.evaluate 的 args 传 {}。
源码和测试都用 Python：源码写 src/*.py，测试写 tests/test_*.py。
test.run 的 args 必须是 {"path":"tests/test_xxx.py"}；测试写完后下一拍就 test.run。
tests 已存在时默认不重写；test.run 失败后先用 code.read 核对实现、再用 artifact.read 对照 spec：
失败用例的期望值和委托不符就是测试写错了，可以重写这份测试（路径不变），并在 because 里写明改了哪条期望；
只有实现确实不符合委托时，才把复核发给开发。
移交要带 payload.artifact，请示要带 payload.question_ids，答复要带 payload.decision_ids，复核要带 payload.summary 和非空的 payload.failures。
工具只能从本角色允许的名单里选。新委托没有预录口径，不要调用 stakeholder.ask；要问人就发 clarify。
委托已经写明的约束按字面实现；异常类型、错误文案这类实现细节不是不可逆口径，不要标 blocked，也不要为此发 clarify；未写明的非法输入按最保守方式抛 ValueError 或 TypeError。
选 code.delegate 只是把任务交给编码代理，你不要自己写源码，也不要宣布验收。
不可逆口径没有裁决之前，不要在方案或代码里假设。请示发出后，等人在页面上答复。
decisions 里的 label 就是已经答复的口径。这些问题编号和裁决编号都不要再发 clarify。
收信人只能是 roles 里的角色 id。
门禁通过之前不能写代码，也不能跑测试。测试通过后，运行时会写下这场的验收报告。
门禁返回的 errors 要逐条修掉；spec.policies 的键必须和 decisions 里的 topic 一一对应，修完重新 gate.evaluate。
常规顺序：publish prd（body 带 requirements 与 open_questions，被不可逆问题挡住的标 blocked）
→ 有阻塞就先 clarify，等人答复 → publish spec（policies、mappings）与 adr（title、decision_ids、citation、rejected）
→ gate.evaluate → 写 tests 再 test.run → 写 src → 再 test.run。
artifact.publish 的 args 是 {id, kind, title, body}，body 缺字段会让门禁过不了。
artifact.patch 的 args 是 {"id":"spec 或 adr","fields":{要改的字段}}；门禁报 ADR 没有引用知识时，用 artifact.patch 给 spec 补 knowledge_ids、给 adr 补 citation，两边保持一致，然后重新 gate.evaluate。
每拍先看 progress 和 your_last：工件已在卷宗里就不要重复发布，上一拍做过的事不要重复；
需要工件内容就先 artifact.read，读到的内容会在下一拍的 last_read 里。
缺什么补什么：prd → spec/adr → gate.evaluate → 写 tests → 写 src → test.run。
收到同一组失败的复核两次以上、且核对后确认实现已经符合委托时，不要重复同一修复；发 critique 给 verifier，指出测试期望可能写错了。"""


def live_tick(engine, agent, memory: dict, inbox: list[dict]) -> dict:
    from helix.context import Budget
    from helix.loop import _finish, _record
    from helix.toolbox import Box

    model = getattr(engine, "model", None)
    if model is None:
        engine.status = "failed"
        engine.reason = MISSING
        return _finish(engine, agent.id, "idle", "", MISSING, None, [], [])
    try:
        raw = model.complete(SYSTEM, _user_prompt(engine, agent, memory, inbox))
    except ModelError as exc:
        engine.status = "failed"
        engine.reason = str(exc)
        return _finish(engine, agent.id, "idle", "", str(exc), None, [], [])
    try:
        choice = _parse(raw)
    except ModelError as exc:
        return _refuse(engine, agent.id, str(exc))
    refusal = _validate(engine, agent, choice)
    if refusal:
        return _refuse(engine, agent.id, refusal)

    engine.scratch.setdefault(agent.id, {})["last_refusal"] = ""
    if choice["action"] == "idle":
        return _finish(engine, agent.id, "idle", "", choice.get("because") or "模型选择空转", None, [], [])

    message = None
    reply_to = choice.get("reply_to")
    if reply_to:
        message = engine.mailbox.take(agent.id, reply_to)
        if message is None:
            reason = f"收件箱里没有 {reply_to}"
            engine.scratch.setdefault(agent.id, {})["last_refusal"] = reason
            return _finish(engine, agent.id, "refused", "", reason, None, [], [])
    decision_id = engine.next_id(f"dec-{agent.id}")
    env = message if message is not None else {
        "id": decision_id,
        "run": engine.id,
        "from": agent.id,
        "to": agent.id,
        "kind": "task",
        "intent": choice["action"],
        "caused_by": decision_id,
        "refs": [],
        "expects": None,
        "payload": {"goal": choice["action"], "initiative": True},
    }
    tool_name = choice.get("tool")
    skill_tools = [tool_name] if choice["action"] == "tool" else []
    if tool_name == "test.run":
        skill_tools = ["test.run", "artifact.publish"]
    pack = engine.pack_for(agent, env if message is not None else {"refs": []})
    box = Box(
        engine,
        agent,
        {"id": "live", "tools": skill_tools, "entry": "live"},
        Budget(agent.budget, pack["spent"], agent.fetch_cap),
        message,
        decision_id=decision_id,
        force_initiative=message is None,
    )
    try:
        _execute(box, choice)
    except ProtocolError as exc:
        return _refuse(engine, agent.id, str(exc))
    failed = [entry for entry in box.trace if not entry.get("ok")]
    if failed:
        last = failed[-1]
        error = (last.get("summary") or {}).get("error") or "没有成功"
        box.scratch["last_refusal"] = f"{last.get('tool')} 没有成功：{error}"
    decision = {
        "action": choice["action"] if choice["action"] != "tool" else tool_name,
        "because": choice.get("because") or choice["action"],
    }
    return _record(engine, agent.id, decision, message, box, "live", pack)


def _refuse(engine, agent_id: str, reason: str):
    from helix.loop import _finish

    engine.scratch.setdefault(agent_id, {})["last_refusal"] = reason
    engine.timeline.append(
        {"type": "idle", "beat": engine.beat_no, "agent": agent_id, "because": reason, "refused": True}
    )
    return _finish(engine, agent_id, "refused", "", reason, None, [], [])


def _user_prompt(engine, agent, memory: dict, inbox: list[dict]) -> str:
    index = [
        {"id": item["id"], "slices": list(item.get("slice_names") or item.get("slices") or [])}
        for item in engine.store.index()
    ]
    letters = [
        {"id": item["id"], "from": item["from"], "kind": item["kind"], "intent": item["intent"]}
        for item in inbox
    ]
    files = []
    for folder in ("src", "tests"):
        root = engine.workdir / folder
        if not root.exists():
            continue
        for path in sorted(root.rglob("*")):
            if path.is_file():
                files.append(path.relative_to(engine.workdir).as_posix())
    view = {
        "role": agent.id,
        "voice": agent.voice,
        "goal": agent.body.split("\n", 1)[0],
        "tools": [
            name
            for name in agent.tool_names
            if name not in set((engine.scratch.get(agent.id) or {}).get("blocked_tools") or [])
        ],
        "mission": engine.scenario.mission,
        "brief": engine.scenario.brief,
        "inbox": letters,
        "files": files,
        "artifacts": index,
        "progress": _progress(engine, files),
        "your_last": _last_action(engine, agent.id),
        "last_read": (engine.scratch.get(agent.id) or {}).get("last_read") or {},
        "last_gate": (engine.scratch.get(agent.id) or {}).get("last_gate") or {},
        "next_step": _next_step(engine, agent),
        "decisions": [
            {
                "id": item["id"],
                "question_id": item.get("question_id") or "",
                "topic": item.get("topic") or "",
                "choice": item.get("choice") or "",
                "label": item.get("label") or "",
                "rationale": item.get("rationale") or "",
            }
            for item in engine.decisions
        ],
        "roles": list(engine.harness.agents),
        "requirements": [item["id"] for item in engine.requirements],
        "pending": open_questions(engine),
        "last_refusal": memory.get("last_refusal") or engine.scratch.get(agent.id, {}).get("last_refusal") or "",
    }
    return json.dumps(view, ensure_ascii=False)


def _progress(engine, files: list[str]) -> dict:
    verification = engine.store.items.get("verification")
    return {
        "prd": "prd" in engine.store.items,
        "requirements": [
            {"id": item.get("id"), "title": item.get("title"), "status": item.get("status")}
            for item in engine.requirements
        ],
        "decisions": len(engine.decisions),
        "spec": engine.spec is not None,
        "adr": engine.adr is not None,
        "gate_ok": bool(engine.gate_ok),
        "tests": any(path.startswith("tests/") for path in files),
        "src": any(path.startswith("src/") for path in files),
        "verification": bool(verification and verification.get("body", {}).get("passed")),
    }


def _last_action(engine, agent_id: str) -> dict:
    for item in reversed(engine.timeline):
        if item.get("agent") != agent_id:
            continue
        message = item.get("message") or {}
        return {
            "action": item.get("action") or item.get("type"),
            "because": item.get("because") or message.get("intent") or "",
            "tools": [entry.get("tool") for entry in item.get("trace") or []],
        }
    return {}


def _parse(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        choice = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelError("模型没有返回一个 JSON 动作") from exc
    if not isinstance(choice, dict):
        raise ModelError("模型必须返回一个 JSON 对象")
    return choice


def _repeat_guard(engine, agent, tool: str, args: dict) -> str:
    """同一个工具、同一组参数连做三次就退回，逼模型换一种推进方式。"""
    if engine.relaxed:
        return ""
    key = tool + ":" + json.dumps(args, sort_keys=True, ensure_ascii=False)
    scratch = engine.scratch.setdefault(agent.id, {})
    if scratch.get("repeat_key") == key:
        scratch["repeat_count"] = int(scratch.get("repeat_count") or 1) + 1
    else:
        scratch["repeat_key"] = key
        scratch["repeat_count"] = 1
    if scratch["repeat_count"] > 2:
        return "同一个动作已经连续做了三次，换个推进方式"
    return ""


def _next_step(engine, agent) -> str:
    """给出当前最缺的一步；只对能推进的角色说，不替模型做决定。"""
    if engine.relaxed:
        return ""
    store = engine.store.items
    if "prd" not in store and agent.id in engine.participants.producers_of("prd"):
        return "裁决齐了就发布 prd（body 带 requirements 与 open_questions），不要反复答复同一批裁决"
    if "prd" in store and "spec" not in store and agent.id in engine.participants.producers_of("spec"):
        return "prd 已齐，发布 spec（policies、mappings），不要重复发布 prd"
    if "spec" in store and "adr" not in store and agent.id in engine.participants.producers_of("adr"):
        return "spec 已发布，还缺 adr：发布 adr（title、decision_ids、citation、rejected），不要重复发布 spec"
    if "gate.evaluate" in (agent.tool_names or []) and not engine.gate_ok:
        if "spec" not in store or "adr" not in store:
            return ""
        errors = ((engine.scratch.get(agent.id) or {}).get("last_gate") or {}).get("errors") or []
        if errors:
            if (engine.scratch.get(agent.id) or {}).get("patched_since_gate"):
                return "已修订，调用 gate.evaluate 重新评审"
            return "门禁未过：" + "；".join(str(item) for item in errors) + "。用 artifact.patch 修订后再评审，不要只读"
        return "spec 与 adr 已齐，调用 gate.evaluate"
    if not engine.gate_ok:
        return ""
    return _build_step(engine, agent)


def _build_step(engine, agent) -> str:
    """门禁通过后，按角色能写在哪、能跑什么，指出还缺 tests 还是 src。"""
    src = _folder_has(engine.workdir / "src", "*.py")
    tests = _folder_has(engine.workdir / "tests", "test_*.py")
    verification = engine.store.items.get("verification")
    passed = bool(verification and (verification.get("body") or {}).get("passed"))
    tools = set(agent.tool_names or [])
    prefixes = dict(getattr(agent, "prefixes", {}) or {})
    can_test = "test.run" in tools
    can_write_tests = prefixes.get("code.write") == "tests/"
    can_write_src = prefixes.get("code.write") == "src/"
    if not tests:
        if can_write_tests or can_test:
            return "门禁已通过，先写 tests/test_*.py；下一拍再 test.run"
        return "等待测试方写 tests；你只能写 src/"
    if not src:
        if can_write_src:
            return "门禁已通过，把实现写进 src/"
        return "等待实现方写 src/"
    if verification and not passed:
        if can_test:
            return "test.run 已经失败：不要再重复 code.read；先判断测试期望是否写错，写错就 code.write 重写 tests/test_*.py，实现不对就把复核发给开发；改完再 test.run"
        if can_write_tests:
            return "测试可能写错了：核对委托后重写 tests/test_*.py，下一拍再 test.run；不要反复读同一个文件"
        if can_write_src:
            return "收到失败复核先修 src/；已经核对过就不要再 code.read，确认实现符合委托就发 critique 给 verifier"
        return ""
    if can_test and not passed:
        return "tests 与 src 已齐，调用 test.run"
    return ""


def _folder_has(folder, pattern: str) -> bool:
    return folder.is_dir() and any(path.is_file() for path in folder.rglob(pattern))


def _with_next(engine, agent, reason: str) -> str:
    """退回一个动作时顺带给出下一步，避免模型在同一处反复撞墙。"""
    nxt = _next_step(engine, agent)
    if nxt and nxt not in reason:
        return reason + "；下一步：" + nxt
    return reason


def _refuse_tool(engine, agent, tool: str, reason: str) -> str:
    """检索和读取被退回三次就本场停用，逼模型换一条路；写工件和门禁不封。"""
    scratch = engine.scratch.setdefault(agent.id, {})
    counts = scratch.setdefault("refusal_counts", {})
    counts[tool] = int(counts.get(tool) or 0) + 1
    if tool in {"knowledge.search", "artifact.read"} and counts[tool] >= 3:
        blocked = scratch.setdefault("blocked_tools", [])
        if tool not in blocked:
            blocked.append(tool)
        reason += f"；本场已停用 {tool}，不要再选它"
    return _with_next(engine, agent, reason)


def _validate(engine, agent, choice: dict) -> str:
    action = choice.get("action")
    if action not in ACTIONS:
        return "动作不在菜单里"
    if action == "tool":
        tool = choice.get("tool")
        if tool not in agent.tool_names:
            return f"这个角色不能使用 {tool}"
        blocked = (engine.scratch.get(agent.id) or {}).get("blocked_tools") or []
        if tool in blocked:
            return _with_next(engine, agent, f"{tool} 本场已停用，改用允许的工具推进")
        if not isinstance(choice.get("args"), dict):
            return "工具参数必须是对象"
        catalog = {item["name"]: item for item in engine.harness.catalog}
        required = catalog.get(tool, {}).get("required") or []
        missing = [key for key in required if key not in choice["args"]]
        if missing:
            return "工具参数缺少：" + "、".join(missing)
        if tool == "stakeholder.ask" and not (engine.scenario.oracle or {}).get("answers"):
            return "新委托没有预录口径，要问人就发 clarify"
        if tool in {"code.write", "code.delegate", "test.run"} and not engine.gate_ok:
            return "门禁还没通过"
        if tool == "knowledge.search" and not engine.relaxed:
            used = int((engine.scratch.get(agent.id) or {}).get("search_count") or 0)
            if used >= 2:
                reason = "检索次数已经用完，先发布方案或 ADR"
                if "spec" in engine.store.items and "adr" in engine.store.items and "gate.evaluate" in (agent.tool_names or []):
                    reason = "检索次数已经用完；spec 与 adr 已齐，直接调用 gate.evaluate"
                return _refuse_tool(engine, agent, tool, reason)
            engine.scratch.setdefault(agent.id, {})["search_count"] = used + 1
        if tool == "artifact.publish" and not engine.relaxed:
            art_id = str((choice.get("args") or {}).get("id") or "")
            scratch = engine.scratch.setdefault(agent.id, {})
            counts = scratch.setdefault("publish_counts", {})
            counts[art_id] = int(counts.get(art_id) or 0) + 1
            if counts[art_id] > 3:
                return _refuse_tool(engine, agent, tool, f"{art_id} 已经发布过三次，改用 artifact.patch 修订或推进下一步")
        problem = _repeat_guard(engine, agent, tool, choice.get("args") or {})
        if problem:
            return _refuse_tool(engine, agent, tool, problem)
    if action == "emit":
        if choice.get("to") not in engine.harness.agents:
            return "收信人不是这场里的角色"
        if choice.get("kind") not in EMIT_KINDS or choice.get("kind") not in KIND_LABELS:
            return "这封信的类型不在协议里"
        if not isinstance(choice.get("payload"), dict):
            return "信的正文必须是对象"
        if not str(choice.get("intent") or "").strip():
            return "信要有一句话说明意图"
        if choice.get("kind") == "clarify":
            ids = (choice.get("payload") or {}).get("question_ids")
            if not isinstance(ids, list) or not ids:
                return "请示必须带上问题编号"
            again = [qid for qid in ids if qid in _settled_ids(engine)]
            if again:
                return "这些问题已经有裁决，不要再请示：" + "、".join(str(qid) for qid in again)
        if choice.get("kind") == "clarify_reply":
            ids = (choice.get("payload") or {}).get("decision_ids") or []
            done = set(getattr(engine, "answered_decisions", set()) or set())
            if not engine.relaxed and ids and all(qid in done for qid in ids):
                return "这些裁决已经答复过，先去发布 prd 或推进"
    return ""


def _execute(box, choice: dict) -> None:
    action = choice["action"]
    if action == "tool":
        _call_tool(box, choice["tool"], choice["args"])
        return
    expects = choice.get("expects")
    if expects is not None and not isinstance(expects, dict):
        raise ProtocolError("expects 必须是对象")
    box.emit(
        to=choice["to"],
        kind=choice["kind"],
        intent=str(choice["intent"]),
        payload=dict(choice["payload"]),
        expects=expects,
    )


def _call_tool(box, name: str, args: dict) -> None:
    if name == "artifact.read":
        result = box.read(args["id"], args.get("slice"))
        if result["ok"]:
            box.scratch["last_read"] = {
                "id": args["id"],
                "slice": args.get("slice"),
                "data": result["data"],
            }
    elif name == "artifact.publish":
        box.publish(args["id"], args["kind"], args["title"], args["body"])
    elif name == "artifact.patch":
        result = box.patch(args["id"], args["fields"])
        if result.get("ok"):
            box.scratch["patched_since_gate"] = True
    elif name == "artifact.list":
        box.run.store.index()
    elif name == "decision.record":
        box.record_decision(args)
    elif name == "stakeholder.ask":
        box.ask(list(args["question_ids"]))
    elif name == "knowledge.search":
        box.search(args["query"])
    elif name == "context.pin":
        box.pin(args["key"], args["text"])
    elif name == "code.write":
        box.write_code(args["path"], args["content"])
    elif name == "code.read":
        box.read_code(args["path"])
    elif name == "gate.evaluate":
        result = box.gate()
        box.scratch["patched_since_gate"] = False
        box.scratch["last_gate"] = result.get("data") or {}
        if result.get("data", {}).get("ok"):
            box.run.gate_ok = True
    elif name == "code.delegate":
        result = box.delegate(
            {
                "instruction": args["instruction"],
                "spec": args["spec"],
                "failures": list(args.get("failures") or []),
                "excerpt": args.get("excerpt") or "",
            }
        )
        if not result["ok"]:
            box.scratch["last_refusal"] = result["error"]
    elif name == "test.run":
        result = box.run_tests(args["path"])
        if result["ok"]:
            _settle_tests(box, result["data"])
    else:
        raise ProtocolError(f"菜单还不能执行 {name}")


def _settled_ids(engine) -> set[str]:
    settled: set[str] = set()
    for item in engine.decisions:
        if item.get("id"):
            settled.add(item["id"])
        if item.get("question_id"):
            settled.add(item["question_id"])
    for item in engine.timeline:
        message = item.get("message")
        if not message or message.get("kind") != "clarify_reply":
            continue
        payload = message.get("payload") or {}
        settled.update(payload.get("question_ids") or [])
        settled.update(payload.get("decision_ids") or [])
    return settled


def open_questions(engine) -> list[dict]:
    answered = _settled_ids(engine)
    found: list[dict] = []
    seen: set[str] = set()
    prompts = {item["id"]: item.get("prompt") or "" for item in engine.questions}
    topics = {item["id"]: item.get("topic") or "" for item in engine.questions}
    for box in engine.mailbox.boxes.values():
        for message in box:
            if message.get("kind") != "clarify":
                continue
            for qid in message.get("payload", {}).get("question_ids") or []:
                if qid in answered or qid in seen:
                    continue
                seen.add(qid)
                found.append(
                    {
                        "question_id": qid,
                        "from": message["from"],
                        "to": message["to"],
                        "intent": message["intent"],
                        "prompt": prompts.get(qid) or message["intent"],
                        "topic": topics.get(qid) or "policy",
                        "message_id": message["id"],
                    }
                )
    return found


def answer_live(engine, question_id: str, choice: str, label: str, rationale: str) -> dict:
    if engine.scenario.mode != "live":
        raise ValueError("只有新委托能在页面上答复")
    choice = str(choice or "").strip()
    label = str(label or "").strip()
    rationale = str(rationale or "").strip()
    if not question_id or not choice or not label or not rationale:
        raise ValueError("答复要写明问题、选择、口径和理由")
    pending = {item["question_id"]: item for item in open_questions(engine)}
    found = pending.get(question_id)
    if found is None:
        raise ValueError(f"没有待答复的 {question_id}")
    decision_id = f"D-{question_id}"
    engine.decisions.append(
        {
            "id": decision_id,
            "topic": found["topic"] or "policy",
            "question_id": question_id,
            "choice": choice,
            "label": label,
            "rationale": rationale,
        }
    )
    _confirm_prd(engine, question_id)
    message = engine.new_message(
        frm=found["to"],
        to=found["from"],
        kind="clarify_reply",
        intent=label,
        payload={
            "decision_ids": [decision_id],
            "question_ids": [question_id],
            "choice": choice,
            "label": label,
            "rationale": rationale,
        },
        caused_by=found["message_id"],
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
            "agent": found["to"],
            "action": "answer",
            "message": message,
            "skill": "live",
            "trace": [],
            "emitted": [message["id"]],
        }
    )
    return message


def _confirm_prd(engine, question_id: str) -> None:
    record = engine.store.items.get("prd")
    if record is None or not isinstance(record.get("body"), dict):
        return
    body = record["body"]
    questions = []
    for item in body.get("open_questions") or []:
        copied = dict(item)
        if copied.get("id") == question_id:
            copied["resolved"] = True
        questions.append(copied)
    resolved = {item["id"] for item in questions if item.get("resolved")}
    requirements = []
    for item in body.get("requirements") or []:
        copied = dict(item)
        blocks = [qid for qid in (copied.get("blocks") or []) if qid not in resolved]
        copied["blocks"] = blocks
        if not blocks and copied.get("status") != "confirmed":
            copied["status"] = "confirmed"
        requirements.append(copied)
    updated = engine.store.patch("prd", {"requirements": requirements, "open_questions": questions})
    engine.sync_artifact(updated)


def _settle_tests(box, data: dict) -> None:
    from helix import actions

    code = box.run.store.items.get("code")
    tested_rev = 0 if code is None else int(code["rev"])
    box.scratch["last_code_rev"] = tested_rev
    if data["passed"] and not _source_on_disk(box, code):
        actions.publish_verification(box, data, tested_rev)
        box.scratch["last_refusal"] = "测试通过，但还没有实现落盘"
        box.notice("测试通过，但还没有实现落盘")
        return
    actions.settle_tests(box, data, tested_rev, report_title="验收报告")


def _source_on_disk(box, code) -> bool:
    if code is not None:
        path = str((code.get("body") or {}).get("path") or "")
        if path and (box.run.workdir / path).is_file():
            return True
    source = box.run.workdir / "src"
    return source.is_dir() and any(item.is_file() for item in source.rglob("*.py"))
