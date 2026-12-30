# QwenPaw Hub 独立扩展部署

生产入口为同机 HTTPS 反向代理后面的 `127.0.0.1:8088`。上游为只监听 `127.0.0.1:18088` 的官方 Hub。前端访问 `/hub/platform`，也可在登录后的 Hub 页面点击「平台扩展」。代理在返回首页 HTML 时加入口脚本，原版前端文件和安装目录保持原样。自带 CSP 阻止入口脚本时可直接访问扩展地址。

当前联调基线为 QwenPaw 2.3.1.post1，Linux x86_64。新部署不要向官方安装目录运行 `install.py`、`guard-self-call.py` 或合入旧 SOP 补丁。独立进程使用自己固定版本的依赖与仓库里的 SOP 代码。旧版入口 `python -m evolution` 仅供原安装维护。升级官方版本、升级扩展和切回旧版是三项不同的操作。

## 组件和故障边界

| 模块 | 本地持久数据 | 暂停后的行为 |
|---|---|---|
| Hub 适配器 `adapter` | 授权仅驻内存 | 成员模块等待重新授权，Hub 透传和管理员模块控制仍可用 |
| 公共调度 `scheduler` | 策略、变更记录、算力租约 | 停发自动任务，保留各模块队列 |
| 事件总线 `events` | 有序、按种类与业务键去重的数值事件 | 文档、知识、用量恢复后补发，SOP 扫描统计仅尽力投递 |
| 文档 `documents` | 私有原件、图文包、任务与证据 | 拒绝新 PDF，普通附件和会话仍走官方接口 |
| 视觉解析 `mineru` | 独立权重、临时交换目录 | 已上传 PDF 等待，不降级为纯文本 OCR |
| 知识 `knowledge` | 发布记录与索引核对 | 已通过质检的解析包保留，每 5 分钟重试发布 |
| 自进化 `evolution` | 评测、每日轨迹、策略、审批、版本 | 文档和知识继续工作，恢复后再提交或查看评测 |
| SOP `sop` | 独立工作流版本、运行与审批 | 停止扫描和操作，保留原流程 |
| 用量 `tokens` | 事件游标、用量与成本快照 | 恢复后按序追赶，评测结果仍在其源模块 |

模块清单位于 [modules.json](../../extensions/modules.json)。公开页面和 API 走最长路径匹配。内部接口使用私有目录中的 Unix 套接字，网关拒绝转发 `/internal/`。各模块独立进程、独立数据文件，通过 v1 接口交换信息。审批、人工复核与对应业务的事务仍在同一模块。控制库记录开关、版本及操作人。受管进程同属一个受信任系统账户，不能把进程分离当成抵御恶意插件的安全沙箱。禁止安装不受信任代码。网关本身是统一入口，停网关期间经它访问的页面会中断。

只有聊天附件和工作区上传接口经过 PDF 门禁。不要向终端用户开放 18088、个人 Runtime、内部端口或文件挂载。已有磁盘文件、其他通道、插件自行下载的 PDF 和后续官方新增上传路由需另行纳入治理。成员通过已登录的扩展接口调用后，适配器在内存保留最近一次凭据，最长 24 小时无活动过期。每次代理操作重新向 Hub 核验角色、归属和工作区代次。管理员审批权限沿用原业务。只访问已授权用户的默认工作区。关闭相关页面后可点「断开后台授权」，再次打开业务模块会重新授权。重启适配器后需重新打开业务模块。已入队的解析可以继续，写入 ReMe、轨迹同步和审批依赖有效授权与可用工作区。聊天模型仍由 Hub 管理，自进化使用运维单独配置的内网模型。

## 个人高耗流程自进化

本版在独立扩展中提供成员入口。需要一同更新网关、`evolution` 和 `sop`，保留原数据目录。先停写并备份扩展状态及工作区。首次启动时扩展在既有自进化库添加 `personal_*` 表。无需修改官方安装包、接入外部模型或打开夜间派发。运维可按原步骤切换版本，回退前同步备份已写入的个人技能、记忆和工作流。

