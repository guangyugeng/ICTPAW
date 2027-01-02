# ICTPAW · QwenPaw Hub

**[全量帮助手册 · 2026.12.30](docs/complete/README.md)**　210 页，支持离线搜索和导出完整 PDF、HTML。下载本分支并解压后，打开 `docs/complete/index.html`。个人自进化从第 11 页开始，Python SOP 从第 20 页开始，内网部署从第 65 页开始。

**独立部署入口**　[官方 Hub 与扩展分离、夜间调度、版本切换和迁移](deploy/platform/README.md)。新部署保持官方 Hub 和 Runtime 原样，用户从 `/hub/platform` 进入。 下文中的 `install.py` 和 `python -m evolution` 仅供旧部署维护和回退。

**[共享 Piccolo 决策服务](ICTPAW-Piccolo/README.md)**　多个个人 Runtime 共用一份模型。可选安装 [Harness v2 插件](ICTPAW-Piccolo/HARNESS.md)，用于检索去重、失败恢复建议、答复复核和 SOP 匹配。独立部署，不启用分级决策或夜间派发。参见[双用户验证记录](ICTPAW-Piccolo/VERIFICATION-V2.md)。

[个人高耗流程自进化](deploy/platform/README.md#个人高耗流程自进化)　登录后打开 `/hub/evolution/personal`。选择本人累计至少 10,000 Token 的完整会话，本地生成 Skill、ReMe 记忆和 SOP 私有草稿。成员自行应用，用户或管理员另行发布共享版本。无需启用夜间派发。

[个人 Python SOP 与 OpenSandbox 离线部署](deploy/python/README.md)　进入 `/hub/sop/python`。已完成的万级 Token 对话可自动提取成功执行的 Python 代码，形成个人草稿。用原样例回放并审批，本人开启后，匹配的纯文本对话可直接取回计算结果。仅增加单脚本运行能力。

[PDF 文档中心与 MinerU 离线部署](deploy/mineru/README.md) · 独立部署的统一夜间派发默认关闭。个人 PDF 先加入队列，管理员启用派发后才会按窗口解析。通过结构校验后写入 ReMe，可从脱敏原文创建自进化评测。升级前请同时部署独立解析服务。

[统一优化操作手册与实测截图](docs/browser/README.md) · [管理员配置](evolution/AUTOMATION.md) · [本机模型恢复](deploy/LOCAL_RECOVERY.md)

成员对话结束后，已授权的个人智能体可按同步或定时计划生成优化任务。管理员在「优化任务」核对每轮证据，另一名管理员在「审批队列」复核，通过后回到原智能体的新会话验证效果。原有可回放资产与轨迹技能共用调度、用量统计和审批入口。

## 智能体自进化中心

更多筛选和办公场景见[每日轨迹操作手册](evolution/DAILY.md)。 在 Hub 首页用管理员账号打开「自进化中心 · 每日轨迹」。选定正在运行的个人工作区和智能体，处理成员真实的会话回合。用内网模型做两题对照，第二位管理员批准后在原工作区启用可回滚的文本技能。让成员另开会话复验，再从新回合继续改进。

已有 ICTPAW 安装、OpenJudge j2、Node 24.24.0 和可用 Hub Local 隔离环境时，可在源码根目录用 Hub 解释器启动独立演练。它会创建临时账号，并在真实个人 Runtime 写入一条合成会议决议会话。本机固定回复模型用于检查指令传递。按终端提示操作，退出后清理临时环境。

```bash
export BRIDGE_SLOTS=/opt/ictpaw/slots
/opt/ictpaw/hub/bin/python -m evolution.tests.runtime_trace --demo
```

[接入自己的 Hub](evolution/DAILY.md) · [上游源码、验证证据和限制](evolution/DAILY_TESTS.md)

管理员入口为 `/hub/evolution`。保留 QwenPaw Make Skill 与 Batch，接入独立版本的 AgentScope SOP、OpenJudge、Etchplan 和 ARSI。使用 `python -m evolution` 启动带组件的 Hub。管理端支持训练与留出验收、版本比较、失败分析、双人审批、受管试运行、回滚、Token 分析、组件切换与夜间计划。

- [功能和技术架构](evolution/README.md)
- [Docker 全组件离线部署手册（含 Hub、个人 Runtime、五个执行组件与 R1 SOP）](deploy/docker/README.md)
- [openEuler 24.03 LTS SP3 · RPM/dnf 离线安装](deploy/README.md)
- [接口与任务格式](evolution/API.md)
- [实际测试和限制](evolution/VERIFICATION.md)
- [新用户办公实训 · 三个完整案例及 15 份模板](experiments/workshop/README.md)
- [DeepSeek 办公实测与历次实验归档](experiments/README.md)

下文为可并存的 R1 SOP 工作流及其独立安装说明。新组件可直接挂接原版 Hub，只有保留 R1 的独立工作流页面时才需要安装旧补丁。

## R1 内网 SOP 工作流

适配 QwenPaw 2.3.1.post1、AgentScope 2.0.10、Linux x86_64 和 Python 3.12。上游基线为 [QwenPaw 1810938](https://github.com/agentscope-ai/QwenPaw/tree/1810938888e16c0362632ad46ef8753db2788974)。在单个互信团队的 Hub 内运行，每名用户拥有自己的流程和运行记录。发布审批与步骤验收由其他 Hub 管理员执行。

## 从一个例子开始

先使用测试账号和无敏感数据的样例。以下流程无需模型、业务凭据或外网。

1. 完成下文安装。使用 Hub 的普通成员账号登录，点击右下角「SOP 工作流」，也可直接打开同一站点的 `/hub/sop`。
2. 点「导入 Batch」，选择包内 `examples/release-check/scripts/release.batch.json`。提交审批时勾选第一步之后人工验收。
3. 用另一个管理员账号打开「审批与验收」，检查工具、参数、引用关系和验收位置，点「批准发布」。管理员同样不能审批自己提交的流程。
4. 切回成员账号，刷新流程库，发起运行。输入以下 JSON。

```json
{"released":["P-001","P-002","P-003"],"scheduled":["P-001"]}
```

5. 第一项核对完成后会显示「待验收」。管理员核对 P-002 和 P-003，点击「通过验收」。成员刷新后在「运行记录」点击「继续运行」，下载「未排产清单.txt」。预期包含 2 件零件，分别为 P-002 和 P-003。
6. 再次发起时勾选「仅执行第一步并保存检查点」，测试重启服务后单步继续。手动单步停在动作边界，如下一节点是验收，点一次「继续运行」会进入待验收状态。

## 已有 Hub 就地安装

增量包不含 QwenPaw 源码全集、第三方依赖、私有配置、数据库或镜像。安装器使用 Python 标准库，直接装入选定的虚拟环境并校验上游文件摘要，前端无需 Node 构建、CDN 或第三方脚本。请先备份 Hub 数据目录、环境及镜像并停服。以下命令从解压目录执行，替换为实际服务使用的解释器。

```bash
export PY=/opt/qwenpaw/venv/bin/python
"$PY" install.py --check
"$PY" install.py
"$PY" install.py --check
```

- Hub 控制进程和个人运行环境都需要补丁。共用同一 Python 环境时只安装一次。分开部署时，在两个环境分别运行安装器，随后重启 Hub 及个人运行环境。只装 Hub 可用手动导入，无法自动读取未升级的个人工作区。
- Docker 模式要在个人运行镜像内执行相同安装，沿用原镜像中的 Python、运行用户和启动命令。使用已预载的内网镜像，在 Hub 指定新标签并重建试点运行环境，保留数据卷。请先核实镜像版本、内网镜像策略和容器写权限。离线时禁止在线拉取。
- 安装器检查版本及文件摘要，拒绝覆盖不匹配的文件。现有环境若已对相同入口做过改动，应改用下方源码补丁进行审查与合并。
- 更新或重新安装 QwenPaw 会影响补丁。移除前先停服并用 `"$PY" install.py --rollback` 恢复备份。安装后有人工改动时会停止覆盖。回滚保留工作流数据库、工作区和已有技能，已同步到用户工作区的 Make Skill 参考说明不会自动回退。

## 源码维护方式

可选择在与基线一致的源码树中合入补丁。**与就地安装二选一。** 补丁包含前后端、工具注册、Make Skill 中英文参考说明和打包静态资源所需的 pyproject 配置。它不自动提交或推送。

```bash
git apply --check /path/to/QwenPaw-Hub-SOP.patch
git apply /path/to/QwenPaw-Hub-SOP.patch
```

沿用上游打包流程生成带控制台的发行包，在 Hub 和个人运行镜像中分别部署。源码回退可在没有后续冲突时先用 `git apply -R --check` 校验，再用 `git apply -R` 回退相同补丁。手动装入源码树的 `install.py --root .../src/qwenpaw` 仅适合本地源码试跑，构建 wheel 请用 Git 补丁。

## openEuler 离线准备

目标为 openEuler Linux 6.6、rpm/dnf。R1 历史报告记录的是 Debian 13 x86_64。新增组件的 openEuler 实测见上方报告。建议以目标机相同架构、Python 小版本、glibc 和系统库的制品构建机生成离线 wheel。ARM、其他 Python 版本或软件包源有差异时，需在对应平台从 `requirements.in` 重新解析和验证。前端浏览器运行在客户端，服务端的可选浏览器测试需要本地 Chromium。

1. 通过内网 dnf 仓库准备 Python 3.12、venv、pip、SQLite 及 JSON 函数、unzip、中文字体，以及 Hub 原有的运行隔离依赖。Local 后端需要可用的 Bubblewrap 等隔离支持，Docker 后端需要 Docker 服务、客户端权限及已导入的运行镜像。具体 RPM 名称以本单位仓库为准。
2. 在制品构建机上使用批准的软件源准备 wheel。已部署匹配版本时可跳过本节依赖安装。若存在源码包，请在构建机准备好编译器和构建依赖，先产出 wheel。

```bash
python3.12 -m pip wheel -r requirements-linux-py312.txt -w /srv/qwenpaw-wheels
(cd /srv/qwenpaw-wheels && sha256sum ./*.whl > SHA256SUMS)
```

3. 把增量包与审核后的 wheel 目录分别转入内网。以下示例为全新目录，避免覆盖既有环境。确认清单来自可信制品源。

```bash
(cd /srv/qwenpaw-wheels && sha256sum -c SHA256SUMS)
python3.12 -m venv /opt/qwenpaw/venv
export PATH=/opt/qwenpaw/venv/bin:$PATH
export PIP_NO_INDEX=1 PIP_DISABLE_PIP_VERSION_CHECK=1
python -m pip install --no-index --find-links=/srv/qwenpaw-wheels -r requirements-linux-py312.txt
python -m pip check
python install.py --check
python install.py
export QWENPAW_TELEMETRY_DISABLED=true
export QWENPAW_SOP_SCAN_SECONDS=60
export QWENPAW_HUB_DIR=/srv/qwenpaw/hub
qwenpaw hub --init-admin reviewer
qwenpaw hub --host 127.0.0.1 --port 8088
```

仅空数据目录首次启动时初始化管理员，已有服务保留原来的环境变量、数据目录和账号。将必要环境变量写入服务及容器配置，确保 Hub 服务用户能读写数据盘。首次登录管理员创建成员账号。默认本机入口为 [工作流](http://127.0.0.1:8088/hub/sop)。远程访问沿用单位现有 Hub HTTPS 反向代理和身份验证，转发站点根路径、`/hub/sop`、`/hub/sop/*` 和 `/api/hub/sop*`，不要将个人运行端口直接对外暴露。

4. 将生成技能所需模型配置到内网，关闭外部供应商、公开工具市场、联网检索和不需要的自动更新。由网络策略限制出站流量，仅保留授权内网地址和回环通信。补丁不更改整个平台的出口策略。请在实际网络中完成断外网冷启动、重启、程序回放和出口日志核查。

## 从真实会话自动沉淀

1. 在个人工作区通过 `/skills` 确认启用 Make Skill。升级前已复制过内置技能时，请先在技能池更新 Make Skill 并同步到工作区，检查已定制内容。补丁为内建中英文 Batch 参考手册追加 Hub SOP 兼容说明。
2. 在一次已验证的业务对话中，用内网模型运行以下命令。先检查生成的计划，确认选择 Batch 并完成 Make Skill 自身的发布步骤。

```text
/make-skill 将本次排产核对保存为 Hub SOP 工作流。开启 Batch，输入 released 和 scheduled 两个字符串数组，依次用 sop_reconcile、sop_report、write_file 生成未排产清单.txt，不保存样本值或业务凭据。
```

3. Hub 周期读取正在运行的默认个人环境，默认 60 秒，最短 15 秒。页面刷新查看新草稿，也可点「同步技能」。扫描只读已配置工作区的已启用技能，入口为 `skills/<名称>/scripts/*.batch.json`。每个入口生成一个独立流程，多个文件不会自动推断执行顺序。不会读取全部聊天、执行其他脚本或跨会话挖掘规律。脚本发布与 SOP 批准分开。
4. 工作区、技能、文件与 Hub 用户标识共同划分版本。脚本内容和 SKILL.md 摘要变化都会使旧版本归档，重新送审。重复扫描不重复创建。停用或删除后，下一次成功同步会归档。运行环境不可用时，来源为工作区的执行或恢复会停止并提示同步失败。手动导入是独立副本，同名更新后也要重新审批。
5. 批准只适用于 Hub SOP 工作流。普通个人聊天、原有 Skill 或 Batch 仍受 QwenPaw 自身的工具策略约束。本模块没有为其他入口设置统一审批拦截。

## 可执行范围与恢复语义

| 支持动作 | 参数 | 结果 |
|---|---|---|
| sop_reconcile | released、scheduled 字符串数组 | missing、count，按零件号去重 |
| sop_report | missing 字符串数组 | text |
| sop_filter | rows 对象数组、field、equals | rows，精确相等筛选 |
| read_file | file_path | text，只读本次运行的文本附件 |
| write_file | file_path、content | 生成本次运行可下载的附件 |

- 普通 QwenPaw 对话注册三个纯数据工具。Hub 用受限的批处理工具接口执行上述五项动作。Hub 中的文件名称仅用于索引运行附件，不访问主机目录。原生聊天工具仍有自己的文件语义。
- 仅接受有序的 1 至 50 个动作。动作键为 tool_name、arguments，允许 `${args.name}` 和 `${steps.0.text}` 等引用。脚本、嵌套 Batch、循环跳转、未注册的 MCP 和外部写操作均拒绝。单个 Batch 与单次运行输入各限 64 KiB，累计步骤结果 512 KiB，每轮扫描最多 100 个入口、2 MiB 原文件。首次试点宜用小批量数据。
- 每项动作由原生 SOPStepBase 实例承载，SOPEngine 推进，Batch 每次执行一个动作。跨步骤数据使用已保存的结果和 QwenPaw 原生引用解析。每个动作和人工验收点都保存 SOPRunState、结果、运行修订号及审计事件。管理员可驳回、撤销或验收，创建人可以取消、单步或继续。终态及已撤销的审批不可复用。
- 进程中断后，在「运行记录」从最后一次已提交的检查点继续。未提交的当前动作可能重做，已经落盘的步骤会跳过。版本修订号校验与同进程运行互斥避免重复推进。单 Hub、单控制进程、本地 SQLite 为本版部署范围。未实现外部系统写入的恰好一次执行。
- 数据文件为 `$QWENPAW_HUB_DIR/sop/workflows.sqlite3`。若未设 Hub 根目录，默认在 QwenPaw 工作目录的 hub 子目录。数据库包含执行参数、附件、版本和验收信息。请限制访问并使用受保护的数据盘，停服后连同 Hub 身份库一起备份。普通成员只看本人记录，管理员可查看本 Hub 全员数据。独立保密域使用独立 Hub。列表返回最近 250 条版本、250 条运行及 120 条审计事件。请勿在流程定义内写入机密。
- 本地数据动作无模型调用。对话生成技能及可选的技能评测可能产生内网模型费用。示例使用输入清单，没有连接 PDM、ERP。

## 验收与故障处理

安装后从本包根目录逐个运行下列程序，使用临时数据，不接触生产账号。详情见 TESTS.md。

```bash
python tests/test_offline.py
python tests/make_skill.py
python tests/process_restart.py
python tests/hub_cli.py
SOP_CHROMIUM=/usr/bin/chromium python tests/browser.py
```

- 401 时检查 Hub 登录态，403 时确认审批者具有管理员身份且不是创建者。
- 409 时刷新并检查版本、发布状态及运行修订号，避免重复提交。
- 同步出现 502 或 503 时检查个人运行环境、镜像和内部凭据。确认安装补丁的个人服务可以读取启用技能，访问受 Hub 内部令牌保护。不要把令牌复制到前端。
- 不支持的动作会显示在同步提示中，先把可重复、本地且无外部副作用的部分拆为独立 Batch。不要用执行脚本绕过限制。

