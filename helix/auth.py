"""账号密码与 HS256 JWT。

不引入新依赖：密码用 PBKDF2-HMAC-SHA256，令牌用标准库 HMAC 自签。
只解决单机 MVP 的登录和接口保护，不做刷新令牌、撤销列表和多租户配额。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "workspace" / "helix.db"
SECRET_PATH = ROOT / "workspace" / ".jwt_secret"
ENV_SECRET = "HELIX_JWT_SECRET"
ENV_DB = "HELIX_AUTH_DB"
TOKEN_TTL = 24 * 60 * 60
PBKDF2_ROUNDS = 120_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _now() -> int:
    return int(time.time())


def _db_path() -> Path:
    raw = (os.environ.get(ENV_DB) or "").strip()
    return Path(raw) if raw else DB_PATH


def connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${_b64e(salt)}${_b64e(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt_text, digest_text = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), _b64d(salt_text), int(rounds)
        )
        return hmac.compare_digest(candidate, _b64d(digest_text))
    except (ValueError, TypeError):
        return False


def register(username: str, password: str) -> dict:
    name = (username or "").strip()
    if not 1 <= len(name) <= 64:
        raise ValueError("用户名需要 1 到 64 个字符")
    if len(password or "") < 6:
        raise ValueError("密码至少 6 位")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with closing(connect()) as conn:
        with conn:
            try:
                cursor = conn.execute(
                    "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
                    (name, hash_password(password), now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("用户名已存在") from exc
            user_id = int(cursor.lastrowid)
    return {"id": user_id, "username": name}


def authenticate(username: str, password: str) -> dict | None:
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ?",
            ((username or "").strip(),),
        ).fetchone()
    if row is None or not verify_password(password or "", row["password_hash"]):
        return None
    return {"id": int(row["id"]), "username": row["username"]}


def get_user(user_id: int) -> dict | None:
    with closing(connect()) as conn:
        row = conn.execute(
            "SELECT id, username FROM users WHERE id = ?", (int(user_id),)
        ).fetchone()
    return {"id": int(row["id"]), "username": row["username"]} if row else None


def _secret() -> bytes:
    raw = (os.environ.get(ENV_SECRET) or "").strip()
    if raw:
        return raw.encode("utf-8")
    if SECRET_PATH.exists():
        return SECRET_PATH.read_text(encoding="utf-8").strip().encode("utf-8")
    SECRET_PATH.parent.mkdir(parents=True, exist_ok=True)
    value = secrets.token_urlsafe(48)
    try:
        with SECRET_PATH.open("x", encoding="utf-8") as handle:
            handle.write(value)
    except FileExistsError:
        return SECRET_PATH.read_text(encoding="utf-8").strip().encode("utf-8")
    return value.encode("utf-8")


def issue_token(user: dict, ttl: int = TOKEN_TTL) -> str:
    header = _b64e(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    now = _now()
    payload = _b64e(
        json.dumps(
            {"sub": user["username"], "uid": int(user["id"]), "iat": now, "exp": now + int(ttl)},
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    signature = _b64e(hmac.new(_secret(), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{signature}"


def decode_token(token: str) -> dict | None:
    try:
        header_text, payload_text, signature_text = token.split(".")
        signing_input = f"{header_text}.{payload_text}".encode("ascii")
        expected = hmac.new(_secret(), signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _b64d(signature_text)):
            return None
        header = json.loads(_b64d(header_text))
        if header.get("alg") != "HS256":
            return None
        payload = json.loads(_b64d(payload_text))
        if int(payload.get("exp") or 0) <= _now():
            return None
        return payload
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def user_from_token(token: str) -> dict | None:
    payload = decode_token(token)
    if not payload or not payload.get("uid"):
        return None
    return get_user(int(payload["uid"]))
