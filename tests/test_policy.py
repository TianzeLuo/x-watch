"""发布时机：内容/状态优先，其余按心跳。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from collector.policy import should_publish  # noqa: E402


def gate(**kw):
    base = dict(first_run=False, changed=False, status="ok", last_status="ok",
                age_minutes=10, heartbeat_minutes=180)
    base.update(kw)
    return should_publish(**base)


class ShouldPublishTest(unittest.TestCase):
    def test_new_content_publishes_immediately(self):
        self.assertTrue(gate(changed=True, age_minutes=1))

    def test_first_run_publishes(self):
        self.assertTrue(gate(first_run=True, last_status=None))

    def test_quiet_run_waits_for_heartbeat(self):
        self.assertFalse(gate(age_minutes=179))
        self.assertTrue(gate(age_minutes=180))

    def test_status_change_publishes_once(self):
        # 出错的那一刻立刻发
        self.assertTrue(gate(status="error", last_status="ok", age_minutes=5))
        # 同样的错误反复出现，不重复发，等心跳
        self.assertFalse(gate(status="error", last_status="error", age_minutes=5))
        # 恢复了也要立刻发
        self.assertTrue(gate(status="ok", last_status="error", age_minutes=5))

    def test_persistent_failure_does_not_flood(self):
        """连续 12 小时同一个错误：3 次 commit，而不是每 30 分钟一次。"""
        age, when = 0, []
        for run in range(24):  # 每 30 分钟一轮
            if gate(status="error", last_status="error", age_minutes=age):
                when.append(run)
                age = 0
            age += 30
        self.assertEqual(when, [6, 12, 18])

if __name__ == "__main__":
    unittest.main()
