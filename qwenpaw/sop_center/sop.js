"use strict";
const el = (id) => document.getElementById(id);
const escapeText = (x) =>
  String(x ?? "").replace(
    /[<>&"']/g,
    (m) =>
      ({ "<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;", "'": "&#39;" })[
        m
      ],
  );
const pretty = (x) => escapeText(JSON.stringify(x, null, 2));
const when = (x) =>
  new Date(x * 1000).toLocaleString("zh-CN", { hour12: false });
const toolLabels = {
  read_file: "读取文本附件",
  write_file: "生成结果附件",
  sop_filter: "按字段筛选记录",
  sop_reconcile: "核对设计发布与排产",
  sop_report: "编制未排产清单",
};
const titleOf = (name) => escapeText(toolLabels[name] || name);
const labels = {
  draft: "草稿",
  pending: "待审批",
  approved: "已发布",
  rejected: "已驳回",
  paused: "可继续",
  awaiting: "待验收",
  completed: "已完成",
  cancelled: "已取消",
  error: "执行失败",
  archived: "已归档",
};
const pill = (s) => '<span class="pill ' + s + '">' + labels[s] + "</span>";
const btn = (doit, text, cls = "") =>
  '<button type="button" class="' +
  cls +
  '" data-do="' +
  doit +
  '">' +
  text +
  "</button>";
const empty = (title, text) =>
  '<div class="empty"><h2>' + title + "</h2><p>" + text + "</p></div>";
const note = (text, warn = false) =>
  text
    ? '<div class="' +
      (warn ? "warning" : "note") +
      '">' +
      escapeText(text) +
      "</div>"
    : "";
let db,
  tab = "versions",
  selected = "",
  current,
  filter = "",
  submit,
  waiting = false,
  serial = 0;
const prefix = "/api/hub/sop";
async function api(path = "", data) {
  const token = localStorage.getItem("qwenpaw_auth_token");
  const response = await fetch(prefix + path, {
    method: data ? "POST" : "GET",
    cache: "no-store",
    headers: {
      Authorization: "Bearer " + (token || ""),
      "Content-Type": "application/json",
    },
    body: data ? JSON.stringify(data) : undefined,
  });
  if (response.status === 401) {
    for (const id of ["master", "detail", "account", "tabs", "fields"])
      el(id).replaceChildren();
    if (el("modal").open) el("modal").close();
    throw Error("请先登录 QwenPaw Hub，再进入工作流。");
  }
  const result = await response.json();
  if (!response.ok)
    throw Error(
      typeof result.detail === "string"
        ? result.detail
        : "请求未通过校验，请检查文件名、格式或输入参数。",
    );
  return result;
}
function showError(err) {
  el("notice").innerHTML = note(err.message, true);
}
function pageRows() {
  if (tab === "queue")
    return [
      ...db.versions.filter((v) => v.current && v.status === "pending"),
      ...db.runs.filter((r) => r.status === "awaiting" && r.available),
    ];
  return db[tab];
}
function list() {
  const rows = pageRows();
  const q = filter.toLowerCase();
  const shown = rows.filter((v) =>
    JSON.stringify([
      v.id,
      v.name,
      v.username,
      v.source,
      v.actor,
      v.event,
      v.ref,
      labels[v.status],
    ])
      .toLowerCase()
      .includes(q),
  );
  if (!shown.some((v) => v.id === selected)) selected = shown[0]?.id || "";
  if (tab === "events") selected = "";
  el("cards").innerHTML =
    shown
      .map((v) =>
        tab === "events"
          ? '<button class="card" data-ref="' +
            v.ref +
            '"><b>' +
            escapeText(v.event) +
            "</b><p>" +
            escapeText(v.actor) +
            " · " +
            when(v.ts) +
            "</p><small>" +
            escapeText(v.ref.slice(0, 12)) +
            "</small></button>"
          : '<button class="card ' +
            (selected === v.id ? "selected" : "") +
            '" data-ref="' +
            v.id +
            '"><div class="row"><b>' +
            escapeText(v.name) +
            "</b>" +
            pill(v.current === false ? "archived" : v.status) +
            "</div><p>" +
            escapeText(v.username) +
            " · v" +
            v.number +
            " · " +
            (v.version
              ? v.done + " / " + v.total + " 步"
              : v.actions.length + " 个动作") +
            "</p><small>" +
            when(v.created) +
            "</small></button>",
      )
      .join("") || empty("暂无记录", q ? "试试其他关键词" : "");
}
function trace(ref) {
  return db.events
    .filter((e) => e.ref === ref)
    .map(
      (e) =>
        '<div class="log"><div class="dot"></div><div><b>' +
        escapeText(e.event) +
        "</b><p>" +
        escapeText(e.actor) +
        " · " +
        when(e.ts) +
        "</p><pre>" +
        escapeText(e.note) +
        "</pre></div></div>",
    )
    .join("");
}
function heading(v) {
  return (
    '<div class="line"><h2>' +
    escapeText(v.name) +
    "　<small>v" +
    v.number +
    "</small></h2>" +
    pill(v.current === false ? "archived" : v.status) +
    "</div><p>" +
    escapeText(v.username) +
    " · " +
    when(v.created) +
    "</p>"
  );
}
function detailVersion(v) {
  const mine = db.me.id === v.owner,
    admin = db.me.admin && !mine;
  let actions = "";
  if (v.current && mine && ["draft", "rejected"].includes(v.status))
    actions += btn("submit", "提交审批", "primary");
  if (v.current && admin && v.status === "pending")
    actions +=
      btn("approve", "批准发布", "primary") + btn("reject", "驳回", "danger");
  if (v.current && admin && v.status === "approved")
    actions += btn("revoke", "撤销发布", "danger");
  if (v.current && mine && v.status === "approved")
    actions += btn("start", "发起运行", "primary");
  return (
    heading(v) +
    "<small>" +
    escapeText(v.source) +
    '</small><div class="action">' +
    actions +
    "</div>" +
    note(v.note) +
    (!actions && v.status === "pending" && mine
      ? note("请由非创建者的 Hub 管理员审批。")
      : "") +
    "<hr><h3>执行步骤</h3>" +
    v.actions
      .map(
        (a, i) =>
          '<div class="step"><div class="index">' +
          (i + 1) +
          "</div><div><b>" +
          titleOf(a.tool_name) +
          "　<small>" +
          escapeText(a.tool_name) +
          "</small>" +
          "</b><pre>" +
          pretty(a.arguments) +
          "</pre>" +
          (v.gates.includes(i + 1)
            ? pill("awaiting") + " 完成此步后需人工验收"
            : "") +
          "</div></div>",
      )
      .join("") +
    "<h3>运行参数</h3><p>" +
    v.params.map((k) => "<code>" + escapeText(k) + "</code>").join("　") +
    (v.params.length ? "" : "无") +
    "</p><details><summary>版本摘要与审批记录</summary><pre>SHA-256　" +
    escapeText(v.digest) +
    "</pre>" +
    trace(v.id) +
    "</details>"
  );
}
function resultRow(r, i) {
  let summary;
  if (r.tool_name === "sop_reconcile")
    summary =
      r.count +
      " 件未排产" +
      (r.count ? "　" + r.missing.slice(0, 12).join(" · ") : "");
  else if (r.tool_name === "sop_filter")
    summary = "匹配 " + r.rows.length + " 条记录";
  else summary = r.file_path || r.text || "";
  return (
    '<div class="step done"><div class="index">✓</div><div><div class="row"><b>' +
    titleOf(r.tool_name) +
    "</b><small>" +
    escapeText(r.tool_name) +
    "</small>" +
    (r.tool_name === "write_file"
      ? btn("save" + i, "下载附件", "primary")
      : "") +
    '</div><div class="excerpt">' +
    escapeText(summary) +
    "</div><details><summary>查看原始结果</summary><pre>" +
    pretty(r) +
    "</pre></details></div></div>"
  );
}
function detailRun(v) {
  const mine = v.owner === db.me.id,
    admin = db.me.admin && !mine;
  let actions = "";
  if (v.available) {
    if (mine && ["paused", "error"].includes(v.status))
      actions +=
        btn("continue", "继续运行", "primary") + btn("one", "单步执行");
    if (admin && v.status === "awaiting")
      actions +=
        btn("pass", "通过验收", "primary") +
        btn("refuse", "驳回验收", "danger");
    if (mine && ["paused", "error", "awaiting"].includes(v.status))
      actions += btn("cancel", "取消运行", "danger");
  }
  return (
    heading(v) +
    "<small>运行编号　" +
    v.id +
    "</small>" +
    note(v.error, true) +
    (!v.available ? note("流程版本已变更或撤销。此记录仅供查阅。", true) : "") +
    (actions ? '<div class="action">' + actions + "</div>" : "") +
    "<hr><h3>完成 " +
    v.results.length +
    " / " +
    v.total +
    " 个动作</h3>" +
    (v.next ? "<p>停留位置　" + escapeText(v.next) + "</p>" : "") +
    '<progress aria-label="已完成动作" value="' +
    v.results.length +
    '" max="' +
    v.total +
    '"></progress>' +
    v.results.map(resultRow).join("") +
    "<details><summary>输入与原生检查点</summary><pre>" +
    pretty({ args: v.args, files: Object.keys(v.files), state: v.state }) +
    "</pre></details><h3>运行记录</h3>" +
    trace(v.id)
  );
}
async function detail() {
  const ticket = ++serial;
  current = null;
  if (tab === "events") {
    const ref =
      el("cards").querySelector(".selected")?.dataset.ref ||
      el("cards").querySelector(".card")?.dataset.ref;
    el("detail").innerHTML = ref
      ? "<h2>审计记录</h2><small>" + ref + "</small>" + trace(ref)
      : empty("暂无审计记录", "");
    return;
  }
  const row = pageRows().find((v) => v.id === selected);
  if (!row) {
    el("detail").innerHTML =
      tab === "versions"
        ? empty(
            "从一次成功的对话开始",
            "在工作区启用 Make Skill，输入 <code>/make-skill 流程名称</code> 并选择 Batch。发布后系统会扫描技能，也可以导入本地文件。",
          )
        : empty(tab === "queue" ? "当前没有待审事项" : "暂无运行", "");
    return;
  }
  if (row.version) {
    el("detail").textContent = "正在读取检查点…";
    const run = await api("/runs/" + row.id);
    if (ticket !== serial) return;
    current = run;
    el("detail").innerHTML = detailRun(run);
  } else {
    current = row;
    el("detail").innerHTML = detailVersion(row);
  }
}
async function draw() {
  const names = {
    versions: "流程库",
    queue: "审批与验收",
    runs: "运行记录",
    events: "审计",
  };
  el("tabs").innerHTML = Object.entries(names)
    .map(
      ([id, name]) =>
        '<button data-tab="' +
        id +
        '" class="' +
        (tab === id ? "active" : "") +
        '">' +
        name +
        (id === "queue"
          ? " <em>" +
            (db.versions.filter((v) => v.current && v.status === "pending")
              .length +
              db.runs.filter((v) => v.status === "awaiting" && v.available)
                .length) +
            "</em>"
          : "") +
        "</button>",
    )
    .join("");
  el("master").innerHTML =
    '<div class="search"><input id="search" aria-label="搜索" placeholder="搜索名称、成员、编号" value="' +
    escapeText(filter) +
    '"></div><div id="cards"></div>';
  el("search").oninput = (e) => {
    filter = e.target.value;
    list();
    detail().catch(showError);
  };
  list();
  await detail();
}
async function reload(msg = "") {
  db = await api();
  el("account").textContent =
    db.me.name + (db.me.admin ? " · 管理员" : " · 成员");
  el("notice").innerHTML = note(msg) + note(db.warnings.join("\n"), true);
  await draw();
}
function popup(title, html, label, handler) {
  el("fields").innerHTML = "<h2>" + title + "</h2>" + html;
  el("problem").textContent = "";
  el("submit").textContent = label;
  submit = handler;
  el("modal").showModal();
}
const noteField =
  '<label for="reason">审批意见</label><textarea id="reason" maxlength="500" rows="3" placeholder="驳回或撤销时必填"></textarea>';
function openImport() {
  popup(
    "导入 Batch",
    '<p>同名文件有变化时生成新草稿，旧版本将归档。请选择 Make Skill 的 .batch.json 文件。</p><label for="batch">本地文件</label><input type="file" id="batch" accept=".json" required><details><summary>允许的动作</summary><p>read_file 与 write_file 仅操作本次运行的文本附件。支持 sop_filter、sop_reconcile、sop_report。拒绝脚本和外部网络调用。</p></details>',
    "生成草稿",
    async () => {
      const f = el("batch").files[0];
      if (!f.name.endsWith(".batch.json") || f.size > 65536)
        throw Error("请选择 64 KiB 以内的 .batch.json 文件");
      const d = await api("/import", {
        name: f.name.slice(0, -11),
        batch: JSON.parse(await f.text()),
      });
      selected = d.created[0] || "";
      tab = "versions";
      filter = "";
      return d.created.length ? "已生成待提交草稿" : "文件没有变化，沿用原版本";
    },
  );
}
function openRun(v) {
  const data = Object.create(null);
  for (const k of v.params) {
    let node = data;
    const parts = k.split(".");
    for (const name of parts.slice(0, -1)) {
      node[name] ??= Object.create(null);
      node = node[name];
    }
    node[parts.at(-1)] = ["scheduled", "released", "rows"].includes(k)
      ? []
      : "";
  }
  const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), (x) =>
    x.toString(16).padStart(2, "0"),
  ).join("");
  popup(
    "发起运行",
    '<label for="args">输入参数 · JSON</label><textarea rows="6" id="args">' +
      pretty(data) +
      '</textarea><label for="attachments">输入附件（可选，UTF-8 文本）</label><input type="file" multiple id="attachments"><label><input type="checkbox" id="single"> 仅执行第一步并保存检查点</label>',
    "开始运行",
    async () => {
      const files = Object.create(null);
      for (const f of el("attachments").files) {
        if (f.size > 65536 || Object.hasOwn(files, f.name))
          throw Error("文件过大或重名");
        files[f.name] = await f.text();
      }
      const run = await api("/versions/" + v.id + "/runs", {
        rev: v.rev,
        request: id,
        args: JSON.parse(el("args").value),
        files,
      });
      selected = run.id;
      tab = "runs";
      filter = "";
      if (run.rev === 1)
        await api("/runs/" + run.id, {
          rev: run.rev,
          action: el("single").checked ? "one" : "continue",
        });
      return "运行已保存";
    },
  );
}
function decide(op, v) {
  const titles = {
    submit: "提交审批",
    approve: "批准发布",
    reject: "驳回",
    revoke: "撤销发布",
    pass: "通过验收",
    refuse: "驳回验收",
    cancel: "取消运行",
  };
  const opts =
    op === "submit"
      ? "<p>勾选需要在动作完成后暂停并人工验收的位置。</p>" +
        v.actions
          .map(
            (a, i) =>
              '<label><input type="checkbox" name="gate" value="' +
              (i + 1) +
              '" ' +
              (v.gates.includes(i + 1) ? "checked" : "") +
              "> 第 " +
              (i + 1) +
              " 步 · " +
              titleOf(a.tool_name) +
              "　<small>" +
              escapeText(a.tool_name) +
              "</small>" +
              "</label>",
          )
          .join("")
      : "";
  popup(
    titles[op],
    "<p>" +
      escapeText(v.name) +
      " · v" +
      v.number +
      "</p>" +
      opts +
      (op === "cancel" ? "<p>取消后将无法恢复。</p>" : noteField),
    titles[op],
    async () => {
      const body = {
        rev: v.rev,
        action: { pass: "approve", refuse: "reject" }[op] || op,
        note: el("reason")?.value || "",
      };
      if (!v.version)
        body.gates = Array.from(
          document.querySelectorAll("[name=gate]:checked"),
          (x) => Number(x.value),
        );
      await api((v.version ? "/runs/" : "/versions/") + v.id, body);
      tab = v.version ? "runs" : "versions";
      filter = "";
      return titles[op] + "成功";
    },
  );
}
async function lock(fn) {
  if (waiting) return;
  waiting = true;
  el("submit").disabled = true;
  try {
    await fn();
  } catch (err) {
    if (el("modal").open) el("problem").textContent = err.message;
    else showError(err);
  } finally {
    waiting = false;
    el("submit").disabled = false;
  }
}
el("form").onsubmit = (e) => {
  e.preventDefault();
  lock(async () => {
    let msg = await submit();
    el("modal").close();
    await reload(msg);
  });
};
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || b.id === "submit") return;
  lock(async () => {
    const op = b.dataset.do,
      v = current;
    if (b.dataset.tab) {
      tab = b.dataset.tab;
      selected = "";
      filter = "";
      await draw();
      return;
    }
    if (b.dataset.ref) {
      selected = b.dataset.ref;
      document
        .querySelectorAll(".card")
        .forEach((x) => x.classList.toggle("selected", x === b));
      await detail();
      return;
    }
    if (op === "close") {
      el("modal").close();
      return;
    }
    if (op === "import") {
      openImport();
      return;
    }
    if (op === "reload") {
      await reload();
      return;
    }
    if (op === "sync") {
      const result = await api("/sync", {});
      tab = "versions";
      selected = result.created[0] || "";
      filter = "";
      await reload("同步完成，新增 " + result.created.length + " 个草稿");
      return;
    }
    if (!v) return;
    if (op === "start") {
      openRun(v);
      return;
    }
    if (op.startsWith("save")) {
      const out = v.results[Number(op.slice(4))];
      const a = document.createElement("a");
      a.download = out.file_path;
      a.href = URL.createObjectURL(
        new Blob([out.content], { type: "text/plain" }),
      );
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 3000);
      return;
    }
    if (["one", "continue"].includes(op)) {
      await api("/runs/" + v.id, { rev: v.rev, action: op });
      await reload();
      return;
    }
    decide(op, v);
  });
});
reload().catch(showError);

window.addEventListener("storage", (e) => {
  if (!e.key || e.key === "qwenpaw_auth_token") location.reload();
});
