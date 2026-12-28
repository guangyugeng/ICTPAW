"""Mutation tests, no API and no Hub runtime required."""

import json
import tempfile
import unittest
from pathlib import Path
from shutil import copytree
from unittest.mock import patch

import run
from paired import grade
from verify import HERE, evaluate, get


class TestReconciliation(unittest.TestCase):
    def test_summary(self):
        result = evaluate(HERE)
        self.assertEqual(result, get(HERE / "summary.json"))
        self.assertEqual(result["baseline"] + result["optimized"], result["combined"]["total"])
        self.assertEqual(result["strict"]["net"], 100619)
        self.assertEqual(result["primary_net"], 112214)
        self.assertEqual(result["outstanding"], {"P10": [2, 3, 7]})

    def test_schema(self):
        for bad in ("[1]", '["1","2"]', '["P1"]', '{"answer":"1"}', "1"):
            self.assertEqual(grade(bad, ["1"]), [False])
        self.assertEqual(grade('["1","2"]', ["1", "9"]), [True, False])

    def test_no_live_calls_in_default_mode(self):
        with (
            patch.dict("os.environ", clear=True),
            patch("os.umask"),
            patch.object(run, "preflight") as check,
            patch.object(run, "transport") as http,
            patch("sys.argv", ["run.py", "--sources", "."]),
        ):
            run.main()
            check.assert_called_once()
            http.assert_not_called()

    def test_audit_rejects_modified_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for folder in ("current", "docs", "archive", "followup"):
                copytree(HERE / folder, base / folder)
            for path, change in [
                ("docs/usage.jsonl", lambda rows: rows.append(rows[0])),
                ("docs/usage.jsonl", lambda rows: rows[0].update(response="[]")),
                ("docs/usage.jsonl", lambda rows: rows[0].update(correct=-1)),
                ("current/log/usage.jsonl", lambda rows: rows.pop()),
                ("followup/usage.jsonl", lambda rows: rows[0]["usage"].update(total_tokens=0)),
                ("archive/usage.jsonl", lambda rows: rows[1].update(requestHash=rows[0]["requestHash"])),
            ]:
                target = base / path
                text = target.read_text()
                rows = [json.loads(x) for x in text.splitlines()]
                change(rows)
                target.write_text("\n".join(map(json.dumps, rows)))
                with self.subTest(path=path), self.assertRaises(AssertionError):
                    evaluate(base)
                target.write_text(text)
            path = base / "current/out/live/req-skill.json"
            path.write_text(json.dumps(dict(get(path), rollback=False)))
            with self.assertRaises(AssertionError):
                evaluate(base)


if __name__ == "__main__":
    unittest.main()
