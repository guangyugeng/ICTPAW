# 自进化中心验证记录

本轮使用临时 Hub、独立账号、合成文本样本和本机小模型。测试环境为 x86_64。用户内网的真实模型、证书、生产数据库、内网 RPM 源和业务样本未参与。以下统计只描述实际运行的测试，发布前应使用目标环境复验。

## 组件与环境

| 组件 | 默认执行环境 | 兼容环境 |
| --- | --- | --- |
| Hub 控制面 | QwenPaw 2.3.1.post1 | 同版本加本仓库 R1 SOP |
| QwenPaw 动作 | 2.3.1.post1 | 2.3.1 |
| AgentScope SOP | 2.0.13 | 2.0.10 |
| OpenJudge | py-openjudge 0.2.5 | 0.2.4 |
| Etchplan | 0.1.1，Python 3.11 | 0.1.0，Python 3.12 |
| ARSI | [7726748](https://github.com/ARSI-LAB/ARSI/tree/772674874ca0dd1976f421563f2d2155f118719b) | [b6bf86e](https://github.com/ARSI-LAB/ARSI/tree/b6bf86e26a6f228ad0b32a5fba6b681fe6faaa6f) |
| 解释器 | openEuler Python 3.11.6，Node 24.24.0 | e1 单独使用 Python 3.12.16 |

安装测试从 openEuler 24.03 LTS SP3 官方用户空间启动。使用本地审核测试用轮子、uv 0.13.15、预构建 ARSI 和空的 uv 缓存执行 `deploy/install-offline.sh`。从外部制品准备到离线运行分两段验证。安装和服务运行都无需从 GitHub 或 PyPI 拉包。用户空间测试共享执行宿主的内核，单独的无网卡虚拟机用于验证 Linux 6.6。

## 已运行的用例

| 验证项 | 结果 |
| --- | --- |
| 离线安装 | 独立 Hub、4 个 Python 环境和 ARSI 均已登记并通过能力检查，安装器输出 QUALIFIED。 |
| 32 组交叉验证 | 5 个执行组件分别选两个版本，全部 32 组完成 ARSI 双轮选择、SOP、Batch、真实 OpenJudge 评分和 Etchplan 独立回放。每种 QwenPaw 版本另做原生技能构建。 |
| 独立升级 | 在真实 Hub HTTP 接口中验证候选组合、他人审批切换、排队后回滚默认组合。原任务按提交时的旧摘要执行。 |
| 权限和事务 | 匿名 401、普通用户 403、自审与过期审批 409，重复提交复用任务。并发审批仅一人成功，撤回后未启动的试运行被拦截。 |
| 进程恢复 | 试验子进程提交 Token 回执后强制退出。重启保留已知消耗，中断任务不自动重发，排队任务可继续。实际结束 SOP 工作进程后能重新握手。 |
| 取消 | 本次在启动适配器时发出取消，约 0.31 秒进入已取消，之后重试通过。该耗时不代表正在等待内网模型时的取消上限。 |
| 定时触发 | 临时数据库按真实 UTC+8 分钟边界触发一次，首次观察延迟 2 秒。未批准候选不生效。另测跨日、漏跑、并发触发、授权撤销及停用。 |
| 浏览器 | 本机无头 Chromium 通过真实 Hub 页面验证两名管理员、一名成员和匿名访问。覆盖提交、版本对比、计划启停、复核、下载、试运行、回滚、审计和 390 像素窄屏布局。 |
| R1 回归 | `tests/test_offline.py` 通过，网络审计阻断计数为零。另跑 `tests/process_restart.py`，动作 2 中断后恢复未重复执行动作 1。 |

## 本地模型算例

在回环地址运行 llama.cpp b13721，模型为 Qwen3-0.6B GGUF Q8_0，推理模式关闭，温度 0。使用 [Prompt 示例](examples/prompt.json) 的 5 条训练输入及 2 条留出输入。基线刻意将相同的复制指令重复四次，候选只保留一份。第二次改为调用模型产生候选。两次都返回原字符串，OpenJudge 严格得分均为 1。

| 路径 | 留出基线 | 留出候选 | 本次优化总量 | 预计回本 |
| --- | ---: | ---: | ---: | ---: |
| 规则生成 | 144 | 66 | 735 | 19 次 |
| 模型改写 | 144 | 66 | 910 | 24 次 |

留出用量降幅为 54.17%。模型生成候选额外消耗 175 Token。批准规则候选后输入 Apricot，实际试运行输出 Apricot，返回用量 35 Token。两项优化及这次试运行汇总为 1680 Token，其中输入 1607、输出 73。该算例只验证有冗余时的优化和核算逻辑，不能用于预测真实业务收益。

## 在已装好组件的临时环境复现

以下命令从仓库根目录运行，沿用部署环境的 BRIDGE_SLOTS 与解释器。真实模型和长稳用例会发起实际模型请求并消耗算力。示例任务及浏览器测试使用临时目录，退出时清理。

```bash
python -m unittest evolution.tests.test_store
python -m evolution.flow
python -m evolution.tests.integration
python -m evolution.tests.recovery
python -m evolution.tests.cancel
python -m evolution.tests.clock
EVO_TEST_ALTERNATE='{"paw":"q1","sop":"s1","judge":"j1","etch":"e1","arsi":"a2"}' python -m evolution.tests.integration
python -m evolution.tests.matrix
EVO_CHROMIUM=/path/to/chromium python -m evolution.tests.browser
python -m evolution.tests.local_model
python -m evolution.tests.endurance --seconds 9000 --matrix
python -m evolution.tests.load --groups 50
```

矩阵要求预置相应的历史版本。浏览器用例需要测试端 Playwright 与本地 Chromium。模型用例还需配置回环或批准的内网服务，结果受模型、版本和推理服务参数影响。未执行面向生产的高可用集群测试，也未操作真实成员工作区。
