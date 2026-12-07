"""规则打分：纯函数，无 I/O、无网络，可单测。

设计取舍：规则负责「召回」（宁可多收），精确度交给可选的 LLM 复核。
优先级：0 = 立刻想看（重置/故障/计费），1 = 值得一看（功能/路线图），2 = 丢弃。
"""
from __future__ import annotations

import re

P0_STRONG = [
    "reset", "resetting", "resets", "quota", "rate limit", "rate-limit", "ratelimit",
    "outage", "downtime", "degraded", "incident", "restored", "credits", "billing",
    "pricing", "capacity", "usage cap", "banked", "fixed", "is back", "back online",
    "重置", "配额", "限流", "宕机", "恢复",
]

P1_WEAK = [
    "limit", "limits", "plan", "subscription", "tier", "cap", "update", "improve",
    "improvement", "更新", "订阅",
]

P1_SIGNAL = [
    "launch", "launching", "shipped", "shipping", "rollout", "rolling out",
    "available now", "now available", "you can now", "new feature", "release",
    "beta", "roadmap", "changelog", "we added", "we've added", "support for",
    "上线", "新功能", "支持",
]

CHATTER_ONLY = [
    "thanks", "thank you", "lol", "haha", "congrats", "congratulations", "agreed",
    "love it", "awesome", "so good", "wow", "nice work", "well deserved",
]

_WORD = re.compile(r"[A-Za-z']+")


def _hits(text: str, words: list[str]) -> list[str]:
    return [w for w in words if w in text]


def grade(text: str, kind: str = "tweet", is_retweet: bool = False) -> dict:
    """返回 {priority: 0|1|2, tags: [...], reason: str}。"""
    raw = " ".join((text or "").split())
    low = raw.lower()

    if not raw:
        return {"priority": 2, "tags": [], "reason": "empty"}
    if is_retweet or low.startswith("rt @"):
        return {"priority": 2, "tags": ["retweet"], "reason": "retweet"}

    strong = _hits(low, P0_STRONG)
    weak = _hits(low, P1_WEAK)
    signal = _hits(low, P1_SIGNAL)
    words = len(_WORD.findall(raw))

    if strong:
        return {"priority": 0, "tags": strong[:3], "reason": "rule:p0"}

    # 短回复里的客套话，没有关键词就是噪音
    if words < 6 and any(c in low for c in CHATTER_ONLY):
        return {"priority": 2, "tags": [], "reason": "chatter"}
    if words < 4 and not (weak or signal):
        return {"priority": 2, "tags": [], "reason": "too-short"}

    if signal:
        return {"priority": 1, "tags": (signal + weak)[:3], "reason": "rule:p1"}
    if weak:
        return {"priority": 1, "tags": weak[:3], "reason": "rule:weak"}
    return {"priority": 2, "tags": [], "reason": "no-keyword"}


# ---------- 重置事件的规则兜底 ----------
# LLM 关掉或调用失败时，用这个粗略判断，至少不会让面板空着。
from .reset import HANDLE_PRODUCT  # noqa: E402

_RESET_WORDS = ("reset", "quota", "limits", "credits", "usage cap")
_FUTURE_HINTS = ("tomorrow", "will reset", "we'll reset", "next week", "later today",
                 "tonight", "coming soon", "this weekend", "on monday", "on friday")
_DONE_HINTS = ("is done", "has been reset", "all done", "reset is online", "resetting",
               "restored", "done for", "is back")


def reset_hint(text: str, handle: str) -> dict | None:
    low = (text or "").lower()
    product = HANDLE_PRODUCT.get(handle)
    if not product or not any(w in low for w in _RESET_WORDS):
        return None
    if any(w in low for w in _FUTURE_HINTS):
        return {"product": product, "phase": "announce", "at": None}
    if any(w in low for w in _DONE_HINTS):
        return {"product": product, "phase": "done", "at": None}
    return None
