'use strict'
const $ = (id) => document.getElementById(id)
const key = 'qwenpaw_auth_token',
  token = localStorage.getItem(key)
const kind = { skill: '技能', memory: '记忆', sop: 'SOP' }
const route = { parts: '零件差集与清单', filter: '表格等值筛选', checklist: '人工清单' }
const mode = {
  local: '本地提取',
  model: '内网模型精炼',
  unconfigured: '未配置模型，已本地提取',
  unknown: '精炼未取得完整用量，保留本地草稿',
  running: '精炼中',
  fallback: '精炼未通过，保留本地草稿',
}
const fmt = (n) => (n == null ? '未知' : n.toLocaleString('zh-CN'))
const when = (n) =>
  new Date(n * 1000).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false })
const el = (tag, value = '', cls = '') => {
  const e = document.createElement(tag)
  e.textContent = value
  e.className = cls
  return e
}
const wrap = (cls, ...children) => {
  const e = el('div', '', cls)
  e.append(...children)
  return e
}
const tag = (s) => el('span', s, 'tag')
const title = (s) => el('h3', s)
const empty = (s) => el('p', s, 'empty')
const desc = (s) => el('p', s)
const code = (s) => el('pre', s)
const link = (href, label) => {
  const a = el('a', label)
  a.href = href
  return a
}
let state,
  scan,
  submit,
  offset = 0,
  busy = false
const runs = new Map()
async function api(path = '', data, module = 'evolution/personal') {
  if (!token || token !== localStorage.getItem(key)) throw Error('请返回工作区重新登录')
  const r = await fetch('/api/hub/' + module + path, {
    method: data ? 'POST' : 'GET',
    body: data ? JSON.stringify(data) : undefined,
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    cache: 'no-store',
    redirect: 'error',
  })
  const v = await r.json().catch(() => ({}))
  if (!r.ok)
    throw Error(
      r.status === 404
        ? '记录不可见或收件人尚未打开个人自进化页面'
        : typeof v.detail === 'string'
          ? v.detail
          : '服务暂不可用',
    )
  return v
}
function notice(s, bad = false) {
  $('notice').textContent = s
  $('notice').className = bad ? 'bad' : ''
}
async function perform(fn) {
  if (busy) return
  busy = true
  document.querySelector('main').inert = true
  $('confirm').disabled = true
  $('error').textContent = ''
  notice('正在核对工作区…')
  try {
    const msg = await fn()
    notice(msg || '已刷新')
  } catch (e) {
    notice(e.message, true)
    $('error').textContent = e.message
  } finally {
    busy = false
    document.querySelector('main').inert = false
    $('confirm').disabled = false
  }
}
function button(label, fn, primary = false) {
  const b = el('button', label, primary ? 'primary' : '')
  b.type = 'button'
  b.onclick = () => perform(fn)
  return b
}
function tabs() {
  const cur =
    ['scan', 'mine', 'proof', 'catalog', 'published'].find((id) => '#' + id === location.hash) ||
    'scan'
  document.querySelectorAll('.tab').forEach((t) => (t.hidden = t.id !== cur))
  document
    .querySelectorAll('nav a')
    .forEach((a) => a.toggleAttribute('aria-current', a.hash === '#' + cur))
}
function go(id) {
  history.replaceState(null, '', '#' + id)
  tabs()
  $('tabs').scrollIntoView()
}
window.addEventListener('hashchange', tabs)
window.addEventListener('storage', (e) => {
  if (!e.key || e.key === key) location.reload()
})
function field(name, label, type, val = '', limit = 1800) {
  const box = el('label', label)
  const input = el(type === 'textarea' ? 'textarea' : 'input')
  input.name = name
  input.required = true
  if (type === 'check') {
    input.type = 'checkbox'
    box.prepend(input)
  } else {
    if (type === 'textarea') input.rows = 5
    input.maxLength = limit
    input.value = val
    box.append(input)
  }
  return box
}
function modal(name, items, fn, ok) {
  $('title').textContent = name
  $('fields').replaceChildren(...items)
  $('error').textContent = ''
  $('confirm').textContent = ok
  submit = fn
  $('dialog').showModal()
  return '请核对内容后确认'
}
$('form').onsubmit = (e) => {
  e.preventDefault()
  perform(async () => {
    const v = Object.fromEntries(new FormData(e.target))
    const msg = await submit(v)
    $('dialog').close()
    await refresh()
    return msg || '操作已完成'
  })
}
$('cancel').onclick = () => $('dialog').close()
function list(id, rows, make, message) {
  $(id).replaceChildren(...(rows.length ? rows.map(make) : [empty(message)]))
}
function selected(v) {
  return { agent: v.agent, chat: v.chat, fingerprint: v.fingerprint }
}
async function load(n) {
  if (!$('agent').value) throw Error('请先打开个人工作区')
  scan = await api('/flows?agent=' + encodeURIComponent($('agent').value) + '&offset=' + n)
  offset = n
  let python = ''
  if (scan.items.some((v) => v.eligible)) {
    try {
      const found = await api('/scan', { agent: $('agent').value, offset: n }, 'sop/python')
      python = ' · 新增 Python SOP 草稿 ' + found.created + ' 份'
    } catch {
      python = ' · Python SOP 扫描暂不可用'
    }
  }
  render()
  return (
    '第 ' +
    (offset / 12 + 1) +
    ' 页，跳过 ' +
    scan.skipped +
    ' 条未完成、计量不全或无法读取的记录' +
    python
  )
}
const topic = (value) =>
  value.length < 72 ? value : value.slice(0, 71).replace(/[、， ][A-Za-z0-9_-]*$/, '') + '…'
