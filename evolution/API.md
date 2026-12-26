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
| POST | `/jobs/{id}/retry` | 新 `request_id`。失败、取消、中断、未通过和被驳回均可重试，创建独立任务并保留原配置 |
| POST | `/jobs/{id}/review` | `{"accept":true,"note":"核对留出样本和组件版本"}`。其他管理员批准或驳回 |
| POST | `/jobs/{id}/schedule` | `{"hour":2,"minute":30,"enabled":true}`。每个来源一个每日计划，关闭传 false |
| GET | `/jobs/{id}/export` | 已批准的优化版本导出 ZIP。含资产声明、可选 Skill 和 Etchplan 草案，不包含训练集、模型原始密钥或用户工作区 |
| POST | `/assets/{name}/execute` | `request_id` 和字符串 `input`，固定当前生效指针及其依赖 |
| POST | `/assets/{name}/rollback` | `{"generation":1,"note":"恢复上次批准状态"}`。代次从 overview 获取。组件组合使用 `@components` |

请求标识可使用 12 至 80 位大小写字母、数字、下划线或连字符。网络重发沿用原标识，相同请求返回原任务，不会再次执行。同一标识用于不同输入会冲突。明示重试需使用新标识。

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
