"""受控子进程：限制工作目录、超时、环境变量和输出长度。

这不是容器级隔离：同机进程仍可能被恶意代码逃逸。这里解决的是最常见的
“把模型密钥带进子进程、在仓库外写文件、输出刷爆内存、卡死 worker”。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ALLOWED_ENV = {
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
    "LANG",
    "LC_ALL",
    "PYTHONIOENCODING",
    "PYTHONUTF8",
    "PYTHONDONTWRITEBYTECODE",
}
SENSITIVE = ("API_KEY", "SECRET", "TOKEN", "PASSWORD", "PASSWD", "CREDENTIAL")


class SandboxError(ValueError):
    pass


def clean_env(extra: dict | None = None) -> dict[str, str]:
    """只保留运行命令必需的环境变量；模型密钥、JWT 密钥默认不带进去。"""
    env = {key: value for key, value in os.environ.items() if key.upper() in ALLOWED_ENV}
    for key, value in (extra or {}).items():
        name = str(key)
        if any(token in name.upper() for token in SENSITIVE):
            continue
        env[name] = str(value)
    return env


def resolve_in_root(root: Path, path: str) -> Path:
    """把相对路径解析到 root 内；绝对路径和 symlink 逃逸都拒绝。"""
    root = Path(root).resolve()
    raw = str(path or "").replace("\\", "/")
    if not raw:
        raise SandboxError("路径不能为空")
    if raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        raise SandboxError("路径必须是工作目录内的相对路径")
    candidate = (root / raw).resolve()
    if not candidate.is_relative_to(root):
        raise SandboxError("路径不能跳出工作目录")
    return candidate


def run(
    command: list[str],
    *,
    cwd: Path,
    root: Path,
    timeout: float = 120,
    env: dict | None = None,
    max_output: int = 64_000,
) -> dict:
    """执行一个命令；不经过 shell，返回截断后的 stdout/stderr。"""
    if not isinstance(command, list) or not command or not all(isinstance(item, str) for item in command):
        raise SandboxError("命令必须是字符串列表")
    cwd = Path(cwd).resolve()
    root = Path(root).resolve()
    if not cwd.is_dir():
        raise SandboxError(f"工作目录不存在：{cwd}")
    if not cwd.is_relative_to(root):
        raise SandboxError("工作目录不在允许范围内")
    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        env=clean_env(env),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
    )
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        process.kill()
        stdout, stderr = process.communicate()
    truncated = len(stdout) > max_output or len(stderr) > max_output
    return {
        "ok": (not timed_out and process.returncode == 0),
        "returncode": process.returncode if process.returncode is not None else -1,
        "stdout": _decode(stdout, max_output),
        "stderr": _decode(stderr, max_output),
        "timed_out": timed_out,
        "truncated": truncated,
    }


def _decode(data: bytes | None, limit: int) -> str:
    raw = (data or b"")[:limit]
    text = raw.decode("utf-8", errors="replace")
    if data and len(data) > limit:
        text += "\n…[输出已截断]"
    return text
