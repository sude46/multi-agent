"""进程内指标：模型调用、令牌、耗时、重试和估算成本。"""

from __future__ import annotations

import os
import threading

_LOCK = threading.Lock()
_DATA = {
    "model_calls": 0,
    "model_errors": 0,
    "model_retries": 0,
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "total_tokens": 0,
    "latency_sum": 0.0,
    "cost_usd": 0.0,
}


def reset() -> None:
    with _LOCK:
        for key in _DATA:
            _DATA[key] = 0


def _price(kind: str) -> float:
    raw = os.environ.get(f"HELIX_MODEL_PRICE_{kind.upper()}", "0")
    try:
        return float(raw)
    except ValueError:
        return 0.0


def _tokens(usage: dict | None, key: str) -> int:
    try:
        return max(0, int((usage or {}).get(key) or 0))
    except (TypeError, ValueError):
        return 0


def record_model_call(usage: dict | None, latency: float) -> None:
    prompt = _tokens(usage, "prompt_tokens")
    completion = _tokens(usage, "completion_tokens")
    total = _tokens(usage, "total_tokens") or prompt + completion
    cost = prompt / 1_000_000 * _price("input") + completion / 1_000_000 * _price("output")
    with _LOCK:
        _DATA["model_calls"] += 1
        _DATA["prompt_tokens"] += prompt
        _DATA["completion_tokens"] += completion
        _DATA["total_tokens"] += total
        _DATA["latency_sum"] += max(0.0, float(latency))
        _DATA["cost_usd"] += cost


def record_model_error() -> None:
    with _LOCK:
        _DATA["model_errors"] += 1


def record_model_retry() -> None:
    with _LOCK:
        _DATA["model_retries"] += 1


def snapshot() -> dict:
    with _LOCK:
        return dict(_DATA)


def prometheus() -> str:
    data = snapshot()
    lines = [
        "# HELP helix_model_calls_total 成功的模型调用次数",
        "# TYPE helix_model_calls_total counter",
        f"helix_model_calls_total {data['model_calls']}",
        "# HELP helix_model_errors_total 失败的模型调用次数",
        "# TYPE helix_model_errors_total counter",
        f"helix_model_errors_total {data['model_errors']}",
        "# HELP helix_model_retries_total 模型调用重试次数",
        "# TYPE helix_model_retries_total counter",
        f"helix_model_retries_total {data['model_retries']}",
        "# HELP helix_model_prompt_tokens_total 输入令牌数",
        "# TYPE helix_model_prompt_tokens_total counter",
        f"helix_model_prompt_tokens_total {data['prompt_tokens']}",
        "# HELP helix_model_completion_tokens_total 输出令牌数",
        "# TYPE helix_model_completion_tokens_total counter",
        f"helix_model_completion_tokens_total {data['completion_tokens']}",
        "# HELP helix_model_tokens_total 总令牌数",
        "# TYPE helix_model_tokens_total counter",
        f"helix_model_tokens_total {data['total_tokens']}",
        "# HELP helix_model_latency_seconds_sum 模型调用累计耗时",
        "# TYPE helix_model_latency_seconds_sum counter",
        f"helix_model_latency_seconds_sum {data['latency_sum']:.6f}",
        "# HELP helix_model_latency_seconds_count 模型调用次数",
        "# TYPE helix_model_latency_seconds_count counter",
        f"helix_model_latency_seconds_count {data['model_calls']}",
        "# HELP helix_model_cost_usd_total 估算成本（按环境变量单价）",
        "# TYPE helix_model_cost_usd_total counter",
        f"helix_model_cost_usd_total {data['cost_usd']:.6f}",
    ]
    return "\n".join(lines) + "\n"
