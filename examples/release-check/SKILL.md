---
name: release-check
description: 在 Hub SOP 工作流中按零件号核对已发布和已排产两份清单，并生成未排产附件。
---

使用 Hub SOP 工作流的离线工具集合。输入 released、scheduled 两个字符串数组。
从 scripts/release.batch.json 生成待审批版本，由管理员审批后运行。
在个人工作区试跑时，请使用单独的临时任务目录以免覆盖同名输出。请勿用 shell 或其他工具代替失败步骤。
