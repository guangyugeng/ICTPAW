# QwenPaw Hub PDF 文档中心与 MinerU 离线部署

**独立部署入口**　[官方 Hub 与扩展分离、夜间调度、版本切换和迁移](../platform/README.md)。新部署保持官方 Hub 和 Runtime 原样，用户从 `/hub/platform` 进入。 独立模式的夜间派发默认关闭，新 PDF 会保持排队，启用开关由「平台扩展」统一管理。独立模式下使用 `MINERU_EXCHANGE=/var/lib/ictpaw-platform/documents/pdf/exchange`，以下旧版路径只用于原安装。

适用于 openEuler 24.03、Linux 6.6、x86_64。先按 [Hub 容器手册](../docker/README.md)或[主机安装手册](../README.md)升级当前源码。原有 Hub、Runtime 和五个自进化组件沿用各自版本。新服务独立运行 Python 3.12、MinerU 4.5.6 和本地视觉模型，Hub 沿用 3.11。两侧仅共享一个任务交换目录。

**升级影响**　Hub 会接管个人聊天与工作区的 PDF 上传。请在切流前启动解析服务并验收。如果服务离线，PDF 留在队列，聊天只收到 Markdown 任务回执。不会回退到把原件交给模型自行 OCR。

## 操作流程

1. 在 Hub 打开个人工作区，点击「PDF 文档中心」。选择目标智能体并上传，或直接使用聊天附件、工作区文件上传。文件名、MIME 类型和前 1,024 字节中的 PDF 标记任一命中即进入检查。原件在文档中心下载。普通附件继续走原有接口。
2. 管理员在「调度设置」调整北京时间窗口和全站启动次数。默认 22:00 至次日 06:00，最多 50 次，含重试。单实例串行，模型网关有活跃请求时暂缓新任务。窗口结束或暂停后允许在途任务收尾。取消会撤回租约并通知解析进程退出。知识写入和重试不占用视觉推理配额。
3. 点击「逐页核对」对照原始表格与图片，查看图注、页码和块号。单独的 MD 适合看文字，保留插图请下载「图文包」并在同一目录解压。包内有跨页合并的 `markdown.md`、逐页 `pages.json`、`images/`、保留坐标及父子关系的 `middle_json.json`、`structured_content.json` 和推理回执。
4. 个人智能体使用 ReMe Light，须启用记忆检索和工作区内的相对 `digest_dir`。条目位于 `<digest_dir>/wiki/mineru-<文档号>.md`，素材位于同一智能体工作区根目录，以文档号区分。已入库表示正文读回一致。点击「检查索引」确认 ReMe 图谱已有对应索引节点，再在该智能体里用 `memory_search` 按文档号和问题检索。索引存在本身不能保证每个问题都能正确召回。
5. 管理员可在**本人**已入库文档的逐页视图展开「提交自进化中心」。提供两段可回查的脱敏原文、不同问题和标准答案，确认后才把样本写入管理员可见的任务记录。平台校验页码与原文，固定工具序列，比较基线、预置候选及内网模型改写，独立题验收。需已配置 [内网模型与组件](../../evolution/README.md)。结果从任务链接查看，通过另一位管理员审批后在「生效版本」试运行或回滚 `pdf-<文档号>`。优化对象是证据问答提示词。不会自动改写知识原文、全局聊天指令或模型权重。

## 准备离线介质

只在获准的制品区执行下载。使用与目标机兼容的 Python 3.12 和基础镜像，审查依赖及模型来源、许可证、再分发权限。以下目录均在 Git 工作树外。已具备介质时可直接校验。运行区不需要 npm、模型站点、外网 API 或下载密钥。

```bash
set -euo pipefail
media=/srv/ictpaw-build/mineru-media
mkdir -p "$media/wheels" "$media/models"
lock=deploy/mineru/requirements-linux-py312.txt
python3.12 -m pip wheel --no-deps -r "$lock" -w "$media/wheels"
python3.12 -m venv /srv/ictpaw-build/mineru-env
source /srv/ictpaw-build/mineru-env/bin/activate
python -m pip install --no-index --only-binary=:all: --no-deps --find-links="$media/wheels" -r "$lock"
python -m pip check
export MINERU_MODEL_BASE_DIR="$media/models" MINERU_TELEMETRY_DISABLED=1 HF_HUB_DISABLE_TELEMETRY=1
export MINERU_MODEL_SMALL_BACKEND=onnx MINERU_MODEL_VLM_ENGINE=llama-cpp
mineru-kit models download --tier standard --small-backend onnx --vlm-engine llama-cpp --source huggingface
MINERU_MODEL_SOURCE=local HF_HUB_OFFLINE=1 mineru-kit models verify --tier standard
(cd "$media" && find wheels models -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum >MEDIA.sha256)
```

可用已审核的内网镜像源，或在制品区改用 `--source modelscope`。4.5.6 的下载器按 basic、standard 列出模型资源。standard 获取 ONNX 和 GGUF 两组权重，解析时固定使用 **Advanced** 和 `image_analysis=True`。保留隐藏的模型完成标记。检查制品目录无凭据、无软链接，模型目录允许容器内 UID 10001 读取。权重和轮子不提交 Git。

