'use strict'
const $ = (id) => document.getElementById(id),
  token = localStorage.getItem('qwenpaw_auth_token'),
  base = '/api/hub/sop/python'
const status = {
  draft: '私有草稿',
  pending: '待审批',
  approved: '已批准',
  rejected: '已驳回',
  revoked: '已撤销',
  completed: '已完成',
  running: '运行中',
  failed: '失败',
  interrupted: '已中断',
}
const modes = { chat: '对话复用', test: '回放', manual: '手动执行' }
const fmt = (t) => new Date(t * 1000).toLocaleString('zh-CN', { hour12: false }),
  pretty = (v) => JSON.stringify(v, null, 2)
const el = (tag, txt = '', cls = '') => {
  const n = document.createElement(tag)
  n.className = cls
  n.textContent = txt
  return n
}
const wrap = (cls, ...items) => {
  const box = el('div', '', cls)
  box.append(...items)
  return box
}
const msg = (s, bad = false) => {
  $('notice').textContent = s
  $('notice').className = bad ? 'bad' : ''
}
let state,
  tab,
  selected,
  busy = false,
  submit,
  offset = 0
async function api(path = '', body, file = false) {
  if (!token || token !== localStorage.getItem('qwenpaw_auth_token'))
    throw Error('请重新登录工作区')
  const r = await fetch(base + path, {
    method: body ? 'POST' : 'GET',
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
    redirect: 'error',
  })
  if (r.ok && file) return await r.blob()
  const v = await r.json().catch(() => ({}))
  if (!r.ok)
    throw Error(
      r.status === 404
        ? '记录不可见或接收人尚未访问 Python SOP 页面'
        : r.status === 413
          ? '请求过大'
          : typeof v.detail === 'string'
            ? v.detail
            : '服务未就绪',
    )
  return v
}
async function perform(fn) {
  if (busy) return
  busy = true
  document.querySelector('main').inert = true
  $('confirm').disabled = true
  $('error').textContent = ''
  msg('正在处理…')
  try {
    msg((await fn()) || '已更新')
  } catch (e) {
    msg(e.message, true)
    $('error').textContent = e.message
  } finally {
    busy = false
    document.querySelector('main').inert = false
    $('confirm').disabled = false
  }
}
const button = (name, fn, primary = false) => {
  const b = el('button', name, primary ? 'primary' : '')
  b.type = 'button'
  b.onclick = () => perform(fn)
  return b
}
function field(label, name, value = '', rows = 0, kind = 'text') {
  const box = el('label', label),
    i = el(rows ? 'textarea' : 'input')
  i.name = name
  i.required = !['pattern', 'files'].includes(name)
  if (rows) {
    i.rows = rows
    i.spellcheck = false
  } else {
    i.type = kind
  }
  if (kind === 'checkbox') box.prepend(i)
  else {
    if (kind === 'file') i.multiple = true
    else i.value = value
    box.append(i)
  }
  return box
}
const agree = (s) => field(s, 'ok', '', 0, 'checkbox')
function modal(name, fields, action, fn) {
  $('heading').textContent = name
  $('fields').replaceChildren(...fields)
  $('confirm').textContent = action
  submit = fn
  $('modal').showModal()
  return '请核对内容'
}
$('cancel').onclick = () => $('modal').close()
$('form').onsubmit = (e) => {
  e.preventDefault()
  perform(async () => {
    const ret = await submit(Object.fromEntries(new FormData(e.target)))
    $('modal').close()
    await refresh()
    return ret
  })
}
const agent = () => {
  if (!$('agent').value) throw Error('请先打开个人工作区')
  return $('agent').value
}
const rand = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (x) =>
    x.toString(16).padStart(2, '0'),
  ).join('')
