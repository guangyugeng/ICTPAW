# QwenPaw Hub 全组件 Docker 离线部署手册

**独立部署入口**　[官方 Hub 与扩展分离、夜间调度、版本切换和迁移](../platform/README.md)。新部署保持官方 Hub 和 Runtime 原样，用户从 `/hub/platform` 进入。 下文中的 `install.py` 和 `python -m evolution` 仅供旧部署维护和回退。

**PDF 文档中心另需[离线解析服务](../mineru/README.md)**。Hub 与 Runtime 镜像不包含 MinerU 及其模型。请在切流前单独准备并验收该容器，否则上传的 PDF 会等待解析。

**每日轨迹功能**随本分支源码和发行校验清单进入 Hub 镜像，重用现有 Node 和 PyYAML。构建中的离线安装脚本会做组件自检。更新源码后需重建镜像。现场上线前请另在测试成员的实际 Runtime 验收回环注册、历史读取、技能发布和撤回，详见[管理员操作](../../evolution/AUTOMATION.md)。

适用于 ICTPAW 的单机部署。宿主机基线为 openEuler 24.03 LTS SP3、Linux 6.6、x86_64、RPM/dnf，容器使用 Linux Docker Engine 和 Compose v2。运行区可完全断开公网。使用模型时，另需可达的内网推理服务。本文给出了部署模板和现场验收方法，已有的[宿主机测试记录](../../evolution/VERIFICATION.md)不能代替本次 Docker 验收。

