"""配置加载：config.toml + .secrets/ 下的凭证。

约定：
  .secrets/cookies.json  {"auth_token": "...", "ct0": "..."}  （或浏览器导出的 cookie 列表）
  .secrets/openai_key    纯文本，一行 API key
"""
from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SECRETS = ROOT / ".secrets"
STATE = ROOT / ".state"
LOGS = ROOT / "logs"


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Config:
    handles: tuple[str, ...]
    proxy: str | None
    per_account_limit: int
    max_retries: int
    request_timeout: int
    site_title: str
    max_items: int
    heartbeat_minutes: int
    llm_enabled: bool
    llm_base_url: str
    llm_model: str
    llm_key: str | None
    llm_daily_cap: int
    llm_timeout: int
    cookies: dict


def _load_cookies() -> dict:
    path = SECRETS / "cookies.json"
    if not path.exists():
        raise ConfigError(
            f"缺少 {path}。去浏览器里登录小号，F12 → Application → Cookies → x.com，"
            "把 auth_token 和 ct0 抄成 {\"auth_token\": \"...\", \"ct0\": \"...\"} 存进去。"
        )
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):  # 浏览器扩展导出的 [{name, value}, ...]
        raw = {c["name"]: c["value"] for c in raw if "name" in c and "value" in c}
    missing = [k for k in ("auth_token", "ct0") if not raw.get(k)]
    if missing:
        raise ConfigError(f"{path} 里缺少 {', '.join(missing)}；两个值必须成对。")
    return {"auth_token": raw["auth_token"], "ct0": raw["ct0"]}


def _load_key() -> str | None:
    """支持两种写法：.secrets/openai_key（纯文本）或 .secrets/.env.local（KEY=VALUE）。"""
    plain = SECRETS / "openai_key"
    if plain.exists():
        key = plain.read_text(encoding="utf-8").strip()
        if key:
            return key

    env_file = SECRETS / ".env.local"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            if name.strip() in {"OPENAI_API_KEY", "OPENAI_KEY"}:
                value = value.strip().strip('"').strip("'")
                if value:
                    return value
    return None


def load() -> Config:
    cfg_path = ROOT / "config.toml"
    if not cfg_path.exists():
        raise ConfigError(f"缺少 {cfg_path}")
    with cfg_path.open("rb") as fh:
        raw = tomllib.load(fh)

    accounts = raw.get("accounts", {})
    fetch = raw.get("fetch", {})
    site = raw.get("site", {})
    llm = raw.get("llm", {})

    handles = tuple(
        h.strip().lstrip("@") for h in accounts.get("handles", []) if h.strip()
    )
    if not handles:
        raise ConfigError("config.toml 的 [accounts].handles 是空的，至少写一个账号。")

    key = _load_key()
    return Config(
        handles=handles,
        proxy=fetch.get("proxy") or None,
        per_account_limit=int(fetch.get("per_account_limit", 20)),
        max_retries=int(fetch.get("max_retries", 2)),
        request_timeout=int(fetch.get("request_timeout", 45)),
        site_title=str(site.get("title", "x-watch")),
        max_items=int(site.get("max_items", 400)),
        heartbeat_minutes=max(15, int(site.get("heartbeat_minutes", 180))),
        llm_enabled=bool(llm.get("enabled", True)) and bool(key),
        llm_base_url=str(llm.get("base_url", "https://api.openai.com/v1")).rstrip("/"),
        llm_model=str(llm.get("model", "gpt-6-luna")),
        llm_key=key,
        llm_daily_cap=int(llm.get("daily_call_cap", 60)),
        llm_timeout=int(llm.get("timeout", 45)),
        cookies=_load_cookies(),
    )


def ensure_dirs() -> None:
    for d in (DATA, SECRETS, STATE, LOGS):
        d.mkdir(parents=True, exist_ok=True)
