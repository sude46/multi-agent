"""外部断言：用固定用例直接检查模型写的 src，不依赖它自己写的测试。

评测里 `accepted` 只说明模型自己的测试通过了。这里另起一个进程，按用例声明的
调用与期望值检查真实函数，结果单独记录，避免「自测自评」。
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC_NAME = ".helix_oracle.json"


def _load(src: Path) -> tuple[list[tuple[str, object]], list[str]]:
    """按路径加载 src 下的模块。文件名由模型决定，所以不按包名导入。"""
    modules: list[tuple[str, object]] = []
    errors: list[str] = []
    if not src.is_dir():
        return modules, errors
    sys.path.insert(0, str(src))
    try:
        for index, path in enumerate(sorted(src.rglob("*.py"))):
            if path.name.startswith("__"):
                continue
            name = f"_helix_oracle_mod_{index}_{path.stem}"
            spec = importlib.util.spec_from_file_location(name, path)
            if spec is None or spec.loader is None:
                errors.append(f"{path.name}: 无法加载")
                continue
            module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
            except Exception as exc:  # 模型代码可能在导入时就崩
                errors.append(f"{path.name}: {type(exc).__name__}: {exc}")
                continue
            modules.append((path.name, module))
    finally:
        try:
            sys.path.remove(str(src))
        except ValueError:
            pass
    return modules, errors


def _callable_in(modules: list[tuple[str, object]], name: str):
    for _, module in modules:
        candidate = getattr(module, name, None)
        if callable(candidate):
            return candidate
    return None


def run(workdir: Path, spec: dict) -> dict:
    """在目标工作目录里跑一组固定用例。不捕获模型 stdout，结果通过返回值交回。"""
    name = str((spec or {}).get("call") or "").strip()
    cases = list((spec or {}).get("cases") or [])
    if not name or not cases:
        return {"passed": False, "checked": 0, "failures": [], "reason": "外部断言缺少 call 或 cases"}
    modules, errors = _load(Path(workdir) / "src")
    target = _callable_in(modules, name)
    if target is None:
        reason = f"src 里没有可调用的 {name}"
        if errors:
            reason += "；导入错误：" + "；".join(errors[:3])
        return {"passed": False, "checked": 0, "failures": [], "reason": reason, "import_errors": errors}
    failures: list[str] = []
    for index, case in enumerate(cases, 1):
        label = str(case.get("label") or f"用例{index}")
        args = list(case.get("args") or [])
        kwargs = dict(case.get("kwargs") or {})
        try:
            value = target(*args, **kwargs)
        except Exception as exc:
            if case.get("expect_error"):
                continue
            failures.append(f"{label}：抛出 {type(exc).__name__}: {exc}")
            continue
        if case.get("expect_error"):
            failures.append(f"{label}：应当报错，实际返回 {value!r}")
            continue
        expected = case.get("returns")
        if value != expected:
            failures.append(f"{label}：期望 {expected!r}，实际 {value!r}")
    return {
        "passed": not failures,
        "checked": len(cases),
        "failures": failures,
        "reason": "" if not failures else failures[0],
        "import_errors": errors,
    }


def check(workdir: Path, spec: dict, timeout: int = 30) -> dict:
    """另起进程跑断言，模型代码死循环时不会拖住评测。"""
    workdir = Path(workdir)
    spec_path = workdir / SPEC_NAME
    try:
        spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        return {"passed": False, "checked": 0, "failures": [], "reason": f"写断言文件失败：{exc}"}
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT), str(workdir / "src"), env.get("PYTHONPATH", "")]).strip(os.pathsep)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "helix.oracle", str(workdir), str(spec_path)],
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"passed": False, "checked": 0, "failures": [], "reason": f"外部断言超过 {timeout} 秒"}
    lines = [line for line in (completed.stdout or "").strip().splitlines() if line.strip()]
    if not lines:
        detail = (completed.stderr or "").strip()[-500:]
        return {"passed": False, "checked": 0, "failures": [], "reason": f"断言进程没有输出：{detail}"}
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError:
        return {"passed": False, "checked": 0, "failures": [], "reason": "断言进程输出不是 JSON"}


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(json.dumps({"passed": False, "checked": 0, "failures": [], "reason": "参数不对"}, ensure_ascii=False))
        return 2
    workdir, spec_path = Path(argv[0]), Path(argv[1])
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"passed": False, "checked": 0, "failures": [], "reason": str(exc)}, ensure_ascii=False))
        return 2
    result = run(workdir, spec)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
