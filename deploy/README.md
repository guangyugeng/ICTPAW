# openEuler 内网部署

**独立部署入口**　[官方 Hub 与扩展分离、夜间调度、版本切换和迁移](platform/README.md)。新部署保持官方 Hub 和 Runtime 原样，用户从 `/hub/platform` 进入。 下文中的 `install.py` 和 `python -m evolution` 仅供旧部署维护和回退。

**PDF 文档中心**须另行部署 [MinerU 离线解析服务](mineru/README.md)。不要将解析依赖装进 Hub 或现有组件的 Python 环境。

首次启动、隔离解释器修复和可选的本机模型守护服务请按[启动与恢复](LOCAL_RECOVERY.md)核对。

**本次升级**请保留源码中的 `evolution/upstream`，使用已有 a1 注册的 Node 24.24.0 与 Hub 环境的 PyYAML 6.0.5。全新安装会运行 `python -B -m evolution.partners` 检查两套上游模块，升级旧实例也请在切换前运行。自定义 Node 可通过 `ICTPAW_NODE` 指定只读绝对路径。无需在线拉取额外服务。见[计划与操作](../evolution/AUTOMATION.md)。

使用容器部署时请按 [Docker 全组件离线部署手册](docker/README.md) 制作、转运和验收 Hub 与个人 Runtime 镜像。下文适用于宿主机直接安装，两套方式共用组件锁和制品准备流程。同一数据目录只运行一个 Hub。

目标平台为 openEuler 24.03 LTS SP3、Linux 6.6、x86_64、RPM/dnf。基础环境使用 Python 3.11.6，默认组合不依赖 Python 3.12。ARSI 使用预构建的 Node 运行目录。浏览器运行在客户端。源码仓库不包含 wheel、Node 依赖、系统包、模型、虚拟机、密钥或业务数据库。

## 1. 在制品构建区准备离线介质

使用同架构、同版本的构建机，按组织流程评审来源和签名。先准备内网 dnf 仓库中的 Python 3.11、SQLite（含 JSON 函数）、C++ 运行库、libgomp、CA 信任、Bash、coreutils 和压缩工具。构建机还需要 Git、pip、编译工具、uv 和 Node。RPM 包名以实际仓库为准。验证基础环境时可运行以下命令。

```bash
cat /etc/os-release
uname -rm
rpm -q python3 glibc sqlite
dnf --cacheonly list --installed python3
/usr/bin/python3.11 -c "import sqlite3,ssl; print(sqlite3.connect(':memory:').execute(\"select json_valid('{}')\").fetchone())"
uv --version
```

### Python 制品

从当前源码根目录执行。以下命令只在制品构建区运行。各槽位有互相冲突的版本，按清单分别构建。生产区不执行 pip 在线解析。

```bash
set -eu
export WH=/srv/ictpaw-media/wheels
mkdir -p "$WH"
for id in q2 s2 j2 e2; do
  python3.11 -m pip wheel --no-deps -r "evolution/locks/$id.txt" --wheel-dir "$WH"
done
(cd "$WH" && sha256sum ./*.whl > SHA256SUMS)
```

其中 alibabacloud-tea、proxy-tools、jieba、rouge-score 可能只有源码分发。提前在构建区生成 wheel 并审计。q1、s1、j1 同样使用 Python 3.11。验证较旧的 e1 时需单独的 Python 3.12 和匹配的轮子。Hub 自身虚拟环境与 QwenPaw 执行动作的虚拟环境分开，均可由 q2 锁文件安装。

### ARSI 制品

