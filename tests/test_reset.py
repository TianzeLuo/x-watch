"""重置状态机：预告 → 到点 → 完成 → 新一轮，以及各种过期/乱序情况。"""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from collector.reset import fold  # noqa: E402


def item(created_at: str, *, product: str, phase: str, at: str | None = None, tid: str = "1") -> dict:
    return {
        "id": tid,
        "handle": "thsottiaux" if product == "codex" else "_mohansolo",
        "created_at": created_at,
        "text": f"{phase} {product}",
        "url": f"https://x.com/i/status/{tid}",
        "reset": {"product": product, "phase": phase, "at": at},
    }


def at(iso: str) -> datetime:
    return datetime.fromisoformat(iso).replace(tzinfo=timezone.utc)


class ResetFoldTest(unittest.TestCase):
    def test_announce_in_future(self):
        items = [item("2026-12-01T06:13:00+00:00", product="codex", phase="announce",
                      at="2026-12-02T00:00:00+00:00")]
        state = fold(items, at("2026-12-01T12:00:00"))["codex"]
        self.assertEqual(state["phase_view"], "announce")
        self.assertEqual(state["at"], "2026-12-02T00:00:00+00:00")

    def test_announce_time_passed_is_due(self):
        items = [item("2026-12-01T06:13:00+00:00", product="codex", phase="announce",
                      at="2026-12-02T00:00:00+00:00")]
        state = fold(items, at("2026-12-02T03:00:00"))["codex"]
        self.assertEqual(state["phase_view"], "due")

    def test_done_supersedes_announce(self):
        items = [
            item("2026-12-01T06:13:00+00:00", product="codex", phase="announce",
                 at="2026-12-02T00:00:00+00:00", tid="a"),
            item("2026-12-02T04:44:00+00:00", product="codex", phase="done", tid="b"),
        ]
        state = fold(items, at("2026-12-02T05:00:00"))["codex"]
        self.assertEqual(state["phase_view"], "done")
        self.assertEqual(state["url"], "https://x.com/i/status/b")

    def test_done_expires_after_one_day(self):
        items = [item("2026-12-02T04:44:00+00:00", product="codex", phase="done")]
        self.assertIsNotNone(fold(items, at("2026-12-03T04:00:00"))["codex"])
        self.assertIsNone(fold(items, at("2026-12-03T06:00:00"))["codex"])

    def test_new_announce_after_done_restarts(self):
        items = [
            item("2026-12-02T04:44:00+00:00", product="codex", phase="done", tid="a"),
            item("2026-12-03T08:00:00+00:00", product="codex", phase="announce",
                 at="2026-12-04T00:00:00+00:00", tid="b"),
        ]
        state = fold(items, at("2026-12-03T12:00:00"))["codex"]
        self.assertEqual(state["phase_view"], "announce")
        self.assertEqual(state["url"], "https://x.com/i/status/b")

    def test_stale_announce_expires(self):
        items = [item("2026-12-01T06:13:00+00:00", product="codex", phase="announce",
                      at="2026-12-02T00:00:00+00:00")]
        # 预告时间过去 24 小时仍无确认 → 作废
        self.assertIsNone(fold(items, at("2026-12-03T01:00:00"))["codex"])

    def test_announce_without_time_expires_in_a_day(self):
        items = [item("2026-12-01T06:13:00+00:00", product="codex", phase="announce")]
        self.assertEqual(fold(items, at("2026-12-01T20:00:00"))["codex"]["phase_view"], "announce")
        self.assertIsNone(fold(items, at("2026-12-02T12:00:00"))["codex"])

    def test_products_are_independent(self):
        items = [
            item("2026-12-05T22:05:00+00:00", product="antigravity", phase="done", tid="ag"),
            item("2026-12-03T08:00:00+00:00", product="codex", phase="announce",
                 at="2026-12-04T00:00:00+00:00", tid="cx"),
        ]
        state = fold(items, at("2026-12-05T23:00:00"))
        self.assertEqual(state["antigravity"]["phase_view"], "done")
        self.assertIsNone(state["codex"])  # 预告早已过期，不该借另一个产品续命

    def test_order_independent(self):
        items = [
            item("2026-12-01T06:13:00+00:00", product="codex", phase="announce",
                 at="2026-12-02T00:00:00+00:00", tid="a"),
            item("2026-12-02T04:44:00+00:00", product="codex", phase="done", tid="b"),
            item("2026-12-03T07:47:00+00:00", product="codex", phase="done", tid="c"),
        ]
        now = at("2026-12-03T08:00:00")
        self.assertEqual(fold(items, now)["codex"]["url"], fold(list(reversed(items)), now)["codex"]["url"])

    def test_same_timestamp_done_wins(self):
        items = [
            item("2026-12-02T00:00:00+00:00", product="codex", phase="announce",
                 at="2026-12-02T00:00:00+00:00", tid="a"),
            item("2026-12-02T00:00:00+00:00", product="codex", phase="done", tid="b"),
        ]
        self.assertEqual(fold(items, at("2026-12-02T01:00:00"))["codex"]["url"],
                         "https://x.com/i/status/b")

    def test_real_christmas_week_sequence(self):
        """真实抓到的序列：12/1 预告 → 12/2 完成并再预告 → 12/3 确认完成。"""
        items = [
            item("2026-12-01T06:13:00+00:00", product="codex", phase="announce",
                 at="2026-12-02T00:00:00+00:00", tid="t1"),
            item("2026-12-02T04:44:00+00:00", product="codex", phase="done", tid="t2"),
            item("2026-12-03T07:47:00+00:00", product="codex", phase="done", tid="t3"),
        ]
        self.assertEqual(fold(items, at("2026-12-02T03:00:00"))["codex"]["phase_view"], "due")
        self.assertEqual(fold(items, at("2026-12-02T05:00:00"))["codex"]["phase_view"], "done")
        self.assertEqual(fold(items, at("2026-12-04T00:00:00"))["codex"]["phase_view"], "done")
        self.assertIsNone(fold(items, at("2026-12-04T09:00:00"))["codex"])


if __name__ == "__main__":
    unittest.main()
