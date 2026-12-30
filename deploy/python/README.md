# QwenPaw Hub 个人 Python SOP

版本基线为官方 Hub 2.3.1.post1、独立扩展、OpenSandbox Python SDK 1.3.1、Server 1.3.2 和 Python 3.11 作业镜像。沿用[独立平台部署](../platform/README.md)，网关、自进化、SOP 与扩展依赖一同升级。官方安装目录保持原样。本功能只执行一个脚本，不生成工作流，不启动夜间派发。

## 使用和验证

1. 普通成员通过平台统一入口登录，打开自己的工作区，在原版控制台使用某个智能体。会话结束后，网关请求 SOP 模块读取本人的原生执行回执。也可以在 `/hub/evolution/personal` 扫描历史，或在 `/hub/sop/python` 每页扫描 12 个会话。处理中、失败、计量缺失或累计不足 10,000 Token 的会话不会自动建稿。同一工具调用只生成一次，单次每个会话最多新增 24 份。
2. 在「我的 SOP」查看提取的代码、样例和匹配句。系统核对原生轮次、调用 ID、工具名、状态、错误信息与非空输出。支持 Python 工具、简单的 `python3 -c`、带引号的 heredoc、同轮连续写入并运行的 Python 文件。不从助手回复的代码块建稿，不执行原 shell。仅将问题里唯一对应的顶层赋值改为 `params` 读值。缺少明确参数时，匹配句留空。涉及隐私、语法或证据异常时会跳过。规则不足以识别所有隐私，提交和发布前请检查剩余常量。
3. 例如原脚本 `count=25; print(count * 8)` 返回 `200`。提取结果如下，匹配句为 `计算 {{count}} 件的材料用量`，样例为 `{"count":25}`。本地提取不调用模型。

```python
count = params["count"]
print(count * 8)
```

4. 本人核对脚本后点击「回放验证」。自动提取版本按原样例核对标准输出摘要，忽略行尾格式和首尾空白。核对附件与结果后提交，需另一名管理员审批。审批可见名称、代码、匹配句、参数类型和镜像，不展示样例值、原对话或个人运行记录。编辑会产生新版本，须重新验证与审批。更换样例后按人工草稿验收，不再声称和原执行等价。审批后可手动运行，由本人另行开启自动复用。
5. 在同一智能体输入「计算 31 件的材料用量」，应在对话页看到 `248` 和结果链接。只有一个本人已启用版本完整匹配时才使用沙箱。固定文字、参数名称和类型均受检查。不做语义猜测。多匹配、无匹配、附件和重连交回普通对话。命中后失败会返回提示，不再自动调用模型补算。脚本运行失败会停用此版本的自动匹配。运行结果在个人 SOP 中保存，不回写官方历史，也不作为下轮模型上下文。首次对话、普通回退、另行启用的模型评测仍有各自开销。
6. 手动版本的匹配句可留空。附件从 `inputs` 目录读取，产物写到 `out` 目录根部，例如 `(out / "total.txt").write_text(str(amount))`。输入、输出各最多 8 个文件、合计各 4 MiB，支持 csv、txt、json、md、xlsx、docx、pptx、pdf、png、jpg。标准输出最多 64 KiB，对话展示前 12,000 个字符。需要输入文件的脚本应留空匹配句，手动选择本次文件。每次使用全新沙箱，不挂载个人工作区。
7. 本人或管理员可将已批准版本显式发布给访问过 Python SOP 页的指定登录名，或经确认向本 Hub 全员发布。分享包含名称、代码、参数类型和匹配句。不要使脚本含真实数据、凭据和专有路径。领取人提供自己的样例，得到本人独立草稿，重新验证并审批。撤回共享阻止后续领取，已有副本保留。

## 准备内网介质

以下以 openEuler 24.03、Linux 6.6、x86_64 为例。按[基础部署手册](../docker/README.md)准备独立平台全量介质，使用新 `evolution/locks/q2.txt`，重新生成并签核 `MEDIA.sha256`。另在匹配的制品机上使用已批准的仓库准备作业镜像依赖和独立的服务端 wheel 集合。制品区允许取包，运行区全程离线。所有介质都放在 Git 工作树外。

