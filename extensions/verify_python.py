"""Run from a configured SOP service container. No Hub user data or model call."""

import asyncio
import base64
from extensions.python_box import OpenBox

CODE = """import os
import pandas as pd
import docx, pptx, openpyxl, pymupdf, matplotlib
assert (os.getuid(), os.getgid()) == (10001, 10001)
table = pd.read_csv(inputs / "items.csv")
amount = int(table["count"].sum()) * params["unit"]
(out / "total.txt").write_text(str(amount))
print(amount)"""


async def main():
    service = OpenBox()
    if not service.ready():
        raise SystemExit("请检查 OpenSandbox 配置、凭据、SDK 与镜像摘要")
    result = await service.run(
        CODE, {"unit": 8}, {"items.csv": base64.b64encode(b"count\n12\n19\n").decode()}
    )
    if result["stdout"].strip() != "248" or result["files"] != {"total.txt": "MjQ4"}:
        raise SystemExit("回执或附件内容不符")
    print("通过 OpenSandbox 回放，31 × 8 = 248，附件内容一致")


if __name__ == "__main__":
    asyncio.run(main())
