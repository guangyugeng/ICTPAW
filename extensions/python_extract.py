"""Convert complete, successful native tool receipts to private SOP proposals.

Only data from the authenticated transcript reaches this module. Never parse
assistant Markdown as execution evidence, and never evaluate a shell command.
"""

import ast
import hashlib
import json
import math
import re
import shlex
from collections import Counter

from evolution.native import clean, uid
from evolution.store import check

SHELL = {"execute_shell_command", "shell", "bash", "Bash"}
PYTHON = {"execute_python", "run_python", "python", "python_exec", "python_interpreter"}
CALLS = {"plugin_call", "function_call", "mcp_tool_call"}
NAME = re.compile(r"[a-zA-Z][a-zA-Z_0-9]{0,39}")
SLOT = re.compile(r"\{\{([a-zA-Z][a-zA-Z_0-9]{0,39})\}\}")
FAILED = re.compile(
    r"command failed|exit(?:ed with)? (?:code|status)\s*[:=]?\s*(?!0\b)-?\d|traceback \(most recent|command was blocked|execution was cancelled|timed? out|[\w.]+Error:|\[stderr\]|truncated|输出截断|执行失败",
    re.I,
)
SECRET = re.compile(
    r"(?i)\b(?:password|passwd|access_key|api_?key|token|secret|credential|authorization)\s*[:=]|(?:^|[\s\x22\x27])/(?:home|root|Users|mnt|workspace|etc|proc|var)/|[A-Za-z]:\\\\|://[^/\s]+@"
)
KINDS = {
    str: "str",
    int: "int",
    float: "float",
    bool: "bool",
    list: "list",
    dict: "dict",
}


def digest(output):
    return hashlib.sha256(output.replace("\r\n", "\n").strip().encode()).hexdigest()


def safe(value):
    return (
        isinstance(value, str)
        and not SECRET.search(value)
        and clean(value, len(value) + 1) == value.strip()
        and "[已隐藏]" not in value
    )


def validate_source(code):
    check(
        isinstance(code, str) and 0 < len(code.encode()) <= 32768 and safe(code),
        "代码为空、过长或疑似包含凭据或私有路径",
    )
    try:
        tree = ast.parse(code)
        check(len(tree.body) and sum(1 for _ in ast.walk(tree)) <= 3000, "代码规模超限")
        # Syntax and privacy checks are NOT the isolation boundary.
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                check(safe(node.value), "字面量含敏感数据")
    except (SyntaxError, RecursionError, ValueError):
        raise ValueError("Python 语法无效") from None
    return tree


def validate_params(values, schema=None):
    check(
        isinstance(values, dict)
        and len(values) <= 16
        and all(NAME.fullmatch(k) for k in values),
        "参数名或数量无效",
    )
    raw = json.dumps(values, ensure_ascii=False, allow_nan=False)
    check(len(raw.encode()) <= 65536 and safe(raw), "参数过长或含敏感内容")
    kinds = {k: KINDS.get(type(v)) for k, v in values.items()}
    check(
        all(kinds.values()) and (schema is None or kinds == schema),
        "参数名或类型与测试版本不一致",
    )
    return kinds


def check_pattern(pattern, schema):
    check(
        isinstance(pattern, str) and len(pattern) <= 500 and safe(pattern),
        "匹配句过长或含隐私信息",
    )
    if not pattern:
        return
    tags = SLOT.findall(pattern)
    rest = SLOT.sub("", pattern)
    check(
        "{{" not in rest
        and "}}" not in rest
        and len(rest.strip()) >= 3
        and len(tags) == len(set(tags))
        and set(tags) == set(schema),
        "每个参数需出现一次，并保留明确任务描述",
    )
    check(all(s.strip() for s in SLOT.split(pattern)[2:-1:2]), "参数之间需要文字或标点")


def convert(raw, kind):
    if kind == "str":
        check(
            0 < len(raw) <= 256
            and not re.search(
                r"[\r\n{};；。！？!?，,、]|并且|然后|顺便|另外|不要|取消|改为|不用|别执行",
                raw,
            ),
            "请明确参数",
        )
        return raw
    if kind == "int":
        check(re.fullmatch(r"-?\d{1,16}", raw), "需要整数")
        return int(raw)
    if kind == "float":
        check(re.fullmatch(r"-?\d{1,16}(?:\.\d{1,12})?", raw), "需要数值")
        return float(raw)
    return json.loads(raw)