[ARSI 上游](https://github.com/ARSI-LAB/ARSI) 在测试版本中包版本为 0.0.0，使用完整提交号区分。准备 Node 24.22.1 至 25 之前的独立可执行文件，测试使用 24.24.0。构建工具为 pnpm 11.22.0。注意 ARSI-Evaluator 是上游锁定的 Git 依赖，构建区应能访问相应镜像。

```bash
set -eu
export ARSI_COMMIT=772674874ca0dd1976f421563f2d2155f118719b
git clone https://github.com/ARSI-LAB/ARSI.git arsi-build
cd arsi-build
git checkout --detach "$ARSI_COMMIT"
test "$(git rev-parse HEAD)" = "$ARSI_COMMIT"
pnpm install --frozen-lockfile
pnpm build
test -f dist/src/index.js
tar -czf "../arsi-$ARSI_COMMIT.tar.gz" dist package.json pnpm-lock.yaml node_modules
cd ..
sha256sum "arsi-$ARSI_COMMIT.tar.gz" > "arsi-$ARSI_COMMIT.sha256"
```

确保交付目录包含 ARSI 的运行时资源及完整依赖。保留上游许可证和第三方声明，单独传送内部制品。可使用审计后的内部镜像替代上述拉取。Python 和 Node 介质的校验清单应通过独立可信渠道分发。注册时的提交号由运维声明，中心核验已安装的执行文件、构建脚本、包描述和锁文件摘要，不能替代对依赖供应链的审核。

## 2. 首次安装

以受控账户在独立目录准备源码、uv、Node、ARSI 和 Python wheel。示例假定代码位于 `/opt/ictpaw/current`，ARSI 已解压，所有路径使用绝对路径。安装脚本创建新目录，发现已存在的同名槽位或 Hub 环境时退出。不要将虚拟环境安装好后再移动。

```bash
set -eu
cd /opt/ictpaw/current
sha256sum -c SHA256SUMS
export WHEELHOUSE=/srv/ictpaw-media/wheels
(cd "$WHEELHOUSE" && sha256sum -c SHA256SUMS)
export ARSI_COMMIT=772674874ca0dd1976f421563f2d2155f118719b
export ARSI_HOME="/opt/ictpaw/arsi/$ARSI_COMMIT"
export NODE_BIN=/opt/ictpaw/node-24.24.0/bin/node
export BRIDGE_SLOTS=/opt/ictpaw/slots
export HUB_VENV=/opt/ictpaw/hub
bash deploy/install-offline.sh
```

脚本强制 uv 离线、禁止自动下载解释器、仅使用指定目录里的二进制包。脚本末尾启动各组件，包含 Make Skill 临时发布、原生 Batch 文件执行、正反评分、独立回放、ARSI 双轮策略。看到 `QUALIFIED` 后再开放管理入口。若安装中断，保留日志，换新的版本路径重试。不要覆盖已封存且仍被引用的目录。

### 验收与留档

在源码根目录使用计划运行 Hub 的服务账户执行。沿用上面的 `HUB_VENV`、`BRIDGE_SLOTS`。先依据已核对来源的 `SHA256SUMS` 验证文件。验收命令从临时目录启动一次独立的 Hub，检查身份权限、5 个执行组件、审批、发布、导出、运行与撤回。它使用回环接口、本地示例和临时数据库，测试结束后清理，不触碰已有的 Hub 用户或定时计划。

```bash
set -e
umask 077
cd /opt/ictpaw/current
sha256sum -c SHA256SUMS
"$HUB_VENV/bin/python" -B -m evolution.tests.acceptance --extended > "$HOME/ictpaw-check-$(date +%Y%m%d-%H%M%S).json"
```

标准错误显示进度。退出码为 0 且 JSON 中 `passed` 为真才算通过。记录含源码清单摘要、内核、解释器、Hub 版本、组件摘要及各项耗时。默认验证 `q2,s2,j2,e2,a1`，可通过 `EVO_SLOTS` 指定其他组合，临时 Hub 不读取运行中 Hub 的版本指针。省略 `--extended` 会跳过恢复、取消与真实分钟边界调度测试。验收不调用内网模型，模型与浏览器另按[测试记录](../evolution/VERIFICATION.md)复验。源码清单只用于核对文件，信任基准应来自独立核验过的 Git 提交或内网制品库。

## 3. 接入现有或新建 Hub

- 已有 Hub 可以直接从其解释器运行本仓库的 `python -m evolution`。保持原 `QWENPAW_HUB_DIR`、模型设置和数据目录。先停原进程，备份全部 Hub 数据。避免两个进程同时操作同一控制面。
- 新 Hub 使用独立账户初始化管理员，再用 Hub 自带用户管理创建第二名管理员。保留 R1 独立工作流时，在专门的 Hub 环境中按仓库首页 R1 说明执行预检和安装。执行槽位始终保留原版 QwenPaw。
- 服务用户应有代码、解释器、槽位和 ARSI 目录的读取及执行权限，并仅对自己的数据目录有写权限。安装脚本用 0700 创建槽位，安装账户与服务账户不同时需按本地权限模型授予对应服务组 `rX` 权限。禁止普通成员写入任何组件目录。

```bash
cd /opt/ictpaw/current
export HOME=/var/lib/ictpaw
export BRIDGE_SLOTS=/opt/ictpaw/slots
export QWENPAW_HUB_DIR="$HOME/hub"
export QWENPAW_WORKING_DIR="$HOME/work"
export QWENPAW_SECRET_DIR="$HOME/secret"
export QWENPAW_TELEMETRY_DISABLED=true
export UV_OFFLINE=1 PIP_NO_INDEX=1 HF_HUB_OFFLINE=1
# Only for a new Hub
/opt/ictpaw/hub/bin/qwenpaw hub --init-admin reviewer
/opt/ictpaw/hub/bin/python -m evolution --port 8088
```

本地打开 `http://127.0.0.1:8088/` 登录，点击「自进化中心」或访问 `/hub/evolution`。监听仅限回环地址。多机访问可在内网 TLS 反向代理下提供同源 Hub 入口，保留认证头、真实请求长度、WebSocket 和 Hub 自带安全设置。不要把未初始化的 Hub 暴露给网络。

可选的 [systemd 单元](ictpaw-evolution.service) 与 [配置模板](evolution.conf.example) 假设已创建 ictpaw 服务账户、数据目录及 `/etc/ictpaw/evolution.conf`。先核对路径、文件属主和原有 Hub 运行时，再通过现有变更流程启用。模板默认只允许回环网络，使用内网模型、Docker 或个人 Runtime 时按实际拓扑验证服务账户、隔离策略和必要地址白名单。systemd IP 过滤依赖宿主机支持，同时需在宿主和网络边界落实离线策略。脚本不会自行安装 systemd 服务或创建真实计划。

### 可选内网模型

管理员页面不能指定服务地址。配置 OpenAI 兼容的 `/v1/chat/completions`，由中心拼接 `/chat/completions`。示例如下。

```bash
export EVO_MODEL_BASE=https://10.0.0.20:8443/v1
export EVO_MODEL=local-instruct
export EVO_MODEL_REVISION=model-build-001
export EVO_MODEL_CA=/etc/ictpaw/intranet-ca.pem
export EVO_MODEL_KEY_FILE=/etc/ictpaw/model-key
```

仅支持内网或回环 IP 字面量，TLS 证书需包含目标 IP。模型密钥文件仅限服务用户读取。系统会跳过环境代理，拒绝 HTTP 跳转。回环测试可使用 HTTP，非回环场景默认必须使用 HTTPS。模型须返回 `prompt_tokens`、`completion_tokens` 和 `total_tokens`，三者必须相符。模型后端升级时同步更新修订号。旧任务遇到配置摘要变化会停止，需恢复原版本或重新提交。未配置模型时仍可完成纯规则闭环。

## 4. 独立升级

Python 适配器按目录封存。内置 q1、s1、j1、e1 仅为兼容性测试样例。生产升级使用未占用的 ID，可在服务器端维护独立目录 `/srv/next`。其中 `catalog.json` 是与 [内置清单](../evolution/catalog.json) 同结构的对象，`locks/<id>.txt` 每行锁定一个完整发行版本。示例的新 ID 复用已知的兼容版本，便于演练。

```bash
mkdir -p /srv/next/locks
printf '%s\n' '{"judge-next":["judge","py-openjudge","0.2.5","3.11"]}' > /srv/next/catalog.json
cp evolution/locks/j2.txt /srv/next/locks/judge-next.txt
/opt/ictpaw/hub/bin/python -m evolution.slots --catalog /srv/next --wheels "$WHEELHOUSE" judge-next
```

ARSI 升级时，把新构建和 Node 运行时放在独立只读路径。对另一个实测提交可运行以下命令。

```bash
/opt/ictpaw/hub/bin/python -m evolution.registry a2 \
  --source /opt/ictpaw/arsi/b6bf86e26a6f228ad0b32a5fba6b681fe6faaa6f \
  --revision b6bf86e26a6f228ad0b32a5fba6b681fe6faaa6f \
  --node /opt/ictpaw/node-24.24.0/bin/node
```

打开「组件管理」，只改要升级的一项并运行实测，核对版本和证据后由另一名管理员批准。当前默认组合保存在数据库，未激活过时按 `EVO_SLOTS` 的 paw、sop、judge、etch、arsi 顺序解析。已有任务、受管资产和定时模板保持原摘要。升级完成后可通过「继续优化」迁移资产，再重建定时模板。不要在线替换正在使用的解释器、构建或第三方目录。

## 5. 恢复与维护

- 数据位于 `$QWENPAW_HUB_DIR/evolution/evolution.db`。停服后连同 WAL、身份库、配置、凭据和引用中的组件目录备份。严格限定访问和保留期。
- 每个 Hub 只启动一个服务进程。后台使用排他文件锁和 SQLite 事务。排队任务保留，正在运行的任务遇到进程崩溃后标为中断，取消中的任务标为已取消。管理员核对模型网关实耗后手工重试，防止重复调用。
- 发布和回滚检查版本代次，旧候选不能覆盖较新的发布。回滚只改中心指针，不能撤销已下载的文件或已经发给模型的请求。
- 若新 Hub 版本不兼容，停服并恢复上一套 Hub 解释器和代码路径。原生 Hub 仍可沿用原启动方式。不要删除中心数据库或被旧版本引用的槽位。
