# QwenPaw Hub 共享 Piccolo 决策服务

适配 ICTPAW 使用的 QwenPaw 2.3.1.post1、AgentScope 2.0.10 和 ReMe 0.4.2.0。先在一个 Hub 的两个非生产 Runtime 试用。本包不改 QwenPaw 源码、Hub 数据库、聊天模型或夜间调度。仅在明确指定 --tool-review 时更改符合条件的智能体审批设置。首次绑定只为指定智能体开启自动上下文压缩和决策模型压缩。已有同名供应商或决策模型时会停止并保留原配置。

**从第一版升级**　保留网关地址、状态目录与原绑定，直接按 [Harness 扩展操作](HARNESS.md) 给已绑定的试点成员安装插件。无需再次运行 bind。

**首次部署**　先完成本页第 1 至 3 步，然后在启动个人 Runtime 前执行 [扩展安装](HARNESS.md)。只执行 bind 会保留第一版上下文压缩功能。新增能力包括检索判断、去重、失败恢复建议、交付自检和 SOP 匹配。内网只需要一份 Piccolo 决策模型。

实测结果、延迟与现场复验范围见 [扩展验证](VERIFICATION-V2.md) 和 [基础服务验证](VERIFICATION.md)。

## 服务边界

每台服务主机启动一个网关和一个 Piccolo 推理进程。个人 Runtime 通过 QwenPaw 原生 TypeSafe 提供商发送 System One 请求。连接地址明确指向内网网关，供应商名称仍显示 TypeSafe，模型名称为 Piccolo。无需 TypeSafe 云端密钥或个人 QwenPaw Local 插件。Hub 的共享聊天模型入口不能转发这个协议。

用户的旧工具输出摘录、问题和部分对话会送往同一受信任的内网推理进程。网关按个人 Runtime 凭据授权，不信任客户端自报的用户标识。每个凭据同一时刻只允许一个未完成请求，所有用户合计最多 8 个，推理串行。达到上限返回 429。禁用提示词缓存，不记录用户输入或返回正文。共享进程不能提供硬件级租户隔离。有独立隔离要求的业务应使用单独的服务实例和状态目录。

一个状态目录仅用于一个 Hub。每个 Runtime 配置一份凭据，本版绑定命令选择一个目标智能体，默认是 default。其他智能体可以由有权限的用户选择同一 Runtime 内的供应商，未自动开启。没有自动加入新用户的后台任务。停用或删除成员前应执行 revoke。Hub 的用户禁用或删除事件尚未自动同步到网关。

## 1. 在联网备料机准备

目标是 openEuler Linux 6.6、x86_64、Python 3.11。请选同架构、同 Python 小版本、系统库兼容的备料机。官方引擎为 Linux x64 CPU 包，归档名使用 ubuntu-x64。本次实测系统为 Debian 13。openEuler 现场需要复验动态库、CPU、权限、磁盘和内存。

解压后进入包目录。源码包不包含权重、二进制引擎、依赖包、用户数据或密钥。需已安装 Hub。下列命令下载独立网关所需文件，内网部署时不再联网。

```bash
cd ICTPAW-Piccolo
python3.11 assets.py prepare --model Piccolo-4B-Q4_K_M
python3.11 assets.py verify --model Piccolo-4B-Q4_K_M
sha256sum assets/wheels.json
```

通过可信渠道单独保存依赖清单摘要。将整个目录连同 assets 一起导入内网。权重和官方引擎的 SHA-256 已固定在 assets.py。已从受控仓库取得的同名归档和权重可预先放入 assets，prepare 会核验复用。网络不稳定时也可用支持断点续传的制品工具从下方链接取回文件。按组织流程保留上游许可证。

