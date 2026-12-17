import json
from pathlib import Path
import unittest
from rem_coverage import audit, unique_keys


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads(Path(__file__).with_name("example.json").read_text("utf-8"))

    def test_audit(self):
        self.assertEqual(audit(self.rows)["counts"], dict(
            related=3, session_hit=3, turn_hit=2, complete=2,
            interference=1, clean_complete=1, unrelated=1, empty=1))

    def test_partial(self):
        row = dict(self.rows[0], required=["a", "b"])
        item = audit([row])["cases"]["right-chat"]
        self.assertTrue(item["turn_hit"])
        self.assertEqual(item["missing"], ["b"])
        self.assertFalse(item["complete"])

    def test_unrelated(self):
        r = dict(self.rows[-1], retrieved=["a"])
        self.assertEqual(audit([r])["cases"]["general"], {"kind": "unrelated", "empty": False})

    def test_conflicting_labels_and_unknown_ids(self):
        for edit in (dict(required=["c"]), dict(retrieved=["unknown"]),
                     dict(required=["b","b"]), dict(text="raw"), dict(sessions=[])):
            with self.assertRaises(ValueError):
                audit([dict(self.rows[0], **edit)])

    def test_invalid(self):
        for invalid in ([], [None], [self.rows[0]]*2):
            with self.assertRaises(ValueError):
                audit(invalid)
        with self.assertRaises(ValueError):
            json.loads('{"a":1,"a":2}', object_pairs_hook=unique_keys)


if __name__ == "__main__":
    unittest.main()
