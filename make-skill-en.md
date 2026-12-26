## Workflows for Hub SOP

Use this profile only when the user asks for a reviewable Hub SOP. Create a separate scripts/*.batch.json for each entry point with 1–50 sequential actions. Each action uses only tool_name and arguments. Use args references for inputs and steps references for earlier results. Parameterize sample data. Keep credentials out of the file. Explain the actions before approval.

Available tools are sop_filter(rows,field,equals) returning rows, sop_reconcile(released,scheduled) returning missing and count, sop_report(missing) returning text, read_file(file_path) returning text, and write_file(file_path,content). Hub SOP uses plain attachment names scoped to one run. A regular chat test uses real workspace files, so use disposable names. Keep incompatible tasks as regular skills and tell the user what cannot be imported. Publishing the skill creates a candidate for separate Hub approval.