1. 登录后先打开个人工作区，再从「平台扩展 → 智能体自进化中心」进入 `/hub/evolution/personal`。选择智能体，点击「扫描我的会话」。每页读取最近的 12 个原生会话。以登录用户、工作区代次、智能体和会话为界，逐轮读取原生 `qwenpaw_turn_usage`。输入和输出各计一次，缓存命中不重复累加。跳过失败、未完成、轮次缺失、无完整用量或用量冲突的会话。一段会话包含多个任务时，请先人工确认是否属于同一流程。
2. 合计满 10,000 Token 可生成一组私有草稿。低于门槛的记录只能用于复验。每个会话保留一个生成基线，重复操作不会重跑模型。默认在本机根据目标、末次要求、工具顺序和耗用分布整理，规则可能误判，应用前需核对。主动勾选精炼时只向运维设定的内网模型提交截断、规则脱敏后的任务及结果片段，最多一次。预算上限取原用量的五分之一与 2,400 中较小者，模型输出上限 384。用量不明时保留本地稿并标记待核实。自动遮蔽不能识别所有业务敏感内容。
3. 在「我的资产」逐项编辑、核对、应用。Skill 写入本人原智能体并关闭预加载。记忆写入 ReMe Light 的 digest 区域，需启用记忆搜索，读回确认不等于后续一定召回。固定 SOP 支持未排产零件差集、记录等值筛选，动作固定，运行时重新提供数据。应用后进入本人 SOP 草稿，提交并由其他管理员审核通过才可运行。审核只授权该流程执行，不发布给其他用户。其他流程为可逐步确认的人工清单，不执行模型生成的命令。
4. 重复任务可在「我的资产」直接运行已批准的 SOP，核对输入及结果。直接运行不调用聊天模型，参数与输出留存在原 SOP 运行记录中，遵循该模块的审核与查看权限。固定动作保留原手动执行方式。单独启用的个人 Python SOP 可在对话中自动匹配。启用后用同一智能体新建可比对话，在「节省复验」关联已扫描的会话，或选择该版本最近 50 条已完成运行中尚未核算的直接执行记录。只有确实未使用其他模型处理输入的直接执行，才应按零模型用量核算。
5. 每条复验仅计一次。本人确认任务范围、规模与交付要求可比，填写质量与依据。每次达标按基线减本次实际用量计算，未达标仅扣本次用量。每组再扣一次生成开销。未复验或生成成本未知的组不参与合计。这里显示 Token 估算，无法代表外部账单、硬件成本或人工时间。
6. 本人可直接发布已应用的原创资产，或先交给管理员一份独立共享稿。管理员可发布共享稿，也可依据固定动作或通用模板编写公开版。此管理入口不返回私有标题、记忆正文和对话。共享记忆须另写标题和摘要，发布前人工去除客户信息、标识符、示例值和内部路径。原有管理员的授权轨迹与 SOP 审批权限保持不变。
7. 指定接收人的登录名，对方需先访问过个人自进化页面，发布时绑定其 Hub 用户 ID。勾选全员则覆盖本 Hub，发布前请核对组织边界。接收人主动领取为指定智能体下的独立草稿，再核对并应用。领取的 SOP 仍走本人审批。收回共享稿不会自动撤回发布。本人或管理员可在「发布管理」撤回，已有独立副本保留。

原管理员页面仍在 `/hub/evolution`。独立扩展的旧轨迹策略自动选题也按同会话累计 10,000 Token 过滤，既有的管理员手动评测与旧部署维护命令仍独立运行。个人生成按需触发，不注册新调度。

## 个人 Python SOP

更新网关、自进化、SOP 及扩展环境。请从新版 q2 锁文件重新准备离线介质。独立的 [OpenSandbox 安装、镜像构建与验收](../python/README.md) 覆盖所需的服务端、离线 Python 镜像和平台配置。未配置时保留个人提取与编辑，无法运行代码。入口在个人自进化页和 SOP 中心。新表与原 SOP 使用同一数据库，升级前一并备份。

## 一、无外网介质与 Docker 部署

