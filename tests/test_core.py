"""Regression tests for core parsing and state-transition helpers."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from job_agent import agent, jd_match, llm, ui  # noqa: E402


class JsonParsingTests(unittest.TestCase):
    def test_parse_json_accepts_fenced_object(self):
        self.assertEqual(llm.parse_json('```json\n{"ok": true}\n```'), {"ok": True})

    def test_parse_json_rejects_non_object_root(self):
        with self.assertRaises(ValueError):
            llm.parse_json('[{"ok": true}]')

    def test_chat_json_retries_and_validates_shape(self):
        responses = iter(["not json", '{"requirements": []}'])
        with patch.object(llm, "chat", side_effect=lambda *a, **k: next(responses)) as mocked:
            data = llm.chat_json(
                [{"role": "user", "content": "return requirements"}],
                validator=lambda obj: llm.require_list(obj, "requirements"),
            )
        self.assertEqual(data, {"requirements": []})
        self.assertEqual(mocked.call_count, 2)

    def test_chat_json_fails_clearly_after_second_invalid_response(self):
        with patch.object(llm, "chat", return_value="not json"):
            with self.assertRaisesRegex(ValueError, "连续两次"):
                llm.chat_json([{"role": "user", "content": "return JSON"}])


class CoreLogicTests(unittest.TestCase):
    def test_progress_changes_sets_selected_stage_and_clears_later_stages(self):
        row = {"status": "已投递", **{c: 1 for c in ui.STAGE_COLS}}
        changes = ui.progress_changes(row, "业务一面")
        self.assertEqual(changes["status"], "流程中")
        self.assertEqual(changes["interview1"], 1)
        self.assertEqual(changes["interview2"], 0)
        self.assertEqual(changes["hr_interview"], 0)

    def test_jd_match_strength_bands(self):
        self.assertEqual(jd_match._status(0.7), jd_match.OK)
        self.assertEqual(jd_match._status(0.5), jd_match.PART)
        self.assertEqual(jd_match._status(0.1), jd_match.MISS)

    def test_new_user_message_cancels_pending_write(self):
        state = {
            "pending": [{"id": "call-1", "function": {"name": "add_application", "arguments": "{}"}}],
            "messages": [],
            "steps": 0,
        }
        agent.user_says(state, "先不用了")
        self.assertEqual(state["pending"], [])
        self.assertEqual(state["messages"][0]["role"], "tool")
        self.assertIn('"cancelled": true', state["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
