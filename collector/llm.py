"""可选的 LLM 复核：降噪、判级修正、中文摘要。

原则：
- 只处理规则已经收下的条目，绝不把规则丢掉的捞回来。
- 任何失败都静默回退到规则结果，采集不因翻译停摆。
- 按 tweet id 缓存，重跑不重复计费；每日调用有上限。
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import httpx

from . import config as cfg_mod

PROMPT_VERSION = 6

SYSTEM = """你是给一位订阅了 Codex 和 Antigravity 的工程师做信息过滤的助手。
给你一条 X 上的帖子（回复会附带被回复的原文），作者是这两个产品的负责人。
输入里的 posted_at 是这条推文的 UTC 发布时间，posted_at_pacific 是作者当地（太平洋时间）的发布时间，
now 是当前时间。**解析 today / tomorrow / tonight / EOD 这类相对时间时，必须用 posted_at_pacific 的当地日期，不能用 UTC 日期，也不能用 now。**
跨过 UTC 零点的帖子最容易错：UTC 已经是 12/27，但当地还是 12/26，这时 "tomorrow" 指的是 12/27（当地）。
请输出严格 JSON：

{"priority": 0|1|2, "zh": "一句话中文摘要", "tags": ["英文关键词"], "reset": null | {"product": "codex"|"antigravity", "phase": "announce"|"done", "at": "ISO8601 UTC"|null}}

priority：
0 = 额度/限流重置、服务故障与修复、计费或套餐变动、重要发布 —— 立刻想看
1 = 新功能、版本更新、路线图、使用技巧 —— 稍后想看
2 = 闲聊、客套、玩笑、无实质内容的社交回复 —— 丢弃

reset：只有当作者明确谈到**面向所有用户（或某个订阅档位整体）的额度 / 配额 / 用量上限的重置、清零、追加、发放**时才填，否则必须是 null。
回复某个具体用户的一对一说明不算：像 "Give it 15 mins"、"You have 10 mins"、"Was stuck, got through"、
"your quota is back" 这种只是在说某个人账号的状态，reset 必须是 null。
单独出现 "limit"、"capacity"、"rate" 这类词但不是在讲额度事件，不算。
- product：讲 OpenAI 的 Codex / ChatGPT 额度 → "codex"；讲 Google Antigravity 里的 Gemini 额度 → "antigravity"。
  作者归属优先：@thsottiaux 是 OpenAI（Codex），@_mohansolo 是 Google（Antigravity）；
  正文没有明确指向另一个产品时，直接按作者归属判定。
- phase："announce" = 预告将来发生（tomorrow / will reset / around 4pm / later today 这类未来时）；
         "done" = 已经发生或正在发生（is done / has been reset / resetting now / all done / reset is online）。
- at：帖子里给了具体时间或可推算时间时，换算成 **UTC** 的 ISO8601（精确到小时，如 "2026-12-08T00:00:00Z"）。
      先按 posted_at_pacific 的当地日期推出日期，再换算成 UTC；推算不出来就给 null。
      没有时间点的完成通知（例如 "Banked reset is online"）：phase=done，at=null。

规则：
- 只输出 JSON，不要代码块，不要解释。
- zh 不超过 40 个汉字，说清「发生了什么、对我有什么影响」。
- pending_reset：如果输入里 pending_reset 不是 null（时间，或 "unknown" 表示没写具体时间），
  说明作者之前预告过要重置额度，
  现在正好在等确认。这种情况下，"Back to 100%"、"things are back"、"we're good again"
  这种**没有出现 reset 字样**、但明显在说额度恢复的帖子，也要标 done。
- 判定捷径（重要）：句子里出现 reset / resets 且是完成态（landed / hit / is in / is live /
  went through / applied / done），即使整条推文主要在庆祝发布、讲别的事情，也必须标 done。
- 示例：
  "Happy GPT-6.3 Astra day. Reset landed." → {"product":"codex","phase":"done","at":null}
  "3X usage means the resets hit 3X harder. Reset lands by 8pm PST." → announce（at 按 posted_at 推算）
  "Speeds are back within target. Go wild." → reset = null（讲的是速度，不是额度）
  "Banked reset is online" → {"product":"codex","phase":"done","at":null}
  "Back to 100%. What will you do this weekend?"（pending_reset 非空时）
    → {"product":"codex","phase":"done","at":null}
  posted_at_pacific = 2026-12-26T17:21-08:00 时发 "Tomorrow ... Lands by 4pm PST."
    → at = 2026-12-28T00:00:00Z（当地时间 12/27 16:00），不是 12/29
- 如果一条推文既宣布"刚刚完成了一次重置"，又说"明天再重置一次"，phase 取 announce（未来那次更有用）。
- 拿不准时 priority 给 1，reset 给 null。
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
    reset = data.get("reset")
    if not (isinstance(reset, dict)
            and reset.get("product") in ("codex", "antigravity")
            and reset.get("phase") in ("announce", "done")):
        reset = None
    else:
        at = reset.get("at")
        reset = {
            "product": reset["product"],
            "phase": reset["phase"],
            "at": at if isinstance(at, str) and at[:4].isdigit() else None,
        }

    return {
        "priority": pri,
        "zh": str(data.get("zh") or "").strip()[:120],
        "tags": [str(t)[:24] for t in (data.get("tags") or [])][:4],
        "reset": reset,
    }


_PACIFIC = ZoneInfo("America/Los_Angeles")


def _pacific_local(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(_PACIFIC).isoformat(timespec="minutes")


def _call(client: httpx.Client, cfg, item: dict) -> dict | None:
    payload = {
        "now": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "posted_at": item.get("created_at"),
        # 作者在太平洋时区；跨过 UTC 零点的帖子（UTC 已经是明天、当地还是今天）
        # 必须按当地日期解析 tomorrow/today，否则会整整错一天
        "posted_at_pacific": _pacific_local(item.get("created_at")),
        "handle": item["handle"],
        "kind": "reply" if item.get("kind") == "reply" else "post",
        "text": item["text"],
        "context": item.get("context") or "",
        # 只有"有预告、等确认"的窗口里才会填；用来提示模型这就是那条确认
        "pending_reset": item.get("pending_reset"),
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
            # 重新判定时要能覆盖旧结论（包括判成"不是重置"的情况）
            if verdict.get("reset"):
                item["reset"] = verdict["reset"]
            else:
                item.pop("reset", None)
            if verdict.get("zh"):
                item["zh"] = verdict["zh"]
            if verdict.get("tags"):
                item["tags"] = verdict["tags"]
            item["reason"] = "llm"

    _write(cache_path, cache)
    return stats
