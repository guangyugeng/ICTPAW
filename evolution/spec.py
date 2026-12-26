"""Untrusted task data is declarative. Neither an import path nor a shell command is a task."""

import re

from .flow import TOOLS
from .slots import encode, require


def string(value, limit, empty=False):
    require(
        isinstance(value, str)
        and len(value) <= limit
        and (empty or value.strip())
        and "\x00" not in value,
        "文本为空、过长或含非法字符",
    )
    value.encode("utf8")
    return value


def number(value, low, high):
    require(
        type(value) is int and low <= value <= high, f"整数必须在 {low} 到 {high} 之间"
    )
    return value


def asset(data):
    require(
        isinstance(data, dict) and set(data) == {"steps", "prompt"},
        "版本需要 steps 和 prompt",
    )
    steps = data["steps"]
    require(
        isinstance(steps, list)
        and 1 <= len(steps) <= 12
        and all(t in TOOLS for t in steps)
        and steps.count("model") <= 1,
        "步骤不在工具白名单内或模型步骤多于一次",
    )
    prompt = string(data["prompt"], 4096, empty="model" not in steps)
    require("${" not in prompt, "提示词不能包含 Batch 引用")
    return dict(steps=steps, prompt=prompt)


def validate(data):
    fields = {
        "name",
        "title",
        "kind",
        "base",
        "candidates",
        "rounds",
        "training",
        "holdout",
        "min_score",
        "budget",
        "proposal",
        "etch_required",
        "rule",
    }
    require(
        isinstance(data, dict)
        and set(data) <= fields
        and {"name", "kind", "base", "training", "holdout"} <= set(data),
        "任务字段不完整或存在未知字段",
    )
    name = string(data["name"], 48)
    require(
        re.fullmatch("[a-z][a-z0-9-]{1,47}", name)
        and "--" not in name
        and not name.endswith("-"),
        "资产标识请使用小写英文字母、数字和单连字符，以字母开头，长度 2 到 48",
    )
    kind = data["kind"]
    require(kind in ("sop", "skill", "prompt"), "资产类型错误")
    base = asset(data["base"])
    candidates = data.get("candidates", [])
    require(isinstance(candidates, list) and len(candidates) <= 12, "最多 12 个候选")
    candidates = [asset(x) for x in candidates]
    if kind == "prompt":
        require(
            "model" in base["steps"]
            and all(c["steps"] == base["steps"] for c in candidates),
            "提示词优化需包含模型步骤且固定工具序列",
        )
    proposal = data.get("proposal", "rules")
    require(proposal in ("rules", "model"), "未知提案策略")
    if proposal == "model":
        require(
            "model" in base["steps"] and all("model" in c["steps"] for c in candidates),
            "模型改写需要模型步骤",
        )
    rule = data.get("rule", "exact")
    require(rule in ("exact", "fold", "space", "contains"), "不支持的评分规则")
    known = set()
    for split in ("training", "holdout"):
        cases = data[split]
        require(
            isinstance(cases, list) and 1 <= len(cases) <= 100, "每组样本需 1 到 100 条"
        )
        for item in cases:
            require(
                isinstance(item, dict) and set(item) == {"input", "expected"},
                "样本需要 input 和 expected",
            )
            text = string(item["input"], 2048)
            require(
                "${" not in text and text.strip() not in known,
                "样本含 Batch 引用或训练、留出输入重复",
            )
            known.add(text.strip())
            string(item["expected"], 4096, empty=rule != "contains")
    threshold = data.get("min_score", 1)
    require(
        type(threshold) in (float, int) and 0 <= threshold <= 1,
        "分数必须在 0 到 1 之间",
    )
    etch = data.get("etch_required", False)
    require(
        type(etch) is bool and (not etch or len(data["training"]) >= 5),
        "强制挖掘至少需要 5 条训练样本",
    )
    rounds = number(data.get("rounds", max(len(candidates), 2)), 1, 12)
    require(rounds >= len(candidates), "迭代轮数小于候选数")
    require(len(encode(data).encode()) <= 180000, "任务数据过大")
    return dict(
        name=name,
        title=string(data.get("title", name), 100),
        kind=kind,
        base=base,
        candidates=candidates,
        training=data["training"],
        holdout=data["holdout"],
        min_score=threshold,
        rounds=rounds,
        rule=rule,
        budget=number(data.get("budget", 24000), 1, 2000000),
        etch_required=etch,
        proposal=proposal,
    )


def needs_model(spec):
    return any("model" in a["steps"] for a in [spec["base"], *spec["candidates"]])
