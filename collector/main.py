"""一轮采集的编排：fetch → 去重 → 打分 → 补上下文 → LLM → 落盘 → 发布。"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone

from . import config as cfg_mod
from . import fetch, grade as grade_mod, llm, publish, reset as reset_mod, store
from .policy import should_publish

CONTEXT_BUDGET = 10
SEEN_CAP = 3000


def _classify(exc: BaseException) -> tuple[str, str]:
    name = type(exc).__name__
    msg = f"{name}: {exc}"[:300]
    if name in {"Unauthorized", "Forbidden"} or "auth" in str(exc).lower():
        return "auth", msg
    if name == "TooManyRequests":
        return "ratelimit", msg
    # 代理抖动 / DNS / TLS 这类都算网络问题，页头显示黄色而不是红色
    if any(k in name for k in ("Timeout", "Connect", "Proxy", "SSL", "Network", "Resolution")):
        return "network", msg
    if "connection" in str(exc).lower() or "ssl" in str(exc).lower():
        return "network", msg
    return "error", msg


def _age_minutes(iso: str | None) -> float:
    if not iso:
        return 1e9
    try:
        then = datetime.fromisoformat(iso)
    except ValueError:
        return 1e9
    return (datetime.now(timezone.utc) - then).total_seconds() / 60


async def run() -> int:
    cfg_mod.ensure_dirs()
    cfg = cfg_mod.load()

    state = store.load_state()
    items = store.load_items()
    seen: set[str] = set(state.get("seen_ids") or [])
    first_run = not seen
    state.setdefault("accounts", {})

    status, error = "ok", None
    counts = {"fetched": 0, "new": 0, "kept": 0, "dropped": 0, "retweets": 0,
              "context": 0, "llm_calls": 0, "llm_degraded": 0}
    profiles: dict[str, dict] = {}
    rows: list[dict] = []
    client = None

    try:
        client = await fetch.make_client(cfg)
        if not await client.is_logged_in():
            status, error = "auth", "cookie 失效：登录态为 false"
        else:
            for handle in cfg.handles:
                try:
                    profile, account_rows = await fetch.fetch_account(
                        client, handle, cfg.per_account_limit, cfg.max_retries
                    )
                    profiles[handle] = profile
                    rows.extend(account_rows)
                except Exception as exc:  # noqa: BLE001
                    st, msg = _classify(exc)
                    if st == "auth":
                        raise
                    status, error = ("partial" if status == "ok" else status), msg
    except Exception as exc:  # noqa: BLE001
        st, msg = _classify(exc)
        status = status if status != "ok" else st
        error = error or msg

    if status == "ok" or rows:
        # 同一推文可能同时出现在 Tweets 和 Replies 两个时间线
        uniq: dict[str, dict] = {}
        for row in rows:
            if row["id"] not in seen:
                uniq.setdefault(row["id"], row)
        fresh = list(uniq.values())

        # 老条目这次如果拿到了更完整的正文（长推文的 note 文本），就地补全
        fetched_by_id = {row["id"]: row for row in rows}
        for item in items:
            row = fetched_by_id.get(item["id"])
            if row and len(row.get("text") or "") > len(item.get("text") or ""):
                item["text"] = row["text"]
                if row.get("media"):
                    item["media"] = row["media"]
        counts["fetched"] = len(rows)
        counts["new"] = len(fresh)

        # 有"预告过、还没确认"的重置时，该账号这个时间点之后的推文一律送 LLM，
        # 因为确认语句经常根本不含 reset 这个词（例如 "Back to 100%."）
        pending_at: dict[str, str] = {}
        pending_since: dict[str, str] = {}
        for product, state_row in reset_mod.fold(items).items():
            # 有预告就算"待确认"，哪怕没写具体时间
            if state_row and state_row.get("phase") == "announce":
                pending_at[product] = state_row.get("at") or "unknown"
                pending_since[product] = state_row.get("event_at") or ""

        for row in fresh:
            verdict = grade_mod.grade(row["text"], row["kind"], row.get("retweet", False))
            row.update(verdict)
            row["backfill"] = first_run
            row["name"] = profiles.get(row["handle"], {}).get("name", row["handle"])
            product = reset_mod.HANDLE_PRODUCT.get(row["handle"])
            if (
                verdict["priority"] == 2
                and not row.get("retweet")
                and product in pending_at
                and (row.get("created_at") or "") >= pending_since[product]
            ):
                row["priority"] = 1          # 先别丢，交给 LLM 判断是不是重置确认
                row["reset_probe"] = True
                row["pending_reset"] = pending_at[product]
            if row["priority"] == 2:
                counts["dropped"] += 1
                if "retweet" in verdict["tags"]:
                    counts["retweets"] += 1

        keep = [r for r in fresh if r["priority"] < 2]

        # 给回复补父推正文：只看规则已经收下的，且限流
        budget = CONTEXT_BUDGET
        if client is not None:
            for row in keep:
                if budget <= 0:
                    break
                if row["kind"] == "reply" and row.get("in_reply_to"):
                    parent = await fetch.fetch_context(client, row["in_reply_to"])
                    if parent:
                        row["context"] = parent
                        counts["context"] += 1
                    budget -= 1

        stats = llm.refine(keep, cfg)
        counts["llm_calls"] = stats["calls"]
        counts["llm_degraded"] = stats["degraded"]
        # 带着重置事件的条目哪怕被判成 P2 也要留下，面板要用
        keep = [r for r in keep if r["priority"] < 2 or r.get("reset")]
        for row in keep:
            row.pop("reset_probe", None)
            row.pop("pending_reset", None)

        # LLM 没给重置信息时，用规则兜一层
        for row in keep:
            if not isinstance(row.get("reset"), dict):
                hint = grade_mod.reset_hint(row["text"], row["handle"])
                if hint:
                    row["reset"] = hint

        counts["kept"] = len(keep)

        if keep:
            items = store.merge_new(items, keep, cfg.max_items)

        seen.update(uniq.keys())
        state["seen_ids"] = list(seen)[-SEEN_CAP:]

    now = store.now_iso()
    for handle in cfg.handles:
        entry = state["accounts"].get(handle, {})
        entry.update(profiles.get(handle, {}))
        entry["last_seen"] = now
        state["accounts"][handle] = entry

    meta = {
        "title": cfg.site_title,
        "generated_at": now,
        "last_run": now,
        "status": status,
        "error": error,
        "accounts": [
            {"handle": h, "name": state["accounts"].get(h, {}).get("name", h)}
            for h in cfg.handles
        ],
        "counts": counts,
        "total_items": len(items),
        "llm_enabled": cfg.llm_enabled,
        "heartbeat_minutes": cfg.heartbeat_minutes,
        "resets": reset_mod.fold(items),
        "resets_last": reset_mod.last_reset(items),
    }

    store.save_items(items, cfg.max_items)

    changed = counts["kept"] > 0
    publish_now = should_publish(
        first_run=first_run,
        changed=changed,
        status=status,
        last_status=state.get("status"),
        age_minutes=_age_minutes(state.get("public_meta_at")),
        heartbeat_minutes=cfg.heartbeat_minutes,
    )
    if publish_now:
        store.save_meta(meta)
        if changed:
            message = f"data: +{counts['kept']} 条"
        elif status != "ok":
            message = f"chore: 状态 {status}"
        elif state.get("status") != "ok":
            message = "chore: 恢复 ok"
        else:
            message = "chore: 心跳"
        ok, msg = publish.publish(cfg_mod.ROOT, message)
        if ok:
            state["public_meta_at"] = now
        else:
            error = error or msg
            status = "error"
        state["status"] = status
        state["last_error"] = error
    store.save_state(state)

    print(
        f"[{now}] status={status} fetched={counts['fetched']} new={counts['new']} "
        f"kept={counts['kept']} dropped={counts['dropped']} rt={counts['retweets']} "
        f"llm={counts['llm_calls']}/{counts['llm_degraded']} total={len(items)}"
        + (f" error={error}" if error else "")
    )
    if status == "auth":
        return 2
    if status in {"network", "ratelimit", "error"}:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run()))
