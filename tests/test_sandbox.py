"""工具沙箱：cwd 限制、环境清洗、超时、输出上限和路径逃逸。"""

import sys

import pytest

from helix import sandbox
from helix.engine import Engine


def test_command_runs_and_drops_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("HELIX_MODEL_API_KEY", "should-not-leak")
    result = sandbox.run(
        [sys.executable, "-c", "import os; print(os.environ.get('HELIX_MODEL_API_KEY', ''))"],
        cwd=tmp_path,
        root=tmp_path,
    )
    assert result["ok"] is True
    assert result["stdout"].strip() == ""


def test_rejects_cwd_outside_root(tmp_path):
    with pytest.raises(sandbox.SandboxError):
        sandbox.run([sys.executable, "-c", "print(1)"], cwd=tmp_path.parent, root=tmp_path)


def test_timeout_kills_command(tmp_path):
    result = sandbox.run(
        [sys.executable, "-c", "import time; time.sleep(2)"],
        cwd=tmp_path,
        root=tmp_path,
        timeout=0.2,
    )
    assert result["timed_out"] is True
    assert result["ok"] is False


def test_output_is_capped(tmp_path):
    result = sandbox.run(
        [sys.executable, "-c", "print('x' * 10000)"],
        cwd=tmp_path,
        root=tmp_path,
        max_output=100,
    )
    assert result["truncated"] is True
    assert len(result["stdout"]) < 200


def test_resolve_rejects_absolute_and_parent_paths(tmp_path):
    with pytest.raises(sandbox.SandboxError):
        sandbox.resolve_in_root(tmp_path, "../escape.py")
    with pytest.raises(sandbox.SandboxError):
        sandbox.resolve_in_root(tmp_path, str(tmp_path / "escape.py"))


def test_write_code_refuses_escape(tmp_path):
    engine = Engine.start("harbor", workdir=tmp_path)
    box = engine.make_box("implementer", {"id": "probe", "tools": ["code.write"]})
    result = box.write_code("src/../../escape.py", "print('escape')")
    assert result["ok"] is False
    assert "跳出" in result["error"]
    assert not (tmp_path.parent / "escape.py").exists()


def test_docker_command_is_locked_down(tmp_path):
    args = sandbox.docker_command(
        [sys.executable, "-m", "pytest", "tests"],
        cwd=tmp_path,
        env={"PYTHONPATH": str(tmp_path / "src"), "HELIX_MODEL_API_KEY": "secret"},
        image="python:3.13-slim",
        name="probe",
    )
    assert args[0] == "run"
    assert "--network" in args and "none" in args
    assert "--cap-drop" in args and "ALL" in args
    assert "--security-opt" in args and "no-new-privileges" in args
    assert f"{tmp_path}:/work" in args
    assert "PYTHONPATH=/work/src" in args
    assert not any("HELIX_MODEL_API_KEY" in item for item in args)
    assert args[-4:] == ["python", "-m", "pytest", "tests"]
