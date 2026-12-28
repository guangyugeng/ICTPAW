# 自进化中心验证记录

管理员处理原生运行轨迹的新增验证见[自动优化与复测](AUTOMATION_TESTS.md)。

2026 年 12 月 28 日新增的[每日轨迹验证](DAILY_TESTS.md)单独记录，以下为原优化任务链的测试。

本轮使用临时 Hub、独立账号、合成文本样本和本机小模型。测试环境为 x86_64。用户内网的真实模型、证书、生产数据库、内网 RPM 源和业务样本未参与。以下统计只描述实际运行的测试，发布前应使用目标环境复验。

**结论**　该组合已在离线 x86_64 验证环境中跑通。32 组版本组合均通过。两组连续运行共完成 159 轮，106 项确定性改进走完审批、试运行与回滚，53 次故意制造的回退全部拦截。中文分流的最后一组候选仍有 1 条验收失败，本轮没有把它发布为业务技能。

## 组件与环境

| 组件 | 默认执行环境 | 兼容环境 |
| --- | --- | --- |
| Hub 控制面 | QwenPaw 2.3.1.post1 | 原版 2.3.1、2.3.1.post1 加本仓库 R1 SOP |
| QwenPaw 动作 | 2.3.1.post1 | 2.3.1 |
| AgentScope SOP | 2.0.13 | 2.0.10 |
| OpenJudge | py-openjudge 0.2.5 | 0.2.4 |
| Etchplan | 0.1.1，Python 3.11 | 0.1.0，Python 3.12 |
| ARSI | [7726748](https://github.com/ARSI-LAB/ARSI/tree/772674874ca0dd1976f421563f2d2155f118719b) | [b6bf86e](https://github.com/ARSI-LAB/ARSI/tree/b6bf86e26a6f228ad0b32a5fba6b681fe6faaa6f) |
| 解释器 | openEuler Python 3.11.6，Node 24.24.0 | e1 单独使用 Python 3.12.16 |

测试日期为 2026 年 12 月 26 日。安装测试从 openEuler 24.03 LTS SP3 官方用户空间启动。使用本地审核测试用轮子、uv 0.13.15、预构建 ARSI 和空的 uv 缓存执行 `deploy/install-offline.sh`。从外部制品准备到离线运行分两段验证。安装和服务运行都无需从 GitHub 或 PyPI 拉包。用户空间测试共享宿主的 Linux 6.18.64 内核。另用无网卡虚拟机验证 Linux 6.6。

## 断网虚拟机

使用 QEMU TCG、2 个虚拟 CPU、1984 MiB 内存、只带回环接口的 openEuler 24.03 LTS SP3。启动的内核为 `6.6.0-132.0.0.111.oe2403sp3.x86_64`。启动用 RPM 已校验签名，文件 SHA-256 为 `e1c1cc5e5e51d3de9019637af3c6ff50783efd8e407dca6db541097d7e68e787`。离线虚拟机使用预先安装好的组件，不含模型。TCG 模拟较慢，测试时放宽了进程启动和 Make Skill 超时。

首次启动验证了真实组件、Make Skill 隔离构建、2 条 Etchplan 回放和临时 Hub。通过 FastAPI TestClient 观测到未登录请求 401、提交任务 202、自审 409、他人批准 200。批准后试运行成功，客体退出码为 0。此轮检查使用开发阶段的组件自检，Hub 内的优化任务执行完整 ARSI 过程。浏览器与模型另在同版用户空间测试。

第二次从干净的临时 Hub 运行仓库内的 `evolution.tests.acceptance`，12 项单元测试和完整 Hub 集成测试通过，客体退出码为 0。覆盖权限、完整的 ARSI 双轮优化、切换默认版本、锁定已排队任务、构建并导出 Skill、Etchplan 复核、撤回后阻断执行、定时入队去重、取消和重试。客体内记录的两组检查分别用时 30.215 秒和 2771.244 秒。模拟器耗时不能用于估算物理机性能。

第三次启动不复用已安装的 Hub、槽位或 uv 缓存。使用 2380 MiB 客体内存、相同内核、无网卡、从 GitHub 实际克隆的 `8d309c0` 源码、预置的轮子、Node 和 ARSI 构建。直接执行 `deploy/install-offline.sh`。Hub、QwenPaw、AgentScope、OpenJudge、Etchplan 各自通过 uv 检查的发行包数为 187、187、94、84、14。安装器完成组件自检并输出 `QUALIFIED`，随后 14 项单元测试全部通过。测试没有运行完整发行版的 systemd、SELinux 策略或用户网络。

## 已运行的用例

| 验证项 | 结果 |
| --- | --- |
| 离线安装 | 独立 Hub、4 个 Python 环境和 ARSI 均已登记并通过能力检查，安装器输出 QUALIFIED。 |
| 32 组交叉验证 | 5 个执行组件分别选两个版本，全部 32 组完成 ARSI 双轮选择、SOP、Batch、真实 OpenJudge 评分和 Etchplan 独立回放。每种 QwenPaw 版本另做原生技能构建。 |
| 独立升级 | 从外部目录加载 OpenJudge 0.2.5 版本清单，使用空缓存和本地 wheel 安装到新 ID。重复封存和修改适配器均被拦截。浏览器只切换 OpenJudge，从 0.2.5 切换到 0.2.4 并撤回。在真实 Hub HTTP 接口中验证候选组合、他人审批切换、排队后回滚默认组合。原任务按提交时的旧摘要执行。 |
| 权限和事务 | 匿名 401、普通用户 403、自审与过期审批 409，重复提交复用任务。并发审批仅一人成功，撤回后未启动的试运行被拦截。 |
| 进程恢复 | 试验子进程提交 Token 回执后强制退出。重启保留已知消耗，中断任务不自动重发，排队任务可继续。实际结束 SOP 工作进程后能重新握手。 |
| 取消 | 本次在启动适配器时发出取消，约 0.31 秒进入已取消，之后重试通过。该耗时不代表正在等待内网模型时的取消上限。 |
| 定时触发 | 临时数据库按真实 UTC+8 分钟边界触发一次，分别观察到 2 秒、3 秒和 0 秒延迟。未批准候选不生效。另测跨日、漏跑、并发触发、授权撤销及停用。 |
| 浏览器 | 本机无头 Chromium 通过真实 Hub 页面验证两名管理员、一名成员和匿名访问。覆盖提交、版本对比、计划启停、复核、下载、试运行、回滚、审计和 390 像素窄屏布局。 |
| R1 回归 | `tests/test_offline.py` 通过，网络审计阻断计数为零。另跑 `tests/process_restart.py`，动作 2 中断后恢复未重复执行动作 1。 |
| 并发与去重 | 8 个线程向同一调度器提交 50 批请求，合计 2400 次提交，实际执行 600 个唯一任务。所有输出和 Etchplan 复核均通过，耗时 167.38 秒。每批结束控制进程持有 13 个文件描述符。此项直接调用服务层，不是 HTTP 吞吐测试。 |
| 发布与权限 | 从 GitHub 全新克隆功能基线 `01de23f`，以非 root 账户在只读代码和版本目录下验证 83 个文件校验值、12 项事务测试以及 Hub 集成。另测 2 项样例与留出集检查。 |
| 模型接入 | 以非 root 账户用浏览器导入 Prompt、模型改写、审批和核算。另用临时证书和密钥在回环地址连接真实 HTTPS 模型。缺少受信证书时连接失败，缺少密钥时返回 401，恢复两者后模型用量与 HTTP 相同。 |

扩展验收又分别使用默认组合和另一组兼容版本运行一次。第二次使用从 GitHub 重新克隆的 [8d309c0](https://github.com/guangyugeng/ICTPAW/commit/8d309c0da5caea103d70f0fb17018bb7179063fa)，以非 root 账户校验 90 个文件，使用 `q1,s1,j1,e1,a2`。两次均通过事务、Hub、恢复、取消和真实调度检查。Hub 宿主版本均为 2.3.1.post1。

## 连续运行

每轮用临时数据库、冷启动的执行器和实际 Qwen3 模型。轮换 QwenPaw、AgentScope、OpenJudge 和 Etchplan 的 16 种组合，每组测试固定一个 ARSI 提交。每轮分别测试一个确定性 SOP 或 Skill，以及一个有意带有重复指令的模型复制任务。表中的通过数专指第一类任务完成了受控审批、试运行和回滚。拦截数是刻意引入留出集回退的任务数。模型候选只进入待审，未自动发布。

| 运行批次 | 秒 | 轮次 | 通过 | 拦截 | 模型待审 | 模型实耗 Token | 单轮中位数 / 最慢秒数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 开发快照 · a1 | 9034.07 | 117 | 78 | 39 | 117 | 105,378 | 53.54 / 403.13 |
| 仓库版本 · a2 | 4739.48 | 42 | 28 | 14 | 42 | 37,653 | 68.92 / 402.97 |

第一组于开发中启动，覆盖当时已加载的实现，后续增加的整份 Batch 验证和试运行复核由发布版另验。第二组从只读的 GitHub 克隆 `8d309c0` 启动。二者有重叠，不能把各自耗时相加当成总工时。两组运行中注入的回退均被拦截，没有通过降低验收线换取通过率。第一组在第三次虚拟机安装开始前完成的 105 轮中位耗时为 53.28 秒，余下 12 轮中位耗时约 245 秒。当时两组 CPU 推理和 TCG 虚拟机同时运行。这些数字反映当前测试环境的资源竞争，不是生产服务响应时间。

[机器可读记录](validation.json) 汇总了版本组合、验收、并发、浏览器、模型算例和两组连续运行结果。记录只包含合成测试数据的统计，详细测试步骤见同目录测试源码。

## 本地模型算例

在回环地址运行 llama.cpp b13721，模型为 Qwen3-0.6B GGUF Q8_0，推理模式关闭，温度 0。使用 [Prompt 示例](examples/prompt.json) 的 5 条训练输入及 2 条留出输入。基线刻意将相同的复制指令重复四次，候选只保留一份。第二次改为调用模型产生候选。两次都返回原字符串，OpenJudge 严格得分均为 1。

| 路径 | 留出基线 | 留出候选 | 本次优化总量 | 预计回本 |
| --- | ---: | ---: | ---: | ---: |
| 规则生成 | 144 | 66 | 735 | 19 次 |
| 模型改写 | 144 | 66 | 910 | 24 次 |

留出用量降幅为 54.17%。模型生成候选额外消耗 175 Token。批准规则候选后输入 Apricot，实际试运行输出 Apricot，返回用量 35 Token。两项优化及这次试运行汇总为 1680 Token，其中输入 1607、输出 73。该算例只验证有冗余时的优化和核算逻辑，不能用于预测真实业务收益。

## 中文工单分流

同一 Qwen3-0.6B 以严格匹配区分设备、账号、网络。每次都把前轮已查看的留出数据转入训练集，并编写全新的验收输入。以下 4 个任务独立运行，验收线固定为全部正确。每行只比较同一次测试所用的基线与候选。基线 Prompt 一直相同。除第一轮允许模型改写外，其他轮使用人工编写的候选，由 ARSI 组织测量和选择。

| 输入 | 训练条数 | 留出基线 | 留出候选 | 本次总 Token | 处理 |
| --- | ---: | ---: | ---: | ---: | --- |
| [首次](examples/triage.json) | 6 | 5/6 | 5/6 | 3835 | 模型给出“网络组”，预期“网络”。虽然节省 36 Token，仍未通过。 |
| [限定标签](examples/triage-v2.json) | 12 | 7/9 | 未入选 | 3816 | 训练集基线为 11/12，缩短提示词后只有 10/12。 |
| [比较四条候选](examples/triage-v3.json) | 21 | 8/9 | 未入选 | 11291 | 所有候选训练得分都低于基线的 18/21。 |
| [明确输出格式](examples/triage-v4.json) | 30 | 9/12 | 11/12 | 18414 | 留出用量从 1634 降到 1596 Token，仍有一条未通过。 |

四个任务均停留在 `blocked`。训练阶段未选出更好版本时只测量留出基线，未入选的候选不接触留出样本。带模型步骤的 SOP 由中心执行，不生成确定性的 Etchplan 计划。这里的用量差异没有计作已上线节省。该结果验证了阻断逻辑，也表明当前小模型达不到这组工单的发布标准。

## 在已装好组件的临时环境复现

以下命令从仓库根目录运行，沿用部署环境的 BRIDGE_SLOTS 与解释器。真实模型和长稳用例会发起实际模型请求并消耗算力。示例任务及浏览器测试使用临时目录，退出时清理。

```bash
python -m evolution.tests.acceptance --extended
python -m unittest evolution.tests.test_store evolution.tests.test_examples
python -m evolution.flow
python -m evolution.tests.integration
python -m evolution.tests.recovery
python -m evolution.tests.cancel
python -m evolution.tests.clock
EVO_TEST_ALTERNATE='{"paw":"q1","sop":"s1","judge":"j1","etch":"e1","arsi":"a2"}' python -m evolution.tests.integration
python -m evolution.tests.matrix
EVO_CHROMIUM=/path/to/chromium python -m evolution.tests.browser
EVO_TEST_UPGRADE_UI=1 EVO_CHROMIUM=/path/to/chromium python -m evolution.tests.browser
EVO_TEST_MODEL_UI=1 EVO_CHROMIUM=/path/to/chromium python -m evolution.tests.browser
python -m evolution.tests.local_model
python -m evolution.tests.evaluate --model evolution/examples/{triage,triage-v2,triage-v3,triage-v4}.json
python -m evolution.tests.endurance --seconds 9000 --matrix
EVO_SLOTS=q2,s2,j2,e2,a2 python -m evolution.tests.endurance --seconds 4700 --matrix
python -m evolution.tests.load --groups 50
```

验收命令默认使用临时 Hub，扩展模式会再测恢复、取消和定时触发。矩阵和浏览器升级测试要求预置相应的历史版本。浏览器用例需要测试端 Playwright 与本地 Chromium。模型用例还需配置回环或批准的内网服务，结果受模型、版本和推理服务参数影响。未执行面向生产的高可用集群测试，也未操作真实成员工作区。
