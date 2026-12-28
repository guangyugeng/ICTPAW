# QwenPaw Hub 办公自进化实测

2026 年 12 月 27 日，公开资料回放，独立临时 Hub。输入、结论和后续建议均用于软件验证，不代表相关机构的内部业务台账或合规意见。没有接入用户生产库，也没有调用外部模型。

## 从哪里开始

先用浏览器打开 QwenPaw-Field-Review.html。全部结果已在本地内嵌。查看原文需要访问公开链接，内网可使用已预置的原件。

1. 在需求台账搜索 SWE-053，核对第 32 页、矩阵第 70 页和培训资料第 156 页。SWE-086 从旧矩阵的 5.2.1 移到 5.2，SWE-150 的章节为 2.2.7，容易被换行后的文件编号 7150.2 干扰。与第 2 章不适用矩阵区分开。SWE-110 见于培训材料第 161 页，未凭培训材料将其补入本轮 D 版要求。
2. 章程换版搜索“第一百三十四条”。第 83 项是新增，第 94 项是删除。对照原表第 45、48–49 页。切换配套制度，选择“更名并废止旧版”核对两项旧称。修订结果由同一份公告的原对照表归并，未用模型推断未列条文的效力。
3. 决议跟踪搜索 2.03。核对股东会通知、境内决议和英文公告，查看复算的赞成率。通知落款 2025 年 11 月 12 日，境内披露日期为 11 月 13 日。7 项包含公司章程与 6 个逐项表决的子议案。执行凭证未提供，不代填责任人，不把表决通过当作执行完成。
4. 登记复核人、期限、状态和凭证。台账与公开文件只读，个人意见保存在当前浏览器本地存储中，不适合作为正式审计系统。浏览器可能限制本地文件存储，关闭前请导出 JSON。页面不会发送通知或创建实际计划。
5. 自进化实验可展开每个版本的训练和留出评分，含未通过原因、样本序号和回执。原件索引含网址和 SHA-256。中文导航名、影响提示与建议由报告编制时另行整理，未参与模型评分。

## 业务结果与适用范围

- 8 份 PDF 共 533 页，另有 1 个 NASA 存档网页。按指定文件版本提取，不声称覆盖全部历史文件。正文 130 个带 SWE 编号的条目中，100 个与附录 C 的编号及章节一致，30 个属第 2 章。两版矩阵 97 个共同编号有 5 个章节变动。旧条款与新条款的文字仍须另行比对。
- 修订表 221 个片段中有 65 个跨页续行，归入 57 个跨页条目，汇总 156 项。原表明确新增 22 项、删除 15 项，另外 119 项归类为修订。23 项配套制度均与董事会清单核对，17 项经董事会通过生效，6 项需股东会批准。
- 7 项会议表决逐一核对同意、反对、弃权及总量，检查加总和比例。文件解析使用本地 Poppler、PyMuPDF 和针对版式的 Python 规则。中心接收短文本或结构化对象。程序固定了文档结构、比较条件及预期数量，更换来源需要重新标注和验收。没有通用 OCR、自动学习任意新文档或直接处理任意 PDF 的结论。

## 中心与验证

| 能力 | 实测方式 | 证据 |
|---|---|---|
| QwenPaw Make Skill / Batch | 真实构建、验证技能并导出。全部 316 个结构化对象逐条运行三个主技能 | out/assets、out/batch-verification.json |
| AgentScope SOP | 每步通过 SOPEngine 的检查点推进，验证执行回执 | out/jobs 中的评分和轨迹摘要 |
| OpenJudge | 严格匹配分类标签或结构化输出，与复原 JSON 比较 | out/jobs、out/batch-verification.json |
| Etchplan | 确定性成功轨迹挖掘、留出回放、试用验证 | out/assets 中的计划与 out/live |
| ARSI | 基线、候选、测量、选择和留出验证。使用规则与本地模型提案 | out/jobs 的 candidates、selected、result |
| 模型与计量 | 本地 Qwen3-1.7B Q8_0，关闭思考，温度为 0 | out/costs、out/summary.json |
| 发布管理 | 测试账号分权、驳回、重试、导出、试用及撤回 | log、out/live |
| 管理页与可靠性 | Playwright 浏览器、匿名与成员权限、组件切换回退、定时器、重启和取消 | log/acceptance.json、log/domain-ui.log、log/ui.log |

19 个任务包含 6 个主流程、9 个含推理的实验和 4 个负例或复核任务。9 个通过的版本均在临时库批准、试用、撤回。提交人和复核人为程序操控的不同测试账号。35 次试用中，34 次确定性试用核对了已有计划，另一次是模型推理。Etchplan 对模型步骤不编译。各任务使用的业务源存在重叠，不能将记录数加总成独立业务样本数。

三个 SOP 都处理带来源或时间的行去重与排序，三个主技能使用相同的 JSON 封装步骤，按业务独立保存。测试过程中有意添加重叠检索结果和重复输入。没有把手工编排的规则描述成从原文自动学出的全部流程。实验按训练结果选优，要求留出严格匹配率达到 100%，并保留既有正确项。用于评分的标签有人工指定值及按结构生成的精确期望值。严格匹配衡量指定任务，不代表语义全面正确。

