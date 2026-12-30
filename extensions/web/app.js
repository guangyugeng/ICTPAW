'use strict'
const $ = (id) => document.getElementById(id)
const node = (tag, text, cls = '') => {
  const el = document.createElement(tag)
  el.textContent = text
  el.className = cls
  return el
}
const base = '/api/platform/'
const key = 'qwenpaw_auth_token',
  token = localStorage.getItem(key)
const labels = {
  running: '运行中',
  starting: '启动中',
  stopped: '已停用',
  offline: '未就绪',
  start: '启动',
  stop: '停用',
  restart: '重启',
  upgrade: '切换版本',
  rollback: '回退',
  done: '已完成',
  review: '待复核',
  expired: '租约过期',
  failed: '失败',
  deferred: '已延后',
  cancelled: '已取消',
}
const events = {
  'documents.parsed': 'PDF 已解析',
  'knowledge.ready': '知识已写入',
  'sop.synced': 'SOP 已同步',
  'evolution.usage': '模型用量',
}
const fields = {
  start: '开始时间',
  end: '结束时间',
  parallel: '并发上限',
  token_budget: '评测 Token 预算',
  max_docs: 'PDF 启动上限',
  max_evolution: '评测启动上限',
  max_sop: 'SOP 扫描上限',
  max_knowledge: '索引检查上限',
}
const clock = (n) => [Math.floor(n / 60), n % 60].map((x) => String(x).padStart(2, '0')).join(':')
const date = (t) =>
  new Date(t * 1000).toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
const line = (a, b, c) => {
  const e = node('div', '', 'line')
  ;[a, b, c].forEach((v) => e.append(node('span', v)))
  return e
}
const link = (title, href) => {
  const a = node('a', title)
  a.href = href
  return a
}
let current,
  model,
  pending,
  busy = false
