"""模型只负责在允许的动作里选下一拍。密钥来自环境变量，不进仓库。"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

ENV_BASE = "HELIX_MODEL_BASE_URL"
ENV_KEY = "HELIX_MODEL_API_KEY"
ENV_NAME = "HELIX_MODEL_NAME"
MISSING = f"新委托需要配置模型：{ENV_BASE}、{ENV_KEY}、{ENV_NAME}"
DOTENV = Path(__file__).resolve().parent.parent / ".env"


def _read_dotenv(path: Path = DOTENV) -> dict[str, str]:
    """读仓库根目录的 .env；真实环境变量仍然优先。"""
    if not path.exists():
        return {}
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        found[key.strip()] = value.strip().strip('"').strip("'")
    return found


class ModelError(Exception):
    pass


class ModelNotConfigured(ModelError):
    pass


class ModelConfig:
    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    @classmethod
    def from_env(cls, environ: dict | None = None) -> "ModelConfig | None":
        if environ is None:
            env = _read_dotenv()
            env.update(os.environ)
        else:
            env = environ
        base = (env.get(ENV_BASE) or "").strip()
        key = (env.get(ENV_KEY) or "").strip()
        name = (env.get(ENV_NAME) or "").strip()
        if not base or not key or not name:
            return None
        return cls(base, key, name)

    def public(self) -> dict:
        return {"configured": True, "model": self.model, "base_url": self.base_url}


def model_status(environ: dict | None = None) -> dict:
    config = ModelConfig.from_env(environ)
    if config is None:
        return {"configured": False, "model": "", "base_url": ""}
    return config.public()


class OpenAIClient:
    """兼容 OpenAI 的 /chat/completions。后面把地址和密钥配进环境即可。"""

    def __init__(self, config: ModelConfig) -> None:
        self.config = config

    @classmethod
    def from_env(cls, environ: dict | None = None) -> "OpenAIClient | None":
        config = ModelConfig.from_env(environ)
        if config is None:
            return None
        return cls(config)

    def complete(self, system: str, user: str) -> str:
        url = self.config.base_url + "/chat/completions"
        body = json.dumps(
            {
                "model": self.config.model,
                "temperature": 0,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ModelError(f"模型接口返回 {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise ModelError(f"模型接口连不上：{exc.reason}") from exc
        try:
            return payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError("模型接口没有返回内容") from exc


class ScriptedModel:
    """测试用的模型。按顺序交回事先写好的回复。"""

    def __init__(self, replies: list) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []

    def complete(self, system: str, user: str) -> str:
        self.calls.append({"system": system, "user": user})
        if not self.replies:
            raise ModelError("模型没有下一拍")
        item = self.replies.pop(0)
        if isinstance(item, str):
            return item
        return json.dumps(item, ensure_ascii=False)


def probe(client, prompt: str = "只回复 OK") -> dict:
    """用一句话检查模型是否真的能连上。"""
    try:
        reply = client.complete("你是连通性检查，只回复 OK。", prompt)
    except ModelError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "reply": str(reply).strip()[:40]}

