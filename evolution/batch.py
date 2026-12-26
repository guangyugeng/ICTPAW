"""Map between an approved QwenPaw Batch document and the managed linear SOP."""

import json

from .slots import encode, require
from .spec import asset


def decode(document, prompt=""):
    if isinstance(document, str):
        document = json.loads(document)
    require(
        isinstance(document, dict) and set(document) == {"actions"},
        "需要标准 Batch actions 对象",
    )
    sequence = document["actions"]
    require(
        isinstance(sequence, list) and 1 <= len(sequence) <= 12, "Batch 动作数量无效"
    )
    steps = []
    for i, row in enumerate(sequence):
        require(
            isinstance(row, dict) and set(row) == {"tool_name", "arguments"},
            "不支持额外控制字段",
        )
        name = row["tool_name"]
        args = row["arguments"]
        require(
            isinstance(name, str)
            and name.startswith("hub_")
            and isinstance(args, dict),
            "不支持该工具",
        )
        tool = name[4:]
        expected = {
            "value": "${args.value}" if i == 0 else "${steps.%d.value}" % (i - 1)
        }
        if tool == "model":
            prompt = args.get("prompt")
            expected["prompt"] = prompt
        require(args == expected, "工具必须引用前一步的 value，首步读取 args.value")
        steps.append(tool)
    return asset({"steps": steps, "prompt": prompt})


def check_skill(pool, pins, files, expected, cases):
    """Execute the exact generated batch, never an arbitrary imported script."""
    document = json.loads(files["scripts/evolution.batch.json"])
    require(
        decode(document, expected["prompt"]) == expected, "Skill 批处理与评测版本不同"
    )
    if "model" in expected["steps"]:
        return dict(mode="model-receipts", verified=0)
    worker = pool.get("paw", pins["paw"])
    require("batch" in worker.ident["methods"], "本版本未提供整批验证能力")
    for value, actual in cases:
        response = pool.invoke(
            pins, "paw", "batch", dict(actions=document["actions"], value=value)
        )
        require(response["value"] == actual, "原生 Batch 与逐步 SOP 输出不一致")
    return dict(
        mode="native-batch", verified=len(cases), bytes=len(encode(document).encode())
    )
