"""Test the files that operators can import without calling a model."""

import json
import unittest
from pathlib import Path

from ..spec import needs_model, validate
from .evaluate import evaluate

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class Examples(unittest.TestCase):
    def test_templates(self):
        for path in EXAMPLES.glob("*.json"):
            with self.subTest(example=path.name):
                spec = validate(json.loads(path.read_text(encoding="utf-8")))
                if needs_model(spec):
                    with self.assertRaisesRegex(ValueError, "--model"):
                        evaluate(path, allow_model=False)
                else:
                    self.assertIn(spec["kind"], ("sop", "skill"))

    def test_independent_holdouts(self):
        previous = {}
        for suffix in ("", "-v2", "-v3", "-v4"):
            path = EXAMPLES / f"triage{suffix}.json"
            spec = validate(json.loads(path.read_text(encoding="utf-8")))
            train = {r["input"].strip(): r["expected"] for r in spec["training"]}
            holdout = {r["input"].strip(): r["expected"] for r in spec["holdout"]}
            if previous:
                self.assertEqual(previous, train)
            self.assertFalse(set(holdout).intersection(train))
            self.assertEqual(set(holdout.values()), {"账号", "网络", "设备"})
            self.assertEqual(spec["min_score"], 1)
            self.assertEqual(spec["rule"], "exact")
            previous = {**train, **holdout}


if __name__ == "__main__":
    unittest.main()
