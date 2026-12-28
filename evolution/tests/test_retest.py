"""Guard against stale approval cards and silent token regressions."""

from unittest import TestCase
from unittest.mock import patch

from evolution.daily import compact_rule, instruction, token_cost
from evolution.autopilot import profile
from evolution.local_model import command, healthy


class Retest(TestCase):
    spec = dict(
        title="物资核验", rule="当物资核验缺签章时，必须回复待核。", must="待核", expected="待核"
    )

    def test_fold_keeps_condition_and_literal(self):
        self.assertEqual(compact_rule(self.spec), "物资核验缺签章→待核")
        self.assertIn("适用范围", instruction(self.spec))
        self.assertEqual(instruction(dict(self.spec, compact=True)), "物资核验缺签章→待核")

    def test_preserve_complex_rules(self):
        for override in (
            dict(title="特殊物资"),
            dict(rule="非特殊情况待核"),
            dict(expected="合格"),
            dict(rule=self.spec["rule"] + "否则人工确认。"),
            dict(rule="当物资核验待核时，必须回复待核。"),
        ):
            self.assertIsNone(compact_rule(self.spec | override))
        self.assertEqual(profile({}), "standard")
        with self.assertRaises(ValueError):
            profile({"profile": "override"})

    def test_count_actual_tokens_only(self):
        rows = [
            dict(base=dict(tokens=74), candidate=dict(tokens=122)),
            dict(base=dict(tokens=85), candidate=dict(tokens=119)),
        ]
        self.assertEqual(
            token_cost(rows, 200), dict(base=159, candidate=241, delta=82, draft=200)
        )
        for bad in (None, True, -1, "9", 0):
            rows[0]["candidate"]["tokens"] = bad
            self.assertIsNone(token_cost(rows)["delta"])

    def test_local_worker(self):
        cmd = command(__file__, __file__, "test", 18227, 8)
        self.assertEqual(cmd[cmd.index("--host") + 1], "127.0.0.1")
        self.assertEqual(cmd[cmd.index("--cache-ram") + 1], "0")
        self.assertEqual(cmd[cmd.index("-np") + 1], "1")
        with patch("http.client.HTTPConnection") as connection:
            r = connection.return_value.getresponse.return_value
            r.status = 200
            r.read.return_value = b'{"status":"ok"}'
            self.assertTrue(healthy(18227))
            r.status = 503
            self.assertFalse(healthy(18227))
            r.status = 200
            r.read.return_value = b"not a health response"
            self.assertFalse(healthy(18227))