按 [基础介质手册](../docker/README.md) 第 2 节准备签核的 openEuler 24.03、Linux 6.6、Python 3.11 基础镜像，以及独立目录下的 uv、Node、ARSI、wheels 和 MEDIA.sha256。单独按 [MinerU 手册](../mineru/README.md) 准备 Python 3.12 镜像、模型和 worker 包。依赖、模型、业务数据和镜像均在源码仓库外流转。确认内网出口策略只放行已批准的服务。host 网络本身不会阻止公网访问。

制品机使用已提交的干净源码，预载基础镜像，以下路径和标签为示例。打包脚本按提交导出，离线构建三个镜像并执行独立验收，任一步失败都应停止发版。

```bash
export BASE_IMAGE=internal/openeuler-python311:24.03-sp3
bash deploy/platform/bundle.sh /srv/ictpaw-media /srv/ictpaw-p1 p1
export MINERU_BASE=internal/openeuler-python312:24.03-sp3
bash deploy/mineru/bundle.sh /srv/mineru-media /srv/ictpaw-mineru
sha256sum /srv/ictpaw-p1/DELIVERY.sha256 /srv/ictpaw-mineru/SHA256SUMS
```

把上述两个输出目录转入内网。先用独立渠道核对清单摘要和配置，再运行下列命令。新安装示例使用 UID/GID 10001。已有数据先执行迁移章节，勿重新初始化账户。按站点要求配置 SELinux 和反向代理，保留流式响应、WebSocket 和原始 Host。仅允许可信管理员访问引擎。

```bash
set -euo pipefail
umask 077
cd /srv/ictpaw-p1
sha256sum --strict --quiet -c DELIVERY.sha256
docker load -i images.tar
while read -r tag id; do test "$(docker image inspect --format '{{.Id}}' "$tag")" = "$id"; done <images.ids
install -d -o 10001 -g 10001 -m 0700 /var/lib/ictpaw /var/lib/ictpaw-platform
install -d -o root -g 10001 -m 0750 /etc/ictpaw/platform /opt/ictpaw/releases
for f in /etc/ictpaw/hub.env /etc/ictpaw/platform.env; do
  if ! test -e "$f"; then install -m 0600 /dev/null "$f"; fi
done
if ! test -e /etc/ictpaw/platform/releases.json; then
  printf '{}\n' >/etc/ictpaw/platform/releases.json
  chgrp 10001 /etc/ictpaw/platform/releases.json
  chmod 0640 /etc/ictpaw/platform/releases.json
fi
grep -q '^ICTPAW_RELEASES=' /etc/ictpaw/platform.env || echo ICTPAW_RELEASES=/run/ictpaw/releases.json >>/etc/ictpaw/platform.env
. ./release.env
base=(docker compose -p ictpaw-p1 --env-file release.env -f compose.yaml)
"${base[@]}" config --quiet
if ! test -f /var/lib/ictpaw/hub/control.db; then
  "${base[@]}" run --rm --no-deps --pull never hub qwenpaw hub --init-admin reviewer
  "${base[@]}" run --rm --no-deps --pull never -T -e "RUNTIME_IMAGE=$RUNTIME_IMAGE" hub python - <seed.py
fi
```

如已有上游 Hub，只启动 `"${base[@]}" up -d --pull never --no-build --no-deps platform`，使上游指向原版回环端口。需要新 Hub 管理个人容器时，先核准 Docker 引擎访问。以下叠加配置仅给 Hub 挂载套接字，rootful 引擎的访问权等同于宿主高权限。已有安装应在官方管理界面核对 Runtime 标签为本次的 `RUNTIME_IMAGE`、禁止拉取、关闭公开注册。

```bash
test -S /var/run/docker.sock
export DOCKER_GID=$(stat -c '%g' /var/run/docker.sock)
all=("${base[@]}" -f managed.yaml)
"${all[@]}" config --quiet
"${all[@]}" up -d --pull never --no-build --wait --wait-timeout 300
"${all[@]}" ps

cd /srv/ictpaw-mineru
sha256sum --strict --quiet -c SHA256SUMS
docker load -i worker.tar
. ./release.env
test "$(docker image inspect --format '{{.Id}}' "$MINERU_IMAGE")" = "$(cat image.id)"
export MINERU_EXCHANGE=/var/lib/ictpaw-platform/documents/pdf/exchange
export MINERU_MODELS=/srv/ictpaw-mineru/models
install -d -m 0700 -o 10001 -g 10001 "$MINERU_EXCHANGE"
worker=(docker compose -p ictpaw-vision --env-file release.env -f compose.yaml)
"${worker[@]}" up -d --pull never --no-build --wait
```

