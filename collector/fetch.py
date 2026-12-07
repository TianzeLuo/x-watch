"""采集层：用 twikit(twifork) + 小号 cookie 拉「原创 + 回复」。

两个已踩过的坑，别动：
1. httpx 解析 no_proxy 里的 "<local>" / "[::1]" 会抛 Invalid port，必须先清洗。
2. twikit 里父推 id 字段叫 tweet.in_reply_to，不是 in_reply_to_status_id。
"""
from __future__ import annotations

import asyncio
import os
import re
import warnings
from datetime import datetime, timezone

warnings.filterwarnings("ignore")


def sanitize_proxy_env() -> None:
    os.environ["no_proxy"] = "localhost,127.0.0.1"
    os.environ["NO_PROXY"] = "localhost,127.0.0.1"


async def make_client(cfg):
    sanitize_proxy_env()
    from twikit import Client

    client = Client("en-US", proxy=cfg.proxy, impersonate="chrome124")
    client.set_cookies(cfg.cookies)
    return client


def _iso(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%a %b %d %H:%M:%S %z %Y").astimezone(
            timezone.utc
        ).isoformat()
    except ValueError:
        return None


def _media(tweet) -> list[dict]:
    """图片/视频封面。视频只存封面图，点开去 X 看。"""
    out = []
    try:
        items = tweet.media or []
    except Exception:  # noqa: BLE001 - 媒体解析失败不该毁掉整条推文
        return out
    for m in items[:4]:
        url = getattr(m, "media_url", None)
        if not url:
            continue
        out.append(
            {
                "url": url,
                "type": getattr(m, "type", None),
                "w": getattr(m, "width", None),
                "h": getattr(m, "height", None),
            }
        )
    return out


def _is_retweet(tweet) -> bool:
    """转推的正文是原推内容（没有 "RT @" 前缀），只能靠这个字段判断。"""
    try:
        return tweet.retweeted_tweet is not None
    except Exception:  # noqa: BLE001
        return False


def full_text(tweet) -> str:
    """长推文（note tweet）在 tweet.text 里只有前 275 个字符，完整正文在 full_text。"""
    try:
        note = tweet.full_text
    except Exception:  # noqa: BLE001
        note = None
    return note or getattr(tweet, "text", "") or ""


def clean_text(raw: str) -> str:
    """压掉多余空白，但保留段落换行（前端是 pre-wrap）。"""
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def normalize(tweet, kind: str, handle: str) -> dict:
    media = _media(tweet)
    text = clean_text(full_text(tweet))
    if media:
        # 有图时正文末尾通常是个指向图片的 t.co，展示层用不上
        text = re.sub(r"\n*https://t\.co/\w+$", "", text).strip()
    return {
        "id": str(tweet.id),
        "handle": handle,
        "kind": kind,
        "retweet": _is_retweet(tweet),
        "text": text,
        "media": media,
        "created_at": _iso(tweet.created_at),
        "in_reply_to": str(tweet.in_reply_to) if getattr(tweet, "in_reply_to", None) else None,
        "url": f"https://x.com/{handle}/status/{tweet.id}",
        "likes": getattr(tweet, "favorite_count", None),
        "replies": getattr(tweet, "reply_count", None),
    }


async def _with_retry(coro_factory, retries: int):
    last = None
    for attempt in range(retries + 1):
        try:
            return await coro_factory()
        except Exception as exc:  # noqa: BLE001 - 统一在调用方分类
            name = type(exc).__name__
            if "TooManyRequests" in name or "Unauthorized" in name or "Forbidden" in name:
                raise
            last = exc
            if attempt < retries:
                await asyncio.sleep(2 ** attempt)
    raise last  # type: ignore[misc]


async def fetch_account(client, handle: str, limit: int, retries: int) -> tuple[dict, list[dict]]:
    user = await _with_retry(lambda: client.get_user_by_screen_name(handle), retries)
    rows: list[dict] = []
    for kind, tab in (("tweet", "Tweets"), ("reply", "Replies")):
        try:
            items = await _with_retry(
                lambda tab=tab: client.get_user_tweets(user.id, tab, count=limit), retries
            )
        except Exception as exc:  # 单个时间线失败不影响另一个
            if type(exc).__name__ in {"TooManyRequests", "Unauthorized"}:
                raise
            items = []
        for tw in items:
            rows.append(normalize(tw, kind, handle))
    profile = {
        "id": str(user.id),
        "name": getattr(user, "name", handle),
        "followers": getattr(user, "followers_count", None),
    }
    return profile, rows


async def fetch_context(client, tweet_id: str) -> str | None:
    """取父推正文，给 'Done!' 这类回复补上下文。失败就算了。"""
    try:
        parent = await client.get_tweet_by_id(tweet_id)
    except Exception:  # noqa: BLE001
        return None
    text = clean_text(full_text(parent))
    if not text:
        return None
    return text[:400]