function flowCard(v) {
  const actions = wrap('controls')
  if (v.eligible) {
    const existing = state.flows.find((f) => f.id === v.id)
    if (
      !existing &&
      state.flows.some((f) => f.info.agent === v.agent && f.info.topic === v.topic)
    ) {
      actions.append(button('已发现相似流程，先查看已有资产', () => go('mine')))
    }
    actions.append(
      button(
        existing ? '查看个人资产' : '生成个人草稿',
        async () => {
          if (!existing) {
            const refine = $('refine').checked
            if (
              refine &&
              !confirm('将本流程的脱敏片段发送给运维配置的内网模型，最多调用一次。确认继续？')
            )
              return '已取消'
            const reply = await api('/generate', { ...selected(v), refine })
            await refresh()
            const f = state.flows.find((x) => x.id === reply.id)
            go('mine')
            return mode[f.mode] + ' · ' + fmt(f.cost) + ' Token，已保存为私有草稿'
          }
          go('mine')
        },
        true,
      ),
    )
  } else actions.append(tag('低于门槛 · 仅可用于复验'))
  return wrap(
    'item',
    wrap('row', title(topic(v.topic)), el('strong', fmt(v.tokens) + ' Token')),
    desc(
      when(v.end) +
        ' · ' +
        v.count +
        ' 轮 · 输入 ' +
        fmt(v.prompt) +
        ' · 第 ' +
        v.peak +
        ' 轮消耗最高，使用 ' +
        fmt(v.peak_tokens) +
        ' Token',
    ),
    desc(
      '工具调用 ' +
        v.calls +
        ' 次　' +
        Object.entries(v.tools)
          .map(([n, k]) => n + ' × ' + k)
          .join('　'),
    ),
    actions,
  )
}
function edit(a) {
  const fixed = a.route && a.route !== 'checklist'
  return modal(
    '编辑个人草稿',
    [
      field('title', '名称', 'text', a.title, 70),
      fixed ? code(a.body) : field('body', '正文', 'textarea', a.body),
    ],
    async (v) => {
      await api('/assets/' + a.id + '/edit', { rev: a.rev, title: v.title, body: v.body || a.body })
    },
    '保存',
  )
}
function apply(a) {
  const hint =
    a.kind === 'skill'
      ? '在原智能体新建按需加载的技能，不常驻系统提示。'
      : a.kind === 'memory'
        ? '在原工作区 ReMe 新增独立的知识条目。'
        : a.batch
          ? '将固定动作导入个人 SOP 草稿，按原有流程审批后运行。'
          : '保存为逐项执行的个人清单。'
  return modal(
    '应用到 ' + a.agent,
    [
      desc(hint),
      title(a.title),
      code(a.body),
      ...(a.batch ? [code(JSON.stringify(a.batch, null, 2))] : []),
      field('review', '已检查内容、权限和适用条件', 'check'),
    ],
    async () => {
      await api('/assets/' + a.id + '/apply', { rev: a.rev, confirmed: true })
      return '已应用至本人工作区'
    },
    '确认应用',
  )
}
function publication(a, admin = false, offer = false) {
  const fixed = a.route && a.route !== 'checklist'
  const defaults = {
    parts: '输入已发布、已排产零件号数组。\n去重并计算未排产差集。\n生成未排产清单。',
    filter: '输入记录、字段及目标值。\n按字段精确匹配并返回结果。',
  }
  const fields = [
    desc(
      offer
        ? '只把以下共享稿交给本 Hub 管理员，供其审核发布。请移除个人信息、原始材料、编号和内部路径。'
        : '仅发布以下版本。请移除个人信息、原始材料、编号和内部路径。接收人可以独立保存副本。',
    ),
    field('title', '共享名称', 'text', a.shared_title || '', 70),
  ]
  if (fixed) fields.push(code(defaults[a.route]))
  else
    fields.push(
      field(
        'body',
        a.kind === 'memory' ? '另写一份可复用的记忆摘要' : '共享正文',
        'textarea',
        a.shared_body || (admin ? a.template : a.kind === 'memory' ? '' : a.body),
      ),
    )
  if (offer) {
    fields.push(field('checked', '已复核共享稿，允许管理员另行发布', 'check'))
    return modal(
      '交给管理员发布',
      fields,
      async (v) => {
        await api('/assets/' + a.id + '/offer', {
          rev: a.rev,
          confirmed: true,
          title: v.title,
          body: fixed ? defaults[a.route] : v.body,
        })
        return '管理员可查看共享稿，其他成员尚未收到'
      },
      '提交共享稿',
    )
  }
  fields.push(field('audience', '接收人登录名（需先访问过此页面）', 'text', '', 120))
  const all = field('all', '向本 Hub 全员发布', 'check')
  const cb = all.querySelector('input'),
    recipient = fields[fields.length - 1].querySelector('input')
  cb.required = false
  cb.onchange = () => {
    recipient.disabled = cb.checked
  }
  fields.push(all, field('consent', '已检查共享版本和发布范围', 'check'))
  return modal(
    '发布' + kind[a.kind] + ' · ' + (admin ? a.username : a.agent),
    fields,
    async (v) => {
      await api('/assets/' + a.id + '/publish', {
        rev: a.rev,
        title: v.title,
        body: fixed ? defaults[a.route] : v.body,
        audience: cb.checked ? '*' : v.audience,
        all: cb.checked,
        confirmed: true,
      })
      return '已发布独立版本，可在发布管理撤回'
    },
    '发布',
  )
}
async function reuse(a) {
  const sop = (path, data) => api(path, data, 'sop')
  const stored = (await sop('')).versions.find((v) => v.id === a.installed && v.current)
  if (!stored || stored.status !== 'approved')
    return '请先到 SOP 中心提交此版本，由其他管理员审批后再运行。'
  const canonical = (actions) =>
    JSON.stringify(actions, (_key, v) =>
      v && typeof v === 'object' && !Array.isArray(v)
        ? Object.fromEntries(
            Object.keys(v)
              .sort()
              .map((k) => [k, v[k]]),
          )
        : v,
    )
  if (canonical(stored.actions) !== canonical(a.batch.actions))
    throw Error('SOP 动作已变化，请回到 SOP 中心核对版本')
  const parts = a.route === 'parts'
  const fields = parts
    ? [
        field('released', '已发布零件号', 'textarea', '', 32000),
        field('scheduled', '已排产零件号（允许为空）', 'textarea', '', 32000),
      ]
    : [
        field('rows', '记录数组（JSON）', 'textarea', '', 64000),
        field('field', '字段', 'text', '', 100),
        field('equals', '匹配值', 'text', '', 500),
      ]
  if (parts) fields[1].querySelector('textarea').required = false
  const request = Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) =>
    n.toString(16).padStart(2, '0'),
  ).join('')
  const ids = (s) => s.split(/[、，,\s]+/u).filter(Boolean)
  let sent
  return modal(
    '直接运行 · ' + route[a.route],
    [
      desc(
        (parts
          ? '编号用顿号、逗号、空格或换行分隔。结果写入本次运行的未排产清单。'
          : '按字符串精确匹配。') + '输入和结果保存在 SOP 运行记录中，沿用原审批权限。',
      ),
      ...fields,
      field('confirmRun', '已核对本次输入，直接执行已批准的本地步骤', 'check'),
    ],
    async (v) => {
      const args = parts
        ? { released: ids(v.released), scheduled: ids(v.scheduled) }
        : { rows: JSON.parse(v.rows), field: v.field, equals: v.equals }
      if (parts && !args.released.length) throw Error('请填写已发布编号')
      if (sent && sent !== JSON.stringify(args))
        throw Error('输入已变化，请先查看原运行记录，再重新打开表单')
      sent = JSON.stringify(args)
      let r = await sop('/versions/' + a.installed + '/runs', { rev: stored.rev, args, request })
      if (r.status === 'paused') r = await sop('/runs/' + r.id, { rev: r.rev, action: 'continue' })
      if (r.status !== 'completed') return '运行已记录，请前往 SOP 中心检查审批和执行状态。'
      const value = parts ? r.results[1].text : JSON.stringify(r.results[0], null, 2)
      runs.set(a.id, { id: r.id, value })
      return '本地执行完成 · ' + r.id.slice(0, 8) + ' · 可前往节省复验核对结果'
    },
    '确认本地运行',
  )
}
function assetCard(a) {
  const status = {
    draft: '私有草稿',
    writing: '应用中',
    uncertain: '待重新核对',
    applied: '已应用',
  }[a.status]
  const row = wrap(
    'row',
    tag(kind[a.kind]),
    title(a.title),
    el('small', a.agent + ' · ' + status + (a.imported ? ' · 领取副本' : '')),
  )
  const buttons = wrap('controls')
  if (a.status === 'draft') buttons.append(button('编辑', () => edit(a)))
  if (['draft', 'uncertain'].includes(a.status))
    buttons.append(
      button(a.status === 'draft' ? '应用到我的工作区' : '重新核对写入', () => apply(a), true),
    )
  if (a.status === 'applied' && !a.imported) {
    buttons.append(
      button('发布给其他用户', () => publication(a)),
      button(a.shared_title ? '更新共享稿' : '交给管理员发布', () => publication(a, false, true)),
    )
    if (a.shared_title)
      buttons.append(
        button('收回共享稿', async () => {
          if (!confirm('从管理员待发布列表收回共享稿？已发布版本请在发布管理中另行撤回。'))
            return '已取消'
          await api('/assets/' + a.id + '/offer', { rev: a.rev, confirmed: true, remove: true })
          await refresh()
          return '共享稿已收回'
        }),
      )
  }
  const card = wrap('item', row, code(a.body))
  if (a.batch) {
    const d = el('details')
    d.append(
      el('summary', '查看固定动作 · ' + route[a.route]),
      code(JSON.stringify(a.batch, null, 2)),
    )
    card.append(d)
    if (a.installed)
      buttons.append(
        button('直接运行 SOP', () => reuse(a), true),
        link('/hub/sop', '前往 SOP 审批和运行 ↗'),
      )
    const run = runs.get(a.id)
    if (run)
      card.append(
        title('本次结果 · ' + run.id.slice(0, 8)),
        code(run.value),
        link('#proof', '核验节省量'),
      )
  }
  if (a.installed === 'checklist') {
    const steps = a.body.split('\n').filter((v) => v.trim())
    card.append(
      desc('已完成 ' + a.runs + ' 次 · 当前第 ' + (a.step + 1) + ' / ' + steps.length + ' 步'),
      code(steps[a.step]),
    )
    buttons.append(
      button('确认完成此步', async () => {
        await api('/assets/' + a.id + '/step', { step: a.step, runs: a.runs })
        await refresh()
      }),
    )
  } else if (a.installed) card.append(el('small', '写入位置　' + a.installed))
  card.append(buttons)
  return card
}
async function prove(f, direct = false) {
  const choices = direct
    ? (await api('/flows/' + f.id + '/runs')).map((r) => ({
        run: r.id,
        topic: 'SOP · ' + r.id.slice(0, 8),
        tokens: 0,
        end: r.created,
      }))
    : (scan?.items || []).filter(
        (v) => v.agent === f.info.agent && v.id !== f.id && v.start >= f.created,
      )
  if (!choices.length)
    return direct
      ? '暂无可关联记录，请先在 SOP 中心完成运行。'
      : '请到高耗流程扫描包含新会话的页面，再返回此处复验。'
  const box = el('label', direct ? '本人已完成的固定 SOP' : '同智能体的新会话'),
    select = el('select')
  select.name = 'test'
  choices.forEach((v, i) =>
    select.append(new Option(v.topic + ' · ' + fmt(v.tokens) + ' Token · ' + when(v.end), i)),
  )
  box.append(select)
  const flag = field('quality', '质量达标（未勾选只计成本）', 'check')
  flag.querySelector('input').required = false
  return modal(
    '核算节省量',
    [
      desc('原流程 · ' + f.info.topic),
      box,
      ...(direct
        ? [field('direct', '已直接提交结构化参数，未额外调用模型或计入其他复验', 'check')]
        : []),
      field('note', '核验依据', 'text', '', 200),
      flag,
      field('same', '已核对任务范围、输入规模和交付要求可比', 'check'),
    ],
    async (v) => {
      await api('/flows/' + f.id + '/verify', {
        ...(direct ? { run: choices[v.test].run, direct: !!v.direct } : selected(choices[v.test])),
        equivalent: true,
        quality: !!v.quality,
        note: v.note,
      })
    },
    '记录复验',
  )
}
function proof(f) {
  const c = wrap(
    'item',
    wrap('row', title(topic(f.info.topic)), tag(f.info.agent)),
    desc(
      '原流程 ' +
        fmt(f.info.tokens) +
        ' · ' +
        mode[f.mode] +
        ' · 生成开销 ' +
        fmt(f.cost) +
        ' Token',
    ),
    title(f.net == null ? '净节省待核算' : '按原流程估算净节省 ' + fmt(f.net) + ' Token'),
  )
  for (const direct of [false, true]) {
    const tests = f.proofs.filter((p) => !!p.direct === direct)
    if (!tests.length) continue
    const passed = tests.filter((p) => p.quality).length
    const cost = tests.reduce((sum, p) => sum + p.total, 0)
    const gain = passed * f.info.tokens - cost
    c.append(
      desc(
        (direct ? '本地 SOP' : '普通对话') +
          ' · 达标 ' +
          passed +
          ' / ' +
          tests.length +
          ' · 实耗 ' +
          fmt(cost) +
          ' · 计入 ' +
          (gain > 0 ? '+' : '') +
          fmt(gain) +
          ' Token',
      ),
    )
  }
  f.proofs.forEach((p) =>
    c.append(
      desc(
        when(p.at) +
          (p.direct ? ' · 直接运行 SOP · ' : ' · 复验会话 · ') +
          (p.quality ? '达标' : '未达标') +
          ' · ' +
          fmt(p.total) +
          ' Token · ' +
          p.note,
      ),
    ),
  )
  const actions = wrap('controls')
  if (state.assets.some((a) => a.flow === f.id && a.status === 'applied'))
    actions.append(button('关联复验会话', () => prove(f)))
  else c.append(desc('应用个人资产后可复验。'))
  if (
    state.assets.some(
      (a) =>
        a.flow === f.id && a.kind === 'sop' && a.route !== 'checklist' && a.status === 'applied',
    )
  )
    actions.append(button('关联本地 SOP 运行', () => prove(f, true)))
  c.append(actions)
  return c
}
function render() {
  const s = state
  $('who').textContent = s.username
  $('admin').hidden = !s.admin
  $('manage').hidden = !s.admin
  $('total').textContent = fmt(s.assets.length)
  $('spent').textContent = s.flows.some((f) => f.cost == null)
    ? '待核实'
    : fmt(s.flows.reduce((n, f) => n + f.cost, 0))
  const verified = s.flows.filter((f) => f.net != null)
  $('net').textContent = verified.length ? fmt(verified.reduce((n, f) => n + f.net, 0)) : '待复验'
  $('eligible').textContent = scan ? fmt(scan.items.filter((v) => v.eligible).length) : '未扫描'
  list(
    'flows',
    scan?.items || [],
    flowCard,
    scan ? '本页没有可核算的会话' : '点击「扫描我的会话」读取当前智能体的实际用量',
  )
  $('prev').disabled = !offset
  $('next').disabled = !scan?.more
  $('paging').textContent = scan ? '第 ' + (1 + offset / 12) + ' 页' : ''
  list('assets', s.assets, assetCard, '暂无个人资产。扫描高耗流程或从共享库领取。')
  list('proofs', s.flows, proof, '生成个人草稿后，将在这里保留原流程用量。')
  list(
    'shared',
    s.catalog,
    (p) =>
      wrap(
        'item',
        wrap('row', tag(kind[p.kind]), title(p.title)),
        code(p.body),
        button(
          '领取到 ' + ($('agent').value || '个人智能体'),
          async () => {
            if (!$('agent').value) throw Error('请先打开个人工作区')
            await api('/publications/' + p.id + '/copy', { agent: $('agent').value })
            await refresh()
            go('mine')
            return '已领取，请核对后再应用'
          },
          true,
        ),
      ),
    '暂无可领取的版本',
  )
  list(
    'outgoing',
    s.outgoing,
    (p) => {
      const row = wrap(
        'item',
        wrap('row', tag(kind[p.kind]), title(p.title)),
        desc(when(p.created) + ' · ' + p.label),
      )
      if (p.revoked) row.append(tag('已撤回'))
      else
        row.append(
          button('撤回', async () => {
            if (confirm('停止后续领取？已领取的个人副本将保留。')) {
              await api('/publications/' + p.id + '/withdraw', {})
              await refresh()
              return '已撤回'
            }
          }),
        )
      return row
    },
    '暂无发布记录',
  )
  if (s.admin)
    list(
      'managed',
      s.managed,
      (a) =>
        wrap(
          'item',
          wrap(
            'row',
            tag(kind[a.kind]),
            title(a.username),
            desc((route[a.pattern] || '') + ' · ' + a.id.slice(0, 8)),
            button(a.shared_title ? '审阅并发布 · ' + a.shared_title : '编写共享版本', () =>
              publication(a, true),
            ),
          ),
        ),
      '暂无可发布的其他成员资产',
    )
}
async function refresh() {
  state = await api()
  render()
}
async function init() {
  await refresh()
  const current = $('agent').value
  const agents = await api('/agents')
  $('agent').replaceChildren(...agents.map((a) => new Option(a.name || a.id, a.id)))
  if (agents.some((a) => a.id === current)) $('agent').value = current
  if (current !== $('agent').value) {
    scan = null
    offset = 0
  }
  render()
}
$('scanNow').onclick = () => perform(() => load(0))
$('prev').onclick = () => perform(() => load(Math.max(0, offset - 12)))
$('next').onclick = () => perform(() => load(offset + 12))
$('agent').onchange = () => {
  scan = null
  offset = 0
  render()
}
$('reload').onclick = () => perform(init)
tabs()
perform(init)
