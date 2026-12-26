"""Mine isolated traces. Replays can consult recordings only, never live tools."""

from datetime import datetime, timezone

from etchplan_compiler.planner import compile_pattern
from etchplan_core.schemas.trace import Trace
from etchplan_miner.sequence_mining import mine_patterns
from etchplan_runtime.executor import PlanExecutor
from etchplan_runtime.registry import Registry
from etchplan_validator.static import validate_static

ROLE = "etch"


def as_trace(i, rows):
    now = datetime.now(timezone.utc)
    key = f"case-{i}"
    items = []
    for pos, row in enumerate(rows):
        items.append(
            dict(
                trace_id=key,
                event_id=f"{key}-{pos}",
                event_index=pos,
                kind="tool_call",
                name=row["tool"],
                tool={"name": row["tool"]},
                input={"redacted": {"value": row["input"]}},
                output={"redacted": {"value": row["output"]}},
            )
        )
    return Trace(
        trace_id=key,
        tenant_id="hub",
        app_id="evolution",
        workflow_hint="managed_text",
        started_at=now,
        ended_at=now,
        status="success",
        outcome={"score": 1.0, "label": "pass"},
        events=items,
    )


def replay(plan, rows):
    seen = []

    def bind(name):
        def from_recording(value):
            row = rows[len(seen)]
            if (name, value) != (row["tool"], row["input"]):
                raise ValueError("Divergent call")
            seen.append(name)
            return {"value": row["output"]}

        return from_recording

    reg = Registry(tools={r["tool"]: bind(r["tool"]) for r in rows})
    outcome = PlanExecutor(plan, registry=reg).run({"value": rows[0]["input"]})
    if outcome["status"] != "success" or seen != [r["tool"] for r in rows]:
        raise ValueError("Replay differs from expected trace")
    return True


async def mine(training, holdout):
    if len(training) < 5 or not holdout:
        raise ValueError("Need training and separate replay data")
    samples = training + holdout
    if len({x[0]["input"] for x in samples}) != len(samples):
        raise ValueError("Repeated input")
    # Keep typed scalar equality across traces without putting raw text into plans.
    # The executor below must still reproduce every call on the original held-out values.
    symbols = {}

    def token(value):
        return symbols.setdefault(value, f"scalar{len(symbols)}")

    traces = []
    for i, row in enumerate(training):
        redacted = [
            dict(tool=r["tool"], input=token(r["input"]), output=token(r["output"]))
            for r in row
        ]
        traces.append(as_trace(i, redacted))
    patterns = mine_patterns(traces, min_support=5)
    if not patterns:
        raise ValueError("No repeated pattern")
    pattern = max(patterns, key=lambda x: (x.support, len(x.steps)))
    plan = compile_pattern(pattern)
    if validate_static(plan) or any(
        n.type != "tool.call" or n.is_mutating_live() for n in plan.nodes
    ):
        raise ValueError("Only read-only tool plans accepted")
    names = [n.tool for n in plan.nodes]
    if names != [r["tool"] for r in training[0]]:
        raise ValueError("Different tool sequence")
    matches = sum(replay(plan, row) for row in holdout)
    return {
        "tools": names,
        "support": pattern.support,
        "replayed": matches,
        "mode": "draft",
        "plan": plan.model_dump(mode="json"),
        "bindings": [n.args for n in plan.nodes],
    }


METHODS = {"mine": mine}


async def verify(plan, rows):
    from etchplan_core.schemas.plan import ExecutionPlan

    compiled = ExecutionPlan.model_validate(plan)
    if (
        validate_static(compiled)
        or any(
            node.type != "tool.call" or node.is_mutating_live()
            for node in compiled.nodes
        )
        or [n.tool for n in compiled.nodes] != [r["tool"] for r in rows]
    ):
        raise ValueError("Untrusted execution plan")
    return {"verified": replay(compiled, rows)}


METHODS["verify"] = verify
