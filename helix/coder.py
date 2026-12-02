"""开发这一拍把任务交给编码代理。代理返回文件内容，运行时再写入 src/。"""

from __future__ import annotations

import json
from pathlib import Path

from helix import sandbox


class CoderError(Exception):
    pass


class ScriptedCoder:
    """录好的两稿。草稿和修复都是文件，不是运行时里的 render 函数。"""

    def __init__(self, recorded: Path) -> None:
        self.recorded = recorded
        self.name = "scripted"

    def write(self, workdir: Path, task: dict) -> dict:
        del workdir
        name = "repair" if task.get("failures") else "draft"
        manifest = self.recorded / "code.json"
        if manifest.exists():
            data = json.loads(manifest.read_text(encoding="utf-8"))
            entry = data.get(name) or data.get("draft")
            if not entry:
                raise CoderError(f"录制清单里没有 {name} 稿")
            source = self.recorded / entry["source"]
            if not source.exists():
                raise CoderError(f"没有录好的编码稿 {entry['source']}")
            return {
                "coder": self.name,
                "files": [{"path": entry["path"], "content": source.read_text(encoding="utf-8")}],
            }
        source = self.recorded / f"{name}.py"
        if not source.exists():
            raise CoderError(f"没有录好的编码稿 {name}.py")
        return {
            "coder": self.name,
            "files": [{"path": "src/split_bill.py", "content": source.read_text(encoding="utf-8")}],
        }


class ExternalCoder:
    """调用外部命令。命令读取工作目录里的 .helix_task.json，从标准输出交回文件。"""

    def __init__(self, command: list[str], name: str = "external") -> None:
        self.command = list(command)
        self.name = name

    def write(self, workdir: Path, task: dict) -> dict:
        del task
        try:
            result = sandbox.run([*self.command, str(workdir)], cwd=workdir, root=workdir, timeout=120)
        except (sandbox.SandboxError, OSError) as exc:
            raise CoderError(f"编码代理起不来：{exc}") from exc
        if result["timed_out"]:
            raise CoderError("编码代理超过 120 秒")
        if result["returncode"] != 0:
            detail = (result["stderr"] or result["stdout"] or "").strip()
            raise CoderError(detail or f"编码代理退出码 {result['returncode']}")
        try:
            payload = json.loads(result["stdout"])
        except json.JSONDecodeError as exc:
            raise CoderError("编码代理没有交回 JSON") from exc
        files = payload.get("files") or []
        if not files:
            raise CoderError("编码代理没有交回文件")
        return {"coder": self.name, "files": files}
