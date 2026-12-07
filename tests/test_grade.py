"""规则打分的回归测试：样例全部来自 2026-12-07 的真实抓取。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from collector.grade import grade  # noqa: E402


class GradeTest(unittest.TestCase):
    def test_real_reset_announcements_are_p0(self):
        samples = [
            "Banked reset is online",
            "Resetting Gemini quota on AGY for all users 🚀 Some of the models look",
            "My dot just confirmed that the reset is done",
            "Global reset tomorrow around 4pm PST. We're so back",
            "We made a billing mistake at launch of GPT-6.2 that incorrectly distributed credits",
        ]
        for text in samples:
            with self.subTest(text=text):
                self.assertEqual(grade(text)["priority"], 0, text)

    def test_reply_with_reset_keyword_is_p0(self):
        self.assertEqual(grade("Just reset the limits!", "reply")["priority"], 0)

    def test_product_updates_are_p1(self):
        samples = [
            "Small but highly requested feature - you can now go to settings and enable visualizing context window",
            "Large Antigravity release for the weekend.",
            "New Antigravity release the day after Thanksgiving with many improvements",
        ]
        for text in samples:
            with self.subTest(text=text):
                self.assertEqual(grade(text)["priority"], 1, text)

    def test_chatter_is_dropped(self):
        samples = ["Hi", "Iykyk 😂", "Will be a jolly Christmas!", "Huge!", "?", "  "]
        for text in samples:
            with self.subTest(text=text):
                self.assertEqual(grade(text)["priority"], 2, text)

    def test_retweet_is_dropped(self):
        verdict = grade("RT @MengTo: I made an interactive 3D hero with Astra 6.2")
        self.assertEqual(verdict["priority"], 2)
        self.assertIn("retweet", verdict["tags"])

    def test_short_social_reply_dropped(self):
        self.assertEqual(grade("@jasona Lots more for us to do but thanks", "reply")["priority"], 2)


if __name__ == "__main__":
    unittest.main()
