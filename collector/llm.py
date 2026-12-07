"""可选的 LLM 复核：降噪、判级修正、中文摘要。

原则：
- 只处理规则已经收下的条目，绝不把规则丢掉的捞回来。
- 任何失败都静默回退到规则结果，采集不因翻译停摆。
- 按 tweet id 缓存，重跑不重复计费；每日调用有上限。
"""
from __future__ import annotations

import json
from datetime import date

import httpx

from . import config as cfg_mod

PROMPT_VERSION = 1

SYSTEM = """你是给一位订阅了 Codex 和 Antigravity 的工程师做信息过滤的助手。
给你一条 X 上的帖子（如果是回复，会附带被回复的原文），作者是这两个产品的负责人。
判断它对订阅者的价值，输出严格 JSON：
{"priority": 0|1|2, "zh": "一句话中文摘要", "tags": ["英文关键词"]}

priority 定义：
0 = 额度/限流重置、服务故障与修复、计费或套餐变动、重要发布 —— 立刻想看
1 = 新功能、版本更新、路线图、使用技巧 —— 稍后想看
2 = 闲聊、客套、玩笑、无实质内容的社交回复 —— 丢弃

规则：
- 只输出 JSON，不要代码块，不要解释。
- zh 不超过 40 个汉字，说清「发生了什么、对我有什么影响」。
- 拿不准时给 1，不要给 2。
"""


def _paths():
    return cfg_mod.STATE / "llm_cache.json", cfg_mod.STATE / "llm_usage.json"


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write(path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def _budget_left(cap: int) -> int:
    _, usage_path = _paths()
    usage = _read(usage_path, {"date": "", "count": 0})
    if usage.get("date") != date.today().isoformat():
        usage = {"date": date.today().isoformat(), "count": 0}
        _write(usage_path, usage)
    return max(0, cap - int(usage.get("count", 0)))


def _spend(n: int = 1) -> None:
    _, usage_path = _paths()
    usage = _read(usage_path, {"date": date.today().isoformat(), "count": 0})
    usage["count"] = int(usage.get("count", 0)) + n
    _write(usage_path, usage)


def _parse_json(content: str) -> dict | None:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[1] if "\n" in text else text
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or "priority" not in data:
        return None
    try:
        pri = int(data["priority"])
    except (TypeError, ValueError):
        return None
    if pri not in (0, 1, 2):
        return None
    return {
        "priority": pri,
        "zh": str(data.get("zh") or "").strip()[:120],
        "tags": [str(t)[:24] for t in (data.get("tags") or [])][:4],
    }


def _call(client: httpx.Client, cfg, item: dict) -> dict | None:
    payload = {
        "handle": item["handle"],
        "kind": "reply" if item.get("kind") == "reply" else "post",
        "text": item["text"],
        "context": item.get("context") or "",
    }
    body = {
        "model": cfg.llm_model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
    }
    resp = client.post(
        f"{cfg.llm_base_url}/chat/completions",
        headers={"Authorization": f"Bearer {cfg.llm_key}"},
        json=body,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    return _parse_json(content)


def refine(items: list[dict], cfg) -> dict:
    """就地修改 items，返回统计。失败条目保持规则结果。"""
    stats = {"calls": 0, "degraded": 0, "dropped": 0, "cached": 0, "last_error": None}
    if not items or not cfg.llm_enabled:
        return stats

    cache_path, _ = _paths()
    cache = _read(cache_path, {})
    budget = _budget_left(cfg.llm_daily_cap)

    try:
        client = httpx.Client(proxy=cfg.proxy, timeout=cfg.llm_timeout)
    except TypeError:  # 老版本 httpx
        client = httpx.Client(proxies=cfg.proxy, timeout=cfg.llm_timeout)

    with client:
        for item in items:
            ck = f"{item['id']}:{PROMPT_VERSION}"
            if ck in cache:
                verdict = cache[ck]
                stats["cached"] += 1
            elif budget <= 0:
                stats["degraded"] += 1
                continue
            else:
                try:
                    verdict = _call(client, cfg, item)
                except Exception as exc:  # noqa: BLE001
                    stats["last_error"] = f"{type(exc).__name__}: {exc}"[:200]
                    verdict = None
                if verdict is None:
                    stats["degraded"] += 1
                    continue
                cache[ck] = verdict
                _spend(1)
                budget -= 1
                stats["calls"] += 1

            item["priority"] = verdict["priority"]
            if verdict.get("zh"):
                item["zh"] = verdict["zh"]
            if verdict.get("tags"):
                item["tags"] = verdict["tags"]
            item["reason"] = "llm"

    _write(cache_path, cache)
    return stats
