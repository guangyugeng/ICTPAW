'use strict'
const $ = (s) => document.querySelector(s)
const el = (s, root = document) => root.querySelector(s)
const m = $('#modal'),
  detail = $('#details')
const esc = (v) =>
  String(v ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  )
const json = (v) => JSON.stringify(v, null, 2)
const fmt = (v) => (v == null ? '—' : Number(v).toLocaleString('zh-CN'))
const pct = (v) => (v == null ? '—' : (v * 100).toFixed(1).replace(/\.0$/, '') + '%')
const date = (v) =>
  new Date(v * 1000).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })
const states = {
  queued: '排队中',
  running: '运行中',
  cancelling: '取消中',
  cancelled: '已取消',
  interrupted: '已中断',
  failed: '执行失败',
  review: '待审批',
  approved: '已批准',
  rejected: '已驳回',
  blocked: '未通过',
  completed: '已完成',
  skipped: '转人工', live: '已发布', withdrawn: '已撤回', attention: '发布待恢复',
  publishing: '发布中', reverting: '撤回中',
}
const kinds = { trace: '轨迹技能', prompt: 'Prompt', sop: 'SOP', skill: 'Skill', components: '组件验证' }
const rules = { exact: '严格匹配', fold: '忽略大小写', space: '忽略空白', contains: '包含参考文本' }
const sources = {
  baseline: '基线',
  rules: '规则提案',
  provided: '指定候选',
  model: '模型改写',
  unchanged: '无变更',
}
const components = {
  paw: 'QwenPaw',
  sop: 'AgentScope SOP',
  judge: 'OpenJudge',
  etch: 'Etchplan',
  arsi: 'ARSI',
}
const tools = {
  trim: '去首尾空格',
  upper: '转大写',
  lower: '转小写',
  normalize: '去首尾空格并大写',
  label: '加方括号',
  identity: '原样传递',
  unique: '逐行去重',
  sort: '逐行排序',
  collapse: '合并空白',
  compact_json: '压缩 JSON',
  model: '内网模型',
}
const tabs = {
  daily: '每日轨迹',
  jobs: '优化任务',
  review: '审批队列',
  assets: '生效版本',
  costs: 'Token 分析',
  schedules: '夜间计划',
  components: '组件管理',
  audit: '操作记录',
}
const statePill = (s) => '<span class="pill ' + esc(s) + '">' + esc(states[s] || s) + '</span>'
const button = (op, text, id = '', cls = 'small') =>
  '<button type="button" class="' +
  cls +
  '" data-do="' +
  op +
  '" data-id="' +
  esc(id) +
  '">' +
  esc(text) +
  '</button>'
const table = (headers, rows) =>
  '<div class="scroller"><table><thead><tr>' +
  headers.map((h) => '<th>' + h + '</th>').join('') +
  '</tr></thead><tbody>' +
  rows.join('') +
  '</tbody></table></div>'
const route = () => (Object.hasOwn(tabs, location.hash.slice(1)) ? location.hash.slice(1) : 'daily')
const empty = (title, sub, op, label) =>
  '<div class="empty"><h2>' +
  esc(title) +
  '</h2><p class="muted">' +
  esc(sub) +
  '</p>' +
  (op ? button(op, label, '', 'primary') : '') +
  '</div>'
const options = (items, current) =>
  Object.entries(items)
    .map(
      ([v, t]) =>
        '<option value="' +
        esc(v) +
        '" ' +
        (current === v ? 'selected' : '') +
        '>' +
        esc(t) +
        '</option>',
    )
    .join('')
const metrics = (items) =>
  '<dl class="stats">' +
  items
    .map(
      ([k, v, desc]) =>
        '<div><dt>' + esc(k) + '</dt><strong>' + esc(v) + '</strong><dd>' + esc(desc) + '</dd></div>',
    )
    .join('') +
  '</dl>'
const pathJob = (key) => '/jobs/' + encodeURIComponent(key)
const flow = (asset) =>
  '<div class="tools">' + asset.steps.map((t) => '<code>' + esc(t) + '</code>').join(' → ') + '</div>'
const pending = (s) => ['queued', 'running', 'cancelling'].includes(s)
let me,
  snapshot,
  config,
  costs,
  current,
  formAction,
  offset = 0,
  toastTimer,
  busy = false,
  epoch = 0,
  tabFilter = '',
  inspecting = 0
const issue = (text) => {
  const dest = m.open ? el('.error', m) : detail.open ? el('.error', detail) : null
  if (dest) {
    dest.textContent = text
    dest.scrollIntoView({ block: 'nearest' })
  } else toast(text)
}
function toast(text) {
  const box = $('#toast')
  box.hidden = false
  box.textContent = text
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => (box.hidden = true), 4200)
}
function deny(text) {
  $('#trace-modal').close()
  $('#office').close()
  m.close()
  detail.close()
  me = snapshot = current = config = null
  $('#workspace').hidden = true
  $('#content').replaceChildren()
  $('#access').hidden = false
  $('#access').textContent = text + '。请返回 Hub 使用管理员账号登录。'
}
async function api(path, data, blob = false) {
  const token = localStorage.getItem('qwenpaw_auth_token')
  if (!token) {
    deny('尚未登录')
    throw Error('请先登录 Hub')
  }
  const headers = { Authorization: 'Bearer ' + token }
  if (data) headers['Content-Type'] = 'application/json'
  const r = await fetch('/api/hub/evolution' + path, {
    method: data ? 'POST' : 'GET',
    headers,
    cache: 'no-store',
    redirect: 'error',
    body: data ? JSON.stringify(data) : undefined,
  })
  if (!r.ok) {
    const error = await r.json().catch(() => ({}))
    const msg = typeof error.detail === 'string' ? error.detail : '请求失败，状态码 ' + r.status
    if ([401, 403].includes(r.status)) deny(msg)
    throw Error(msg)
  }
  return blob ? r.blob() : r.json()
}
const requestId = () =>
  Array.from(crypto.getRandomValues(new Uint32Array(4)), (x) => x.toString(16).padStart(8, '0')).join('')