**拿到离线包的运维人员**从[第 4 节](#import)开始。**首次制包**按第 1–3 节操作。**已有 Hub**先读[第 8 节](#recover)，保留原有数据、用户和版本引用，跳过首次初始化。下文命令使用 Bash，每段先确认当前机器和工作目录。

## 1. 明确要交付的组件

| 交付位置 | 组件与版本 | 现场通过条件 |
| --- | --- | --- |
| 宿主机 | Docker Engine、CLI、Compose v2、系统服务、网络与防火墙 | 服务启动，离线可载入两张 linux/amd64 镜像 |
| `ictpaw-hub` | Python 3.11、QwenPaw 2.3.1.post1、AgentScope 2.0.10、Docker SDK 7.1.0、控制台、R1 SOP、自进化中心 | 管理员登录，两个入口可见，单进程运行 |
| Hub 内 `q2` | 原版 QwenPaw 2.3.1.post1，Make Skill 和 Batch | 可生成受管 Skill，并执行导出的 Batch |
| Hub 内 `s2` | AgentScope 2.0.13 的 SOPEngine | 步骤回执、顺序和检查点一致 |
| Hub 内 `j2` | py-openjudge 0.2.5 | 正反例评分分别为 1、0 |
| Hub 内 `e2` | Etchplan 0.1.1 | 确定性自检能在 2 条留出记录上回放 |
| Hub 内 `a1` | ARSI `772674874ca0dd1976f421563f2d2155f118719b`、Node 24.24.0 | 双轮策略自检记录 9 个操作 |
| `ictpaw-runtime` | 同版个人 QwenPaw、R1 工具和技能同步接口 | 由 Hub 按需创建，成员工作区可读写，重建后数据保留 |
| 数据盘 | Hub 身份与凭据、个人工作区、SQLite、SOP、审批、审计、Token 记录、夜间计划 | 停机备份并完成一次隔离恢复 |
| 站点提供 | TLS 入口、内网 CA、组织模型及自进化模型，按需提供内部制品源 | 分别验证两条模型调用路径，出口审计无公网访问 |

五个执行组件由 Hub 拉起本地子进程，使用标准输入输出通信。四个 Python 槽位各有独立环境，ARSI 使用单独的 Node。前端资源随包提供。无需为这些组件分别发布端口，也无需另建 Redis、PostgreSQL 或定时任务容器。历史实验、外网 API、模型权重和可选浏览器都不属于运行必需项。PDF、表格实验的依赖另见[实验说明](../../experiments/README.md)，两张镜像不预装通用办公转换或 OCR 服务。

```text
内网浏览器 → 同机 HTTPS 反向代理 → 127.0.0.1:8088 → Hub + R1 + 自进化中心
                                                   ├─ q2 / s2 / j2 / e2 / a1
                                                   ├─ /var/lib/ictpaw（持久化）
                                                   ├─ 内网模型（两套配置）
                                                   └─ 本机 Docker Engine → 各成员 Runtime
Hub → 127.0.0.1:动态端口 → Runtime:8088
Runtime → 专用网桥网关:动态模型端口 → Hub 模型服务
```

- 本仓库的 [启动入口](../../evolution/__main__.py) 固定监听回环地址。Hub 使用 Linux host 网络，无 `ports` 映射。这样既能访问成员容器发布到宿主回环的端口，也能绑定模型服务的网桥地址。请留出 8088，停止原有同端口服务。个人容器仍使用独立网桥。
- [基础配置](compose.yaml)不挂载 Docker 套接字，适合只运行中心和手动导入 SOP。需要成员容器、会话技能同步时，叠加 [managed.yaml](managed.yaml)。**能调用 rootful Docker 套接字的 Hub 具有宿主机级控制能力**。仅在受信任的专用主机启用，限制管理权限和镜像来源，不给个人容器传套接字。只读挂载套接字也不能限制 API 写操作。受限环境可只用基础配置，此时不保证个人 Runtime 可用。
- 使用本机标准 Engine、不做 UID 重映射，Hub 与 Runtime 均使用 UID/GID 10001。共享同一信任域，避免把不互信的组织合并到同一实例。预留磁盘容纳两代镜像、介质、解包空间、工作区与备份。以试点并发量乘以每个 Runtime 的资源上限，再加 Hub、五个子进程和系统余量进行容量评估。上游默认每个 Runtime 为 2 CPU、4096 MiB 内存、1024 PID、512 MiB 共享内存，按压测调整并设置最大并发数。
- 在宿主机、Docker 守护进程、容器转发路径及上游边界落实出口控制。只允许必要的内网地址、回环、管理入口和模型网桥回连。检查代理、DNS、内网时间同步、IP 地址冲突以及 SELinux 审计。禁用公网更新、外部渠道、在线市场和自动拉取。离线变量与 `pull_policy` 不能替代网络策略。

## 2. 制品区准备

### 2.1 宿主机 RPM 和构建基础镜像

在与目标机发行版、架构和仓库快照相同的制品机工作。只在制品区从经批准的来源取包。按站点实际包名选择**一套**兼容的 Docker Engine、CLI、containerd、runc、Compose v2 插件和相应依赖，避免混装不同供应商的运行时。运行区还需 Bash、GNU coreutils、tar、curl、iproute、Python 3、RPM、dnf 和 systemd。可从已配置的 RPM 源导出，例如先用 `dnf provides '*/docker' '*/dockerd' '*/cli-plugins/docker-compose'` 确认包名，再运行下列命令。`dnf download` 需要制品机提供下载插件。

```bash
set -euo pipefail
: "${ENGINE_RPM:?填入 Engine 包名或 NEVRA}" "${CLI_RPM:?填入 CLI 包名或 NEVRA}"
: "${COMPOSE_RPM:?填入 Compose v2 插件包名或 NEVRA}"
mkdir -p /srv/ictpaw-host/rpms
dnf download --resolve --alldeps --destdir=/srv/ictpaw-host/rpms \
  "$ENGINE_RPM" "$CLI_RPM" "$COMPOSE_RPM" curl iproute python3 tar coreutils
(cd /srv/ictpaw-host && rpm -K rpms/*.rpm && sha256sum rpms/*.rpm > HOST.sha256)
```

如果目标机已有合格引擎，可省略主机 RPM 介质。另行保留厂商签名和信任根。在干净的同版测试机预演一次仅用本地 RPM 的安装，确认依赖闭合。

构建机另需 Git、BuildKit（本机 docker 驱动）、pip、编译工具、GNU tar、cmp、uv、Node、pnpm。先制备同架构的本地基础镜像。以下示例使用已载入且配置了内网 dnf 源的 openEuler 用户空间镜像，包名按发行版核对。若使用现成基础镜像，直接检查下列条件。运行机只导入最终镜像。

```bash
: "${OE_IMAGE:?已载入的 openEuler 镜像及固定标签}"
export BASE_IMAGE=ictpaw-oe311:sp3-r1
docker image inspect "$OE_IMAGE" >/dev/null
docker build --pull=false --build-arg "OE_IMAGE=$OE_IMAGE" -t "$BASE_IMAGE" - <<'BASE'
ARG OE_IMAGE
FROM ${OE_IMAGE}
USER 0
RUN dnf -y install python3 sqlite bash coreutils tar gzip shadow-utils \
      ca-certificates libstdc++ libgomp tzdata glibc-langpack-en \
 && dnf clean all && test -x /usr/bin/python3.11 \
 && groupadd -g 10001 ictpaw \
 && useradd -M -u 10001 -g 10001 -d /var/lib/ictpaw ictpaw
BASE
docker image inspect --format '{{.Os}}/{{.Architecture}} {{.Id}}' "$BASE_IMAGE"
```

基础镜像构建用到了 dnf 源。全隔离构建机可在制品区用 `docker image save -o base.tar "$BASE_IMAGE"` 导出，用可信摘要核验后在构建机 `docker image load -i base.tar`。保证无预设业务入口、无凭据、无旧虚拟环境，`/tmp` 可写。按实际 wheel 和 Node 链接需求补齐动态库。构建脚本检查 Python 3.11、SSL、SQLite JSON 函数和服务用户。

### 2.2 Python、Node 和 ARSI

从**已核验的仓库提交根目录**执行。先准备新的空介质目录。构建机的 Python ABI、glibc、架构要与基础镜像匹配。先按[制品准备说明](../README.md#arsi-制品)制作指定提交的 ARSI 压缩包，使用 pnpm 11.22.0 的冻结锁安装、构建，保留 `dist/src/index.js`、`package.json`、`pnpm-lock.yaml`、完整 `node_modules` 及内部符号链接。该提交的 Git 依赖 ARSI-Evaluator 也需可用。Node 允许 `>=24.22.1,<25`，下面使用独立的 Linux 可执行文件，不能复制版本管理器的启动脚本。

```bash
set -euo pipefail
export MEDIA=/srv/ictpaw-media-r1
mkdir "$MEDIA"
mkdir "$MEDIA/wheels"
sha256sum --quiet -c SHA256SUMS
for slot in q2 s2 j2 e2; do
  python3.11 -m pip wheel --no-deps -r "evolution/locks/$slot.txt" -w "$MEDIA/wheels"
done
python3.11 -m pip wheel --no-deps 'docker==7.1.0' -w "$MEDIA/wheels"
node --version
uv --version
install -m 0755 "$(command -v node)" "$MEDIA/node"
install -m 0755 "$(command -v uv)" "$MEDIA/uv"
rev=772674874ca0dd1976f421563f2d2155f118719b
cp "/srv/arsi-$rev.tar.gz" "$MEDIA/arsi.tar.gz"
(
  cd "$MEDIA"
  sha256sum arsi.tar.gz node uv wheels/*.whl > MEDIA.sha256
)
```

将上游归档放到命令所示路径，或调整 `cp` 的源路径。`MEDIA.sha256` 中的 `arsi.tar.gz` 对应上述固定提交。确认本地编译的 wheel 可在干净基础镜像安装。独立核验每批制品的来源、版本、签名或摘要，单独传递清单的可信摘要。Git 仅保存源码和模板。

## 3. 构建、验收与封包

在专用构建机使用干净 Git 检出、已导入的基础镜像和第 2 节介质。将 `TMPDIR` 指向有足够空间的本地磁盘。脚本使用当前提交，拒绝覆盖现有输出目录或同名本地镜像标签。每次重制请换版本号。

```bash
set -euo pipefail
export BASE_IMAGE=ictpaw-oe311:sp3-r1
export MEDIA=/srv/ictpaw-media-r1
export TMPDIR=/srv/ictpaw-build-tmp
mkdir -p "$TMPDIR"
(cd "$MEDIA" && sha256sum --strict -c MEDIA.sha256)
bash deploy/docker/bundle.sh "$MEDIA" /srv/ictpaw-r1 r1
cd /srv/ictpaw-r1
sha256sum --strict -c DELIVERY.sha256
python3 -c 'import json; assert json.load(open("acceptance.json"))["passed"] is True'
sha256sum DELIVERY.sha256
```

[打包脚本](bundle.sh)从 Git 导出核心清单，隔离未跟踪文件和实验目录。[Dockerfile](Dockerfile)使用本地 wheel，`--network=none` 运行安装步骤。基础镜像需提前载入，构建器也应切断公网。安装器先封存原版五槽位并输出 `QUALIFIED`，再在 Hub 和 Runtime 共用的应用环境执行 R1 补丁预检、安装、复核。Docker SDK 仅追加到 Hub，直接往 q2 执行槽位加包会破坏版本核对。个人 Runtime 首次启动按[入口脚本](runtime.sh)以默认设置初始化空工作区，使用 QwenPaw 的 `--accept-security` 参数。启用前请审阅其工具权限和运行隔离要求。

脚本利用无网络、无生产挂载的容器执行 `evolution.tests.acceptance --extended`，并检查 Runtime 内能找到 SOP 模块。完整交付目录应同时具有以下文件，脚本报错或缺少最终清单时请保留构建日志、修复原因后重新制包。

| 文件 | 用途 |
| --- | --- |
| `images.tar`、`images.ids`、`release.env` | 两张镜像，以及各自的镜像 ID 和版本化标签 |
| `compose.yaml`、`managed.yaml`、`README.md` | 运行模板与手册副本 |
| `source.tar`、`build.txt`、`MEDIA.sha256` | 对应核心源码、提交与基础镜像 ID、构建输入摘要 |
| `acceptance.json`、`DELIVERY.sha256` | 临时中心验收记录和整包校验清单 |

把整个目录及需要的 `ictpaw-host` 一起转入内网。通过独立可信渠道传递 `DELIVERY.sha256` 和 `HOST.sha256` 的摘要或签名。不要把生产密钥、用户数据、历史日志放入交付目录。保留原始介质和第三方许可记录，以便重建。

<a id="import"></a>
## 4. 内网主机安装与导入

以下示例使用有主机管理权限的运维账户。将交付目录放到 `/srv/ictpaw-r1`。全程保持公网断开。不使用 `docker pull`、在线安装器、`docker compose build` 或临时公网镜像做探测。

### 4.1 系统和引擎

```bash
set -euo pipefail
umask 077
cat /etc/os-release
uname -rm
df -h /var /srv
df -i /var /srv
ss -lntp | grep ':8088 ' || true
# 仅缺少引擎时执行以下 RPM 安装段。先核对 HOST.sha256 的可信摘要。
cd /srv/ictpaw-host
sha256sum --strict -c HOST.sha256
sha256sum rpms/*.rpm | LC_ALL=C sort | cmp - <(LC_ALL=C sort HOST.sha256)
rpm -K rpms/*.rpm
dnf --disablerepo='*' --setopt=localpkg_gpgcheck=1 install ./rpms/*.rpm
systemctl enable --now docker
docker version
docker info --format '{{.OSType}} {{.Architecture}} {{.DockerRootDir}}'
docker compose version
docker compose up --help | grep -E -- '--pull|--no-build|--wait'
docker system df
```

确认签名密钥已通过受信任渠道导入，结果没有 `NOKEY` 或签名失败。核对 Docker 数据盘空间和端口，已有引擎时从 `docker version` 开始核查。使用 `docker context show` 和 `docker context inspect --format '{{.Endpoints.docker.Host}}'` 确认本机标准套接字，排除指向远端守护进程的 `DOCKER_HOST`。在宿主机上按站点策略设置容器日志轮转。先确认支持本手册所用 Compose 参数。

### 4.2 介质校验与镜像导入

```bash
set -euo pipefail
cd /srv/ictpaw-r1
sha256sum DELIVERY.sha256
# 将上面结果与独立可信摘要比对，一致后继续
sha256sum --strict -c DELIVERY.sha256
cat build.txt release.env images.ids
python3 -c 'import json; assert json.load(open("acceptance.json"))["passed"] is True'
while read -r tag expected; do
  if id=$(docker image inspect --format '{{.Id}}' "$tag" 2>/dev/null); then
    test "$id" = "$expected" || { echo "本机同名镜像冲突 $tag" >&2; exit 1; }
  fi
done < images.ids
docker image load -i images.tar
while read -r tag expected; do
  test "$(docker image inspect --format '{{.Id}}' "$tag")" = "$expected"
  test "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$tag")" = linux/amd64
done < images.ids
mkdir -p /opt/ictpaw/releases
mkdir /opt/ictpaw/releases/r1
tar -xf source.tar -C /opt/ictpaw/releases/r1
(cd /opt/ictpaw/releases/r1 && sha256sum --quiet -c SHA256SUMS)
```

`source.tar` 为核心源码快照，完整相对链接从 `/opt/ictpaw/releases/r1/deploy/docker/README.md` 或仓库查看。实验档案需从仓库另取。对生产区来说，`MEDIA.sha256` 仅用于留档，`DELIVERY.sha256` 才是此次转运文件的校验清单。

### 4.3 在目标机独立复验

```bash
cd /srv/ictpaw-r1
set -euo pipefail
umask 077
. ./release.env
docker run --rm --pull=never --network none --read-only \
  --tmpfs /tmp:mode=1777 --tmpfs /var/lib/ictpaw:uid=10001,gid=10001,mode=0700 \
  "$HUB_IMAGE" python -B -m evolution.tests.acceptance --extended > target-check.json
python3 - <<'PY'
import json
r = json.load(open("target-check.json"))
assert r["passed"] is True
assert set(r["components"]) == {"paw", "sop", "judge", "etch", "arsi"}
assert all(c["exit_code"] == 0 for c in r["checks"])
print(r["kernel"], r["machine"], r["hub"], [c["name"] for c in r["checks"]])
PY
```

预期含 `transactions`、`hub`、`recovery`、`cancel`、`clock`。最后一项等待真实分钟边界，只操作临时数据库。该测试不访问实际 Docker 套接字、不验证成员容器、反向代理或内网模型。下面继续验收这些路径。

## 5. 首次启动

### 5.1 创建目录和首位管理员

仅用于新站点。先确认 UID/GID 10001 没有与宿主业务账户冲突，数据盘已挂载。采用绝对路径并让宿主和 Hub 容器内的 `/var/lib/ictpaw` 完全一致。Docker 守护进程解析成员工作区的**宿主路径**，使用不同路径会造成容器挂到空目录。避免用符号链接改变该路径。

```bash
set -euo pipefail
umask 077
cd /srv/ictpaw-r1
test ! -e /var/lib/ictpaw/hub/control.db
test ! -e /etc/ictpaw/hub.env
install -d -m 0700 -o 10001 -g 10001 /var/lib/ictpaw
install -d -m 0700 /etc/ictpaw
install -d -m 0750 -o root -g 10001 /etc/ictpaw/secrets
install -m 0600 /dev/null /etc/ictpaw/hub.env
. ./release.env
compose_base=(docker compose -p ictpaw --env-file release.env -f compose.yaml)
"${compose_base[@]}" config --quiet
"${compose_base[@]}" run --rm --no-deps --pull never hub qwenpaw hub --init-admin reviewer
```

在交互终端按提示设密码，禁止把密码放进命令行。此步骤仅初始化首位管理员，尚未启动服务。已经有账号的站点不得删除数据库重新初始化。若启用 SELinux，按本机策略给共享数据目录及只读凭据目录配置合适的容器标签，验证子容器也能写工作区。不要修改系统套接字标签、全局关闭 SELinux 或扩大为 777 权限。

### 5.2 启用个人容器并启动全组件

本节为全组件路径。请先确认已按第 1 节评估宿主机权限。仅在完成管理员初始化后启动，运行区无需执行 pip 或安装 Node。`seed.py` 使用上游的 `HubConfigStore.ensure` 在新库写入 `runtime.provisioner=docker`、`source=custom`、交付的 Runtime 标签、`pull_policy=never` 和关闭公开注册。已有配置不一致会停止并保留原值。`python -m evolution` 只接受 `--port`，运行时会读取已持久化设置。

```bash
set -euo pipefail
cd /srv/ictpaw-r1
. ./release.env
compose_base=(docker compose -p ictpaw --env-file release.env -f compose.yaml)
"${compose_base[@]}" run --rm --no-deps --pull never -T -e "RUNTIME_IMAGE=$RUNTIME_IMAGE" \
  hub python deploy/docker/seed.py
test -S /var/run/docker.sock
export DOCKER_GID=$(stat -c '%g' /var/run/docker.sock)
compose_hub=("${compose_base[@]}" -f managed.yaml)
"${compose_hub[@]}" config --quiet
"${compose_hub[@]}" run --rm --no-deps --pull never -T -e "RUNTIME_IMAGE=$RUNTIME_IMAGE" \
  hub python - <<'PY'
import docker, os
client = docker.from_env()
assert client.ping() and client.info()["OSType"] == "linux"
print("Engine OK", client.images.get(os.environ["RUNTIME_IMAGE"]).id)
PY
"${compose_hub[@]}" up -d --pull never --no-build --wait --wait-timeout 300
"${compose_hub[@]}" ps
```

只运行中心时，跳过本节全部命令，使用 `"${compose_base[@]}" up -d --pull never --no-build --wait --wait-timeout 300`，后续设置 `compose_hub=("${compose_base[@]}")`。不要把只启动中心记录为全组件通过。已使用 Docker 的站点如要移除套接字，请先停用个人运行环境。

**重新登录终端后**，全组件维护命令先恢复以下变量。使用相同项目名和相同的叠加文件，防止启动第二个 Hub。

```bash
set -euo pipefail
cd /srv/ictpaw-r1
. ./release.env
export DOCKER_GID=$(stat -c '%g' /var/run/docker.sock)
compose_hub=(docker compose -p ictpaw --env-file release.env -f compose.yaml -f managed.yaml)
```

## 6. 登录、代理和两条模型路径

### 6.1 检查入口

```bash
set -euo pipefail
url=http://127.0.0.1:8088
curl --noproxy '*' -fsS "$url/api/version"
for path in / /hub/evolution /hub/sop; do
  curl --noproxy '*' -fsS -o /dev/null -w "$path %{http_code}\n" "$url$path"
done
for path in /api/hub/evolution/me /api/hub/sop; do
  code=$(curl --noproxy '*' -sS -o /dev/null -w '%{http_code}' "$url$path")
  test "$code" = 401
done
```

站点首页及两个页面应返回 200，匿名受保护 API 返回 401。容器健康检查只验证自进化接口存在并拒绝匿名访问。**健康状态不能证明个人容器、模型或五个执行组件可用。** 在服务器本机打开 `http://127.0.0.1:8088/`，用首位管理员登录，创建第二位管理员和试点成员。远程电脑或手机上的 `127.0.0.1` 指向设备本身，使用站点内网 HTTPS 域名访问。

同机内网 Nginx 示例片段如下。将代理及其依赖 RPM、WebSocket 支持和证书随站点基础设施预置。替换域名、证书路径和上传限制，使用内网 DNS。`map` 放在 `http` 上下文。代理保留整个站点的根路径、授权头、请求长度和 WebSocket，禁止缓存身份与 API 响应。在 Hub 设置中同步外部访问地址和准确的可信代理 IP，代理先清理外部传入的转发头。只向允许的内网网段开放 443。

```nginx
map $http_upgrade $ictpaw_connection {
    default upgrade;
    ''      close;
}
server {
    listen 443 ssl;
    server_name paw.intra.example;
    ssl_certificate     /etc/nginx/tls/paw.crt;
    ssl_certificate_key /etc/nginx/tls/paw.key;
    client_max_body_size 32m;
    location / {
        proxy_pass http://127.0.0.1:8088;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header Forwarded "";
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $ictpaw_connection;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 600s;
    }
}
```

在合并站点配置后运行 `nginx -t`，通过后按维护流程重载。检查浏览器证书链、登录、流式会话、文件上传和下载。代理若在独立容器中，默认网桥下的回环地址无法连接宿主 Hub。本例使用宿主机代理。

### 6.2 成员聊天使用 Hub 组织模型

1. 管理员在 Hub 设置中核对默认运行后端为 Docker、镜像源为自定义、镜像标签与 `release.env` 一致、拉取策略为 `never`。根据主机容量设置 `capacity.max_running_runtimes`。保留第二位管理员的审批权限。
2. 在模型管理中创建组织连接，填入内网服务地址、协议、凭据和配额范围。例如 Chat Completions 选择 `chat`，使用服务提供的基地址。内网 CA 需受 Hub 发起请求时使用的 HTTP 客户端信任，必要时在构建区更新信任链后重制镜像。不要关闭 TLS 校验。
3. 发布准确的上游模型 ID，指定可用成员、输入输出上限、默认模型、预算和时区。停用不需要的外部连接，验证普通成员不能修改组织凭据。配置对应 `/api/hub/admin/model-connections`、`/api/hub/admin/models`、`/api/hub/admin/model-policy`。
4. 用试点成员发送一条脱敏短消息，在网关和 Hub 用量页核对模型、成功回执及 Token。平台通过专用网桥给 Runtime 注入内部模型 URL 和令牌。无需把组织密钥写入成员镜像或公开网桥端口。只允许该网桥到所需监听地址，拒绝成员间互访和未授权出站。

### 6.3 自进化中心使用运维指定的模型

纯规则、Make Skill、Batch、评分及回放可以在无模型时验收。需要真实推理时，将内部 CA 和单行密钥经安全渠道分别放到 `/etc/ictpaw/secrets/intranet-ca.pem` 和 `/etc/ictpaw/secrets/model-key`，属主 root、组 10001、权限 0640。把下列内容**合并**到宿主 `/etc/ictpaw/hub.env`，用站点实值替换示例，禁止把密钥本身填入此文件。

```dotenv
EVO_MODEL_BASE=https://10.0.0.20:8443/v1
EVO_MODEL=local-instruct
EVO_MODEL_REVISION=model-build-001
EVO_MODEL_CA=/run/ictpaw/intranet-ca.pem
EVO_MODEL_KEY_FILE=/run/ictpaw/model-key
```

[模型适配器](../../evolution/model.py)接收内网或回环 **IP 字面量**，不使用域名、代理或跳转。非回环默认 HTTPS，证书的 IP SAN 必须匹配。程序在基地址后追加 `/chat/completions`。不需要密钥时省略密钥路径，勿与 `EVO_MODEL_KEY` 同设。模型须支持非流式请求、`max_tokens`、`finish_reason=stop`，并返回非负整数用量，满足 `prompt_tokens + completion_tokens = total_tokens > 0`。更新模型时同步修订号，避免旧任务误用新模型。

```bash
# 先排空任务并处于维护窗口。修改 env_file 后需重建容器。
"${compose_hub[@]}" up -d --no-build --pull never --force-recreate --wait --wait-timeout 300
"${compose_hub[@]}" exec -T hub python -c 'from evolution.model import identity; print(identity())'
# 仅在授权内网推理后执行，下面的命令会真实消耗 Token
"${compose_hub[@]}" exec -T hub python -m evolution.tests.evaluate --model evolution/examples/triage-v4.json
```

`identity()` 只检查配置。工单样例的任务预算为 48,000 Token，实际调用另受网关限制。`review` 表示达到送审条件，`blocked` 表示候选未达标。评估程序不会批准发布。该调用直接访问 `EVO_MODEL_BASE`，应在模型服务端另设硬配额，分别核算成员聊天与自进化中心的用量。

## 7. 断公网验收清单

先禁用不必要的正式计划和外部渠道，在测试站点使用合成数据。每行分别记录通过、失败或未启用，并附脱敏证据。

| 检查项 | 操作与预期结果 |
| --- | --- |
| 身份与权限 | 登录管理员后进入 `/hub/evolution`，组件接口 `/api/hub/evolution/components` 应有 `worker=true`，五个槽位可用。成员访问该 API 应返回 403。 |
| 组件闭环 | 在组件管理验证当前组合，确认五项均通过。导入 `evolution/examples/skill.json`，检查训练与留出分离、自审被拒、第二位管理员审批、导出 Skill 与 Batch、回滚和审计记录。只在测试资产上执行。 |
| 个人环境 | 新成员登录并进入会话。检查下方命令输出，Runtime 来自指定镜像，8088 仅发布到回环随机端口，网络禁用 ICC。成员在工作区写入无敏感内容的文件，停止、重启后仍可读取。另一成员无法读取。 |
| R1 SOP | 在 `/hub/sop` 按[排产示例](../../README.md#从一个例子开始)导入 `examples/release-check/scripts/release.batch.json`，管理员验收后下载结果，应含 P-002、P-003。再测试同步已启用的工作区技能，确认没有重复草稿。 |
| 模型与成本 | 按第 6 节分别核对成员聊天和中心评估。记录模型修订、输入和输出用量、失败原因，区分真实计量与规则执行。 |
| 夜间调度及恢复 | 查 `target-check.json` 中的 `clock`、`cancel`、`recovery`。计划使用 UTC+8。测试不需创建生产计划。停服前排空请求，重启后检查队列、审批和历史资产。 |
| 全离线复启 | 在无外网、无在线镜像源的目标机重启服务和试点 Runtime。核对引擎、工作区、两类入口与模型路由。同时查看出口防火墙、DNS、代理与 Docker 日志。出现公网请求尝试时定位发起方并治理后重测。 |

```bash
"${compose_hub[@]}" exec -T hub python -m evolution.tests.evaluate evolution/examples/sop.json
docker ps -a --filter label=io.qwenpaw.hub.managed=true \
  --format 'table {{.Names}}\t{{.Image}}\t{{.Ports}}\t{{.Status}}'
docker network ls --filter name=qwenpaw-hub-
# 选定试点容器与对应网桥，避免输出完整 inspect 中的令牌
: "${RUNTIME_ID:?试点容器 ID}" "${HUB_NET:?专用网桥名}"
docker inspect --format '{{.Image}} {{json .NetworkSettings.Ports}}' "$RUNTIME_ID"
docker network inspect --format '{{json .Options}} {{json .IPAM.Config}}' "$HUB_NET"
docker exec "$RUNTIME_ID" sh -c 'test -w "$QWENPAW_WORKING_DIR" && test ! -S /var/run/docker.sock'
```

预期 `com.docker.network.bridge.enable_icc` 为 `false`。网桥需要可用的私有 IPv4 网关。上游 `/api/hub/healthz` 会按用户状态创建或启动个人环境，不适合做匿名探针。验收时保留清单摘要、Git 提交、两张镜像 ID、服务版本、五槽位摘要、各测试结果及出口审计结论。严禁导出完整容器环境、请求授权头或未脱敏模型数据。

<a id="recover"></a>
## 8. 备份、升级和回退

### 8.1 已有 Hub 迁移

先清点旧 Hub 的根目录、工作目录、密钥目录、备份目录、绝对路径、服务用户、原始版本、已启用组件和 Runtime 镜像 ID。若系统已有不同的路径、SELinux 策略、UID 或多个环境，先在隔离副本中验证迁移，调整绑定和环境变量，确保容器和 Docker 宿主路径一致。上游数据库保存的个人运行路径不会因为修改环境变量而自动重写。已有 Hub 使用原数据和凭据，不重新初始化或执行 `seed.py`。停止原服务、禁用其自动拉起后再接管，一个数据目录只允许一个 Hub 进程。旧控制库若提示 schema 不兼容，应恢复原版本并验证迁移办法。

### 8.2 冷备份

由管理员暂停接单、停用需要冻结的计划，记录原状态，等在途调用结束并停止成员 Runtime。保存引用中的**所有**旧镜像和槽位，尤其是已固定旧镜像 ID 的 Runtime。下列示例按本文默认路径执行。备份位置应位于受限且加密的独立存储，包含高敏感凭据。

```bash
set -euo pipefail
umask 077
backup=/srv/ictpaw-backups/$(date +%Y%m%d-%H%M%S)
mkdir -p "$backup"
cp build.txt images.ids release.env compose.yaml managed.yaml "$backup/"
"${compose_hub[@]}" stop -t 120 hub
docker ps --filter label=io.qwenpaw.hub.managed=true
# 确认本实例没有运行中的写入者后再继续
tar --xattrs --acls --selinux --numeric-owner -C / -cpf "$backup/state.tar" \
  var/lib/ictpaw etc/ictpaw
(cd "$backup" && sha256sum state.tar build.txt images.ids release.env compose.yaml managed.yaml > BACKUP.sha256)
tar -tf "$backup/state.tar" >/dev/null
# 仅做例行备份且不升级时，使用原配置恢复服务
"${compose_hub[@]}" up -d --pull never --no-build --wait --wait-timeout 300
```

不可遗漏 `hub/control.db`、`hub/secrets/.vault_key`、`hub/runtimes/`、`hub/evolution/evolution.db`、`hub/sop/workflows.sqlite3` 及相关 WAL、SHM、work、secret、deps。另行保存完整旧交付介质、站点 TLS、代理配置和其他外置挂载。将备份清单摘要和介质分开保管。

### 8.3 升级和恢复演练

1. 用新标签制包，在新目录按第 4 节校验并载入。先用隔离的停机副本验证旧任务、账号、技能、附件和版本摘要能被新镜像读取。旧资产依赖旧槽位时，按[独立升级说明](../README.md#4-独立升级)保留旧 ID 和内容，用新 ID 加入新版本，重新构建镜像。不要在运行中的只读容器内覆盖组件。
2. 完成冷备并停止旧服务。在新交付目录重建第 5 节的 Compose 变量（把命令中的 r1 换为新版路径），沿用 `-p ictpaw`，用 `up -d --pull never --no-build --wait --wait-timeout 300` 启动。已有 Hub 仍持有数据库里的 Runtime 策略。管理员选择新标签，保留 `custom` 和 `never`，先重建一个试点 Runtime，确认实际镜像 ID、工作区和 SOP 同步，再分批重建。普通重启可能沿用旧镜像 ID。
3. 应用回退时先停新服务。若数据库和槽位仍兼容，可恢复旧交付目录、旧模型修订及 Runtime 策略，使用原标签重建试点并验收。若数据结构已变化，按下列方法恢复同一时点的完整快照。恢复快照会撤回该时间点之后的数据，先封存当前状态。
4. **恢复演练优先在隔离空机进行**。禁用真实模型出口和外部渠道，避免恢复后自动运行正式计划。恢复机使用相同绝对路径、UID/GID，先加载备份对应的镜像。以下命令由 root 运行，要求目标路径不存在，禁止覆盖生产目录。

```bash
set -euo pipefail
: "${backup:?指定已核验的备份目录绝对路径}"
(cd "$backup" && sha256sum --strict -c BACKUP.sha256)
test ! -e /var/lib/ictpaw && test ! -L /var/lib/ictpaw || exit 1
test ! -e /etc/ictpaw && test ! -L /etc/ictpaw || exit 1
tar --xattrs --acls --selinux --numeric-owner -C / -xpf "$backup/state.tar"
python3 - <<'PY'
import os, sqlite3
os.setgroups([])
os.setgid(10001)
os.setuid(10001)
from pathlib import Path
root = Path("/var/lib/ictpaw/hub")
for rel in ("control.db", "evolution/evolution.db", "sop/workflows.sqlite3"):
    path = root / rel
    assert path.is_file(), path
    con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        assert con.execute("PRAGMA quick_check").fetchall() == [("ok",)], path
    finally:
        con.close()
    print(rel, "ok")
PY
```

在恢复站点确认目录权限与安全标签、`.vault_key`、套接字组号、模型地址和待运行计划。按原交付版本重建 Compose 变量并启动，复验第 7 节。核对中断任务与模型网关的实际计量后再决定重试，防止重复扣费。中心的资产回滚仅改变受管版本指针，不能撤销已导出的文件或已发出的模型调用。

## 9. 按症状排查

```bash
"${compose_hub[@]}" ps -a
"${compose_hub[@]}" logs --tail 150 hub
journalctl -u docker --since '15 minutes ago' --no-pager
df -h /var /srv
df -i /var /srv
```

日志限授权运维查阅，外发前脱敏。

| 现象 | 优先检查与处理 |
| --- | --- |
| 构建访问外网、找不到基础镜像 | 确认 Docker 上下文、本机 BuildKit 驱动、架构和 `BASE_IMAGE` 标签。核对内网基础镜像已加载，避免外部 Dockerfile frontend 或远程 builder。 |
| 缺 wheel、ABI 或动态库错误 | 核对四份锁、额外的 Docker SDK、CPython 3.11 和 glibc。回制品区补齐并重制。不要在目标机联网修包。 |
| ARSI 无法启动、组件显示 invalid | 检查 Node 的实际版本和可执行权限、ARSI 归档层级、pnpm 符号链接、只读路径和槽位摘要。先在隔离验收容器运行 `python -m evolution.flow`。 |
| 8088 不通或重启循环 | 查端口占用、原 systemd 服务、数据目录权限、控制库和 SELinux。先在宿主查回环，再查 TLS 代理，避免重复启动。 |
| 管理页有响应但个人环境不可用 | 复跑 SDK 探测，核对套接字 GID、Engine API 兼容性、默认后端、可用内存、并发上限和站点授权。不要用特权模式绕过权限。 |
| 镜像已加载仍报缺失 | 比对 `images.ids`、当前策略和被固定的镜像 ID。加载旧镜像或在管理员确认后重建该 Runtime，保留数据目录。 |
| 空工作区、同步 502/503 | 核对同路径挂载、成员目录属主、网桥网关、模型监听端口及防火墙。查 `hub/runtimes/<id>/logs/app.log`，确认两端均应用 R1。 |
| 401、403、409、413 | 依次排查登录态、管理员资格、版本冲突或自审、请求长度。自进化 POST 要求 JSON、有效 Content-Length，最大 200000 字节。 |
| 模型 TLS 失败或无用量 | 分别检查两条模型路径、IP SAN、CA、密钥权限、服务端修订和用量字段。`blocked` 需查看留出评分与失败样本。 |

## 10. 现场交接记录

| 项目 | 填写内容 |
| --- | --- |
| 发行与环境 | 日期、站点、负责人、Git SHA、内核、Engine、Compose、架构 |
| 完整性 | 独立核验的交付摘要、镜像 ID、组件摘要与源介质保存位置 |
| 验收 | 目标机验收 JSON、角色与审批、个人容器、SOP、模型计量、离线复启和出口审计 |
| 恢复 | 快照时间、备份摘要、恢复耗时、已验证的上一版本、未通过项与责任人 |

### 核对依据

- 仓库内的[组件清单](../../evolution/catalog.json)、[安装器](../install-offline.sh)、[验收程序](../../evolution/tests/acceptance.py)及[接口说明](../../evolution/API.md)。
- 对应上游提交的 [Docker Runtime](https://github.com/agentscope-ai/QwenPaw/blob/1810938888e16c0362632ad46ef8753db2788974/src/qwenpaw/hub/docker_provisioner.py)、[配置存储](https://github.com/agentscope-ai/QwenPaw/blob/1810938888e16c0362632ad46ef8753db2788974/src/qwenpaw/hub/config.py)和[控制面](https://github.com/agentscope-ai/QwenPaw/blob/1810938888e16c0362632ad46ef8753db2788974/src/qwenpaw/hub/control_app.py)。
- Docker 官方的 [Host 网络](https://docs.docker.com/engine/network/drivers/host/)、[守护进程安全](https://docs.docker.com/engine/security/)、[Compose up](https://docs.docker.com/reference/cli/docker/compose/up/)、[镜像导出](https://docs.docker.com/reference/cli/docker/image/save/)和[镜像导入](https://docs.docker.com/reference/cli/docker/image/load/)。网页仅作制品区核对参考，运行时不需要访问。