MinerU 默认断网，权重只读，只共享交换目录。独立停启用 `"${worker[@]}" stop mineru` 和 `"${worker[@]}" start mineru`。换版先排空在途任务，核对相同解析协议、模型、镜像 ID 与版本，再换标签并执行 `up -d --no-build --pull never mineru`。版本或推理回执不符合当前质检要求会被拒绝，跨协议需先升级文档模块。管理页只显示外管服务的状态。

将模型配置写入 `/etc/ictpaw/platform.env`，例如下列内网示例。仅对模型服务开放必要的目的 IP 和端口。凭据使用只读文件单独分发，宿主路径为 `/etc/ictpaw/platform/`，权限 root:10001 0640。更新环境变量后仅重建 platform 容器。无模型可验证管理、文档、知识及规则功能，无法验证真实模型评测。

```ini
EVO_MODEL_BASE=https://10.10.1.20:8443/v1
EVO_MODEL=internal-chat
EVO_MODEL_REVISION=site-r1
EVO_MODEL_CA=/run/ictpaw/intranet-ca.pem
EVO_MODEL_KEY_FILE=/run/ictpaw/model-key
```

## 二、主机安装与独立服务

适用于已有官方 Hub 的 openEuler 主机。使用独立的系统账户及组 `ictpaw-platform`，不要授予其读取 Hub 数据目录的权限。用官方环境运行 `qwenpaw hub --host 127.0.0.1 --port 18088`。以下以 root 在已验收、校验通过的源码目录操作，部署目录不可复用。准备的介质必须与目标 Python 及 CPU 兼容。实际安装只使用本机介质。

```bash
set -euo pipefail
getent passwd ictpaw-platform >/dev/null || useradd --system --user-group --home-dir /var/lib/ictpaw-platform --shell /sbin/nologin ictpaw-platform
install -d -m 0755 /opt/ictpaw /opt/ictpaw/modules /opt/ictpaw/releases /etc/ictpaw
install -d -m 0750 -g ictpaw-platform /etc/ictpaw/platform
WITH_EVALUATOR=1 bash deploy/platform/stage.sh /srv/ictpaw-media /opt/ictpaw/platform
if ! test -e /etc/ictpaw/platform.env; then
  echo ICTPAW_RELEASES=/etc/ictpaw/platform/releases.json >/etc/ictpaw/platform.env
  chmod 0600 /etc/ictpaw/platform.env
fi
if ! test -e /etc/ictpaw/platform/releases.json; then
  echo '{}' >/etc/ictpaw/platform/releases.json
  chmod 0640 /etc/ictpaw/platform/releases.json
  chgrp ictpaw-platform /etc/ictpaw/platform/releases.json
fi
install -m 0644 deploy/platform/*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now ictpaw-platform
```

平台默认仅允许回环地址，访问内网模型须通过 systemd drop-in 增加目的地址 `IPAddressAllow=`，模型凭据改用主机绝对路径。默认使用独立 MinerU 容器，交换目录按实际 UID 做专门授权。若选择管理页直接启停本机解析进程，须先停止同目录的外部解析服务，并在 `platform.env` 设以下变量。需要可用的 util-linux、非特权 user namespace 及网络隔离能力。子进程在 `unshare -Urn` 中运行。隔离启动失败时维持待处理状态，禁止去除断网限制。Python、模型和全部依赖均须已经独立离线安装。

```ini
ICTPAW_MINERU_PYTHON=/opt/mineru/venv/bin/python
MINERU_MODEL_BASE_DIR=/srv/ictpaw-mineru/models
MINERU_MODEL_SMALL_BACKEND=onnx
MINERU_MODEL_ONNX_DEVICE=cpu
MINERU_MODEL_VLM_ENGINE=llama-cpp
MINERU_MODEL_VLM_MAX_CONCURRENCY=1
OMP_NUM_THREADS=3
OPENBLAS_NUM_THREADS=1
MINERU_INTRA_OP_NUM_THREADS=2
```

