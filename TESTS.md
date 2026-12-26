# 验收记录

2026-12-26 · QwenPaw Hub SOP 增量包 R1

## 测试环境

- Debian 13 x86_64，Python 3.12.16，QwenPaw 2.3.1.post1，AgentScope 2.0.10。
- 安装预先获取的依赖后，使用本地缓存离线重建独立 Python 环境。加入 Hub 可选 Docker SDK 后核对 184 个锁定版本，依赖一致性检查通过。包中没有 wheel、浏览器和虚拟环境。
- 使用原版 QwenPaw 控制端、个人应用路由、身份服务、Make Skill 脚本、run_tool_batch 和 AgentScope SOP 模块。网页使用本地 Chromium 无头浏览器。
- 已验证 Git 补丁在对应版本的目标文件上可应用、可反向检查。没有重新构建完整上游镜像。

## 已执行的回归

| 检查 | 结果 |
|---|---|
| tests/make_skill.py | 通过。测试程序提供结构化计划和样例文件，调用原版 create_plan、init_draft、validate_skill、publish_skill，发现启用 Skill 的 3 个动作。未通过真实大模型生成计划。 |
| tests/test_offline.py | 通过。Hub 与个人应用经进程内 ASGI 通信，用测试记录代替实际容器发现和凭据读取。覆盖自动扫描、重复扫描不新增、符号链接跳过、匿名访问、管理员禁止自批、他人不可见、版本审批和步骤人工验收。 |
| 同一测试中的断网约束 | Python 审计钩子禁止 socket.connect、socket.getaddrinfo 和 socket.sendto。本次回归观察到这些调用 0 次。该约束仅覆盖测试进程，不能代替部署侧网络策略。 |
| 同一测试中的并发和恢复 | 通过。相同请求标识不新建第二次运行，冲突输入和并发推进被拒绝。新建 Hub 应用后续跑只调用 sop_report 和 write_file。另覆盖中途异常、驳回、撤销、取消、文件内容改变后禁止旧版本恢复。日志中故意注入的 RuntimeError 对应动作失败测试。 |
| tests/process_restart.py | 通过。子进程完成动作 1，进入动作 2 时在实际调用工具之前强制退出。新解释器从磁盘加载，最终三个动作各完成一次，结果为未排产 A。未验证外部写入的幂等性。 |
| tests/hub_cli.py | 通过。真实 qwenpaw hub 监听临时回环端口，首页和工作流页面返回 200，未授权 API 返回 401，随后正常关闭。 |
| tests/browser.py | 通过。两个隔离浏览器会话预置测试 Hub 签发的令牌，执行导入、提交、审批、发起、验收、继续、下载和审计。下载附件包含 P-002 和 P-003，390 像素宽度下未发现页面横向溢出。浏览器拦截非测试地址。 |
| 静态检查 | 通过 Python 语法、导入和未定义变量检查，两个 JavaScript 文件通过 node --check。 |

## 验收边界

未部署到用户的 openEuler 6.6 主机。没有验证内网模型、真实企业网络出口、实际 Local 或 Docker 运行隔离、生产账号、PDM 或 ERP。生产验收时建议从无敏感数据的测试工作区开始，覆盖断网冷启动、企业身份策略、镜像重建、技能变更、数据库恢复和跨用户隔离。

## 路由索引

| 路径 | 用途 |
|---|---|
| GET /hub/sop | 工作流页面，复用 Hub 登录状态 |
| GET /api/hub/sop | 当前用户可见的流程、运行与审计 |
| POST /api/hub/sop/sync | 同步当前用户个人运行环境 |
| POST /api/hub/sop/import | 手动导入 Batch 独立副本 |
| POST /api/hub/sop/versions/{id} | 提交、批准、驳回或撤销。提交时 gates 为需人工验收的动作序号，按 1 起算 |
| POST /api/hub/sop/versions/{id}/runs | 使用已批准的版本及请求标识创建运行 |
| GET /api/hub/sop/runs/{id} | 查看结果与原生运行状态 |
| POST /api/hub/sop/runs/{id} | 单步、继续、取消、通过验收或驳回 |
| GET /api/sop-sources | 个人运行环境的内部扫描路由，受运行环境边界令牌保护 |

修改操作需要带当前 rev，服务端会检查所属用户、权限和状态。完整请求范例见 tests/test_offline.py。