| 文件 | 获取地址 |
| --- | --- |
| Piccolo-4B-Q4_K_M.gguf，约 2.71 GB | [固定版本权重](https://huggingface.co/agentscope-ai/Piccolo-4B-Q4_K_M/resolve/f59bb3818035bf8d5ec812c7a7022d9b03985f12/Piccolo-4B-Q4_K_M.gguf) |
| Piccolo-4B-Q8_0.gguf，约 4.48 GB | [可选的固定版本权重](https://huggingface.co/agentscope-ai/Piccolo-4B-Q8_0/resolve/e2d8c27820222576a97d12612301420f47a8a142/Piccolo-4B-Q8_0.gguf) |
| llama-piccolo-v1-bin-ubuntu-x64.tar.gz | [QwenPaw 官方专用引擎](https://download.qwenpaw.agentscope.io/files/models/llama_cpp/piccolo-v1/llama-piccolo-v1-bin-ubuntu-x64.tar.gz) |

默认试点为 Q4_K_M。试验另一个量化版本时，用新的备料目录，或使用 `python3.11 assets.py prepare --model Piccolo-4B-Q8_0 --skip-wheels` 补齐权重。保持服务单元、verify 和 bind 的模型名一致。不要用普通聊天模型或普通 llama.cpp 包代替。

## 2. 在内网主机启动

建议先使用 Hub Local 同机部署。以现有 Hub 系统账户运行命令，示例假定账户名 ictpaw。服务目录放在 /opt/ictpaw-piccolo，状态目录放在 /var/lib/ictpaw-piccolo。程序目录和 assets 不向普通成员开放写权限，状态目录为 0700 且需要允许执行临时解压的推理引擎。若服务账户名不同，请修改单元文件 User 和下面的账户名。仅用管理员权限执行系统目录、单元安装和服务管理操作。

```bash
cd /opt/ictpaw-piccolo
sha256sum assets/wheels.json
# 与备料机记录的摘要核对
python3.11 assets.py verify --model Piccolo-4B-Q4_K_M
python3.11 -m venv .venv
.venv/bin/python -m pip install --no-index --find-links ./assets/wheels -r requirements.txt
.venv/bin/python -m pip check
.venv/bin/python test_piccolo.py -v
sudo install -d -m 0700 -o ictpaw /var/lib/ictpaw-piccolo
sudo install -m 0644 ictpaw-piccolo.service /etc/systemd/system/ictpaw-piccolo.service
sudo systemctl daemon-reload
sudo systemctl enable --now ictpaw-piccolo.service
sudo systemctl status ictpaw-piccolo.service
curl --fail --silent --show-error http://127.0.0.1:19081/health
```

首次启动需校验权重并等待预热。就绪响应为 `{"ready":true}`。用 `journalctl -u ictpaw-piccolo.service -n 60` 核对日志。没有 systemd 时可用下面的前台命令测试。同一个状态目录只能有一个服务进程。

```bash
.venv/bin/python serve.py --state /var/lib/ictpaw-piccolo --model Piccolo-4B-Q4_K_M --threads 4 --slow-cpu
```

## 3. 绑定两个试点成员

使用运行 Hub 的系统账户和已安装 **QwenPaw 2.3.1.post1 的 Python**。此处与独立网关虚拟环境不同。HUB_DIR 必须是包含 control.db 和 runtimes 的宿主机真实路径。先让每个试点成员完成一次个人工作区初始化，再从 Hub 管理页面停止对应 Runtime。请在维护窗口执行，避免用户同时重启。备份个人工作目录和 secrets，留在内网。

```bash
cd /opt/ictpaw-piccolo
export HUB_PY=/opt/ictpaw/hub/bin/python
export HUB_DIR=/实际路径/包含control.db的目录
export STATE=/var/lib/ictpaw-piccolo
"$HUB_PY" hub.py list --hub "$HUB_DIR"
```

将下方两个 ID 替换为上一步列出的试点 Runtime ID。先运行 plan，再按同一组参数执行 bind。非默认智能体可追加 `--agent 实际ID`。本机地址默认是 http://127.0.0.1:19081，不加 /v1。

```bash
export A=personal-成员A的实际ID
export B=personal-成员B的实际ID
for RID in "$A" "$B"; do
  "$HUB_PY" hub.py plan --hub "$HUB_DIR" --state "$STATE" --runtime "$RID" --slow-cpu || break
done
for RID in "$A" "$B"; do
  "$HUB_PY" hub.py bind --hub "$HUB_DIR" --state "$STATE" --runtime "$RID" --slow-cpu || break
done
```

绑定会向该 Runtime 的 secrets 写入 QwenPaw 加密的供应商快照。服务器端 clients 只保存凭据摘要。bindings 存放受限的配置备份，可能包含个人设置，禁止上传。网关与 Hub 需由同一受信账户管理这些文件。若 Hub 使用自定义凭据目录或非标准布局，请按真实部署核对后再接入。

## 4. 验收

重新启动两个个人 Runtime，分别进入模型设置，查看 TypeSafe 的内网地址及 Piccolo 决策模型，点击测试。检查响应中的 success 和 verification，单看 HTTP 200 不足以判断成功。确认原对话模型、工具审批设置保持原值。以下命令只使用合成数据，可在同机用原有 Hub 解释器做单次复验。

```bash
"$HUB_PY" check.py --root "$HUB_DIR/runtimes/$A"
"$HUB_PY" check.py --root "$HUB_DIR/runtimes/$B" --compact
```

第一项使用真实模型判断是否保留数字并选择加法。第二项调用 ReMe，对已完结任务中的旧工具结果评分。依据模型输出可能保留或生成预览。样例引用是合成标识，不会写入成员历史库。真实业务验收还应检查自动压缩触发后的原文恢复、端到端耗时和主模型实际输入量。手工 /compact 不触发同一条判断路径。

服务单元为慢速 CPU 开启 `--slow-cpu`。网关在等待推理时发送 JSON 允许的空白分块，默认最长 120 秒。绑定时带同名参数会将智能体的决策压缩总时限设为 120 秒。已开始发送响应后，迟到的错误会表现为错误 JSON，客户端应拒绝没有合法 answers 的响应。禁用反向代理的缓冲，保留请求超时和重试限制。低延迟环境可去掉两处参数，网关单次总时限 8.5 秒。不要把慢速模式直接用于自动批准工具。若决策失败，QwenPaw 原有上下文压缩逻辑仍可继续。

## 5. Docker 和多机路径

现场使用 Docker 时，容器内的 127.0.0.1 只指向该容器。将网关绑定到 Runtime 可达的主机内网 IP，提供含该 IP 的有效证书与私钥。例如在服务的 ExecStart 末尾追加 `--host 10.10.0.8 --tls-cert /etc/ictpaw/tls/server.pem --tls-key /etc/ictpaw/tls/server.key`。允许所需来源访问网关端口，保留 Hub 容器间隔离策略。确认 Runtime 和检查端均信任内网证书链，并确认实际网络策略允许访问该内网地址。不要关闭证书校验。

plan、bind 和 check 均追加 `--url https://10.10.0.8:19081`。仍需由管理账户在可以访问 Hub 真实数据目录与网关状态目录的位置执行绑定，不要把管理目录挂到成员容器。该网络拓扑未在本次环境验证。只有同机 Hub Local 已做双用户实测。

## 6. 撤销、恢复和停机

如已安装扩展，恢复绑定前请先执行 detach。单独撤销会立即阻止该凭据的新请求，已开始的计算可能继续至结束。恢复配置前先停对应 Runtime。undo 仅恢复本工具改动的字段，保留无关变化。若受管字段另有编辑，命令停止自动覆盖，按受限快照人工核对。更换模型先逐个执行 undo，再切换服务并重新绑定。

```bash
"$HUB_PY" hub.py revoke --hub "$HUB_DIR" --state "$STATE" --runtime "$A"
# 已安装插件的成员此时需先运行 hub.py detach，参数与 undo 相同
"$HUB_PY" hub.py undo --hub "$HUB_DIR" --state "$STATE" --runtime "$A"
```

所有用户完成恢复后，按需执行 `sudo systemctl disable --now ictpaw-piccolo.service`。回滚不会删除权重或成员工作区，请按内网留存政策管理配置备份。

## 上游依据

- [ICTPAW 独立部署基线](https://github.com/guangyugeng/ICTPAW/blob/main/deploy/platform/README.md)
- [QwenPaw 的 System One 供应商实现](https://github.com/agentscope-ai/QwenPaw/blob/1810938888e16c0362632ad46ef8753db2788974/src/qwenpaw/providers/typesafe_provider.py)
- [QwenPaw 运行库清单](https://github.com/agentscope-ai/QwenPaw/blob/1810938888e16c0362632ad46ef8753db2788974/plugins/provider/local-llamacpp/runtime-release.json)
- [Piccolo 官方说明](https://github.com/agentscope-ai/Piccolo)
- [QwenPaw 自动上下文压缩](https://qwenpaw.agentscope.io/docs/context/)
- [QwenPaw 中间件接口](https://qwenpaw.agentscope.io/docs/plugins/)
- [工具风险评估实现](https://github.com/agentscope-ai/QwenPaw/blob/1810938888e16c0362632ad46ef8753db2788974/src/qwenpaw/security/decision_model.py)