### 公共调度独立于网关运行

默认每个模块由平台分别管理。若需网关停机时调度进程仍运行，可将任意 Python 模块交给同机 systemd 管理。例如配置 `ICTPAW_EXTERNAL_MODULES=scheduler`，多个名称用英文逗号分隔。由运维接管后，管理页展示状态，启停和更新改由 systemd 负责。切换前先停止相应受管模块，确保同一份数据只有一个写入进程。

```bash
bash deploy/platform/stage.sh /srv/ictpaw-media /opt/ictpaw/releases/scheduler-p1
ln -s /opt/ictpaw/releases/scheduler-p1 /opt/ictpaw/modules/scheduler
# 已更新 /etc/ictpaw/platform.env 中的 ICTPAW_EXTERNAL_MODULES
systemctl restart ictpaw-platform
systemctl enable --now ictpaw-module@scheduler
systemctl status ictpaw-module@scheduler
```

外管模块使用同一用户、私有运行目录和数据根。独立进程入口为各安装目录的 `venv/bin/python -B -m extensions.runner scheduler`，工作目录为对应 `source`。自进化服务需使用 `WITH_EVALUATOR=1`，并通过 `/etc/ictpaw/platform/evolution.env` 单独配置模型。替换外管版本时，先停对应单元，原子更新其专属软链接，再启对应单元。其他服务无需重启。仅使用受保护本机 Unix 套接字。环境不支持套接字时，内置托管模式可显式配置 `ICTPAW_LOOPBACK_PORT=23000`，私有接口用回环端口加清单中的 slot，平台启动时随机生成进程间凭据。仅适用于受信任独占宿主，请预留端口并阻止非信任本机程序占用。外管模式不使用此选项。

## 三、独立升级、切换和回滚

1. 在独立制品区校验目标提交、源码清单和离线介质。目标目录中的代码、解释器、执行槽和版本登记文件只允许运维写入。版本号不可复用。备份目标模块数据，包括 SQLite WAL。升级必须保持 v1 协议和数据向后兼容，涉及不可逆变更先停写并演练恢复。
2. 从**新源码**运行 `WITH_EVALUATOR=1 bash deploy/platform/stage.sh /srv/ictpaw-media /opt/ictpaw/releases/p2`。仅升级非评测模块可省略该变量并沿用当前执行槽。Docker 运行区须在相同架构、相同基础环境和相同绝对路径制备该目录，配置 `PLATFORM_GROUP=10001`。不要跨发行版搬运虚拟环境。只读挂载整个 releases 目录。
3. 将新标签**追加**到 releases.json 后原子替换，保留正在使用及准备回退的标签。主机和容器均使用宿主 `/etc/ictpaw/platform/releases.json`。下例中的 slots 为可选项。独立 MinerU 环境可额外指定绝对路径 `mineru_python` 和 `models`。
4. 进入「平台扩展」，点「刷新状态」，仅在目标卡片选择「切换版本」。服务端只接受已登记标签。切换会停止该模块，校验发布目录并启动新进程。协议、进程身份或健康检查失败时恢复原配置并尝试重新拉起。检查模块状态、日志和业务接口。可用「回退」切回上一标签。回退代码不会自动回滚数据库，受管开关与版本在平台重启后保留。

```json
{
  "p2": {
    "root": "/opt/ictpaw/releases/p2/source",
    "python": "/opt/ictpaw/releases/p2/venv/bin/python",
    "slots": "/opt/ictpaw/releases/p2/slots"
  }
}
```

官方 Hub 的升级只替换官方安装或镜像。先用隔离副本换新 Hub 和匹配的 Runtime，保留扩展版本。登录后点击「检查 Hub 接口」，该检查覆盖身份和运行环境列表。还需实际检查登录令牌、默认工作区、聊天和流式响应、附件、技能、记忆读写及索引。未来版本如改变相应协议、登录存储键、CSP 或上传路径，应先更新适配器、网关和契约测试再切流。保留旧版镜像及变更前快照。无需把扩展重新打入官方包。