```bash
set -euo pipefail
export MEDIA=/srv/python-sop-media
mkdir -p "$MEDIA"/{wheels,server}
install -m 0755 "$(command -v uv)" "$MEDIA/uv"
python3.11 -m pip download --only-binary=:all: --no-deps \
  -r deploy/python/requirements.txt -d "$MEDIA/wheels"
python3.11 -m pip wheel 'opensandbox-server==1.3.2' -w "$MEDIA/server"
(
  cd "$MEDIA"
  sha256sum uv wheels/*.whl > PYTHON.sha256
  sha256sum server/*.whl > SERVER.sha256
)
```

预置已核验的基础镜像和 OpenSandbox 配套镜像。Server 1.3.2 提供的 Docker 示例使用 `opensandbox/execd:release-1.3.1` 和 `opensandbox/egress:release-1.3.1`。按站点要求镜像到内网仓库，记录并核对摘要。基础镜像需要 `/usr/bin/python3.11`、`env`、`tail`、`sh`、可写 `/tmp` 和 UID/GID 10001。制品审核后按独立渠道核对两份清单及各镜像的摘要。作业镜像只含 Python 运行环境和执行器。

```bash
export BASE_IMAGE=internal/openeuler-python311:24.03-sp3
export IMAGE=registry.intra/ictpaw/python-sop:v1
bash deploy/python/build.sh "$MEDIA" "$IMAGE"
```

在受控发布环节将此镜像送入内网 OCI 仓库，或通过离线搬运工具导入内网仓库。部署使用内网仓库实际返回的 `repo@sha256:…` 清单摘要。Docker 的本地 image ID 不能代替仓库摘要。预拉取作业镜像、execd 与 egress，不允许向外网拉取。

## 配置独立 OpenSandbox 服务

已有合规服务可直接复用。新部署建议使用单独执行节点，管理接口仅允许平台服务访问。此处给出 Docker 例子，命令在执行节点运行。若服务端 wheel 包需先编译，请在制品区完成。服务进程需要管理本机容器的权限，只授予专用运维账户，禁止给 Hub、SOP 或脚本挂载 Docker 套接字。

```bash
set -euo pipefail
umask 077
cd /srv/python-sop-media
sha256sum --strict --quiet -c SERVER.sha256
./uv venv --offline --python /usr/bin/python3.11 /opt/opensandbox
./uv pip install --python /opt/opensandbox/bin/python --offline --no-index \
  --find-links server --only-binary :all: opensandbox-server==1.3.2
./uv pip check --offline --python /opt/opensandbox/bin/python
/opt/opensandbox/bin/opensandbox-server init-config /etc/opensandbox.toml --example docker
```

编辑生成的文件，合并以下字段并保留其他默认项。凭据用受管密钥注入服务进程的 `OPENSANDBOX_SERVER_API_KEY`，或按官方配置安全设置 `server.api_key`。保留身份认证。示例的回环地址供同机或 HTTPS 反向代理使用，远程访问须让代理保留实际 Host 并使用内网受信证书。

```toml
[server]
host = "127.0.0.1"
port = 8080
max_sandbox_timeout_seconds = 180

[runtime]
type = "docker"
execd_image = "registry.intra/opensandbox/execd:release-1.3.1"

[docker]
network_mode = "bridge"
publish_host = "127.0.0.1"
no_new_privileges = true
pids_limit = 96

[egress]
image = "registry.intra/opensandbox/egress:release-1.3.1"
mode = "dns+nft"
```

使用 `/opt/opensandbox/bin/opensandbox-server --config /etc/opensandbox.toml` 由内网进程管理器托管。保留示例的能力裁剪和默认 seccomp。不要配置额外主机目录、凭据、代理或全局业务环境变量。执行节点还需设置临时磁盘配额、独立网段、主机防火墙和容器隔离。限制执行节点访问控制面与业务内网。服务端和节点应独立监控残留容器。一次请求限制 1 CPU、2 GiB，脚本墙钟时间 35 秒，沙箱生命周期 140 秒。每个 SOP 服务并行不超过 3 个，每名成员同时 1 个。每次结束尝试销毁，异常中断由服务端超时回收。

