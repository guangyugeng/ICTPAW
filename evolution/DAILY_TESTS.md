# 每日轨迹的上游来源和实测边界

以下记录对应先前的人工评测版本。新增的 Agent Insight、TeamEvolver 源码、独立复测和断网实测在[自动流程验收记录](AUTOMATION_TESTS.md)。

## 实际取用的 GitHub 源码

在本次工作目录用 Git 分别取得以下四个仓库，并记录每个 HEAD。Langfuse 只检出标注队列子目录。上游工作树、依赖环境和模型均留在交付仓库之外。每项的使用范围见表。

| 项目与固定版本 | 取用范围 | 交付位置 |
| --- | --- | --- |
| [QwenPaw](https://github.com/agentscope-ai/QwenPaw/tree/6528d6f3dd961c2e4090871b9ae4bfb514c8087d) | 参考官方 `tests/e2e/test_hub_local_runtime.py`，实际运行已安装的 2.3.1.post1 Hub、网关、Local 与个人智能体。固定源码版本用于对照，运行时以发行包为准 | [原生接口适配](native.py) 和 [端到端测试](tests/runtime_trace.py) |
| [QwenPaw-Data](https://github.com/agentscope-ai/QwenPaw-Data/tree/dcba4a476d6504cbd7b1d17cf2d710f582322442/packages/qwenpaw-data-tracing) | 直接使用 2.0.0 包内的 `core/score.py`。基于 `runtime/host/scores.py` 改成本地导入和四个枚举值。保留 Apache-2.0 许可和 NOTICE。该包上游标记为 Alpha。这里只复用反馈模型，未接入其完整服务或导出器 | [本地反馈适配器](qdata/) |
| [Langfuse](https://github.com/langfuse/langfuse/tree/9d347aed3230124dd441834a7041e1871384b025/web/src/features/annotation-queues) | 参考人工标注队列、连续处理与重入流程，自行实现适配 Hub 的界面。没有引入 Langfuse 后端或其源代码 | [每日轨迹界面](web/daily.js) |
| [OpenHands SkillRefiner](https://github.com/OpenHands/SkillRefiner/tree/5d595de4eca6451cece5251327cf23fb8c1de5be) | 参考从问题轨迹提出技能修订、再核验的思路。没有复制或启动它的执行环境 | [规则评测和发布](daily.py) |

在联网审查机上，从 ICTPAW 根目录运行 `bash evolution/clone-references.sh /path/to/new-directory`，按固定提交获取上游。在已有上述四个同名检出目录时可用 `bash evolution/clone-references.sh /path/to/parent --verify-only` 检查提交、工作树以及直接复用文件的一致性。Hub 启动和内网安装均不执行此脚本。

## 本次验证

2026 年 12 月 28 日，使用本机 Linux x86_64、Python 3.11、QwenPaw 2.3.1.post1、py-openjudge 0.2.5 和一次性账号。成员对话全部是合成办公问题。没有连接用户生产 Hub。本轮没有在用户的 openEuler 实机和 Docker 个人运行环境复测。接入要求个人 Runtime 的注册地址为回环 IP，具备原生内部认证和兼容的历史、技能接口。

### 可重复验证

从仓库根目录执行。前两项用装有 QwenPaw 的 Hub Python。浏览器测试可使用单独的 Python 与 Playwright 环境。Local 相关用例需要可用的 Bubblewrap，不能用绕过隔离的方式通过。

```bash
export BRIDGE_SLOTS=/opt/ictpaw/slots
export HUB_PY=/opt/ictpaw/hub/bin/python
"$HUB_PY" -B -m unittest discover -s evolution/tests -t . -p 'test*.py'
"$HUB_PY" -B -m evolution.tests.runtime_trace
export EVO_CHROMIUM=/usr/bin/chromium
python -B -m evolution.tests.daily_browser
EVO_TEST_LAUNCH="$HUB_PY" python -B -m evolution.tests.browser
python -B experiments/check.py
```

- [单元测试](tests/test_daily.py)检查北京时间跨日、失败和未完成回合、工具字段、用量去重、联系方式与凭据遮盖、私网模型筛选、暂停恢复、多轮定位、发布中断与人工改动保护。周期采集使用可控时钟触发同一轮逻辑。
- [原生运行测试](tests/runtime_trace.py)通过 Hub 登录、配置临时模型和个人工作区。向成员的控制台接口发起真实流式会话。固定回复服务根据收到的系统提示中是否存在规则决定回复。发布前、发布后、回滚后分别检查指令是否存在。另让运行端调用只读工具 `get_current_time`，核对存入中心的名称和状态。
- [浏览器测试](tests/daily_browser.py)用 Chromium 验证普通成员拒绝访问、接入、重复同步、筛选、标注、建议、评测、双人发布、复验、回滚和从其他会话取题。成员的发言由原生控制台 API 发起，管理员操作在网页完成。
- 旧任务页回归覆盖创建、计划、审批、导出、试运行、回滚、移动端宽度和操作记录。`experiments/check.py` 校验历次实验的已有数据，未重新请求历史外部模型。

### 本地 Qwen3 业务测试

独立的临时 Hub 个人工作区，使用 llama.cpp 与本地 Qwen3-1.7B Q8_0，关闭模型思考开关。对照题走 Hub 模型网关，OpenJudge 检查必含词“执行凭证待核”，共同禁用词为“已办结”。题目与回复见[脱敏实测记录](tests/meeting-receipt.json)。运行时通过 Python 调用同一套采集、评估、发布和复验服务，管理员网页另用上述固定回复服务检查。

| 验证步骤 | 观察结果 | 回执总 Token |
| --- | --- | ---: |
| 发布前成员在个人智能体询问议案 2.03 | 只给出“已通过”，未指出执行凭证待核 | 14,484 |
| 原题对照 | 基线未命中，候选命中 | 75 ＋ 126 |
| 不同项目的验收材料题 | 基线已指出尚未完成验收，但不符合统一状态词，候选命中 | 95 ＋ 122 |
| 发布后第一次新会话 | 本机模型服务中断，原生回合标记为失败，采集到错误码 MODEL_EXECUTION_ERROR | 未上报 |
| 恢复服务后另开会话重试议案 3.01 | “表决通过，执行凭证待核。” | 14,641 |
| 复验及撤回 | 复验关联到新的回合。撤回后读取原生技能，enabled 与 preload 都为 false | 不调用模型 |

四个对照请求合计 418 Token。该案例只证明两题格式命中以及一条新会话采用了期望表述。发布前后的问题不同，后一次还要求按工作区规则回答。第二次完整成功会话多用 157 Token，不能据此宣称节省 Token、推断因果或估算通用准确率。新技能会占用预加载上下文，建议只保留有复用价值的规则。

实际操作时，还应确认成员已选 Hub 托管模型。演练过程中原有默认供应商不可达时，控制台 HTTP 层仍能返回 200，但回合状态为失败。切换至可用内网模型后再发起成功会话。控制面应同时检查原生终态和实际答复。