## 四、旧数据迁移与回退

暂停调度，等待解析、发布、评测和审批写入结束，停止旧 Hub 和 worker 并备份整个旧数据卷及模型配置。使用新扩展的解释器在源码目录执行。目标必须是旧 Hub 目录以外的全新路径，父目录预先存在。systemd 首次启动可能自动创建状态目录，迁移到新路径后在停机状态切换。容器方式可将停机的旧卷快照只读挂载到迁移容器，另挂载独立输出目录。SQLite 备份要求快照完整，含未合并 WAL。

```bash
/opt/ictpaw/platform/venv/bin/python -B -m extensions.migrate \
  --hub /var/lib/ictpaw/hub --output /var/lib/ictpaw-platform-new
chown -R ictpaw-platform:ictpaw-platform /var/lib/ictpaw-platform-new
```

迁移复制评测、审批、SOP、PDF 队列、原件、成果、已发布引用和已有文档夜间设置。校验数据库及逐份文件摘要，失败时不发布目录。已存在的 ReMe 条目保留在对应个人工作区，官方控制库、用户和 Vault 继续由 Hub 管理。旧版 PDF 开关不再自动启用全平台调度。新事件和用量投影在各模块启动后补齐。切换前核对总数、抽样下载、个人归属与审批历史，停用旧端后切换状态目录和 worker 挂载。必要时停新服务，恢复同时间点的控制库、个人工作区和旧服务。切换后产生的新任务不能通过简单回退自动合并。

## 五、调度与验收

**统一夜间派发默认关闭。** 新安装、旧版迁移以及从早期默认开启的调度库首次升级时，平台保留时间窗口、配额、历史记录和待办队列，并将派发设为暂停。调度服务在线仅表示管理接口可用。暂停期间新 PDF 只排队，自动评测、SOP 扫描和定时索引检查不会启动。在途任务允许收尾，手动评测、已有知识检索和正常聊天照常可用。

需要恢复时，管理员进入「平台扩展 → 夜间算力调度 → 调整策略」，勾选「启用全平台夜间派发」并保存。以后重启沿用管理员的选择。仅调整时间和配额不会启用派发。文档中心的调度入口跳转至平台统一设置。

预设窗口为北京时间 22:00 至次日 06:00，并发 1，单窗最多启动 PDF 50 次、自动评测 25 次、SOP 5 次、索引核对 50 次，评测预算 600,000 Token。前台聊天、推理或流式 HTTP 请求活动时暂缓发放新租约。不会抢占在途推理。租约 120 秒超时，评测按预算预留、回执结算，异常过期保守保留已占预算。模块自己保存队列、判断业务条件和重试。公共服务负责并发、窗口和总量，不采集硬件实时显存。人工请求、知识发布重试、轻量轨迹同步及在线聊天不受这个夜间预算控制。

在独立测试目录运行以下命令。测试只使用临时数据，默认不加载 MinerU。冒烟测试中的损坏版本会触发预期的校验错误。真实 PDF 和内网大模型需要单独验收。

```bash
cd /opt/ictpaw/platform/source
export BRIDGE_SLOTS=/opt/ictpaw/platform/slots
sha256sum --strict --quiet -c SHA256SUMS
/opt/ictpaw/platform/venv/bin/python -B -m unittest extensions.tests.test_platform
/opt/ictpaw/platform/venv/bin/python -B -m extensions.tests.smoke
```

验收时使用两名成员和两名管理员。确认成员之间的 SOP 与 PDF 不可互见，管理员可以审批他人的流程。上传一份包含图注和合并单元格的已授权 PDF，重复上传应复用任务。确认处于预设窗口内也不会自动派发。仅在隔离测试环境中显式开启派发并调整测试窗口，核对原图、表格、页码及引用，确认 ReMe 写入读回和索引。停用文档服务，确认新 PDF 上传被拒绝且普通会话可用。恢复后核对历史记录。停调度并观察待处理任务，确认恢复后仅在允许时段开始。选用脱敏证据创建评测，人工复核后再发布。结束测试后关闭测试环境的派发。
