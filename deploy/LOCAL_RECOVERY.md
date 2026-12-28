# Hub Local 启动与本机模型恢复

适用于独立安装的 Linux Hub Local。部署前完成[离线安装](README.md)，使用当前版本源码。外部模型由内网推理集群托管时，只需要下面的解释器检查和 Hub 侧复测设置。服务管理命令应由有权维护该主机的人员执行。

## 确认隔离运行环境可找到解释器

Hub venv 中的 Python 有时经多级链接指向临时目录。Bubblewrap 重建文件系统并覆盖临时目录后，该链接可能无法解析。安装脚本现在使用安装时指定的 Python 3.11，将匹配的间接或失效链接规范成直接绝对链接，再运行导入位置检查。服务的 ExecStartPre 只检查，不写安装目录。不会关闭隔离或映射整个宿主机目录。

已有安装应先停服、备份配置和虚拟环境，核对 pyvenv.cfg 的 home 与受信任解释器目录。以安装目录所有者运行以下命令。请勿对来自其他用户或来源不明的 venv 执行修复。

```bash
cd /opt/ictpaw/current
/usr/bin/python3.11 -I -B deploy/check-hub-python.py /opt/ictpaw/hub
# 仅当诊断显示解释器链接问题时，按原来的基座路径修复
/usr/bin/python3.11 -I -B deploy/check-hub-python.py /opt/ictpaw/hub --relink /usr/bin/python3.11
/usr/bin/python3.11 -I -B deploy/check-hub-python.py /opt/ictpaw/hub
```

修复程序校对主次版本、实际基座目录、venv 的 sys.prefix 和 qwenpaw 包可见性。替换链接后若执行验证失败，会恢复旧链接。若 Python 本体丢失、版本不匹配或安装位于沙箱覆盖目录，使用本地 RPM 和制品在新路径重建。检查通过后还要实际启动成员工作区。systemd 模板使用 /usr/bin/python3.11，自定义安装须同步修改服务中的检查命令。

## 防止同步转交给自己，允许查询本工作区已预加载的进化技能

在 QwenPaw 2.3.1.post1 中，当前智能体对自己的 chat_with_agent 调用可能生成递归子会话，直到工具超时。新离线安装会在 Hub venv 中为这个同步入口增加检查。调用方和目标 ID 规范化后相同就立即提示直接答复，其他目标仍走原流程。它不处理 A → B → A 等跨智能体循环，也不限制异步委派。

已有安装在维护窗口停止成员运行环境后，以安装目录所有者执行以下命令。重新启动运行环境后才会加载新代码。

```bash
cd /opt/ictpaw/current
/opt/ictpaw/hub/bin/python -I -B deploy/guard-self-call.py --install
/opt/ictpaw/hub/bin/python -I -B deploy/guard-self-call.py --check
/opt/ictpaw/hub/bin/python -I -B deploy/guard-self-call.py --viewer --install
/opt/ictpaw/hub/bin/python -I -B deploy/guard-self-call.py --viewer --check
# 如需还原，先停服，执行下行后重新启动
# /opt/ictpaw/hub/bin/python -I -B deploy/guard-self-call.py --viewer --rollback
# /opt/ictpaw/hub/bin/python -I -B deploy/guard-self-call.py --rollback
```

另一个 --viewer 检查解决了预加载后调用内置 Skill 查看器时返回未找到的问题。它只将本次请求已经生效、已预加载、名称以 hub-evo- 开头的技能加入可查询列表，保留 QwenPaw 原本的工作区筛选和同名去重，不读取额外目录。关闭工具面板的普通工具并不会移除系统内置的 Skill。预加载的说明仍会进入系统提示，再次查询会额外消耗 Token。

两项检查分别只对受支持版本的 agent_management.py 和 runtime/builder.py 原始 SHA-256 或对应补丁内容生效，采用原子替换。安装和还原均可重复运行。升级前在新环境重新核对源码与哈希，检查失败时保留旧部署。该更改只在安装目录内生效，不改离线轮包和其他组件的独立槽位。

## 可选的本机 llama.cpp 服务

适用于单机测试和有本机进程隔离的可信主机。准备匹配架构的 llama-server、动态库及 GGUF 文件，分别存放在 /opt/ictpaw/llama 和 /opt/ictpaw/models。仓库只提供代码和服务模板。测试使用 llama.cpp b13731 与 Qwen3-1.7B Q8_0，其他构建请核对参数支持。下列服务固定监听 127.0.0.1，无外网下载，不绑定局域网地址。免密端点只应供可信本机进程使用，多用户环境请使用有鉴权的内网网关。

```bash
cd /opt/ictpaw/current
install -m 0644 deploy/ictpaw-local-model.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now ictpaw-local-model.service
/opt/ictpaw/hub/bin/python -B -m evolution.local_model --wait-ready 185
journalctl -u ictpaw-local-model.service -n 30 --no-pager
```

在 Hub 模型连接中选择兼容的 Chat Completions 协议，地址为 `http://127.0.0.1:18227/v1`，上游模型名为 `qwen3-1.7b`。主机直装的网关才能用这个回环地址。容器内的回环只指向该容器。模板按单并发、16,384 上下文、512 逻辑批次和 256 物理批次启动，并关闭额外提示缓存和检查点。按实际上下文给生成预留空间，长文档请先切片。模板不支持多租户并发容量承诺。

守护进程每秒检查子进程及 /health，加载最多等待 180 秒。已就绪后连续 6 次健康检查失败才重启。意外退出按 1、2、4 秒递增间隔重启，5 分钟内启动 4 次均失败时退出并交给 systemd 的启动频率限制。反复失败请查看主机内存、模型权限、端口占用和服务日志。维护时停止整个 unit，避免只停子进程导致自动拉起。

恢复后不重放进行中的对话、工具调用或审批。成员若看到上游不可达，保留原回合，先核查工具是否已执行和模型实际计量，再开新任务。失败轨迹仍转人工。未上报用量不会算作零。同一计划当天已经入队时，选择人工单次处理或等待下次周期。

## 本地安装后的兼容性核对

完成两项安装后，在源码根目录运行以下检查。使用一次性临时目录，构造人工示例，不发起模型请求。

```bash
/opt/ictpaw/hub/bin/python -B -m evolution.tests.runtime_compat
```

程序用真实 QwenPaw AgentBuilder 和 AgentScope 内置 Skill 核对生效与移出生效集合后的查询结果，再验证同一智能体不会向自己派发同步任务。该检查独立于模型是否在某次回答中选择工具。
