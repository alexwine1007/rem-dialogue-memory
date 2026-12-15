from pathlib import Path
import tempfile
import unittest

from rem_chat import RemMemory


class OfflineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "sources.sqlite3"
        self.mem = RemMemory(self.db, "owner-a")
        for event in [
            dict(id="u1", role="user", text="书桌整理先只动左边，右边的信件暂时别碰。"),
            dict(id="a1", role="assistant", text="先整理左边，用纸盒收好小工具，右边保留原样。"),
            dict(id="u2", role="user", text="就按你这套书桌整理方式，纸盒换成布袋。")]:
            self.mem.append(dict(event, owner_id="owner-a", session_id="s1", occurred_at="2026-01-01T01:00:00+00:00"))

    def tearDown(self):
        self.mem.close()
        self.temp.cleanup()

    def recall(self):
        return self.mem.recall("书桌整理布袋", query_clock="2026-01-02T00:00:00+00:00")

    def test_recall_keeps_old_constraint_and_latest_change(self):
        result = self.recall()
        self.assertTrue(self.mem.validate(result))
        self.assertEqual({e["id"] for e in result["packet"]["evidence"]}, {"u1", "a1", "u2"})

    def test_cold_restart_recalls_same_evidence(self):
        original = self.recall()["packet"]["evidence"]
        self.mem.close()
        self.mem = RemMemory(self.db, "owner-a")
        self.assertEqual(self.recall()["packet"]["evidence"], original)

    def test_withdrawal_invalidates_old_packet_and_new_query_excludes_it(self):
        result = self.recall()
        self.mem.withdraw("a1")
        with self.assertRaises(ValueError):
            self.mem.validate(result)
        self.assertNotIn("a1", [e["id"] for e in self.recall()["packet"]["evidence"]])

    def test_source_tamper_rejected(self):
        result = self.recall()
        result["packet"]["evidence"][0]["text"] += "伪造内容"
        with self.assertRaises(ValueError):
            self.mem.validate(result)

    def test_augmentation_tamper_rejected(self):
        result = self.recall()
        result["augmentation_text"] += "伪造内容"
        with self.assertRaises(ValueError):
            self.mem.validate(result)

    def test_other_owner_has_no_sources(self):
        with RemMemory(self.db, "owner-b") as other:
            result = other.recall("书桌整理", query_clock="2026-01-02T00:00:00+00:00")
            self.assertEqual(result["packet"]["evidence"], [])

    def test_future_sources_rejected(self):
        with self.assertRaises(ValueError):
            self.mem.recall("书桌整理", query_clock="2025-12-31T00:00:00+00:00")

    def test_later_user_update_invalidates_previous_packet(self):
        result = self.recall()
        self.mem.append(dict(id="u3", role="user", text="书桌整理今天暂停。", owner_id="owner-a", session_id="s1", occurred_at="2026-01-01T02:00:00+00:00"))
        with self.assertRaises(ValueError):
            self.mem.validate(result)
        self.assertIn("u3", [e["id"] for e in self.recall()["packet"]["evidence"]])
