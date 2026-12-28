# 长 PDF 与报价表复核演练

本包使用两套完整的合成办公材料，演示怎样把一次审查中重复出现的动作整理成可再次运行的 SOP。东区和西区是虚构项目。无需密钥，打开 QwenPaw-SOP-Review.html 即可离线查看所有结果和原件截图。

## 如何体验

1. 选择东区，在“澄清改变结论”筛选项下打开 R03。对照需求书第 15 页、澄清单第 1 页、供应商甲响应册第 3 页，确认承诺的 25 天高于新上限 20 天。
2. 切换西区，R03 的依据换成第 91 页和第 19 页。原上限仍是 30 天，新上限变为 18 天，承诺为 21 天。核对两次判断是否各自使用当期材料。
3. 对照报价复算区，打开 cases 目录中的 quotes.xlsx。东区 B 表 D8 比复算值多 1,250 元，西区 A 表 D8 比复算值少 860 元。D2 到 D7 为逐行小计。
4. 展开扫描字段记录，对照 OCR 原始值与原件。表单中的瓦曾被读成 A，R08 曾被读成 ROS。未收到确认的扫描区域会中止本例的出表过程。报告支持按供应商、状态和改判条件筛选。

## 对话指令示范

> 复核这个文件夹里的会议中心改造项目。逐页检查技术要求、澄清单、两家供应商的响应册和报价表。先标出哪些文件缺失、哪些页需要 OCR。每个指标须保留原值、现值、供应商承诺和页码。变更按正式澄清单重新判定。报价按数量和含税单价逐行重算。证据不足时单独列出，请复核人确认后再导出三份清单和一份摘要。不要修改原件或代替评审人员作出决定。

这段话供复用需求时参考。本次是按该业务目标人工编排和执行脚本，未用模型从聊天记录自动提炼流程。

## 流程边界

| 阶段 | 保留在模板中的信息 | 每批重新读取的信息 | 发生异常时 |
|---|---|---|---|
| 归集 | 资料类型和文件角色 | 两套各四份 PDF 和一份报价簿 | 缺件中止 |
| 解析 | 文本层优先，图像页按已知表单提取指标行 | 页码、来源、图像摘要 | 不识别或未确认的图像暂停出表 |
| 比对 | 条款编号、单位、上下限、澄清优先顺序 | 原门槛、新门槛、承诺数值 | 重复编号、缺行、单位冲突停止，明确写着待补的条目进入待补证 |
| 报价 | 数量乘单价，小计求和 | 价格、行次、申报总额 | 小计错误停止，总额不符输出差额 |
| Hub | 同一份八步 Batch，第四步后为审批点 | 结构化记录和本批复核说明 | 退回后不得从原任务继续 |
| 交付 | 三张清单和一份摘要 | 仅本次运行的受管附件 | 提交人与复核人分开 |

本地程序负责读取原件、分析与形成记录，模板演练基于固定格式、24 项可量化要求和 3 条修订，未实现任意长文档的语义推理、图片表格通用识别或混合页版面解析。扫描件为人工制作的图像页。本次按图像摘要核对字段，验证表存于 verified-fields.json，只能用于本演练，不得当成其它文件的标准答案。图像摘要仅覆盖指定表单区域，跨域或不同格式不得直接复用。本例没有进行模型费用估算。实际采购与制度判断仍由业务人员负责。

## 交付目录

- cases/east、cases/west 包含原件。requirements.pdf 为技术要求，amendment.pdf 为变更，A.pdf、B.pdf 为各供应商响应，quotes.xlsx 含两张报价表。
- results 下的各项目目录含 pages.json、原件摘要 digests.json、完整核对结果 review.json、脱离长正文的 Hub 入参 hub-input.json 以及 Hub 实际生成的四个附件。
- office-bid 保存技能说明与原生 Batch，不保存项目页码、答案或个人凭据。Hub 运行记录见 results/hub-proof.json。
- 交互式复核页面由 report.py 在本地生成，原件截图直接嵌入 HTML。它是独立复核表，并未替换 Hub 管理页面。
- verify-package.py 只校验交付包文件。validate.py 重算条款、差额和防错测试，并与本次结果比较。

## 离线重放

解压后先进入目录，保留原包，在副本上重放。使用 Python 3.12，配套 PyMuPDF 1.26.6 和 openpyxl 3.1.5。重新 OCR 还需 Tesseract 与 chi_sim、eng 语言数据。可用 TESSDATA_PREFIX 指向本地数据目录，无需联网。依赖包和 OCR 字库不随本包分发。

```bash
python3 verify-package.py
python3 validate.py
python3 report.py
```

如需从 PDF 重新开始，先在单独副本上用一个新的本地缓存目录，按东区、西区顺序运行。只在同一授权测试目录内复用缓存。图像摘要会受渲染器版本影响，未命中已核对清单时应先检查实际图像。

```bash
python3 extract.py east --cache .test-cache
python3 extract.py west --cache .test-cache
python3 review.py
python3 validate.py
python3 report.py
```

sample_docs.py 是样本生成程序，重放无需运行。重新生成会改写副本中的样本，另需 fontTools 与 Noto Sans CJK 字体。重新生成后需核对原件并刷新结果。

## Hub 验收

实际使用 [ICTPAW 28f1cc6](https://github.com/guangyugeng/ICTPAW/tree/28f1cc61c6a6a74583b8785a02a15df67111a01d) 的 R1 补丁、QwenPaw 2.3.1.post1、AgentScope 2.0.10 和 Python 3.11。在已安装该补丁的独立测试环境内，执行 `python hub_replay.py`。该脚本使用临时身份、本地数据库和进程内 HTTP 传输，模拟个人运行环境发现与凭据提供，调用真实 Hub 路由、AgentScope SOP 和原生 QwenPaw Batch。测试创建人不能自批、重复同步、请求幂等、第四步验收、驳回后不能恢复及两次完整运行。没有访问或更改生产业务系统，也没有将外部解析器注册成 Hub 内置工具。用户可在现有 R1 Hub 导入 office-bid/scripts/triage.batch.json，提交时将第 4 步设为验收点，执行时使用 hub-input.json 的 args 和 files 两部分。

## 后续可沉淀的办公流程

| 任务 | 指令示例 | 交付与验收 |
|---|---|---|
| 制度换版 | 对照 2025、2026 两版差旅制度与各部门流程表，区分新增、取消、修改、例外和生效日期 | 新旧页码、受影响岗位、流程修改清单。找不到依据的条目标为待确认 |
| 经营月报 | 合并六个部门月度工作簿，与上月经营简报按同口径比对，逐项追查异常波动 | 数据底稿、差异原因、汇报摘要。所有数字可定位至单元格 |
| 费用核验 | 关联发票、退款记录和报销申请，识别重复申报、部分退款和缺票 | 可复算金额清单和疑点清单。金额不符时不自动入账 |
| 会议追踪 | 把连续三次会议纪要、变更邮件和上周台账按任务编号对齐 | 保留改期、撤销、负责人变更的原文依据，由责任人确认后再更新 |

以上四项是设计建议，本轮实际测试限于两套投标材料。

## 场景来源

- [WorkBuddy 官方 · 文件内容识别与处理](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Practice-Cases/Practice-One)
- [WorkBuddy 官方 · 数据分析并可视化](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Practice-Cases/Practice-Three)
- [WorkBuddy 官方 · 技能](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market)
- [腾讯云开发者社区 · 投标审查实践](https://developer.cloud.tencent.com/article/2728771)

以上为场景设计参考。未直接运行 WorkBuddy，所有本包数字均来自独立合成测试。
