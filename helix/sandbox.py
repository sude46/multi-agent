"""受控子进程：限制工作目录、超时、环境变量和输出长度。

默认是进程沙箱；设置 HELIX_SANDBOX_ENGINE=docker 后，测试和编码代理可
在无网络、限内存的临时容器里执行。它仍不是多租户安全边界：Docker socket
本身是特权入口，详见 README。

默认沙箱解决的是最常见的“把模型密钥带进子进程、在仓库外写文件、输出刷爆
内存、卡死 worker”。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ENGINE_ENV = "HELIX_SANDBOX_ENGINE"
IMAGE_ENV = "HELIX_SANDBOX_IMAGE"
DEFAULT_IMAGE = "helix-sandbox:latest"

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
    engine: str | None = None,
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
    mode = (engine or os.environ.get(ENGINE_ENV) or "process").strip().lower()
    if mode == "docker":
        docker = shutil.which("docker")
        if docker is None:
            raise SandboxError("HELIX_SANDBOX_ENGINE=docker 但找不到 docker 命令")
        name = f"helix-sbx-{uuid.uuid4().hex[:12]}"
        image = os.environ.get(IMAGE_ENV) or DEFAULT_IMAGE
        args = docker_command(command, cwd=cwd, env=env, image=image, name=name)
        return _execute(
            [docker, *args],
            timeout=timeout,
            max_output=max_output,
            on_timeout=lambda: _docker_stop(docker, name),
        )
    if mode != "process":
        raise SandboxError(f"未知沙箱引擎：{mode}")
    return _execute(
        command,
        cwd=cwd,
        env=clean_env(env),
        timeout=timeout,
        max_output=max_output,
    )


def docker_command(
    command: list[str],
    *,
    cwd: Path,
    env: dict | None = None,
    image: str = DEFAULT_IMAGE,
    name: str = "helix-sandbox",
) -> list[str]:
    """构造 docker run 参数；独立出来方便测试，不实际启动容器。"""
    cwd = Path(cwd).resolve()
    mapped = list(command)
    first = Path(mapped[0])
    if first.name.lower() in ("python", "python3", "python.exe", "python3.13") or first.resolve() == Path(sys.executable).resolve():
        mapped[0] = "python"
    args = [
        "run",
        "--rm",
        "--name",
        name,
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--memory",
        "512m",
        "--cpus",
        "1",
        "--pids-limit",
        "128",
        "--tmpfs",
        "/tmp:rw,size=64m",
        "-v",
        f"{cwd}:/work",
        "-w",
        "/work",
    ]
    for key, value in (env or {}).items():
        if any(token in str(key).upper() for token in SENSITIVE):
            continue
        env_value = str(value).replace(str(cwd), "/work").replace("\\", "/")
        args.extend(["-e", f"{key}={env_value}"])
    args.extend([image, *mapped])
    return args


def _execute(
    command: list[str],
    *,
    cwd: Path | None = None,
    env: dict | None = None,
    timeout: float = 120,
    max_output: int = 64_000,
    on_timeout=None,
) -> dict:
    process = subprocess.Popen(
        command,
        cwd=str(cwd) if cwd else None,
        env=env,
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
        if on_timeout is not None:
            on_timeout()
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


def _docker_stop(docker: str, name: str) -> None:
    for args in (["kill", name], ["rm", "-f", name]):
        try:
            subprocess.run(
                [docker, *args],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue


def _decode(data: bytes | None, limit: int) -> str:
    raw = (data or b"")[:limit]
    text = raw.decode("utf-8", errors="replace")
    if data and len(data) > limit:
        text += "\n…[输出已截断]"
    return text
