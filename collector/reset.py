"""重置事件的状态机。

真实场景不是"一条推文一个状态"，而是一串事件：
    预告（带时间或不带） → 到点 → 实际完成 → 之后可能又预告下一次

所以这里按时间顺序折叠事件，后发生的覆盖先发生的：
    announce → 显示倒计时 / 已到点
    done     → 显示"已完成"，24 小时后自动消失
    done 之后出现新的 announce → 重新进入预告状态（新一轮）
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

PRODUCTS = ("codex", "antigravity")

DONE_TTL = timedelta(hours=24)          # 完成后保留一天
ANNOUNCE_GRACE = timedelta(hours=24)    # 过了预告时间还没确认，再留一天就作废
HANDLE_PRODUCT = {"thsottiaux": "codex", "_mohansolo": "antigravity"}


def parse_ts(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _view(state: dict, now: datetime) -> dict:
    """补上给人看的 phase_view，并判断是否过期。"""
    phase = state["phase"]
    if phase == "done":
        if now - state["_event_at"] > DONE_TTL:
            return {}
        state["phase_view"] = "done"
        return state

    at = parse_ts(state.get("at"))
    if at is not None:
        if now > at + ANNOUNCE_GRACE:
            return {}
        state["phase_view"] = "due" if now >= at else "announce"
        return state

    # 没有具体时间的预告：只保留一天
    if now - state["_event_at"] > ANNOUNCE_GRACE:
        return {}
    state["phase_view"] = "announce"
    return state


def last_reset(items: list[dict], now: datetime | None = None) -> dict:
    """最近一次重置，供"目前没有进行中的事件"时交代上下文。

    两种来源：
    - 明确的完成推文 → confirmed=True
    - 预告时间已过、但之后一直没有完成推文 → confirmed=False（按预告算作已发生）

    注意：确认推文可能比预告里写的时刻还早（"by 4pm PST" 结果提前了），
    所以只要某个预告发出之后已经出现了完成推文，这个预告就算已兑现，不再当成"未确认"。
    """
    now = now or datetime.now(timezone.utc)
    done_best: dict[str, tuple[datetime, dict]] = {}
    announes: dict[str, list[tuple[datetime, datetime, dict]]] = {}

    for it in items:
        reset = it.get("reset")
        if not isinstance(reset, dict):
            continue
        product, phase = reset.get("product"), reset.get("phase")
        if product not in PRODUCTS:
            continue
        created = parse_ts(it.get("created_at"))
        if created is None or created > now + timedelta(minutes=5):
            continue

        if phase == "done":
            prev = done_best.get(product)
            if prev is None or created > prev[0]:
                done_best[product] = (created, it)
        elif phase == "announce":
            at = parse_ts(reset.get("at"))
            if at is not None and at <= now:
                announes.setdefault(product, []).append((at, created, it))

    out: dict[str, dict | None] = {}
    for product in PRODUCTS:
        done = done_best.get(product)
        done_ts = done[0] if done else None

        # 只保留"在最后一次完成之后发出"的预告，它们才算还没确认的新一轮
        fresh = [
            entry for entry in announes.get(product, [])
            if done_ts is None or entry[1] > done_ts
        ]

        if fresh:
            at, created, it = max(fresh, key=lambda e: e[0])
            out[product] = {
                "event_at": at.isoformat(),
                "confirmed": False,
                "zh": it.get("zh"),
                "url": it.get("url"),
            }
        elif done:
            it = done[1]
            out[product] = {
                "event_at": done_ts.isoformat(),
                "confirmed": True,
                "zh": it.get("zh"),
                "url": it.get("url"),
            }
        else:
            out[product] = None
    return out


def fold(items: list[dict], now: datetime | None = None) -> dict:
    """把条目里的 reset 事件折成每个产品的当前状态。"""
    now = now or datetime.now(timezone.utc)
    events = []
    for it in items:
        reset = it.get("reset")
        if not isinstance(reset, dict):
            continue
        product, phase = reset.get("product"), reset.get("phase")
        if product not in PRODUCTS or phase not in ("announce", "done"):
            continue
        ts = parse_ts(it.get("created_at"))
        if ts is None:
            continue
        # 只看"截至 now 已经发生"的事件；留 5 分钟容忍时钟偏差
        if ts > now + timedelta(minutes=5):
            continue
        events.append((ts, product, phase, reset.get("at"), it))

    events.sort(key=lambda e: e[0])

    latest: dict[str, dict] = {}
    for ts, product, phase, at, it in events:
        prev = latest.get(product)
        # 同一时刻的冲突：done 优先（完成是更确定的事实）
        if prev and ts == prev["_event_at"] and prev["phase"] == "done" and phase == "announce":
            continue
        latest[product] = {
            "phase": phase,
            "at": at if phase == "announce" else None,
            "event_at": it.get("created_at"),
            "_event_at": ts,
            "zh": it.get("zh"),
            "text": it.get("text"),
            "url": it.get("url"),
            "handle": it.get("handle"),
            "product": product,
        }

    out: dict[str, dict | None] = {}
    for product in PRODUCTS:
        state = latest.get(product)
        if state is None:
            out[product] = None
            continue
        view = _view(state, now)
        if not view:
            out[product] = None
            continue
        view.pop("_event_at", None)
        out[product] = view
    return out
