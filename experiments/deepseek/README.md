# DeepSeek 文档与中心实测复现

[查看全部结论和口径](../README.md) · [结构化汇总](summary.json) · [中心任务](current/out/jobs) · [取证代码](cases.py)

## 数据与方法

模型回执返回 `deepseek-flash`。本次使用 Chat Completions，温度 0，关闭思考。文档回答上限 384 Token。实验日期按北京时间记录，JSONL 中的 utc 使用零时区。逐次记录模型、时间、耗时、请求标识散列、输入与回答摘要和 API usage。文档记录含实际回答，中心日志只保留评测和计量所需信息。请求标识已散列，离线校验能复算账目，不能独立向模型厂商验证历史账单。

| 目录 | 内容 | 请求 |
|---|---|---:|
| [docs](docs) | 43 组主实验，先生成完整题目、参考字段与材料摘要，再交替执行全文与精简 | 86 |
| [archive](archive) | 另用 NASA 旧版矩阵 99 行，5 组、每行一次，两边共用同一列号问题 | 10 |
| [followup](followup) | 看到初测失配后追加 G08、P14、M04 的格式约束，每组只重试精简侧一次 | 3 |
| [current](current) | Hub 任务、提案、留出、试用、发布与撤回 | 185 |

- 数据来源见 [8 份 PDF 清单及摘要](../field/out/sources.json) 和 [旧版网页清单及摘要](../field/out/revisions.json)。规范、培训材料、制度与会议文件使用不重叠的页段。修订公告前 3 页按页处理，后续 70 页按跨页归并后的 156 行对照表处理。对照基线发送完整页段或原表两侧的完整行，精简侧只保留定位线索、段号、必要的邻近行或条文前 24 字。模型未接收评分参考数组。
- 问题和选材规则针对已知文档编写，部分参考来自相同源文件的本地解析。该实验测量指定业务字段的查证与格式遵循，未评测未知 PDF 的通用阅读能力。修订表 3 个异常条号见 [例外说明](../README.md#业务核对)。批处理核对结构化输出，不替代原文语义审查。
- 复测只改格式说明，原始回答仍在 docs。补测和保守口径在主实验后追加。主实验、补测、复测和历史记录分别存放，首轮与复测没有择优拼接。复测后按整组新回答替换旧回答，所有复测消耗照计。
- 文档请求通过 [paired.py](paired.py) 直连 API，中心通过 [live.py](live.py) 的本机临时转发器使用同一模型。二者独立计量。中心使用 [field/src](../field/src) 的原有业务测试，没有改生产服务。ARSI 的提案和候选使用模型与人工规则，OpenJudge 按严格匹配打分。训练、留出和发布后样本在各自任务内核对摘要。跨任务有复用，不应相加当作独立业务样本。

## 离线复核

以下命令在 ICTPAW 仓库根目录执行。仅核算历史记录不需要 API 密钥，不读取企业数据，不产生网络请求。

```bash
python3 -B experiments/check.py
python3 -B experiments/deepseek/verify.py
python3 -B experiments/deepseek/test_reconciliation.py
```

验证器按原始回答重算逐项得分，检查每组两边的完整性、唯一请求、缓存守恒、中心账本、留出隔离、试用撤回和 316 个批处理结果。测试还故意修改回答、回执、得分和撤回状态，验证校验器能拒绝被破坏的记录。历史汇总和报告可从本次冻结记录重新生成。不要把报告模板的本次结论直接应用到其他运行。

## 准备公开材料

使用 Python 3.12、PyMuPDF 1.26.6、Poppler 25.03.0。先创建独立工作副本，以下命令应从仓库根目录开始。下载命令仅供联网准备机使用。内网环境可预置相同原件后移除 `--download`。外部站点发生变更或摘要不符时停止复现，不能混用不同版本。

```bash
mkdir -p experiments/.runs
cp -R experiments/field experiments/.runs/public
base=experiments/.runs/public
python3 "$base/src/sources.py" --download
python3 "$base/src/read_sources.py"
python3 "$base/src/revisions.py"
python3 -B experiments/deepseek/run.py --sources "$base"
```

最后一步本地重建 99 个文档请求并与归档摘要比较，没有付费调用。保留 input 和 work.json 在工作区。该目录已被 Git 忽略。请勿把自有办公材料混入公开实验。

## 重新执行中心与模型

必须使用完整仓库，以及已安装的临时 Hub 和独立组件版本目录，参见 [组件环境](../field/README.md#重跑中心)。将 `HUB_PY` 指向 q2 虚拟环境内的 Python，`BRIDGE_SLOTS` 指向包含 q2、s2、j2、e2、a1 的目录。记录的基础提交为 [28f1cc6](https://github.com/guangyugeng/ICTPAW/tree/28f1cc61c6a6a74583b8785a02a15df67111a01d)。每次使用新的目标目录。

```bash
python3 -B experiments/deepseek/run.py --sources "$base" --local-only --dest experiments/.runs/local-01
```

以下命令会向 DeepSeek 发送固定的公开材料并产生实际费用。运行时从隐藏输入或环境变量 DEEPSEEK_API_KEY 读取密钥。不要把密钥作为命令参数。转发器只在回环地址监听并使用随机临时凭据，真实密钥仅用于模型端点。脚本不接受自定义外部目标。累计达到 360 个请求或已返回用量达到 400,000 时停止发出后续请求，在途请求仍可能完成。

```bash
python3 -B experiments/deepseek/run.py --sources "$base" --live --dest experiments/.runs/api-01
python3 -B experiments/deepseek/verify.py --root experiments/.runs/api-01 --sources "$base"
```

模型版本、服务端缓存、模型提案和得分可能变化。复现脚本把本次使用的测试入口串联起来，重跑结果另存，保留原归档。新一轮只有通过完整对账后才写入汇总。不要以旧结果替代新测量。