const act = (a, kind, body = {}) => api('/version/' + a.id + '/' + kind, { ...body, rev: a.rev })
function go(t, id) {
  tab = t
  selected = id
  history.replaceState(null, '', '#' + t)
}
function edit(a) {
  const id = a?.agent || agent()
  return modal(
    a ? '另存为新版本' : '创建个人 Python SOP',
    [
      field('名称', 'name', a?.name || '批次用量计算'),
      field('匹配句 · 可留空，仅手动运行', 'pattern', a?.pattern ?? '计算 {{count}} 件的材料用量'),
      field('样例参数 · JSON', 'sample', pretty(a?.sample || { count: 25 }), 3),
      field('Python 源码', 'code', a?.code || "count = params['count']\nprint(count * 8)", 10),
      el(
        'p',
        '用 params 取值，inputs 读取附件，out 写入结果。修改后必须重新回放和审批。旧版会保留至你切换或停用。',
      ),
    ],
    '保存私有草稿',
    async (v) => {
      const r = await api('/save', {
        ...v,
        base: a?.id,
        rev: a?.rev,
        agent: id,
        sample: JSON.parse(v.sample),
      })
      go('mine', r.id)
      return '已创建个人草稿'
    },
  )
}
async function upload() {
  const files = {},
    entries = [...document.querySelector('input[type=file]').files]
  if (entries.length > 8 || entries.reduce((n, f) => n + f.size, 0) > 4 * 1024 * 1024)
    throw Error('文件超限，最多 8 个，合计 4 MiB')
  for (const f of entries) {
    if (Object.hasOwn(files, f.name)) throw Error('附件名称重复')
    const b = new Uint8Array(await f.arrayBuffer())
    let s = ''
    for (let i = 0; i < b.length; i += 8192) s += String.fromCharCode(...b.subarray(i, i + 8192))
    files[f.name] = btoa(s)
  }
  return files
}
function run(a, trial) {
  const request = rand()
  const fields = [
    el(
      'p',
      trial && a.extracted
        ? '使用原样例回放，检查标准输出与原回执是否一致。'
        : '运行只在新建的 OpenSandbox 沙箱中进行。',
    ),
    trial
      ? el('pre', pretty(a.sample), 'result')
      : field('本次参数', 'params', pretty(a.sample), 4),
    trial && a.pattern
      ? el('p', '自动复用需通过无附件回放。依赖文件时，请清空匹配句并另存为手动版本。')
      : field('可选附件', 'files', '', 0, 'file'),
    agree('已检查代码和数据，允许送入内网沙箱执行'),
  ]
  return modal(
    trial ? '回放验证' : '直接运行',
    fields,
    trial ? '开始回放' : '执行脚本',
    async (v) => {
      const result = await act(a, trial ? 'test' : 'manual', {
        request,
        params: trial ? a.sample : JSON.parse(v.params),
        files: trial && a.pattern ? {} : await upload(),
      })
      go('runs', result.id)
      return trial ? '回放通过，请核对输出后在我的 SOP 提交审批' : '运行完成，未调用对话模型'
    },
  )
}
function change(a, kind, label, explain) {
  const fields = [el('p', explain)]
  if (['approve', 'reject'].includes(kind)) fields.push(field('审核意见', 'note', '', 2))
  fields.push(agree('已核对版本和操作范围'))
  return modal(label, fields, label, async (v) => {
    await act(a, kind, { note: v.note, confirmed: true })
    return '操作完成'
  })
}
function publish(a) {
  return modal(
    '发布独立版本',
    [
      el(
        'p',
        '共享内容包含名称、代码、匹配句和参数类型。样例参数和执行记录不随版本发布。请检查源码内的个人信息。',
      ),
      field('接收人登录名（需先访问此页），填 * 为全员', 'recipient'),
      agree('已确认可公开的代码与发布范围'),
    ],
    '发布',
    async (v) => {
      if (v.recipient === '*' && !confirm('向本 Hub 全员发布此版本？'))
        throw Error('未确认全员发布')
      await act(a, 'publish', { recipient: v.recipient, confirmed: true, all: v.recipient === '*' })
      return '已发布给指定范围'
    },
  )
}
function show(a) {
  const d = $('detail'),
    own = tab === 'mine',
    review = tab === 'review'
  const controls = wrap('actions')
  d.append(wrap('row', el('h2', a.name), el('span', '版本 ' + a.version, 'badge')))
  if (own || review)
    d.append(
      el(
        'p',
        (own ? a.agent : a.username) +
          ' · ' +
          status[a.status] +
          (a.extracted ? ' · 来自成功执行回执' : ' · 手动版本') +
          (a.verified ? ' · 回放通过' : '') +
          (a.source_tokens ? ' · 原会话 ' + a.source_tokens.toLocaleString() + ' Token' : ''),
      ),
    )
  if (a.note) d.append(el('p', '审核意见　' + a.note))
  d.append(
    el('h3', '对话匹配句'),
    el('p', a.pattern || '仅手动运行'),
    el('h3', 'Python'),
    el('pre', a.code),
  )
  const info = el('details')
  info.append(
    el('summary', own ? '样例参数与执行镜像' : '参数类型与版本信息'),
    el(
      'pre',
      pretty(own ? a.sample : typeof a.schema === 'string' ? JSON.parse(a.schema) : a.schema),
      'result',
    ),
    el('code', a.image || ''),
  )
  d.append(info)
  if (tab === 'shared')
    controls.append(
      button(
        '领取为个人草稿',
        () =>
          modal(
            '领取独立副本',
            [
              el('p', '请按参数类型填写自己的测试数据。领取后需重新回放、审批和启用。'),
              el('pre', a.schema, 'result'),
              field('个人样例 JSON', 'sample', '{}', 4),
            ],
            '领取',
            async (v) => {
              await act(a, 'copy', { agent: agent(), sample: JSON.parse(v.sample) })
              go('mine')
              return '已领取到个人草稿'
            },
          ),
        true,
      ),
    )
  if (own) {
    if (a.status === 'draft') {
      controls.append(button('回放验证', () => run(a, true), true))
      if (a.verified)
        controls.append(
          button('提交审批', () =>
            change(
              a,
              'submit',
              '提交审批',
              '确认回放输出正确。其他管理员将看到代码、名称和匹配句。',
            ),
          ),
        )
    }
    if (['draft', 'rejected', 'pending'].includes(a.status))
      controls.append(
        button('丢弃草稿', () =>
          change(a, 'discard', '丢弃草稿', '清空此稿源码和样例。已完成的运行记录保留。'),
        ),
      )
    if (a.status === 'approved') {
      controls.append(button('运行', () => run(a, false), true))
      if (a.pattern)
        controls.append(
          a.enabled
            ? button('关闭自动复用', () =>
                change(a, 'disable', '关闭自动复用', '对话将不再匹配此版本。'),
              )
            : button('启用自动复用', () =>
                change(
                  a,
                  'enable',
                  '启用自动复用',
                  '仅本人原智能体的完整匹配句可触发。仅启用无外部副作用、无需附件的脚本。同一 SOP 的旧版将自动停用。',
                ),
              ),
        )
    }
    controls.append(button('编辑为新版', () => edit(a)))
  }
  if (review && a.status === 'pending') {
    controls.append(
      button(
        '批准',
        () =>
          change(
            a,
            'approve',
            '批准执行',
            '请核对代码、样例验证状态及参数用途。批准后仍由本人启用。',
          ),
        true,
      ),
      button('驳回', () => change(a, 'reject', '驳回', '请说明需修改的内容。')),
    )
  }
  if ((own || review) && a.status === 'approved')
    controls.append(
      button('发布给其他用户', () => publish(a)),
      button('撤销版本', () =>
        change(a, 'revoke', '撤销版本', '立即停止执行和后续领取，已领取的独立副本保留。'),
      ),
    )
  d.append(controls)
}
async function result(a) {
  const v = await api('/runs/' + a.id),
    d = $('detail')
  d.append(
    el('h2', a.name + ' · ' + modes[v.mode]),
    el(
      'p',
      fmt(v.started) +
        ' · ' +
        status[v.status] +
        ' · ' +
        (v.finished ? (v.finished - v.started).toFixed(2) + ' 秒' : '执行中'),
    ),
    el('pre', v.result || '无文本输出', 'result'),
  )
  const row = wrap('actions')
  for (const name of v.files)
    row.append(
      button('下载 ' + name, async () => {
        const blob = await api(
            '/runs/' + a.id + '/file?name=' + encodeURIComponent(name),
            null,
            true,
          ),
          link = el('a')
        link.href = URL.createObjectURL(blob)
        link.download = name
        link.click()
        setTimeout(() => URL.revokeObjectURL(link.href), 15000)
        return '已请求下载'
      }),
    )
  row.append(
    button('查看源码', async () => {
      go('mine', a.asset)
      await render()
    }),
  )
  d.append(row)
}
async function render() {
  $('admin').hidden = !state.admin
  $('who').textContent = state.user
  $('ready').textContent = state.ready ? '已配置' : '未配置'
  $('image').textContent = state.image || '请由运维配置 OpenSandbox 镜像摘要及服务凭据'
  $('drafts').textContent = state.assets.filter((a) => a.status === 'draft').length
  $('active').textContent = state.assets.filter((a) => a.enabled).length
  $('hits').textContent = state.runs.filter(
    (a) => a.mode === 'chat' && a.status === 'completed',
  ).length
  for (const n of document.querySelectorAll('nav a'))
    n.toggleAttribute('aria-current', n.hash === '#' + tab)
  const list = $('list'),
    d = $('detail')
  list.replaceChildren()
  d.replaceChildren()
  const rows = tab === 'mine' ? state.assets.filter((a) => a.status !== 'discarded') : state[tab]
  if (!rows?.length) {
    list.append(el('p', '此处暂无记录', 'empty'))
    d.append(
      el('h2', tab === 'mine' ? '从一次成功执行开始' : '暂无记录'),
      el(
        'p',
        tab === 'mine'
          ? '扫描已完成的高耗对话，或点击「新建脚本」。自动草稿仅本人可见。'
          : '有符合条件的记录时会显示在这里。',
      ),
    )
    return
  }
  const cur = rows.find((a) => a.id === selected) || rows[0]
  selected = cur.id
  for (const a of rows) {
    const li = button('', async () => {
      selected = a.id
      await render()
    })
    li.className = 'item'
    li.setAttribute('aria-pressed', String(a === cur))
    li.append(
      el('strong', a.name),
      el(
        'small',
        tab === 'runs'
          ? modes[a.mode] + ' · ' + status[a.status] + ' · ' + fmt(a.started)
          : tab === 'sent'
            ? a.label + ' · ' + (a.revoked ? '已撤回' : '已发布')
            : 'V' + a.version + ' · ' + (a.enabled ? '自动复用中' : status[a.status] || '可领取'),
      ),
    )
    list.append(li)
  }
  if (tab === 'runs') await result(cur)
  else if (tab === 'sent') {
    d.append(el('h2', cur.name), el('p', '接收范围　' + (cur.label === '*' ? '全员' : cur.label)))
    if (!cur.revoked)
      d.append(
        button('撤回发布', async () => {
          if (confirm('停止后续领取？已领取副本保留。')) {
            await act(cur, 'withdraw')
            await refresh()
          }
        }),
      )
  } else show(cur)
}
async function refresh() {
  state = await api()
  await render()
}
function hash() {
  const key = location.hash.slice(1)
  if (key.startsWith('run-')) {
    tab = 'runs'
    selected = key.slice(4)
  } else {
    tab = ['runs', 'review', 'sent', 'shared'].includes(key) ? key : 'mine'
    selected = null
  }
}
async function init() {
  state = await api()
  await render()
  const old = $('agent').value,
    agents = await api('/agents').catch((e) => {
      if (state.admin) return []
      throw e
    })
  $('agent').replaceChildren(...agents.map((a) => new Option(a.name || a.id, a.id)))
  if (agents.some((a) => a.id === old)) $('agent').value = old
  if (!agents.length) return '个人工作区尚未就绪，可查看已有记录和审批。'
  return state.ready
    ? '已加载个人版本和审批状态'
    : '尚未配置沙箱。可以保存草稿，配置后另存新版并回放。'
}
$('agent').onchange = () => {
  offset = 0
  $('scan').textContent = '扫描历史'
}
$('scan').onclick = () =>
  perform(async () => {
    const r = await api('/scan', { agent: agent(), offset })
    offset = r.more ? offset + 12 : 0
    $('scan').textContent = offset ? '扫描下一页' : '扫描历史'
    go('mine')
    await refresh()
    return (
      '本页达标 ' +
      r.eligible +
      ' 个会话 · 新增 ' +
      r.created +
      ' 份草稿 · 跳过 ' +
      r.skipped +
      ' 个未完成或计量不全的会话'
    )
  })
$('create').onclick = () => perform(() => edit())
$('refresh').onclick = () => perform(init)
addEventListener('hashchange', () =>
  perform(async () => {
    hash()
    await render()
  }),
)
addEventListener('storage', (e) => {
  if (!e.key || e.key === 'qwenpaw_auth_token') location.reload()
})
hash()
perform(init)
