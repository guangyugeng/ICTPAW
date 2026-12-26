"""Bounded, local data tools available both during Make Skill and in the SOP runner."""

import json

from agentscope.message import TextBlock, ToolResultState
from agentscope.tool import ToolChunk

from ...runtime.tool_registry import tool_descriptor


def transform(name, kwargs):
    if name == "sop_filter":
        rows = kwargs["rows"]
        if (
            not isinstance(kwargs["field"], str)
            or not isinstance(rows, list)
            or not all(isinstance(r, dict) and kwargs["field"] in r for r in rows)
        ):
            raise ValueError("筛选字段缺失")
        return {"rows": [r for r in rows if r[kwargs["field"]] == kwargs["equals"]]}
    if name in ("sop_reconcile", "sop_report"):
        for values in kwargs.values():
            if not isinstance(values, list) or not all(
                isinstance(x, str) and x.strip() for x in values
            ):
                raise ValueError("请提供零件号字符串数组，空数组表示无记录")
        if name == "sop_reconcile":
            missing = sorted(set(kwargs["released"]) - set(kwargs["scheduled"]))
            return {"missing": missing, "count": len(missing)}
        missing = kwargs["missing"]
        return {"text": f"未排产零件共 {len(missing)} 件\n" + "\n".join(missing)}
    raise ValueError("工具未开放")


def chunk(name, **kwargs):
    try:
        if len(json.dumps(kwargs, ensure_ascii=False).encode()) > 65536:
            raise ValueError("输入超过 64 KiB")
        result = transform(name, kwargs)
        state = ToolResultState.SUCCESS
    except ValueError as e:
        state = ToolResultState.ERROR
        result = {"ok": False, "error": str(e)}
    return ToolChunk(
        is_last=True,
        state=state,
        content=[TextBlock(text=json.dumps(result, ensure_ascii=False))],
    )


@tool_descriptor(
    tool_type="internal",
    policy_name="SopReconcile",
    ui_description="核对已发布和已排产的零件",
)
async def sop_reconcile(released: list[str], scheduled: list[str]) -> ToolChunk:
    """Return missing part IDs and count using only the supplied lists.

    Args:
        released: IDs of released parts.
        scheduled: IDs of scheduled parts.
    """
    return chunk("sop_reconcile", released=released, scheduled=scheduled)


@tool_descriptor(
    tool_type="internal", policy_name="SopReport", ui_description="生成未排产清单"
)
async def sop_report(missing: list[str]) -> ToolChunk:
    """Return a text report for a list of missing part IDs.

    Args:
        missing: Unscheduled part IDs.
    """
    return chunk("sop_report", missing=missing)


@tool_descriptor(
    tool_type="internal", policy_name="SopFilter", ui_description="按字段精确筛选数据"
)
async def sop_filter(rows: list[dict], field: str, equals: str) -> ToolChunk:
    """Return rows matching an exact string field.

    Args:
        rows: An array of JSON objects.
        field: Field name shared by the rows.
        equals: Required field value.
    """
    return chunk("sop_filter", rows=rows, field=field, equals=equals)
