'use strict'
;(() => {
  const $ = (id) => document.getElementById(id)
  const base = '/api/hub/documents'
  const admin = '/api/hub/evolution/documents'
  const evaluationNames = {
    queued: '排队中',
    running: '评测中',
    review: '待审批',
    approved: '已审批',
    rejected: '已驳回',
    failed: '失败',
    blocked: '未通过',
    cancelled: '已取消',
    interrupted: '中断',
  }
  const names = {
    queued: '等待夜间',
    parsing: '多模态解析中',
    waiting: '待写入 ReMe',
    publishing: '写入中',
    ready: '已入库',
    cancelled: '已取消',
    failed: '处理失败',
    review: '需复核',
  }
  const time = (n) => [Math.floor(n / 60), n % 60].map((x) => String(x).padStart(2, '0')).join(':')
  const minutes = (s) => s.split(':').reduce((v, n) => v * 60 + Number(n), 0)
  const node = (tag, text, cls = '') => {
    const child = document.createElement(tag)
    child.textContent = text
    child.className = cls
    return child
  }
  let data,
    offset = 0,
    current,
    page,
    serial = 0,
    previewRequest = 0
  const token = localStorage.getItem('qwenpaw_auth_token')
  const userKey = 'qwenpaw_auth_token'
  addEventListener('storage', (e) => {
    if (!e.key || e.key === userKey) location.reload()
  })
  async function request(path, body, blob = false) {
    if (!token || token !== localStorage.getItem(userKey)) throw Error('请返回 Hub 登录')
    const headers = { Authorization: 'Bearer ' + token }
    const file = body instanceof File
    if (body) headers['Content-Type'] = file ? 'application/pdf' : 'application/json'
    const r = await fetch(path, {
      headers,
      method: body ? 'POST' : 'GET',
      body: file ? body : JSON.stringify(body),
      cache: 'no-store',
      redirect: 'error',
    })
    if (!r.ok) {
      const err = await r.json().catch(() => ({}))
      throw Error(typeof err.detail === 'string' ? err.detail : '请求失败 ' + r.status)
    }
    return blob ? r.blob() : r.json()
  }
  function showError(error) {
    const open = document.querySelector('dialog[open]')
    if (!open) {
      $('alert').textContent = error.message
      return
    }
    let box = open.querySelector('.problem')
    if (!box) {
      box = node('div', '', 'problem')
      open.querySelector('.bar').after(box)
    }
    box.textContent = error.message
    open.scrollTop = 0
  }
  const run = (fn) => async (event) => {
    event?.preventDefault()
    const btn = event?.submitter || event?.currentTarget
    if (btn) btn.disabled = true
    try {
      await fn()
    } catch (e) {
      showError(e)
    } finally {
      if (btn) btn.disabled = false
    }
  }
  function button(text, fn) {
    const btn = node('button', text)
    btn.onclick = run(fn)
    return btn
  }
  document
    .querySelectorAll('[data-close]')
    .forEach((b) => (b.onclick = () => b.closest('dialog').close()))
  document
    .querySelectorAll('dialog')
    .forEach((d) => (d.onclose = () => d.querySelector('.problem')?.remove()))
  function download(doc, kind, ext) {
    return async () => {
      const a = document.createElement('a')
      a.href = URL.createObjectURL(await request(base + '/' + doc.id + '/' + kind, undefined, true))
      a.download = doc.name.replace(/\.pdf$/i, '') + '.' + ext
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 5000)
    }
  }
  function row(doc) {
    const item = node('article', '', 'doc')
    const body = node('div', '', 'data')
    body.append(
      node('h3', doc.name),
      node(
        'small',
        doc.agent +
          ' · ' +
          doc.pages +
          ' 页 · 复用 ' +
          doc.hits +
          ' 次 · ' +
          new Date(doc.updated * 1000).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }),
      ),
    )
    if (doc.report)
      body.append(
        node(
          'small',
          doc.report.vlm_pages +
            ' 页视觉推理 · ' +
            doc.report.tables +
            ' 个表格 · ' +
            doc.report.figures +
            ' 张图 · ' +
            doc.report.seconds +
            ' 秒',
        ),
      )
    if (doc.note) body.append(node('small', doc.note))
    if (doc.optimization && data.admin) {
      const link = node(
        'a',
        '问答优化 ' +
          doc.optimization.slice(0, 8) +
          ' · ' +
          (evaluationNames[doc.evaluation] || doc.evaluation) +
          ' ↗',
      )
      link.href = '/hub/evolution?job=' + encodeURIComponent(doc.optimization) + '#jobs'
      body.append(link)
    }
    const actions = node('div', '', 'actions')
    actions.append(button('原件', download(doc, 'source', 'pdf')))
    if (doc.report)
      actions.append(
        button('逐页核对', () => preview(doc, 1)),
        button('MD', download(doc, 'markdown', 'md')),
        button('图文包', download(doc, 'bundle', 'zip')),
      )
    if (doc.state === 'ready')
      actions.append(
        button('检查索引', async () => {
          const result = await request(base + '/' + doc.id + '/index')
          let info = body.querySelector('.index-status')
          if (!info) {
            info = node('small', '', 'index-status')
            body.append(info)
          }
          info.textContent = result.indexed ? 'ReMe 已索引' : 'ReMe 索引尚未就绪，请稍后再查'
        }),
      )
    const act = (cmd) => async () => {
      await request(base + '/' + doc.id + '/' + cmd, {})
      await refresh()
    }
    if (doc.state === 'ready') actions.append(button('同步缓存', act('sync')))
    if (['queued', 'parsing', 'waiting'].includes(doc.state))
      actions.append(button('取消', act('cancel')))
    if (['cancelled', 'failed', 'review', 'waiting'].includes(doc.state))
      actions.append(button(doc.report ? '重试写入' : '重新排队', act('retry')))
    const state = doc.state === 'queued' && !data.policy.enabled ? '派发已暂停' : names[doc.state]
    item.append(body, node('span', state || doc.state, 'tag ' + doc.state), actions)
    return item
  }
  async function refresh() {
    const version = ++serial
    const res = await request(base + '?offset=' + offset)
    if (version !== serial) return
    data = res
    $('alert').textContent = ''
    $('dashboard').hidden = false
    $('center').hidden = $('manage').hidden = !data.admin
    const p = data.policy
    $('dispatchPaused').hidden = p.enabled
    $('manage').textContent = 'parallel' in p ? '平台调度设置 ↗' : '调度设置'
    $('range').textContent =
      (p.enabled ? (data.window ? '夜间运行时段' : '等待夜间窗口') : '已暂停派发') +
      '　' +
      time(p.start) +
      ' – ' +
      time(p.end)
    $('engine').textContent =
      '北京时间 · 每晚最多 ' +
      p.max_docs +
      ' 次 · MinerU ' +
      data.revision +
      ' Advanced · ' +
      (data.online ? '服务已连接' : '等待离线服务启动')
    const c = data.counts
    const count = Object.values(c).reduce((n, v) => n + v, 0)
    const counts = [
      ['待解析', c.queued],
      ['正在处理', (c.parsing || 0) + (c.publishing || 0)],
      ['已入库', c.ready],
      ['待处理异常', (c.failed || 0) + (c.review || 0) + (c.waiting || 0)],
    ]
    $('totals').replaceChildren(
      ...counts.map(([label, n]) => {
        const card = node('div', label)
        card.append(node('b', n || 0))
        return card
      }),
    )
    $('count').textContent = '共 ' + count + ' 份'
    $('list').replaceChildren(...data.items.map(row))
    if (!data.items.length)
      $('list').append(node('div', '尚无文档。可在此上传 PDF，也可在聊天或工作区中上传。', 'blank'))
    $('prev').disabled = offset === 0
    $('next').disabled = offset + 30 >= count
    $('prev').parentNode.hidden = count <= 30
  }
  $('prev').onclick = run(async () => {
    offset = Math.max(offset - 30, 0)
    await refresh()
  })
  $('next').onclick = run(async () => {
    offset += 30
    await refresh()
  })
  $('refresh').onclick = run(refresh)
  $('manage').onclick = () => {
    const p = data.policy
    if ('parallel' in p) {
      location.assign('/hub/platform#schedule')
      return
    }
    $('enabled').checked = p.enabled
    $('start').value = time(p.start)
    $('end').value = time(p.end)
    $('limit').value = p.max_docs
    $('global').textContent =
      '全站待解析 ' +
      (data.summary.queued || 0) +
      ' 份，已入库 ' +
      (data.summary.ready || 0) +
      ' 份'
    $('policy').showModal()
  }
  $('policy').querySelector('form').onsubmit = run(async () => {
    await request(admin + '/policy', {
      enabled: $('enabled').checked,
      start: minutes($('start').value),
      end: minutes($('end').value),
      max_docs: Number($('limit').value),
    })
    $('policy').close()
    await refresh()
  })
  $('add').onclick = run(async () => {
    const list = (await request('/api/agents')).agents.filter(
      (a) => a.enabled !== false && !a.managed_by_app,
    )
    if (!list.length) throw Error('请先在 Hub 开启个人工作区和智能体')
    $('agent').replaceChildren(...list.map((a) => new Option(a.name + ' · ' + a.id, a.id)))
    $('files').value = ''
    $('upload').showModal()
  })
  $('upload').querySelector('form').onsubmit = run(async () => {
    let added = 0,
      reused = 0
    for (const f of Array.from($('files').files)) {
      if (f.size > 64 * 1024 * 1024) throw Error('文件超过 64 MiB · ' + f.name)
      const result = await request(
        base + '/upload?' + new URLSearchParams({ agent: $('agent').value, name: f.name }),
        f,
      )
      if (result.cached) reused++
      else added++
    }
    offset = 0
    $('upload').close()
    await refresh()
    $('alert').textContent = '新建 ' + added + ' 份，复用 ' + reused + ' 份。'
  })
  const images = []
  function clearImages() {
    while (images.length) URL.revokeObjectURL(images.pop())
    $('illustrations').replaceChildren()
  }
  $('preview').addEventListener('close', () => {
    previewRequest++
    clearImages()
    current = null
    $('experiment').reset()
  })
  async function preview(doc, n) {
    const id = ++previewRequest
    const result = await request(base + '/' + doc.id + '/page?page=' + n)
    if (id !== previewRequest) return
    current = doc
    page = n
    $('docname').textContent = doc.name
    $('position').textContent = n + ' / ' + doc.pages
    $('info').textContent = doc.published || '已通过结构校验，等待写入'
    $('back').disabled = n === 1
    $('forward').disabled = n === doc.pages
    $('text').textContent = result.text
    $('training').hidden = !data.admin || doc.state !== 'ready'
    if (!$('preview').open) $('preview').showModal()
    clearImages()
    for (const asset of result.images) {
      const blob = await request(
        base + '/' + doc.id + '/image?page=' + n + '&index=' + asset.index,
        undefined,
        true,
      )
      if (id !== previewRequest) return
      const image = node('img', '')
      image.src = URL.createObjectURL(blob)
      images.push(image.src)
      image.alt =
        (asset.type === 'table' ? '原始表格' : '原始插图') +
        ' · 第 ' +
        n +
        ' 页 · 块 ' +
        asset.index
      if (asset.continued) image.alt += ' · 续接上一页'
      if (asset.caption) image.alt += ' · ' + asset.caption
      $('illustrations').append(node('small', image.alt), image)
    }
  }
  $('back').onclick = () => preview(current, page - 1).catch(showError)
  $('forward').onclick = () => preview(current, page + 1).catch(showError)
  for (const [group, title] of [
    ['training', '原题'],
    ['holdout', '独立验收题'],
  ]) {
    const box = node('fieldset', '')
    box.append(node('legend', title))
    for (const [field, label] of [
      ['page', '原件页码'],
      ['excerpt', '证据摘录'],
      ['question', '问题'],
      ['expected', '标准答案'],
    ]) {
      const l = node('label', label),
        input = document.createElement(field === 'excerpt' ? 'textarea' : 'input')
      input.name = group + '_' + field
      input.required = true
      if (field === 'page') {
        input.type = 'number'
        input.min = '1'
        input.value = '1'
      }
      l.append(input)
      box.append(l)
    }
    $('pairs').append(box)
  }
  $('experiment').onsubmit = run(async () => {
    const fd = new FormData($('experiment'))
    const sample = (g) => ({
      page: Number(fd.get(g + '_page')),
      excerpt: fd.get(g + '_excerpt'),
      question: fd.get(g + '_question'),
      expected: fd.get(g + '_expected'),
    })
    const result = await request(admin + '/' + current.id + '/optimize', {
      training: sample('training'),
      holdout: sample('holdout'),
      confirmed: $('consent').checked,
      request_id: crypto.getRandomValues(new Uint32Array(4)).join('-'),
    })
    location.href = '/hub/evolution?job=' + encodeURIComponent(result.id) + '#jobs'
  })
  refresh().catch(showError)
  setInterval(() => {
    if (data && !document.hidden && !document.querySelector('dialog[open]'))
      refresh().catch(showError)
  }, 12000)
})()