addEventListener('storage', (e) => {
  if (!e.key || e.key === key) location.reload()
})
async function api(path, body) {
  if (!token || token !== localStorage.getItem(key)) throw Error('请返回工作区登录')
  const r = await fetch(base + path, {
    cache: 'no-store',
    redirect: 'error',
    method: body ? 'POST' : 'GET',
    body: body ? JSON.stringify(body) : undefined,
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
  })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw Error(typeof data.detail === 'string' ? data.detail : '服务暂不可用')
  return data
}
function choose(item, op) {
  pending = [item.name, op]
  $('choice').textContent = labels[op] + ' · ' + item.title
  $('warning').textContent =
    op === 'stop'
      ? '该模块将停止提供服务，待办记录保留。正在执行的任务可能中断。'
      : op === 'rollback'
        ? '回退至 ' + item.previous + '，数据库保持当前状态。'
        : op === 'start'
          ? '启动后将检查服务健康状态。'
          : '仅重启当前模块。切换失败时自动恢复原配置，请在空闲时操作。'
  $('versionLabel').hidden = op !== 'upgrade'
  $('version').replaceChildren(
    ...current.versions.filter((v) => v !== item.version).map((v) => new Option(v, v)),
  )
  $('change').showModal()
}
function card(item) {
  const c = node('article', ''),
    title = node('div', '', 'row')
  const badge = node('span', labels[item.state], 'right flag ' + item.state)
  if (item.name === 'scheduler' && item.state === 'running') {
    badge.id = 'dispatch'
    badge.textContent = '读取策略中'
    badge.className = 'right flag stopped'
  }
  title.append(node('h2', item.title), badge)
  c.append(title, node('p', item.description))
  const ops = node('div', '', 'ops')
  if (current.admin) {
    c.append(
      node(
        'small',
        item.external
          ? '由外部服务管理'
          : (item.version === 'bundled' ? '随本次部署安装' : '版本 ' + item.version) +
              (item.restarts ? ' · 异常重启 ' + item.restarts + ' 次' : ''),
      ),
    )
    if (!item.external) {
      const actions = item.enabled ? ['stop', 'restart'] : ['start']
      if (current.versions.length > 1) actions.push('upgrade')
      if (item.previous) actions.push('rollback')
      for (const op of actions) {
        const b = node('button', labels[op])
        b.dataset.module = item.name
        b.dataset.op = op
        b.onclick = () => choose(item, op)
        ops.append(b)
      }
    }
  }
  if (item.name === 'evolution' && current.admin && item.state === 'running')
    ops.append(link('管理端 ↗', '/hub/evolution'))
  if (item.href && item.state === 'running') ops.append(link('打开 ↗', item.href))
  c.append(ops)
  return c
}
function schedule(value) {
  model = value.policy
  $('dispatch').textContent = model.enabled ? '派发已启用' : '派发已暂停'
  $('dispatch').className = 'right flag ' + (model.enabled ? 'running' : 'stopped')
  $('paused').hidden = model.enabled
  $('status').textContent =
    '北京时间 ' +
    clock(model.start) +
    ' – ' +
    clock(model.end) +
    ' · ' +
    (!model.enabled
      ? '派发已暂停'
      : value.busy
        ? '正在为在线任务让出算力'
        : value.window
          ? '可派发'
          : '等待窗口') +
    ' · 并发 ' +
    value.active +
    ' / ' +
    model.parallel
  const limits = [
    ['PDF 解析', value.counts.documents || 0, model.max_docs],
    ['自动评测', value.counts.evolution || 0, model.max_evolution],
    ['SOP 扫描', value.counts.sop || 0, model.max_sop],
    ['索引检查', value.counts.knowledge || 0, model.max_knowledge],
    ['评测 Token 已用及预留', value.tokens, model.token_budget],
  ]
  $('limits').replaceChildren(
    ...limits.map(([k, n, m]) => {
      const e = node('div', k)
      e.append(node('b', n.toLocaleString() + ' / ' + m.toLocaleString()))
      return e
    }),
  )
  $('runs').replaceChildren(
    ...value.recent.map((r) =>
      line(
        current.items.find((i) => i.name === r.module)?.title || r.module,
        date(r.created),
        labels[r.outcome] || r.outcome,
      ),
    ),
  )
  if (!value.recent.length) $('runs').textContent = '暂无执行记录'
}
async function refresh() {
  if (busy) return
  busy = true
  try {
    const state = await api('modules')
    current = state
    $('probe').hidden = !state.admin
    const live = state.items.filter((x) => x.state === 'running')
    $('summary').textContent =
      live.length +
      ' / ' +
      state.items.length +
      ' 个模块运行中 · ' +
      (state.admin ? '管理员视图' : '个人工作区')
    $('nav').replaceChildren(...live.filter((x) => x.href).map((i) => link(i.title, i.href)))
    $('modules').replaceChildren(...state.items.map(card))
    const sections = [
      ['scheduler', 'schedule', schedule],
      [
        'knowledge',
        'knowledge',
        (v) =>
          $('entries').replaceChildren(
            ...v.map((i) =>
              line(
                i.published,
                i.pages + ' 页',
                i.indexed === 1
                  ? '已索引'
                  : i.indexed === 0
                    ? '待索引'
                    : i.checked
                      ? '等待授权'
                      : '待检查',
              ),
            ),
          ),
      ],
      [
        'tokens',
        'tokens',
        (v) =>
          $('costs').replaceChildren(
            ...v.map((i) =>
              line(
                events[i.kind] || i.kind,
                i.records + ' 条',
                i.tokens != null ? i.tokens + ' Token' : i.pages != null ? i.pages + ' 页' : '—',
              ),
            ),
          ),
      ],
      [
        'events',
        'events',
        (v) =>
          $('journal').replaceChildren(
            ...v.map((i) => line(events[i.kind] || i.kind, '#' + i.seq, date(i.at))),
          ),
      ],
    ]
    await Promise.all(
      sections.map(async ([id, section, render]) => {
        if (!live.some((x) => x.name === id)) {
          $(section).hidden = true
          return
        }
        try {
          const value = await api(id)
          render(value)
          $(section).hidden = false
          if (Array.isArray(value) && !value.length)
            $(section).lastElementChild.textContent = '暂无记录'
        } catch (e) {
          $(section).hidden = true
          if (id === 'scheduler') $('dispatch').textContent = '策略不可用'
          $('notice').textContent = '部分数据未更新 · ' + e.message
        }
      }),
    )
  } catch (e) {
    $('summary').textContent = e.message
    $('modules').replaceChildren()
    $('nav').replaceChildren()
    document.querySelectorAll('section:not(#modules)').forEach((el) => (el.hidden = true))
  } finally {
    busy = false
  }
}
for (const [k, label] of Object.entries(fields)) {
  const row = node('label', label),
    field = node('input', '')
  field.name = k
  field.required = true
  field.type = ['start', 'end'].includes(k) ? 'time' : 'number'
  if (field.type === 'number') {
    field.min = 1
    field.max = k === 'parallel' ? 16 : k === 'token_budget' ? 1000000000 : 500
  }
  row.append(field)
  $('fields').append(row)
}
$('edit').onclick = () => {
  const form = $('settings').elements
  for (const k of Object.keys(fields))
    form[k].value = form[k].type === 'time' ? clock(model[k]) : model[k]
  form.enabled.checked = model.enabled
  $('policy').showModal()
}
function submit(formId, fn) {
  const form = $(formId)
  form.onsubmit = async (e) => {
    e.preventDefault()
    const dialog = form.closest('dialog'),
      button = e.submitter
    button.disabled = true
    try {
      await fn(form.elements)
      dialog.close()
      $('notice').textContent = '操作已完成'
      await refresh()
    } catch (err) {
      dialog.querySelector('.error').textContent = err.message
    } finally {
      button.disabled = false
    }
  }
}
submit('settings', (form) => {
  const body = {}
  if (form.enabled.checked !== model.enabled) body.enabled = form.enabled.checked
  for (const k of Object.keys(fields))
    body[k] =
      form[k].type === 'time'
        ? form[k].value.split(':').reduce((n, s) => n * 60 + Number(s), 0)
        : Number(form[k].value)
  return api('scheduler', body)
})
submit('action', () =>
  api(
    'modules/' + pending.join('/'),
    pending[1] === 'upgrade' ? { version: $('version').value } : {},
  ),
)
document
  .querySelectorAll('[data-close]')
  .forEach((b) => (b.onclick = () => b.closest('dialog').close()))
document
  .querySelectorAll('dialog')
  .forEach((d) => (d.onclose = () => (d.querySelector('.error').textContent = '')))
$('reload').onclick = refresh
refresh().then(() => {
  if (location.hash) $(location.hash.slice(1))?.scrollIntoView()
})
setInterval(() => {
  if (!document.hidden && !document.querySelector('dialog[open]')) refresh()
}, 15000)

$('probe').onclick = async () => {
  try {
    const v = await api('compatibility')
    $('contract').textContent = !v.runtimes
      ? 'Runtime 接口字段不兼容'
      : v.sample
        ? '身份与运行环境清单检查通过'
        : '身份检查通过，暂无运行环境可供核对'
  } catch (e) {
    $('contract').textContent = e.message
  }
}
$('revoke').onclick = async () => {
  try {
    await api('revoke', {})
    location.replace('/')
  } catch (e) {
    $('contract').textContent = e.message
  }
}
