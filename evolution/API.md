# 管理接口与数据格式

浏览器和服务端同源。除静态页面外，接口均以 `/api/hub/evolution` 为前缀，要求有效的 Hub 管理员 `Authorization: Bearer <token>`。不在 URL 里传身份令牌。POST 使用带 Content-Length 的 JSON 对象，限制 200000 字节。任务规范编码后不超过 180000 字节。排队接口返回 HTTP 202 与 `{"id":"…"}`，按 ID 查询结果。

| 方法 | 路径 | 参数与结果 |
| --- | --- | --- |
| GET | `/me` | 当前管理员 ID 和用户名 |
| GET | `/overview?state=review&offset=0` | 可选状态及偏移，单页 50 条。还返回状态数、现行版本、计划、最近 100 条审计和发布历史 |
| GET | `/components` | 可用槽位、默认组合、工具名、后台状态和模型标识 |
| POST | `/qualify` | `request_id` 和 `slots`，五项必须齐备，验证通过后仍需审批 |
| GET | `/costs` | 近 30 天报告用量，最近 100 个已批准优化版本的留出测量和试运行统计 |
| POST | `/batch` | 受管 Batch JSON，校验后返回基线声明，不执行 |
| POST | `/jobs` | `request_id` 和 `task`，样例见下文 |
| GET | `/jobs/{id}` | 状态、参数、版本摘要、模型标识、生成记录、评测、回放、用量和判定 |
| POST | `/jobs/{id}/cancel` | 空对象，排队立即取消，运行中在安全边界停止 |
| POST | `/jobs/{id}/retry` | 新 `request_id`。受管资产失败、取消、中断、未通过和被驳回均可重试，创建独立任务并保留原配置 |
| POST | `/jobs/{id}/review` | `{"accept":true,"note":"核对留出样本和组件版本"}`。其他管理员批准或驳回 |
| POST | `/jobs/{id}/schedule` | `{"hour":2,"minute":30,"enabled":true}`。每个来源一个每日计划，关闭传 false |
| GET | `/jobs/{id}/export` | 已批准的优化版本导出 ZIP。含资产声明、可选 Skill 和 Etchplan 草案，不包含训练集、模型原始密钥或用户工作区 |
| POST | `/assets/{name}/execute` | `request_id` 和字符串 `input`，固定当前生效指针及其依赖 |
| POST | `/assets/{name}/rollback` | `{"generation":1,"note":"恢复上次批准状态"}`。代次从 overview 获取。组件组合使用 `@components` |

请求标识可使用 12 至 80 位大小写字母、数字、下划线或连字符。网络重发沿用原标识，相同请求返回原任务，不会再次执行。同一标识用于不同输入会冲突。明示重试需使用新标识。

## 每日轨迹

共用上文管理员认证、同源、POST 大小限制及 `/api/hub/evolution` 前缀。浏览器使用 [每日轨迹操作手册](DAILY.md) 的流程。下表中 `{id}` 是回合 ID，`{rev}` 是改进版本 ID。模型对象直接采用列表响应的 `models[]`，不接受浏览器传入端点或密钥。成功返回 200。过期版本或状态冲突返回 409，权限不足返回 403。所有写入在单进程 Hub 管理。

