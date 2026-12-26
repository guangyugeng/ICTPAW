"""Exercise upstream Make Skill publication in a temporary workspace, without a model."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(importlib.util.find_spec("qwenpaw").origin).parent
scripts = root / "agents/skills/make-skill-zh/scripts"
sample = Path(__file__).resolve().parents[1] / "examples/release-check"


def main():
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        space = base / "workspaces/default"
        space.mkdir(parents=True)
        env = dict(
            os.environ,
            PATH=str(Path(sys.executable).parent) + os.pathsep + os.getenv("PATH", ""),
            QWENPAW_TELEMETRY_DISABLED="true",
            QWENPAW_RUNTIME_INTERNAL_TOKEN="local-unit-test",
            QWENPAW_WORKING_DIR=str(base),
            QWENPAW_SECRET_DIR=str(base / ".secret"),
        )

        def call(script, **params):
            p = subprocess.run(
                [sys.executable, str(scripts / (script + ".py"))],
                input=json.dumps(dict(workspace=str(space), **params)),
                text=True,
                capture_output=True,
                env=env,
                timeout=160,
            )
            if p.returncode:
                raise RuntimeError(p.stdout + p.stderr)
            d = json.loads(p.stdout)
            print(script, d["ok"], flush=True)
            return d

        plan = call(
            "create_plan",
            plan=dict(
                revision=1,
                focus="排产核对",
                name="release-check",
                goal="按零件号核对排产差异",
                type="workflow",
                batch=True,
                steps=["比较数据", "生成附件"],
                package=["SKILL.md", "scripts/release.batch.json"],
            ),
        )
        draft = call("init_draft", plan_id=plan["plan_id"])
        shutil.copytree(sample, draft["skill_dir"], dirs_exist_ok=True)
        valid = call("validate_skill", draft_id=draft["draft_id"])
        call(
            "publish_skill", draft_id=draft["draft_id"], expected_digest=valid["digest"]
        )
        p = subprocess.run(
            [
                sys.executable,
                "-c",
                'from qwenpaw.sop_center.sources import scan; from qwenpaw.sop_center.engine import validate; d=scan(); assert len(d["items"])==1 and len(validate(d["items"][0]["batch"])[0])==3; print("discovery PASS")',
            ],
            env=env,
            timeout=90,
        )
        p.check_returncode()


if __name__ == "__main__":
    main()