def match(pattern, schema, question):
    """Anchored literal segments, no user-supplied regular expression."""
    if (
        not pattern
        or not question
        or len(question) > 4096
        or re.search(
            r"不要执行|不要使用工具|不用工具|禁止执行|仅解释|不要运行", question
        )
    ):
        return None
    text = question.strip()
    pieces = SLOT.split(pattern)
    if not text.startswith(pieces[0]):
        return None
    text = text[len(pieces[0]) :]
    values = {}
    try:
        for k, sep in zip(pieces[1::2], pieces[2::2]):
            if sep:
                if text.count(sep) != 1:
                    return None
                val, _, text = text.partition(sep)
            else:
                val, text = text, ""
            values[k] = convert(val.strip(), schema[k])
        if text:
            return None
        validate_params(values, schema)
        return values
    except (ValueError, RuntimeError, TypeError, RecursionError, KeyError):
        return None


def literal_in_question(value, question):
    if isinstance(value, (list, dict)):
        # JSON in a request may have different whitespace or object key order.
        matches = []
        token = "[" if isinstance(value, list) else "{"
        decoder = json.JSONDecoder()
        for pos, char in enumerate(question):
            if char != token:
                continue
            try:
                parsed, end = decoder.raw_decode(question, pos)
            except (ValueError, RecursionError):
                continue
            if json.dumps(parsed, sort_keys=True) == json.dumps(value, sort_keys=True):
                matches.append(question[pos:end])
        return matches[0] if len(matches) == 1 else ""
    return value if isinstance(value, str) else json.dumps(value)


def generalize(code, question):
    tree = validate_source(code)
    check(
        not any(isinstance(n, ast.Name) and n.id == "params" for n in ast.walk(tree)),
        "保留变量冲突",
    )
    pattern = question.strip() if len(question) <= 500 and safe(question) else ""
    sample = {}
    edits = []
    # Only parameterize unambiguous assignments also present in the request.
    for node in tree.body:
        if len(edits) >= 12:
            break
        if (
            not isinstance(node, ast.Assign)
            or len(node.targets) != 1
            or not isinstance(node.targets[0], ast.Name)
        ):
            continue
        name = node.targets[0].id
        if not NAME.fullmatch(name) or any(change[2] == name for change in edits):
            continue
        value = node.value
        if not isinstance(value, (ast.Constant, ast.List, ast.Dict, ast.UnaryOp)):
            continue
        try:
            item = ast.literal_eval(value)
        except (ValueError, TypeError, RecursionError):
            continue
        if type(item) not in KINDS or type(item) is bool:
            continue
        if isinstance(item, float) and not math.isfinite(item):
            continue
        if json.loads(json.dumps(item)) != item:
            continue
        token = literal_in_question(item, pattern)
        if not token or len(token) > 256 or pattern.count(token) != 1:
            continue
        pos = pattern.index(token)
        if type(item) in (int, float) and (
            (pos and pattern[pos - 1] in "0123456789.-")
            or (
                pos + len(token) < len(pattern)
                and pattern[pos + len(token)] in "0123456789."
            )
        ):
            continue
        if (
            not isinstance(item, (list, dict))
            and len(token) == 1
            and isinstance(item, str)
        ):
            continue
        edits.append((pos, pos + len(token), name, node, item))
    edits.sort(key=lambda t: t[0])
    if any(a[1] > b[0] for a, b in zip(edits, edits[1:])):
        edits = []
    for start, end, k, n, v in reversed(edits):
        sample[k] = v
        pattern = pattern[:start] + "{{" + k + "}}" + pattern[end:]
        n.value = ast.Subscript(
            ast.Name("params", ast.Load()), ast.Constant(k), ast.Load()
        )
    schema = validate_params(sample)
    try:
        check_pattern(pattern, schema)
    except RuntimeError:
        pattern = ""
    if not sample or match(pattern, schema, question) != sample:
        pattern = ""
    source = ast.unparse(ast.fix_missing_locations(tree))
    validate_source(source)
    return dict(code=source, pattern=pattern, sample=sample, schema=schema)


