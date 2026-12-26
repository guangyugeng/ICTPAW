"""Receipt-bound SOP steps and recorded, non-mutating Etchplan replay."""

import os

from .slots import digest, require

TOOLS = (
    "identity",
    "trim",
    "upper",
    "lower",
    "normalize",
    "label",
    "collapse",
    "unique",
    "sort",
    "compact_json",
    "model",
)


def execute(pool, pins, asset, value, model=None, check=lambda: None):
    steps = asset["steps"]
    checkpoint = None
    rows = []
    usage = 0
    for i, tool in enumerate(steps):
        check()
        msg = pool.call(pins, "sop", steps=steps, checkpoint=checkpoint)
        require(
            msg["waiting"] and not msg["done"] and msg["index"] == i,
            "Invalid SOP intent",
        )
        if tool == "model":
            require(model is not None, "No model configured")
            output, cost = model(asset["prompt"], value)
            usage += cost
        else:
            output = pool.call(pins, "paw", tool=tool, value=value)["value"]
        require(
            isinstance(output, str) and len(output) <= 8192, "Invalid action output"
        )
        row = dict(tool=tool, input=value, output=output)
        ack = pool.call(
            pins,
            "sop",
            steps=steps,
            checkpoint=msg["checkpoint"],
            receipt=dict(index=i, digest=digest(row)),
        )
        require(
            ack["index"] == i
            and not ack["waiting"]
            and ack["done"] == (i + 1 == len(steps)),
            "Invalid SOP receipt",
        )
        checkpoint = ack["checkpoint"]
        value = output
        rows.append(row)
    return dict(output=value, trace=rows, tokens=usage)


def make_skill(pool, pins, name, asset):
    paw = pool.get("paw", pins["paw"])
    require("build_skill" in paw.ident["methods"], "Missing Make Skill adapter")
    return pool.invoke(
        pins,
        "paw",
        "build_skill",
        dict(name=name, **asset),
        int(os.getenv("EVO_SKILL_TIMEOUT", "240")) * 4,
    )


def qualify(pool, pins, with_skill=True, log=lambda *args: None):
    """No model or external services required. Test all adapters before activation."""
    from .engine import Experiment
    from .spec import validate

    flow = {"steps": ["normalize", "label"], "prompt": "规范化并添加方括号"}
    evidence = {}
    for role in ("sop", "paw", "judge", "etch"):
        evidence[role] = pool.get(role, pins[role]).ident
        log(role, evidence[role]["version"])
    traces = []
    for value in ("Alpha", "beta", "Gamma", "delta", "Zeta", "中文mix", "x19"):
        outcome = execute(pool, pins, flow, value)
        ref = "[" + value.upper() + "]"
        require(outcome["output"] == ref, "QwenPaw Batch incorrect")
        require(
            pool.call(pins, "judge", actual=outcome["output"], reference=ref)["score"]
            == 1,
            "OpenJudge positive control failed",
        )
        traces.append(outcome["trace"])
    require(
        pool.call(pins, "judge", actual="a", reference="A")["score"] == 0,
        "OpenJudge negative control failed",
    )
    replay = pool.call(pins, "etch", training=traces[:5], holdout=traces[5:])
    require(
        replay["replayed"] == 2 and replay["tools"] == flow["steps"], "Invalid replay"
    )
    evidence["replayed"] = replay["replayed"]
    log("replayed", replay["replayed"])
    if with_skill:
        skill = make_skill(pool, pins, "hub-skill-check", flow)
        from .batch import check_skill

        evidence["batch"] = check_skill(
            pool, pins, skill["files"], flow, [("  合同a ", "[合同A]")]
        )
        evidence["skill"] = skill["digest"]
        log("make-skill", skill["scope"])

    rows = [
        dict(input=trace[0]["input"], expected=trace[-1]["output"]) for trace in traces
    ]
    task = validate(
        dict(
            name="hub-qualification",
            kind="sop",
            base=dict(steps=["trim", "upper", "label"], prompt=flow["prompt"]),
            training=rows[:5],
            holdout=rows[5:],
            rounds=2,
            etch_required=True,
        )
    )
    result = Experiment(pool, pins, task, lambda *_: None, pool.check).run()
    require(
        result["eligible"] and result["asset"] == flow and result["operations"] == 9,
        "End-to-end policy and evaluation failed",
    )
    evidence["arsi"] = dict(
        operations=result["operations"],
        selected=result["version"],
        score=result["after"]["score"],
    )
    log("arsi", evidence["arsi"])
    return evidence


if __name__ == "__main__":
    from .bridge import Pool
    from .registry import defaults, resolve

    with Pool() as pool:
        qualify(pool, resolve(defaults()), log=print)
        print("QUALIFIED")