模型任务在 153 份回执上共计 15,353 Token，输入 14,777、输出 576，含 853 个提案 Token 和 76 个试用 Token。另有一次制度改写在 90 秒超时，未返回完整用量，实耗无法从中心获知。单独的服务连通性探测不计入中心。10 余条样本不足以估计整个业务收益。会议短版仅测同一议案的三个阶段，380 降到 230 Token。无示例的编号归并在五条对照上从 360 降到 0 Token，均为 5/5。受管规则使用前必须保证输入的多行都为同一编号，外部检查在 src/control.py。该条件未封装为外部 Hub 任意调用的授权控制。不得用规则直接处置混合编号。

需求初版在留出集错分 SWE-058。把失败项加入后续训练并更换六条验证数据，新候选仅 4/6。制度改写超时后，限制候选重跑，再轮换条款复测。短版训练正确数仅为 2/5 和 4/5，均未获留出测试。票决极短版在训练中将两条待审误判为通过。修订后换用此前未评分的 2.06 议案才通过。短句和重复编号由文件实体或字段重组，非原始长文端到端盲测。本轮未调用 DeepSeek，也不能据此估算其价格或效果。

## 离线校验

在解压后的目录中用 Python 3.11 或 3.12 运行以下命令，无需安装依赖。不要使用 Python 的 -O 模式。程序检查文件摘要、台账约束、316 条记录散列、计量、门槛和回放。它不会重新推理。

```bash
python3 src/verify.py
```

## 从原件复现

保留交付包，在工作副本执行。原件、模型、Python 依赖、Hub 源码和系统二进制均不包含在压缩包内。公网准备机运行首条命令，之后可将 input 目录拷贝进内网。已有原件可跳过下载。下载程序只处理清单中的公开链接，原件变化时拒绝混用。正文用 Python 3.12、PyMuPDF 1.26.6、Poppler 25.03.0。历史网页按完整字节核验，若存档页面变化需保留此前已核对的版本。

```bash
python3 src/sources.py --download
python3 src/sources.py
python3 src/read_sources.py
python3 src/revisions.py
python3 src/enrich.py
python3 src/report.py
```

本轮已按此顺序在独立工作目录复现。read_sources.py 生成仅供本地重放的 work.json，含来源摘录，请留在工作目录。rollout 和推理的每次任务 ID 与计量可能变化，重新跑中心后不能用旧运行的固定摘要判断新结果。重新生成报告时，先保留原版作为对照。

## 重跑中心

在已装好 [ICTPAW 28f1cc6](https://github.com/guangyugeng/ICTPAW/tree/28f1cc61c6a6a74583b8785a02a15df67111a01d) 的独立临时测试环境中运行。原次环境是 Debian 13 x86_64、Python 3.11.18、QwenPaw 2.3.1.post1、AgentScope 2.0.13、OpenJudge 0.2.5、Etchplan 0.1.1、ARSI 772674874ca0dd1976f421563f2d2155f118719b，版本槽为 q2、s2、j2、e2、a1。另验证 OpenJudge 0.2.4 切换与恢复。运行记录不替代 openEuler 实机验收。

使 ICTPAW_ROOT、HUB_PY、BRIDGE_SLOTS 分别指向仓库、Hub 解释器和已验证的版本目录。设置 PYTHONPATH 包含仓库根目录。重放前须完成原件解析。源程序仅创建临时中心，使用本地进程与本地模型。原生技能限定于此中心注册的工具。重新运行在工作副本中更新 out 下相应文件。

```bash
export PYTHONPATH="$ICTPAW_ROOT"
export QWENPAW_TELEMETRY_DISABLED=true
"$HUB_PY" -B src/skills.py
"$HUB_PY" -B src/all_rows.py
```

模型实验使用 [Qwen3-1.7B Q8_0](https://huggingface.co/Qwen/Qwen3-1.7B-GGUF) 和 llama.cpp b13731，在已准备的本地机器上启动两个终端。本轮模型摘要见 log/weight.txt。每次实验都接收真实模型回执。若更换模型，需要重新建基线和得分。

```bash
llama-server --host 127.0.0.1 --port 18876 -m Qwen.gguf -a qwen3-1.7b -ngl 0 -t 4 -c 4096 -np 1 --reasoning off --no-webui
```

```bash
export EVO_MODEL_BASE=http://127.0.0.1:18876/v1
export EVO_MODEL=qwen3-1.7b EVO_MODEL_REVISION=Q8_0-b13731-no-thinking
for run in prompts repair bounded short replace_model control
do
  "$HUB_PY" -B "src/$run.py" || exit 1
done
python3 src/report.py
```

浏览器检查需要 Python Playwright 和现成 Chromium，设置 EVO_CHROMIUM 指向可执行文件。先后执行 python3 src/check.py 和 EVO_TEST_LAUNCH="$HUB_PY" python3 src/ui_test.py。后者按上述固定提交中的浏览器回归程序替换模板与预期值，运行临时实例。中心全套扩展验收可在仓库根目录运行 "$HUB_PY" -B -m evolution.tests.acceptance --extended。不会部署生产服务。
