"""Pin reversible QwenPaw Hub fixes for self-delegation and Skill lookup."""
import argparse
import hashlib
import os
from pathlib import Path
import stat
import sys
import tempfile

UPSTREAM = "d3c41854deb8b64063b7979e42822130881d8a9bae6ab4cd0ed332bda9e43e82"
ANCHOR = b"""        return _tool_text_response("ERROR: 'text' is required for chat")\n"""
GUARD = '''    caller = normalize_id(resolve_calling_agent_id())
    if caller and caller == normalized_to_agent:
        return _tool_text_response(
            "不能把任务转交给当前智能体自身。请依据已有信息和技能直接回答用户。",
        )
'''.encode()


BUILDER = "cb5c24d3f8a4bee6491772f8d5e1e140dc7e37d6615855d292306a4b07a47007"
PRELOAD = b'        ctx.extras["preloaded_skills"] = list(preloaded_skills.values())\n'
VIEWER = b"""        # Only already effective, approved-in-scope evolution skills.
        viewer_skills.extend(
            skill for name, skill in preloaded_skills.items()
            if name.startswith("hub-evo-")
        )
"""


def update(path, action, viewer=False):
    sha, anchor, patch = (BUILDER, PRELOAD, VIEWER) if viewer else (UPSTREAM, ANCHOR, GUARD)
    if path.is_symlink() or not path.is_file():
        raise ValueError("Expected a regular source file in the Hub venv")
    data = path.read_bytes()
    original = data.replace(anchor + patch, anchor, 1)
    if hashlib.sha256(original).hexdigest() != sha or original.count(anchor) != 1:
        raise ValueError("Unsupported QwenPaw tool source. Review before upgrading.")
    guarded = original.replace(anchor, anchor + patch, 1)
    if action == "check":
        if data != guarded:
            raise ValueError("Selected compatibility fix is absent")
        return "verified"
    target = original if action == "rollback" else guarded
    if data == target:
        return "unchanged"
    compile(target, str(path), "exec")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(target)
            os.fchmod(f.fileno(), stat.S_IMODE(path.stat().st_mode))
            f.flush()
            os.fsync(f.fileno())
        if path.read_bytes() != data:
            raise ValueError("Concurrent source change")
        os.replace(tmp, path)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
    return action


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--viewer", action="store_true", help="Target preloaded Hub Skill lookup instead")
    mode = p.add_mutually_exclusive_group(required=True)
    for verb in ("install", "rollback", "check"):
        mode.add_argument("--" + verb, action="store_const", dest="action", const=verb)
    args = p.parse_args()
    if sys.prefix == sys.base_prefix:
        p.error("Use the Python executable in the target Hub venv")
    from importlib.metadata import distribution
    dist = distribution("qwenpaw")
    file = "runtime/builder.py" if args.viewer else "agents/tools/agent_management.py"
    mod = Path(dist.locate_file("qwenpaw/" + file))
    if dist.version != "2.3.1.post1" or not mod.resolve().is_relative_to(Path(sys.prefix).resolve()):
        p.error("Expected the pinned QwenPaw 2.3.1.post1 inside this venv")
    try:
        print(file, update(mod, args.action, args.viewer))
    except ValueError as exc:
        p.error(str(exc))