平台使用 SDK 1.3.1 的同源服务端代理接口。该选项已标记为维护模式，升级前请运行联调验收。不要与 `execd.auth_signing_key_file` 组合使用。Docker 后端不接受 `secureAccess=true`，必须显式选择 docker 并隔离其端点。Kubernetes 为默认值，要求支持 secureAccess。两种后端均要求服务端返回同源代理端点及 `enforcementMode=dns+nft`，启动默认拒绝的网络策略，回读验证失败即终止，不会改在宿主机上运行脚本。

## 接入和验收

在平台主机把匹配的密钥放在 `/etc/ictpaw/platform/opensandbox.key`，属主 root、组 10001、权限 0440。按平台 Compose 文件只读挂载到 `/run/ictpaw`。扩展与网关同属受信服务，配置过滤不是进程间的强隔离。使用独立受管 SOP 进程时仅在其运行环境挂入凭据。编辑 `/etc/ictpaw/platform.env`，按实际地址和摘要替换示例。

```dotenv
ICTPAW_OSB_URL=https://sandbox.intra
ICTPAW_OSB_RUNTIME=docker
ICTPAW_OSB_KEY_FILE=/run/ictpaw/opensandbox.key
ICTPAW_OSB_IMAGE=registry.intra/ictpaw/python-sop@sha256:<64位小写十六进制摘要>
ICTPAW_PYTHON_CHAT=1
ICTPAW_PYTHON_CAPTURE=1
```

仅本机服务可使用 `http://127.0.0.1:8080`。内网私有 CA 请安装到信任库，或通过 `SSL_CERT_FILE` 提供完整 CA 文件。入口代理请求体上限至少 7 MiB，流式响应超时建议超过 150 秒。在平台交付目录重新创建 platform 容器并进行线上前验收。

```bash
docker compose --env-file release.env -f compose.yaml up -d --no-deps platform
docker compose --env-file release.env -f compose.yaml exec -T platform python -B -m extensions.verify_python
```

验收命令创建真实临时沙箱，检查网络策略，读取合成 CSV、导入办公组件，确认 `31 × 8 = 248` 及下载文件内容并销毁。继续核对服务端清理日志、独立出口封锁与资源限制。再用上文示例进行成员和审批人联调。无 Docker 环境可先运行以下回归，使用模拟 HTTP 端点核验官方 SDK 的请求与响应，不能替代服务器部署验收。

```bash
python -B -m unittest extensions.tests.test_platform extensions.tests.test_personal \
  extensions.tests.test_python_sop extensions.tests.test_python_box
```

自动提取仅覆盖统一入口的原版流式 console/chat 请求。请求需包含登录令牌、会话 ID、单条用户消息和有效长度，最多 512 KiB。原生历史尚未落盘、客户端断线或服务暂停时可手动扫描。`ICTPAW_PYTHON_CAPTURE=0` 关闭对话后的自动提取。`ICTPAW_PYTHON_CHAT=0` 关闭整个对话接入，单次请求头 `X-ICTPAW-Skip-SOP: 1` 可单独跳过。更换镜像摘要后需另存新版本、重新回放和审批。

升级前停止写入并备份 SOP 模块数据目录。版本、运行结果、文件、发布与审计记录保存在原 SOP 数据库中，需保护磁盘和备份，按站点要求落实保留期限。撤销版本会停用并撤回其共享。回退时先关闭对话接入并停止当前服务，再恢复匹配版本的程序与备份。夜间调度与本功能独立。

参考 [OpenSandbox 配置](https://open-sandbox.ai/getting-started/configuration)、[出网策略](https://open-sandbox.ai/guides/network-security) 和 [Python SDK](https://open-sandbox.ai/sdks/python)。
