"""Run the vendor tool entry point from a private, disposable copy."""
from __future__ import annotations
import ast
import asyncio
from importlib.metadata import distribution
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

guard = runpy.run_path(str(Path(__file__).resolve().parents[2] / "deploy/guard-self-call.py"))


class SelfCallTest(unittest.TestCase):
    def setUp(self):
        src = distribution("qwenpaw").locate_file("qwenpaw/agents/tools/agent_management.py")
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, src.name)
        self.path.write_bytes(src.read_bytes())
        self.update("rollback")
        self.original = self.path.read_bytes()

    def update(self, action):
        return guard["update"](self.path, action)

    def test_reversible_and_hash_locked(self):
        with self.assertRaises(ValueError):
            self.update("check")
        self.assertEqual(self.update("install"), "install")
        self.assertEqual(self.update("check"), "verified")
        self.assertEqual(self.update("install"), "unchanged")
        self.update("rollback")
        self.assertEqual(self.path.read_bytes(), self.original)
        changed = self.original + b"\n"
        self.path.write_bytes(changed)
        for action in ("install", "rollback", "check"):
            with self.assertRaises(ValueError):
                self.update(action)
        self.assertEqual(self.path.read_bytes(), changed)

    def test_only_same_agent_blocked(self):
        self.update("install")
        tree = ast.parse(self.path.read_text())
        tree.body = [n for n in tree.body if getattr(n, "name", "") in
                     ("chat_with_agent", "normalize_id")]
        for function in tree.body:
            function.decorator_list = []
        exists = Mock(return_value=False)
        env = dict(asyncio=asyncio, agent_exists=exists,
                   resolve_calling_agent_id=lambda: "default",
                   _tool_text_response=str)
        exec(compile(tree, str(self.path), "exec"), env)
        def call(agent):
            return asyncio.run(env["chat_with_agent"](agent, "交办"))
        self.assertIn("自身", call(" 'default' "))
        exists.assert_not_called()
        self.assertIn("not exists", call("other"))
        exists.assert_called_once_with("other", None)

    def test_lookup_only_current_preloaded_hub_skills(self):
        from types import SimpleNamespace
        src = distribution("qwenpaw").locate_file("qwenpaw/runtime/builder.py")
        dest = self.path.with_name("builder.py")
        dest.write_bytes(src.read_bytes())
        def apply(action):
            return guard["update"](dest, action, viewer=True)
        apply("rollback")
        original = dest.read_bytes()
        apply("install")
        self.assertEqual(apply("check"), "verified")
        # Exercise the builder's actual selection loop with synthetic skill objects.
        source = dest.read_text()
        start = source.index("        preloaded_skills: dict")
        end = source.index("        return make_toolkit", start)
        from textwrap import dedent
        env = dict(ctx=SimpleNamespace(extras={}), Path=Path)
        def skill(name, directory):
            return SimpleNamespace(name=name, dir=str(dest.parent / directory))
        hub = skill("hub-evo-example", "live")
        other = skill("other", "native")
        normal = skill("normal", "visible")
        duplicate = skill(hub.name, "shadow")
        env["preload_dirs"] = {Path(hub.dir).resolve(), Path(other.dir).resolve()}
        env["skills"] = [hub, normal, other, duplicate]
        selection = dedent(source[start:end])
        exec(selection, env)
        self.assertEqual(env["ctx"].extras["preloaded_skills"], [hub, other])
        self.assertEqual(env["viewer_skills"], [normal, hub])
        env["skills"] = [normal, other]
        exec(selection, env)
        self.assertEqual(env["viewer_skills"], [normal])
        apply("rollback")
        self.assertEqual(dest.read_bytes(), original)
