"""本地状态与站点数据的读写。公开数据只写 data/，私有状态留在 .state/。"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from . import config as cfg_mod


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read(path: Path, default):
    try:
        with path.open(encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


# ---------- 私有状态 ----------

def load_state() -> dict:
    return _read(
        cfg_mod.STATE / "state.json",
        {"seen_ids": [], "accounts": {}, "public_meta_at": None, "status": "ok"},
    )


def save_state(state: dict) -> None:
    _write(cfg_mod.STATE / "state.json", state)


# ---------- 公开数据 ----------

def load_items() -> list[dict]:
    return _read(cfg_mod.DATA / "items.json", [])


def save_items(items: list[dict], max_items: int) -> None:
    items.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    deduped, seen = [], set()
    for it in items:
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        deduped.append(it)
    _write(cfg_mod.DATA / "items.json", deduped[:max_items])


def save_meta(meta: dict) -> None:
    _write(cfg_mod.DATA / "meta.json", meta)


def merge_new(items: list[dict], fresh: list[dict], max_items: int) -> list[dict]:
    merged = {it["id"]: it for it in items}
    for it in fresh:
        merged[it["id"]] = it
    out = sorted(merged.values(), key=lambda x: x.get("created_at") or "", reverse=True)
    return out[:max_items]
