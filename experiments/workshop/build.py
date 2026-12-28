"""Rebuild the self-contained handbook with the same data and behavior as the Hub module."""

import sys
from pathlib import Path

from fixtures import WEB


def build(dest):
    css = (WEB / "office.css").read_text()
    data = (WEB / "office-data.js").read_text()
    script = (WEB / "office.js").read_text()
    assert "</script" not in (data + script).lower()
    dest.write_text(
        """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<title>QwenPaw Hub · 办公实训手册</title><style>
body{background:#e8efef;margin:0;padding:20px 0}main#office{max-height:none;margin:auto;box-shadow:0 12px 55px #0d324210;border-radius:12px;scrollbar-gutter:auto}
@media(max-width:780px){body{padding:0}main#office{width:100%;border-radius:0}}
"""
        + css
        + """</style></head><body>
<main id="office" aria-label="办公实训"><noscript>请在浏览器中启用本地 JavaScript 后打开，或阅读配套包的文字说明。</noscript></main>
<script>"""
        + data
        + "\n"
        + script
        + "\n</script></body></html>\n"
    )


if __name__ == "__main__":
    build(Path(sys.argv[1]))