def python_source(name, args, written):
    if name in PYTHON:
        return args.get("code") or args.get("python_code") or args.get("source")
    if name not in SHELL:
        return
    cmd = args.get("command", "").strip()
    # No shell expansion, piping, compound commands, script arguments or cwd switches.
    if not cmd or len(cmd) > 35000:
        return
    m = re.fullmatch(
        r"python(?:3(?:\.\d+)?)?\s+(?:-\s+)?<<\s*(['\x22])([A-Za-z_]\w*)\1[ \t]*\n(.+)\n\2",
        cmd,
        re.S,
    )
    if m:
        return m[3]
    if not re.match(r"^python(?:3(?:\.\d+)?)?\s", cmd):
        return
    items = shlex.split(cmd)
    if len(items) == 3 and items[1] == "-c" and not any(t in cmd for t in ("$", "`")):
        return items[2]
    if (
        len(items) == 2
        and written
        and written[0] == items[1]
        and written[2] == args.get("cwd")
    ):
        return written[1]


def failed(data):
    return (
        data.get("exit_code", 0) != 0
        or data.get("returncode", 0) != 0
        or data.get("error")
        or data.get("stderr")
        or data.get("success") is False
        or data.get("state", "success") != "success"
        or data.get("status", "completed") not in ("completed", "success", "succeeded")
    )


def receipts(history):
    records = []
    for m in history:
        if not isinstance(m, dict):
            continue
        kind = m.get("type", "")
        call = kind.removesuffix("_output")
        if call not in CALLS:
            continue
        if (
            m.get("role") != ("assistant" if kind == call else "tool")
            or m.get("status", "completed") != "completed"
        ):
            continue
        turn = (m.get("metadata", {}).get("qwenpaw_transcript_position") or {}).get(
            "turn_id"
        )
        for block in m.get("content", []):
            d = block.get("data") if isinstance(block, dict) else None
            if not isinstance(d, dict) or block.get("delta"):
                continue
            ident = d.get("call_id") or d.get("tool_call_id")
            if (
                isinstance(ident, str)
                and ident
                and turn
                and isinstance(d.get("name"), str)
            ):
                records.append(((turn, ident, call, d["name"]), kind == call, d))
    counts = Counter((key, inp) for key, inp, _ in records)
    pending = {}
    for key, inp, data in records:
        if counts[key, True] != 1 or counts[key, False] != 1:
            continue
        if inp:
            pending[key] = data.get("arguments")
            continue
        args = pending.pop(key, None)
        if args is None:
            continue
        try:
            if isinstance(args, str):
                args = json.loads(args)
            output = data.get("output")
            state = data.get("state")
            if isinstance(output, str) and output.strip().startswith("[{"):
                try:
                    blocks = json.loads(output)
                    if all(
                        isinstance(v, dict) and v.get("type") == "text" for v in blocks
                    ):
                        output = "".join(v["text"] for v in blocks)
                except ValueError:
                    pass
            if isinstance(output, str) and output.strip().startswith("{"):
                try:
                    envelope = json.loads(output)
                    if isinstance(envelope, dict) and {
                        "exit_code",
                        "stdout",
                        "error",
                        "stderr",
                        "returncode",
                        "success",
                    }.intersection(envelope):
                        output = envelope
                except ValueError:
                    pass
            if isinstance(output, dict):
                if failed(output):
                    continue
                state = state or output.get("state")
                output = output.get("stdout")
            if (
                not isinstance(args, dict)
                or not isinstance(output, str)
                or not output.strip()
                or len(output.encode()) > 65536
            ):
                continue
            if state != "success" or failed(data) or FAILED.search(output):
                continue
            yield key, args, output.strip()
        except (ValueError, TypeError, KeyError, RecursionError):
            continue


def proposals(info, rows, history):
    if not info["eligible"]:
        return
    questions = {r["turn"]: r["question"] for r in rows}
    previous = None
    for (turn, ident, _, name), args, output in receipts(history):
        written, previous = previous, None
        if turn not in questions:
            continue
        if name == "write_file" and str(args.get("file_path", "")).endswith(".py"):
            previous = (args["file_path"], args.get("content"), args.get("cwd"), turn)
            continue
        try:
            code = python_source(
                name, args, written if written and written[3] == turn else None
            )
            if not code or "no output" in output.lower():
                continue
            spec = generalize(code, questions[turn])
            yield dict(
                **spec,
                expected=digest(output),
                ref=uid(info["id"], turn, ident),
                flow=info["id"],
                tokens=info["tokens"],
                tool=name,
            )
        except (RuntimeError, ValueError, TypeError, AttributeError, RecursionError):
            continue