| 方法 | 路径 | 输入或输出 |
| --- | --- | --- |
| GET | `/daily/runtimes` | Hub 已注册的个人 Runtime，含成员名、类型、状态 |
| GET | `/daily/agents/{runtime}` | 运行中、可接入的个人智能体 |
| POST | `/daily/watch` | 首次传 `runtime, agent`，返回来源 `id`。暂停或恢复传 `id, enabled` |
| POST | `/daily/sync` | 空对象同步所有已接入来源，指定 `source` 时仅同步该来源。返回 `added, warnings, scheduled` |
| GET | `/daily` | `day` 为北京时间日期或 `all`，默认当天。可选 `source, state, flag, offset`，每页 40 条。返回 `items, counts, days, sources, changes, models, auto`。跨日待办按来源统计，不受日期过滤 |
| GET | `/daily/turn/{id}` | 摘要、模型与工具事件、评语、同会话时间线、同源其他会话问题预览、历史版本、insight 诊断或错误、最近 10 次自动处理记录。记录查阅审计 |
| POST | `/daily/turn/{id}/label` | `version, state, note`。状态为 `useful, problem, ignored, pending`。标记问题必须写明原因 |
| POST | `/daily/turn/{id}/suggest` | `model, note`。调用 Hub 内网模型一次，返回可编辑的 `text` 和用量，不自动提交 |
| POST | `/daily/turn/{id}/evaluate` | `version, model, title, rule, must, probe, expected, avoid`。后四项为原题必含、新问题、新题必含、共同禁用词。兼容入口按单轮手写规则排队，等待至多约五分钟，超时请按提示查任务。原题未通过时跳过新题。`review` 可复核，`blocked` 可修改后再测 |
| POST | `/daily/revision/{rev}` | `action, note`。操作为 `publish, reject, rollback, recover, verify`。发布和驳回必须由其他管理员执行。复验另传 `followup` 回合 ID 与 `ok` 布尔值 |
| POST | `/daily/turn/{id}/auto` | 传当前回合 `version` 和下方验收配置。返回 HTTP 202，`id` 和 `state=queued` |
| GET | `/daily/auto/{id}` | 返回任务、发起账号、计划版本、验收配置和报告。报告可能含 `insight, rule, draft_tokens, tree, revision, message` |
| POST | `/daily/auto/{id}/cancel` | 空对象，仅在进行中接受，已发出请求不保证停止计费 |
| POST | `/daily/policies` | 验收配置加 `source, keyword, trigger`。触发方式默认 `daily`，此时加 `minute`，时间为北京时间当天第 0 至 1439 分钟。相同来源与关键词更新需原作者传当前计划 `version`。保存即启用 |
| POST | `/daily/policies/{id}/pause` | 传计划 `version`。停用并取消该计划进行中任务 |

验收配置为 `model, title, must, probe, expected, avoid`。从 `GET /daily` 的 `models` 原样取一项作为 model 对象。其余为适用范围、原题必含词、复测题、新题必含词、两题共同禁用词，最后一项可空。单次任务版本取自回合详情。重复或陈旧请求可能返回 409。计划和任务不共用版本号。每日同步只对已启用计划排队，默认无计划。

`GET /daily` 的 `auto` 包含 `versions`、`policies` 和最近 50 个任务 `jobs`。自动任务依次处于 `queued`、`diagnosing`、`drafting`、`retesting`。最终为 `review`、`blocked`、`skipped`、`error` 或 `cancelled`。任务结束后通过 `report.revision` 定位独立版本，审批和撤回状态以该版本为准。已拒绝或被撤回的版本保留评测证据。完整操作见[管理员自动化手册](AUTOMATION.md)。

新建轨迹任务的 `id` 与 `GET /jobs/{id}` 相同，`action=trace`。可用 `POST /jobs/{id}/cancel` 或 `POST /jobs/{id}/review`，复核体为 `{"accept":true,"note":"已核对工作区与独立验收结果"}`。任务证据的 `result` 包含 `rounds, selected, strategy, stop, calls, etch, revision`。复验与撤回沿用版本接口。需重试时从原始回合按最新版本重新提交。轨迹任务只写原工作区的原生技能，`/assets` 管理公共受管资产。

| 可选配置 | 约束 |
| --- | --- |
| `trigger` | 计划填 `sync` 时不要求 minute，仅处理启用后同步的新问题。同计划 24 小时内去重，最多 10 条。 |
| `rounds` 和 `depth` | 1 至 5 轮。旧 API 默认 1，界面新建默认 3。默认 `adaptive`，选择 `compare` 要求上限至少 2。 |
| `budget` 和 `profile` | 任务预算 1 至 200000，默认 12000 Token。策略可选 `standard`、`concise`、`budget`。最后一种另要求候选双题总用量不高于基线。 |
| `seed` | 在单次 `/auto` 提交时可指定人工首轮规则，包含原题必含词。留空由模型起草。 |

