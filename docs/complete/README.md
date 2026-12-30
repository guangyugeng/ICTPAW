# QwenPaw Hub 全量帮助手册

2026 年 12 月 30 日版，共 210 页、147 幅插图。适用于 QwenPaw 2.3.1.post1 和独立部署的 ICTPAW 扩展。正文对应本地代码版本 `d459ffa`，发布时核对的 Git 文件树为 `02816cf0dfd1e1371623709e1228f71a116e784d`。

## 离线阅读和下载原件

1. 在 GitHub 上选择本分支，点击 **Code → Download ZIP**，解压后打开 `docs/complete`。已有本地仓库时，也可以直接使用该目录。
2. 保持 `assets` 子目录与 `index.html` 相邻。使用 Chrome 或 Edge 从本地打开 [index.html](index.html)。网页会在本机校验并展示手册，可搜索、翻页、放大图片和计算 Token 净节省。
3. 在顶部点「保存单文件 HTML」或「保存完整 PDF」。导出后每个文件均可独立使用。GitHub 源码预览不会执行阅读器。

分卷用于传输两份完整原件。若浏览器禁止加载本地脚本，请使用以下方法，所需文件都在本目录，无需安装第三方包。

## 用 Python 还原

在仓库根目录使用 Python 3.11 或更高版本执行以下命令。第二行适用于安装了 GNU coreutils 的环境。

```bash
python3 docs/complete/restore.py "$HOME/ictpaw-help"
(cd docs/complete && sha256sum --strict --quiet -c SHA256SUMS)
```

脚本只读取 JSON 数据，不执行分卷内的脚本。它用 [originals.json](originals.json) 校验两份文件的长度和 SHA-256，遇到同名且内容不同的文件会停止。需要另存时换一个输出目录。

| 原件 | 字节数 | SHA-256 |
| --- | ---: | --- |
| QwenPaw-Hub-Complete-Guide-20261230.pdf | 28,766,816 | `0196c70e2ead9993808aa9d5756edcf30dc940aae5bc7c5da9af7c3d80d68a97` |
| QwenPaw-Hub-Complete-Guide-20261230.html | 35,230,301 | `1aa27d87ceb08d841ef0c5b765feef1f46b70eef9b61ea234276194d05c0b43b` |

## 常用页码

| 页码 | 内容 |
| ---: | --- |
| 5 | 登录、模型与日常对话 |
| 11 | 个人高耗流程、Skill、记忆、共享与节省复验 |
| 20 | 个人 Python SOP、成功代码提取、回放、审批与对话自动复用 |
| 30 | 既有固定动作与 Batch |
| 34 | PDF、MinerU 多模态解析和 ReMe 知识库 |
| 39 | 管理端自进化、评测、发布和回滚 |
| 52 | 三个办公实训案例 |
| 56 | 平台管理、模块治理、用户与预算 |
| 65 | 内网部署、升级和迁移 |
| 77 | 验收和故障速查 |
| 83 | 附录 A，统一优化历史演练 19 步 |
| 103 | 附录 B，浏览器历史实操 106 步与六条记录 |

附录保留旧版操作过程。生产站点请按正文及部署版本执行，统一夜间派发默认暂停。现场部署还需阅读 [独立扩展](../../deploy/platform/README.md)、[OpenSandbox 与 Python SOP](../../deploy/python/README.md) 和 [MinerU](../../deploy/mineru/README.md) 的运行条件。
