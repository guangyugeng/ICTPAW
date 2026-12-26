## 用于 Hub SOP 的工作流

仅当用户希望在 Hub SOP 工作流中审批、复用时使用下面的兼容约定。为每个独立入口创建一个 scripts/*.batch.json。每份只包含 actions，每步只写 tool_name 和 arguments，顺序执行，最多 50 步。使用 args 引用参数、steps 引用已完成结果，不要将令牌或私密资料写进脚本。把样本数据换成参数。请在批准计划前向用户说明步骤和入口。

可选工具为 sop_filter(rows,field,equals)，返回 rows；sop_reconcile(released,scheduled)，返回 missing 和 count；sop_report(missing)，返回 text；read_file(file_path)，返回 text；write_file(file_path,content)。Hub SOP 运行时文件只限本次运行的附件，文件名不带目录。普通对话试跑文件工具仍操作所在工作区，试跑须使用独立的安全文件名。超出此范围的任务继续按普通技能流程处理，并说明无法直接纳入本版 Hub SOP。发布后仍须在 Hub 中提交发布审批。