审核记录中的 `trace.*` 标识日常接入、标注、版本和复验操作。所有 `/daily` 请求必须经过同一 Hub 管理员权限检查。


## 任务示例

```json
{
  "request_id": "example-20261226-001",
  "task": {
    "name": "text-format",
    "title": "清理文本并添加方括号",
    "kind": "sop",
    "base": {"steps": ["trim", "upper", "label"], "prompt": "去掉首尾空格，转为大写，加方括号。"},
    "candidates": [],
    "training": [
      {"input": " Alpha ", "expected": "[ALPHA]"},
      {"input": " bravo ", "expected": "[BRAVO]"},
      {"input": " Charlie ", "expected": "[CHARLIE]"},
      {"input": " delta ", "expected": "[DELTA]"},
      {"input": " Echo ", "expected": "[ECHO]"}
    ],
    "holdout": [
      {"input": " 测试six ", "expected": "[测试SIX]"},
      {"input": " 例子7 ", "expected": "[例子7]"}
    ],
    "rule": "exact",
    "proposal": "rules",
    "rounds": 2,
    "min_score": 1,
    "budget": 24000,
    "etch_required": true
  }
}
```

- `kind` 可为 `sop`、`skill`、`prompt`。Prompt 必须使用一次 model 步骤且不可更换工具序列。每个版本包含 1 到 12 步、至多一次模型调用。
- `name` 是 2 到 48 位小写英文标识，可含数字和单个连字符。支持的动作有 identity、trim、upper、lower、normalize、label、collapse、unique、sort、compact_json、model。自然语言说明不自动转为 shell 命令。
- `proposal` 为 rules 或 model。显式 `candidates` 是与 base 同结构的数组，先按顺序执行，再由策略用剩余轮次搜索。轮数范围为 1 至 12。模型提案只能读取当前提示词和至多 3 条截断训练事例。
- `training` 和 `holdout` 均为 1 到 100 条。去除首尾空白后的输入在全任务内唯一。输入最长 2048 字符，参考最长 4096 字符。禁止会触发 Batch 插值的占位符。
- `rule` 支持 exact、fold、space、contains。选用包含模式时参考文本不能留空。平均分范围为 0 到 1。预算为 1 到 2000000 个 Token，纯规则模式实耗可为零。
- `etch_required` 为真时，必须有至少 5 个成功训练样本且能静态检查和独立回放。回放失败时不能批准。
- 受管 Batch 格式采用顶层 actions 数组，仅接受 `hub_<动作名>`。每个 arguments 仅有 value，第一步为 `${args.value}`，其余为前一步的 `${steps.0.value}` 等引用。模型动作还要传 prompt。禁止内嵌控制流和未注册工具。

## 状态与错误

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    queued --> cancelled
    running --> review
    running --> blocked
    running --> failed
    running --> completed
    running --> cancelling
    running --> interrupted
    cancelling --> cancelled
    review --> approved
    review --> rejected
```

`completed` 表示受管试运行完成。优化和组件验证成功后进入 `review`。任何重试都有新 ID，不修改旧任务。组件组合和业务资产各自维护代次，回滚也递增代次。

| HTTP 状态 | 处理 |
| --- | --- |
| 401、403 | 检查登录状态和 Hub 管理员角色 |
| 404 | 核对 ID 和路由前缀 |
| 409 | 冲突、重复审批、自审、状态或版本代次已变。刷新后核对，不要无条件重发 |
| 413、415、422 | 核对长度、JSON 类型、字段、样本、组件角色或模型配置 |
| 503 | 检查本地安装文件、数据目录和权限 |

已入队任务的执行错误在任务详情中查看。生产环境不启用 `BRIDGE_DEBUG`。诊断期间仅使用脱敏样本，避免把完整模型内容写入日志。