构建机预先导入含 python3.12、venv、pip、libgomp 和必要 C++ 运行库的 openEuler 镜像。指定可信的不可变版本，在仓库根目录运行。封包脚本校验源码与介质清单，以断网方式构建，在断网容器中检查模型目录。使用独立可信渠道传递输出清单摘要。

```bash
export MINERU_BASE=internal/openeuler-python312:24.03-sp3
bash deploy/mineru/bundle.sh "$media" /srv/ictpaw-build/mineru-release
sha256sum /srv/ictpaw-build/mineru-release/SHA256SUMS
```

## 内网部署

将输出目录复制到目标机 `/srv/ictpaw-mineru`。先核对清单摘要、审阅配置，确认 Hub 已初始化数据目录、服务 UID 为 10001。以下按默认路径执行。如使用主机版 Hub，交换目录须与其数据根目录下的 `evolution/pdf/exchange` 一致，也可用 Hub 环境变量 `ICTPAW_MINERU_EXCHANGE` 和解析端的 `MINERU_EXCHANGE` 分别指定相同存储的挂载路径。需要本机支持原子重命名和文件锁的文件系统。

```bash
set -euo pipefail
cd /srv/ictpaw-mineru
sha256sum --strict --quiet -c SHA256SUMS
docker load -i worker.tar
source release.env
test "$(docker image inspect --format '{{.Id}}' "$MINERU_IMAGE")" = "$(cat image.id)"
install -d -o 10001 -g 10001 -m 0700 /var/lib/ictpaw/hub/evolution/pdf/exchange
chgrp -R 10001 models
chmod -R g+rX,o-rwx models
docker compose --env-file release.env -f compose.yaml config --quiet
docker compose --env-file release.env -f compose.yaml up -d --pull never
docker compose --env-file release.env -f compose.yaml ps
```

容器禁网、只读根文件系统，权重只读挂载，只能写交换目录及临时文件系统。不挂载 Hub 数据库、凭据、其他工作区或容器引擎。默认示例限制为 4 CPU、12 GiB 内存和 3 GiB 临时空间，按真实文档大小压测后调整。模型子进程每份文档结束后退出。生产应限制交换目录的宿主访问权，执行磁盘容量与日志保留策略。交换目录是可信边界，回执用于校验一致性，不具备独立硬件证明。

### 可选 GPU

`gpu.yaml` 是 Compose 覆盖模板。需另行验证匹配驱动、容器工具包及显存的 CUDA 镜像，包含同一 `worker.py`、同一版本 MinerU、ONNX Runtime、Torch 和本地 vLLM。制品区使用 `mineru-kit models download --tier standard --small-backend torch --vlm-engine vllm`，重新生成并核验清单。准备好独立 GPU 介质后配置 `MINERU_GPU_IMAGE`、`MINERU_GPU`、`MINERU_MODELS` 和 `MINERU_MEMORY`，以 `docker compose -f compose.yaml -f gpu.yaml up -d --pull never` 代替 CPU 启动命令。保持断网，先在测试交换目录实测。CPU 锁文件仅用于 ONNX 和 llama.cpp 组合。

## 验收、故障和恢复

- 先在独立测试 Hub 使用含两行不同数值、图注和合并单元格的脱敏 PDF。将测试窗口设为当前时间，三入口重复提交，应只有一个任务。核对原文、图表坐标、视觉页数、ReMe 读回及索引。恢复夜间窗口。在源码根目录以 Hub 解释器运行 `python -B -m unittest evolution.tests.test_documents`。对已下载的原件和图文包运行 `python -B -m evolution.tests.mineru_check 原件.pdf 图文包.zip`，会重算来源摘要并重新校验结构，无需再次推理。
- 仅处理个人 Hub 代理的 `console/upload`、`workspace/file-upload`、对应智能体路径和文档中心上传。已有文件、外部通道、直连 Runtime 和脚本写入不经过这些入口。按需关闭直连，另行导入存量文档。未自动扫描磁盘。
- 单份最多 64 MiB、1,200 页，代理另受 Hub 请求上限约束。拒绝加密或损坏的 PDF。单用户最多 100 份未完成记录。单任务租约上限 12 小时。结果包最多 256 MiB、展开 512 MiB、逐页正文合计 5 MiB。大文件应按章节切分。
- 无视觉覆盖、缺页、表格错位、图表缺图等结构检查不通过时，不发布。首次质检失败会用同一 Advanced 视觉流程重做一次并启用 OCR 识别文字，仍需全页视觉回执。二次失败转待复核。空白页及自动改分页的文档也可能被拦截。结构校验无法证明所有数字、图注或跨页对应关系在语义上正确，关键数据须对照原件。
- 缓存按租户、用户、Runtime 实例、智能体、原文摘要、解析器版本和策略版本隔离。模型或解析策略升级时同步更新两端 `PROFILE` 后再导入。失败或取消的重复文件在原任务上重试。ReMe 停机后每 5 分钟重试写入，已通过校验的包无需重新推理。「同步缓存」可在不重新推理的情况下从已校验图文包恢复条目和配图。若同名知识条目被人工编辑，保留修改并等待核对。管理员只能看全站计数，文档操作限所有者。
- 回退前暂停新任务，等待在途任务结束。停解析服务，备份整个 Hub 数据目录和关联工作区后按原 Hub 回退步骤恢复匹配版本。取消不等同于删除，原件、结果及知识条目会保留，应纳入单位的数据留存和销毁流程。