function save(blob, name) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 3000)
}
async function refresh(full = false) {
  const id = ++epoch
  const page = route()
  const filter = page === 'review' ? 'review' : page === 'jobs' ? tabFilter : ''
  const [data, versions, usage, inbox] = await Promise.all([
    api('/overview?offset=' + offset + '&state=' + encodeURIComponent(filter)),
    full || !config ? api('/components') : config,
    page === 'costs' ? api('/costs') : null,
    page === 'daily' ? window.traceDesk.load() : null,
  ])
  if (id !== epoch || !me) return
  snapshot = data
  config = versions
  costs = usage
  $('#status').innerHTML =
    '<span><i class="dot ' +
    (config.worker ? '' : 'off') +
    '"></i>' +
    (config.worker ? '后台已连接' : '后台未运行') +
    '</span><span>' +
    esc(page === 'daily' ? 'Hub 可用内网模型 ' + inbox.models.length + ' 个' : '轨迹使用 Hub 授权模型 · 受管资产 ' + (config.model?.name || '规则模式')) +
    '</span><span>UTC+8</span>'
  $('#tabs').innerHTML = Object.entries(tabs)
    .map(
      ([k, v]) =>
        '<a href="#' +
        k +
        '" ' +
        (page === k ? 'aria-current="page"' : '') +
        '>' +
        v +
        (k === 'review' && data.counts.review ? '<b>' + data.counts.review + '</b>' : '') +
        '</a>',
    )
    .join('')
  const views = {
    daily: () => window.traceDesk.view(inbox),
    jobs: jobsView,
    review: jobsView,
    assets: assetsView,
    costs: costsView,
    schedules: schedulesView,
    components: componentsView,
    audit: auditView,
  }
  $('#content').innerHTML = views[page]()
}
function jobsView() {
  const { jobs, counts, totals } = snapshot
  const n = (k) => counts[k] || 0
  const all = Object.values(counts).reduce((a, b) => a + b, 0)
  const review = route() === 'review'
  const title = review ? '等待另一位管理员复核' : '任务记录'
  const count = review ? n('review') : tabFilter ? n(tabFilter) : all
  const stats = metrics([
    ['累计任务', fmt(all), (n('approved') + n('live')) + ' 项已批准或发布'],
    ['运行与排队', fmt(n('running') + n('queued')), n('running') + ' 项运行中'],
    ['等待审批', fmt(n('review')), n('blocked') + ' 项未通过验收'],
    ['实耗 Token', fmt(totals.tokens), '含评测、提案和试运行'],
  ])
  const rows = jobs.map(
    (j) =>
      '<tr><td class="title">' +
      button('open', j.title, j.id, 'link') +
      '<small>' +
      esc(j.action === 'trace' ? '原智能体 · ' + j.target : j.name) +
      ' · ' +
      j.id.slice(0, 8) +
      '</small></td><td>' +
      esc(kinds[j.kind]) +
      '</td><td>' +
      statePill(j.state) +
      '</td><td>' +
      pct(j.score) +
      '</td><td>' +
      fmt(j.tokens) +
      '</td><td>' +
      fmt(j.saved) +
      '</td><td>' +
      esc(j.owner) +
      '</td><td>' +
      date(j.updated) +
      '</td><td>' +
      button('open', review ? '复核' : '详情', j.id) +
      '</td></tr>',
  )
  const filter = review
    ? '<small>禁止自审</small>'
    : '<select aria-label="按状态筛选" id="filter">' +
      options({ '': '全部状态', ...states }, tabFilter) +
      '</select>'
  const pager =
    count > 50
      ? '<div class="bar between">' +
        button('prev', '上一页') +
        '<span>' +
        fmt(offset + 1) +
        ' – ' +
        fmt(offset + jobs.length) +
        ' / ' +
        fmt(count) +
        '</span>' +
        button('next', '下一页') +
        '</div>'
      : ''
  return (
    (review
      ? '<div class="card">检查留出集、失败样本和组件版本。批准后更新受管资产或组件组合，个人工作区保持原状。</div>'
      : stats) +
    '<section class="panel"><div class="bar between"><h2>' +
    title +
    '</h2>' +
    filter +
    '</div>' +
    (rows.length
      ? table(
          [
            '任务 / 标识',
            '类型',
            '状态',
            '留出得分',
            '实耗 Token',
            '留出节省',
            '创建人',
            '更新时间',
            '操作',
          ],
          rows,
        )
      : review
        ? empty('暂无待审任务', '通过留出集验收的候选版本将出现在这里。')
        : empty(
            '当前没有任务',
            '可用内置文本示例验证完整流程，也可导入自己的训练集和留出集。',
            'create',
            '新建优化',
          )) +
    pager +
    '</section>' +
    '<p class="muted">留出节省为同一批留出样本的基线 Token 减去候选 Token。负数表示用量增加，不计作生产节省。</p>'
  )
}
function assetsView() {
  const parts = snapshot.releases.map(
    (r) =>
      '<article class="card stack"><div class="between"><h2>' +
      esc(r.name === '@components' ? '默认组件组合' : r.name) +
      '</h2><span class="pill ' +
      (r.job ? 'good' : '') +
      '">R' +
      r.generation +
      ' · ' +
      (r.job ? '生效中' : '已撤回') +
      '</span></div><p class="sub">' +
      esc(r.title || '已恢复初始状态') +
      ' · ' +
      date(r.at) +
      '</p><div class="actions">' +
      (r.job
        ? button('open', '查看版本', r.job) +
          (r.kind === 'components'
            ? ''
            : button('execute', '试运行', r.name, 'primary small') +
              button('iterate', '继续优化', r.job) +
              button('export', '导出', r.job))
        : '') +
      button('rollback', '回滚', r.name, 'danger small') +
      '</div></article>',
  )
  const rows = snapshot.history.map(
    (r) =>
      '<tr><td>' +
      esc(r.name) +
      '</td><td>R' +
      r.generation +
      '</td><td>' +
      (r.job ? button('open', r.job.slice(0, 8), r.job, 'link') : '初始状态') +
      '</td><td class="long">' +
      esc(r.note) +
      '</td><td>' +
      date(r.at) +
      '</td></tr>',
  )
  return parts.length
    ? '<div class="grid">' +
        parts.join('') +
        '</div><br><div class="panel"><h2 class="bar">最近 100 次版本变更</h2>' +
        table(['资产', '修订', '来源', '说明', '时间'], rows) +
        '</div>'
    : '<div class="panel">' +
        empty('暂无生效版本', '另一位管理员批准后，资产可在这里运行、导出和回滚。') +
        '</div>'
}
function costsView() {
  const total = (field) => costs.series.reduce((sum, row) => sum + row[field], 0)
  const top = metrics([
    ['近 30 天实耗', fmt(total('total')), '按模型 usage 计量'],
    ['模型提案', fmt(total('proposals')), '改写提示词产生的消耗'],
    ['训练和验收', fmt(total('total') - total('proposals') - total('live')), '含失败任务已上报用量'],
    ['试运行', fmt(total('live')), '受管版本的实际调用'],
  ])
  const peak = Math.max(1, ...costs.series.map((r) => r.total))
  const days = costs.series.map(
    (r) =>
      '<tr><td>' +
      esc(r.day) +
      '</td><td><progress value="' +
      r.total +
      '" max="' +
      peak +
      '"></progress> ' +
      fmt(r.total) +
      '</td><td>' +
      fmt(r.input) +
      '</td><td>' +
      fmt(r.output) +
      '</td><td>' +
      fmt(r.proposals) +
      '</td><td>' +
      fmt(r.live) +
      '</td></tr>',
  )
  const items = costs.assets.map(
    (r) =>
      '<tr><td>' +
      button('open', r.name + ' · ' + r.id.slice(0, 8), r.id, 'link') +
      '</td><td>' +
      fmt(r.cost) +
      '</td><td>' +
      fmt(r.cases) +
      '</td><td>' +
      fmt(r.baseline) +
      '</td><td>' +
      fmt(r.candidate) +
      '</td><td>' +
      fmt(r.saved) +
      '</td><td>' +
      fmt(r.payback) +
      '</td><td>' +
      fmt(r.executions) +
      '</td><td>' +
      fmt(r.actual) +
      '</td></tr>',
  )
  return (
    top +
    '<section class="panel"><div class="bar"><h2>每日模型用量</h2><p class="sub">仅列出实际收到模型计量的日期。纯规则任务不调用模型。</p></div>' +
    (days.length
      ? table(['日期', '总量', '输入', '输出', '提案', '试运行'], days)
      : empty('暂无模型计量', '接入内网模型并运行含模型步骤的任务后，在此查看用量。')) +
    '</section>' +
    '<section class="panel"><div class="bar"><h2>已批准版本的回本估算</h2><p class="sub">取最近 100 个批准记录。预计回本次数按优化实耗除以每条留出样本平均节省，再向上取整。试运行次数与实耗独立统计。</p></div>' +
    (items.length
      ? table(
          [
            '资产 · 来源',
            '优化实耗',
            '留出条数',
            '基线用量',
            '候选用量',
            '留出节省',
            '预计回本次数',
            '试运行次数',
            '试运行实耗',
          ],
          items,
        )
      : empty('暂无已批准版本', '验收数据与试运行结果将按版本分开记录。')) +
    '</section>'
  )
}
function schedulesView() {
  const rows = snapshot.schedules.map(
    (s) =>
      '<tr><td>' +
      button('open', s.title, s.source, 'link') +
      '</td><td>' +
      esc(s.owner) +
      '</td><td>' +
      clock(s) +
      '</td><td>' +
      (s.enabled ? date(s.next_run) : '已停用') +
      '</td><td>' +
      (s.last_job ? button('open', s.last_job.slice(0, 8), s.last_job, 'link') : '—') +
      '</td><td>' +
      button('schedule', '编辑', s.source) +
      '</td></tr>',
  )
  return (
    '<section class="panel"><div class="bar"><h2>每日迭代</h2><p class="muted">按北京时间运行，超过 1 小时不补跑，同一资产有待审或运行任务时跳过。每次仍需人工审批。</p></div>' +
    (rows.length
      ? table(['来源', '负责人', '每日', '下次执行', '最近任务', '操作'], rows)
      : empty('尚未设置夜间任务', '在优化任务详情中点击「夜间计划」可设置执行时间。')) +
    '</section>'
  )
}
function componentsView() {
  const rows = Object.entries(components).map(([k, v]) => {
    const list = config.slots.filter((s) => s.role === k)
    const live = list.find((s) => s.id === config.active[k])
    return (
      '<tr><td><b>' +
      v +
      '</b></td><td>' +
      esc(config.active[k]) +
      '</td><td>' +
      (live
        ? '<code>' + esc(live.version.slice(0, 16)) + '</code>'
        : '<span class="pill bad">未就绪</span>') +
      '</td><td>' +
      (k === 'arsi' ? 'Node ' : 'Python ') +
      esc(live?.runtime || '—') +
      '</td><td><select aria-label="' +
      v +
      '" id="slot-' +
      k +
      '">' +
      options(
        Object.fromEntries(list.map((s) => [s.id, s.id + ' · ' + s.version.slice(0, 16)])),
        config.active[k],
      ) +
      '</select></td></tr>'
    )
  })
  return (
    '<div class="panel"><div class="bar between"><h2>独立版本管理</h2>' +
    button('qualify', '验证所选组合', '', 'primary') +
    '</div>' +
    table(['组件', '当前槽位', '版本 / 提交', '解释器', '待验证版本'], rows) +
    '</div>' +
    '<div class="card stack"><h3>升级与撤回</h3><p>运维人员先在服务器离线安装新版本。验证会启动独立进程，实际检查 SOP、Batch、Make Skill、OpenJudge、Etchplan 和 ARSI。通过后由另一位管理员切换默认组合。</p><p class="muted">已提交的任务及已发布版本继续使用原有组件摘要。不要删除仍在引用的版本。管理界面不接收可执行文件或安装路径。</p>' +
    (config.slots.some((s) => s.role === 'invalid')
      ? '<p class="error">存在未通过摘要校验的安装目录，请检查本机安装。</p>'
      : '') +
    '</div>'
  )
}
function auditView() {
  return (
    '<div class="panel"><h2 class="bar">最近 100 次操作</h2>' +
    table(
      ['时间', '操作', '操作者 ID', '资源', '备注'],
      snapshot.audit.map(
        (a) =>
          '<tr><td>' +
          date(a.at) +
          '</td><td>' +
          esc(a.action) +
          '</td><td><code>' +
          esc(a.actor.slice(0, 10)) +
          '</code></td><td>' +
          (/^[a-f0-9]{32}$/.test(a.ref)
            ? button('open', a.ref.slice(0, 10), a.ref, 'link')
            : esc(a.ref)) +
          '</td><td class="long">' +
          esc(a.note) +
          '</td></tr>',
      ),
    ) +
    '</div>'
  )
}
const clock = (s) => [s?.hour ?? 2, s?.minute ?? 0].map((v) => String(v).padStart(2, '0')).join(':')
const stages = {
  replay: '计划复核',
  skill: '原生 Skill',
  candidate: '生成版本',
  measurement: '完成评分',
  selection: '选择版本',
  etch: '轨迹回放',
  usage: '模型计量',
  building: '构建技能',
  component: '组件验证',
}
function evidence(t) {
  const result = t.result
  if (t.action === 'execute')
    return result
      ? (result.etch?.verified ? '<p class="notice">Etchplan 已按生效计划复核本次运行轨迹。</p>' : '') +
          '<h3>受管版本输出</h3><pre>' +
          esc(result.output) +
          '</pre><details><summary>步骤轨迹</summary><pre>' +
          esc(json(result.trace)) +
          '</pre></details>'
      : ''
  if (t.action === 'qualify')
    return (
      '<h3>组件实测回执</h3><pre>' +
      esc(json(result?.evidence || t.events.map((e) => e.data))) +
      '</pre>'
    )
  const byType = (type) => t.events.filter((e) => e.type === type).map((e) => e.data)
  const trials = byType('measurement')
  const candidates = byType('candidate')
  const replay = byType('etch')[0]
  const skill = byType('skill')[0]
  const winner = result?.version ?? candidates.at(-1)?.version
  const rows = candidates.map((c) => {
    const data = trials.filter((r) => r.version === c.version)
    const train = data.find((r) => r.split === 'training')
    const hold = data.find((r) => r.split === 'holdout')
    const selected = winner === c.version && result?.eligible
    return (
      '<tr><td>' +
      button('compare', 'V' + c.version, c.version, 'link') +
      (selected ? ' <span class="pill good">入选</span>' : '') +
      '</td><td>' +
      esc(sources[c.source]) +
      '</td><td>' +
      c.asset.steps.length +
      '</td><td>' +
      pct(train?.score) +
      '</td><td>' +
      fmt(train?.tokens) +
      '</td><td>' +
      pct(hold?.score) +
      '</td><td>' +
      fmt(hold?.tokens) +
      '</td></tr>'
    )
  })
  const checks = trials.flatMap((item) =>
    item.rows.map((row) => ({ ...row, split: item.split, version: item.version })),
  )
  const samples = (onlyBad) =>
    table(
      ['版本', '样本', '输入', '参考', '输出', '诊断', 'Token'],
      checks
        .filter((x) => !onlyBad || !x.passed)
        .map(
          (r) =>
            '<tr><td>V' +
            r.version +
            '</td><td>' +
            (r.split === 'training' ? '训练' : '留出') +
            '</td>' +
            ['input', 'expected', 'actual']
              .map((k) => '<td class="long">' + esc(r[k]) + '</td>')
              .join('') +
            '<td>' +
            esc(r.reason || '通过') +
            '</td><td>' +
            fmt(r.tokens) +
            '</td></tr>',
        ),
    )
  const failed = checks.filter((x) => !x.passed).length
  const metricsBlock = result
    ? metrics([
        ['留出得分', pct(result.after.score), '基线 ' + pct(result.before.score)],
        ['本次用量', fmt(t.tokens), '含生成与评测'],
        ['留出节省', fmt(result.saved), result.percent === null ? '无可比基线' : result.percent + '%'],
        ['预计回本', result.payback ? fmt(result.payback) + ' 次' : '—', '按留出集均值估算'],
      ])
    : ''
  const gate = result
    ? '<div class="notice ' +
      (result.eligible ? '' : 'bad') +
      '">' +
      (result.eligible ? 'V' + winner + ' 已通过验收。' : esc(result.reasons.join('。'))) +
      ' ARSI 共计 ' +
      result.operations +
      ' 次操作。</div>'
    : ''
  const usage = byType('usage')
  const total = (k) => usage.reduce((s, r) => s + r[k], 0)
  return (
    metricsBlock +
    gate +
    (rows.length
      ? '<h3>多版本比较 · ' +
        esc(rules[t.spec.rule || 'exact']) +
        '</h3><div class="panel">' +
        table(['版本', '来源', '步骤', '训练得分', '训练 Token', '留出得分', '留出 Token'], rows) +
        '</div><div id="comparison"></div>'
      : '') +
    (checks.length
      ? '<div><details ' +
        (failed && result ? 'open' : '') +
        '><summary>失败分析 · ' +
        failed +
        ' 条</summary>' +
        (failed ? samples(true) : '未发现不匹配样本') +
        '</details><details><summary>逐条评测 · ' +
        checks.length +
        ' 条</summary><div id="all-samples"></div></details></div>'
      : '') +
    (usage.length
      ? '<p class="notice">模型请求 ' +
        usage.length +
        ' 次，输入 ' +
        fmt(total('input')) +
        ' Token，输出 ' +
        fmt(total('output')) +
        ' Token。提案占 ' +
        fmt(usage.filter((x) => x.phase === 'propose').reduce((s, r) => s + r.total, 0)) +
        ' Token。</p>'
      : '') +
    (replay
      ? '<details><summary>Etchplan · ' +
        (replay.status === 'verified' ? '已回放 ' + replay.replayed + ' 条' : esc(replay.reason)) +
        '</summary><pre>' +
        esc(json(replay)) +
        '</pre></details>'
      : '') +
    (skill
      ? '<details><summary>Make Skill · 已在隔离工作区验证</summary><pre>' +
        esc(
          skill.batch?.mode === 'native-batch'
            ? '整批执行已复核 ' + skill.batch.verified + ' 条留出样本。\n'
            : '含模型步骤，按 SOP 回执验收。\n',
        ) +
        esc(skill.files['SKILL.md']) +
        '</pre><pre>' +
        esc(skill.files['scripts/evolution.batch.json']) +
        '</pre></details>'
      : '')
  )
}
function compare(version) {
  const item = current.events.find((e) => e.type === 'candidate' && e.data.version === version)?.data
  if (!item || !$('#comparison')) return
  $('#comparison').innerHTML =
    '<div class="pair">' +
    [current.spec.base, item.asset]
      .map(
        (a, i) =>
          '<div class="stack"><h3>' +
          (i ? 'V' + version + ' · ' + esc(sources[item.source]) : '基线 V0') +
          '</h3>' +
          flow(a) +
          '<div class="diff ' +
          (i ? '' : 'baseline') +
          '">' +
          esc(a.prompt || '未使用提示词') +
          '</div></div>',
      )
      .join('') +
    '</div>'
}
async function show(key, update = false) {
  const stamp = ++inspecting
  const t = await api(pathJob(key))
  if (stamp !== inspecting || !me || (update && (!detail.open || current?.id !== key))) return
  if (update && current.state === t.state && current.events.length === t.events.length) return
  if (t.action === 'trace') return window.traceDesk.openTask(t)
  current = t
  const active = pending(t.state)
  const mayReview = t.state === 'review' && t.author !== me.id
  const controls = [
    ['retry', '重试', ['failed', 'interrupted', 'blocked', 'cancelled', 'rejected'].includes(t.state)],
    ['cancel', '取消任务', ['queued', 'running'].includes(t.state), 'danger'],
    ['schedule', '夜间计划', t.action === 'optimize'],
    ['copy', '复制优化', t.action === 'optimize'],
    ['export', '导出资产', t.action === 'optimize' && t.state === 'approved'],
    ['reject', '驳回', mayReview, 'danger'],
    ['approve', '批准生效', mayReview, 'primary'],
  ]
    .filter((a) => a[2])
    .map(([op, title, _, cls]) => button(op, title, key, cls || ''))
    .join('')
  const meter =
    active && t.action === 'optimize'
      ? '<p class="muted">已评测 ' +
        t.progress +
        ' 条 · 已用 ' +
        fmt(t.tokens) +
        ' / ' +
        fmt(t.spec.budget) +
        ' Token</p><progress max="' +
        ((1 + t.spec.rounds) * t.spec.training.length + 2 * t.spec.holdout.length) +
        '" value="' +
        t.progress +
        '"></progress>'
      : ''
  const top = detail.scrollTop
  detail.innerHTML =
    '<div class="bar between"><div><h2>' +
    esc(t.title) +
    '</h2><small>' +
    esc(t.owner) +
    ' · ' +
    date(t.created) +
    ' · ' +
    t.id.slice(0, 8) +
    '</small></div>' +
    statePill(t.state) +
    button('close', '关闭') +
    '</div><div class="body stack"><div class="error" role="alert"></div>' +
    (t.state === 'review' && !mayReview
      ? '<p class="notice">任务已提交复核，请由另一位管理员审批。</p>'
      : '') +
    (t.message
      ? '<p class="notice ' + (t.state === 'failed' ? 'bad' : '') + '">' + esc(t.message) + '</p>'
      : '') +
    meter +
    evidence(t) +
    '<details><summary>版本锁定与输入</summary><pre>' +
    esc(json({ pins: t.pins, model: t.model, task: t.spec })) +
    '</pre></details>' +
    '<details><summary>执行记录 · ' +
    t.events.length +
    ' 条</summary>' +
    table(
      ['时间', '事件', '说明'],
      t.events
        .filter((x) => x.type !== 'sample')
        .map(
          (x) =>
            '<tr><td>' +
            date(x.ts) +
            '</td><td>' +
            esc(stages[x.type] || x.type) +
            '</td><td class="long">' +
            esc(JSON.stringify(x.data).slice(0, 180)) +
            '</td></tr>',
        ),
    ) +
    '</details></div>' +
    (controls ? '<footer>' + controls + '</footer>' : '')
  compare(t.result?.version ?? t.events.filter((e) => e.type === 'candidate').at(-1)?.data.version)
  const full = $('#all-samples')
  if (full)
    full.parentElement.addEventListener('toggle', () => {
      if (full.childElementCount) return
      const rows = t.events
        .filter((e) => e.type === 'measurement')
        .flatMap(({ data: d }) =>
          d.rows.map(
            (r) =>
              '<tr><td>V' +
              d.version +
              '</td><td>' +
              (d.split === 'training' ? '训练' : '留出') +
              '</td>' +
              ['input', 'expected', 'actual']
                .map((k) => '<td class="long">' + esc(r[k]) + '</td>')
                .join('') +
              '<td>' +
              esc(r.reason || '通过') +
              '</td></tr>',
          ),
        )
      full.innerHTML = table(['版本', '分组', '输入', '参考', '输出', '诊断'], rows)
    })
  if (!detail.open) detail.showModal()
  detail.scrollTop = update ? top : 0
}
function modal(title, body, label, action) {
  m.innerHTML =
    '<form><div class="bar between"><h2>' +
    esc(title) +
    '</h2>' +
    button('close', '关闭') +
    '</div><div class="body stack">' +
    body +
    '<div class="error" role="alert"></div></div><footer>' +
    button('close', '取消', '', '') +
    '<button type="submit" class="primary">' +
    esc(label) +
    '</button></footer></form>'
  formAction = action
  if (!m.open) m.showModal()
  m.scrollTop = 0
}
function example() {
  const cases = ['Alpha', 'bravo', 'Charlie', 'delta', 'Echo', '测试six', '例子7'].map((x) => ({
    input: ' ' + x + ' ',
    expected: '[' + x.toUpperCase() + ']',
  }))
  return {
    title: '清理文本并添加方括号',
    kind: 'sop',
    name: 'text-format',
    base: { steps: ['trim', 'upper', 'label'], prompt: '去掉首尾空格，转为大写，加方括号。' },
    training: cases.slice(0, 5),
    holdout: cases.slice(5),
    min_score: 1,
    rounds: 2,
    budget: 24000,
    proposal: 'rules',
    candidates: [],
    etch_required: true,
  }
}
let steps = []
function stepEditor() {
  $('#steps').innerHTML = steps
    .map(
      (step, i) =>
        '<div class="step"><span>' +
        (i + 1) +
        '</span><select data-step="' +
        i +
        '" aria-label="第 ' +
        (i + 1) +
        ' 步">' +
        options(Object.fromEntries(Object.entries(tools).map(([k, v]) => [k, v + ' · ' + k])), step) +
        '</select>' +
        button('up', '上移', i) +
        button('remove', '移除', i) +
        '</div>',
    )
    .join('')
}
function readTask() {
  const parse = (id) => {
    try {
      return JSON.parse($(id).value)
    } catch {
      throw Error(
        '请检查' +
          { '#training': '训练集', '#holdout': '留出集', '#candidates': '候选版本' }[id] +
          '的 JSON 格式',
      )
    }
  }
  return {
    name: $('#name').value.trim(),
    title: $('#title').value.trim(),
    kind: $('#kind').value,
    rounds: +$('#rounds').value,
    min_score: +$('#threshold').value,
    budget: +$('#budget').value,
    proposal: $('#proposal').value,
    rule: $('#rule').value,
    etch_required: $('#require').checked,
    base: { steps, prompt: $('#prompt').value },
    training: parse('#training'),
    holdout: parse('#holdout'),
    candidates: parse('#candidates'),
  }
}
function editor(t = example(), fresh = true) {
  if (
    !Array.isArray(t?.base?.steps) ||
    !t.base.steps.every((x) => Object.hasOwn(tools, x)) ||
    !Array.isArray(t.holdout) ||
    !Array.isArray(t.training)
  )
    throw Error('请输入有效任务 JSON')
  steps = [...t.base.steps]
  const id = requestId()
  const samples = (key, title) =>
    '<label>' +
    title +
    '<textarea class="mono" id="' +
    key +
    '" rows="7" spellcheck="false">' +
    esc(JSON.stringify(t[key], null, 1)) +
    '</textarea></label>'
  modal(
    fresh ? '新建优化' : '编辑优化',
    '<div class="between"><span class="muted">仅使用已授权的脱敏样本，先验证再审批。</span><div class="actions"><input id="import" hidden type="file" accept=".json">' +
      button('import', '导入任务或 Batch') +
      button('save', '保存模板') +
      '</div></div>' +
      '<div class="pair"><label>任务名称<input id="title" required maxlength="100" value="' +
      esc(t.title) +
      '"></label><label>资产标识<input id="name" required maxlength="48" value="' +
      esc(t.name) +
      '"></label></div>' +
      '<div class="pair"><label>优化类型<select id="kind">' +
      options({ sop: 'SOP 流程', skill: 'Skill 技能', prompt: 'Prompt 提示词' }, t.kind) +
      '</select></label><label>自动提案<select id="proposal">' +
      options({ rules: '规则搜索', model: '内网模型改写' }, t.proposal) +
      '</select></label></div>' +
      '<div class="between"><h3>基线工具序列</h3>' +
      button('add', '＋ 添加步骤') +
      '</div><div id="steps"></div>' +
      '<label>提示词或技能说明<textarea id="prompt" maxlength="4096">' +
      esc(t.base.prompt) +
      '</textarea></label>' +
      '<small>提示词优化和模型改写都需要「内网模型」步骤。Skill 使用原生 Make Skill 构建。工具集限受管的文本操作。</small>' +
      '<div class="pair"><label>迭代轮数<input type="number" id="rounds" min="1" max="12" value="' +
      esc(t.rounds ?? 2) +
      '" required></label><label>留出集最低得分<input type="number" id="threshold" min="0" max="1" step="0.01" value="' +
      esc(t.min_score ?? 1) +
      '" required></label></div>' +
      '<label>任务 Token 预算<input type="number" id="budget" required min="1" max="2000000" value="' +
      esc(t.budget ?? 24000) +
      '"></label>' +
      '<label class="row"><input id="require" type="checkbox" ' +
      (t.etch_required ? 'checked' : '') +
      '>强制 Etchplan 回放（至少 5 条成功训练轨迹、2 个确定性步骤）</label>' +
      '<h3>评测样本</h3><label>OpenJudge 规则<select id="rule">' +
      options(rules, t.rule || 'exact') +
      '</select></label><small>训练集用于选优，独立留出集仅做最终验收，每组最多 100 条。包含模式只适用于预期关键词检查。</small>' +
      '<div class="pair">' +
      samples('training', '训练集 JSON') +
      samples('holdout', '留出集 JSON') +
      '</div>' +
      '<details><summary>指定候选版本（可选）</summary><p>按顺序先测试指定版本，剩余轮次自动搜索。每项包含 steps 数组和 prompt 文本。</p><textarea id="candidates" class="mono" rows="6">' +
      esc(json(t.candidates || [])) +
      '</textarea></details>',
    '提交优化',
    () => api('/jobs', { request_id: id, task: readTask() }),
  )
  stepEditor()
}
const note = '<label>处理说明<textarea id="note" required maxlength="500"></textarea></label>'
async function action(op, key, elem) {
  const req = requestId()
  const job = pathJob(key)
  switch (op) {
    case 'refresh':
      return refresh(true)
    case 'prev':
      offset = Math.max(0, offset - 50)
      return refresh()
    case 'next':
      if (snapshot.jobs.length === 50) offset += 50
      return refresh()
    case 'close':
      elem.closest('dialog').close()
      return
    case 'create':
      return editor()
    case 'open':
      return show(key)
    case 'compare':
      return compare(Number(key))
    case 'add':
      if (steps.length < 12) steps.push('trim')
      return stepEditor()
    case 'up':
      if (+key > 0) steps.splice(+key - 1, 0, ...steps.splice(+key, 1))
      return stepEditor()
    case 'remove':
      if (steps.length > 1) steps.splice(+key, 1)
      return stepEditor()
    case 'import':
      return $('#import').click()
    case 'save':
      return save(new Blob([json(readTask())], { type: 'application/json' }), 'evolution-task.json')
    case 'copy':
      return editor({ ...current.spec, name: current.spec.name.slice(0, 36) + '-copy' }, false)
    case 'iterate': {
      const t = await api(job)
      return editor({ ...t.spec, base: t.result.asset, candidates: [] }, false)
    }
    case 'cancel':
      return modal(
        '取消当前任务',
        '<p>正在执行的单次操作结束后停止。已经消耗的 Token 会保留在记录中。</p>',
        '确认取消',
        () => api(job + '/cancel', {}),
      )
    case 'retry':
      return modal(
        '新建重试任务',
        '<p>沿用原始输入、组件与预算，重新评测并单独计量。</p>',
        '确认重试',
        () => api(job + '/retry', { request_id: req }),
      )
    case 'approve':
    case 'reject':
      return modal(
        op === 'approve' ? '批准并生效' : '驳回候选',
        '<p>' + esc(current.title) + ' · ' + key.slice(0, 8) + '</p>' + note,
        '确认',
        () => api(job + '/review', { accept: op === 'approve', note: $('#note').value }),
      )
    case 'qualify': {
      const slots = Object.fromEntries(Object.keys(components).map((k) => [k, $('#slot-' + k).value]))
      return modal(
        '验证组件组合',
        '<pre>' +
          esc(json(slots)) +
          '</pre><p>提交完整的离线联通与兼容性测试。不会切换运行中的任务。</p>',
        '开始验证',
        () => api('/qualify', { request_id: req, slots }),
      )
    }
    case 'execute':
      return modal(
        '试运行 · ' + key,
        '<label>输入文本<textarea id="input" required maxlength="2048"></textarea></label>',
        '开始运行',
        () =>
          api('/assets/' + encodeURIComponent(key) + '/execute', {
            input: $('#input').value,
            request_id: req,
          }),
      )
    case 'rollback': {
      const rev = snapshot.releases.find((r) => r.name === key)
      return modal(
        '回滚 · ' + key,
        '<p>将 R' +
          rev.generation +
          ' 的指针切回上一次生效状态。首个修订回滚后恢复初始状态，历史记录保留。</p>' +
          note,
        '确认回滚',
        () =>
          api('/assets/' + encodeURIComponent(key) + '/rollback', {
            generation: rev.generation,
            note: $('#note').value,
          }),
      )
    }
    case 'schedule': {
      const existing = snapshot.schedules.find((s) => s.source === key)
      return modal(
        '夜间计划',
        '<p>每天按北京时间触发，沿用本任务的样本、组件、轮次及单次预算。已有生效版本时从该版本继续优化。</p><label>执行时间<input type="time" id="clock" required value="' +
          clock(existing) +
          '"></label><label class="row"><input type="checkbox" id="enabled" ' +
          (!existing || existing.enabled ? 'checked' : '') +
          '>启用每日运行</label>',
        '保存计划',
        () => {
          const [hour, minute] = $('#clock').value.split(':').map(Number)
          return api(job + '/schedule', { hour, minute, enabled: $('#enabled').checked })
        },
      )
    }
    case 'export':
      return save(await api(job + '/export', null, true), 'evolution-' + key.slice(0, 8) + '.zip')
  }
}
document.addEventListener('click', (event) => {
  const target = event.target.closest('[data-do]')
  if (target && (!busy || (target.dataset.do === 'close' && target.closest('dialog') === detail)))
    action(target.dataset.do, target.dataset.id, target).catch((e) => issue(e.message))
})
document.addEventListener('change', async (event) => {
  const t = event.target
  try {
    if (t.id === 'filter') {
      tabFilter = t.value
      offset = 0
      await refresh()
    }
    if (t.id === 'import' && t.files[0]) {
      if (t.files[0].size > 180000) throw Error('文件过大')
      const doc = JSON.parse(await t.files[0].text())
      if (doc?.actions) {
        const parsed = await api('/batch', doc)
        const original = readTask()
        editor(
          {
            ...original,
            kind: 'skill',
            base: parsed,
            etch_required: !parsed.steps.includes('model') && parsed.steps.length > 1,
          },
          false,
        )
      } else if (doc?.schema === 'hub.asset/1') {
        editor(
          { ...readTask(), name: doc.name, kind: doc.kind, base: doc.asset, etch_required: false },
          false,
        )
      } else editor(doc, false)
    }
    if (t.dataset.step != null) steps[Number(t.dataset.step)] = t.value
    if (t.id === 'kind' && t.value === 'prompt') {
      if (!steps.includes('model')) steps = ['model']
      $('#require').checked = false
      stepEditor()
    }
  } catch (e) {
    issue(e.message)
  }
})
m.addEventListener('submit', async (event) => {
  event.preventDefault()
  if (busy) return
  busy = true
  const submit = el('button[type=submit]', m)
  submit.disabled = true
  try {
    const result = await formAction()
    await refresh(true)
    if (result.id) await show(result.id)
    else if (detail.open) await show(current.id, true)
    m.close()
    if (!detail.open) toast('已保存')
  } catch (e) {
    issue(e.message)
  } finally {
    busy = false
    submit.disabled = false
  }
})
m.addEventListener('cancel', (e) => {
  if (busy) e.preventDefault()
})
detail.addEventListener('close', () => {
  current = null
  inspecting++
})
window.addEventListener('hashchange', () => {
  offset = 0
  tabFilter = ''
  if (me) refresh(true).catch((e) => issue(e.message))
})
window.addEventListener('storage', (e) => {
  if (e.key === 'qwenpaw_auth_token' || !e.key) location.reload()
})
async function start() {
  me = await api('/me')
  $('#account').textContent = me.username
  await refresh(true)
  $('#access').hidden = true
  $('#workspace').hidden = false
  const linked = new URLSearchParams(location.search).get('job')
  if (linked && /^[a-f0-9]{32}$/.test(linked) && route() === 'jobs') await show(linked).catch(e => issue(e.message))
  let polling = false
  let lastDaily = Date.now()
  setInterval(async () => {
    if (!me || busy || m.open || document.hidden || polling) return
    polling = true
    try {
      if (route() === 'daily' && Date.now() - lastDaily >= (window.traceDesk.running() ? 3000 : 60000) &&
          !document.querySelector('dialog[open],body.tr-wait,#content select:focus,#content input:focus')) {
        lastDaily = Date.now()
        await refresh()
      }
      if (detail.open && current && pending(current.state)) await show(current.id, true)
      if (['jobs', 'review'].includes(route()) && document.activeElement?.id !== 'filter')
        await refresh()
    } catch (e) {
      issue(e.message)
    } finally {
      polling = false
    }
  }, 4000)
}
start().catch((e) => deny(e.message))
