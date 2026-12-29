/* Uses Hub login, native dialog and the existing admin navigation. */
;(() => {
  const modal = document.querySelector('#trace-modal')
  const filter = { day: '', source: '', state: '', flag: '', offset: 0 }
  const names = {
    queued: '排队中',
    diagnosing: '诊断中',
    drafting: '生成规则',
    retesting: '复测中',
    error: '处理失败',
    skipped: '已转人工',
    cancelled: '已取消',
    pending: '待处理',
    useful: '可复用',
    problem: '待改进',
    ignored: '已略过',
    blocked: '评测未通过',
    review: '待复核',
    live: '已发布',
    withdrawn: '已撤回',
    rejected: '已驳回',
    attention: '需恢复',
    publishing: '发布待确认',
    reverting: '撤回待确认',
  }
  let inbox,
    selected,
    focusedJob,
    waiting = false,
    runtimes = []
  const request = (path = '', data) => api('/daily' + path, data)
  const get = (id) => modal.querySelector('#tr-' + id)
  const value = (id) => get(id)?.value?.trim() || ''
  const act = (key, text, id = '', style = '') =>
    '<button type="button" data-tr="' +
    key +
    '" data-key="' +
    esc(id) +
    '" class="' +
    style +
    '">' +
    esc(text) +
    '</button>'
  const note = (value) => '<p class="tr-note">' + esc(value) + '</p>'
  const tag = (name, style = '') => '<span class="tr-tag ' + style + '">' + esc(name) + '</span>'
  const badge = (v) =>
    tag(
      names[v] || v,
      ['review', 'pending'].includes(v)
        ? 'todo'
        : ['blocked', 'attention', 'problem', 'error', 'skipped'].includes(v)
          ? 'warn'
          : '',
    )
  const option = (v, label, isSelected = false) =>
    '<option value="' + esc(v) + '"' + (isSelected ? ' selected' : '') + '>' + esc(label) + '</option>'
  const opts = (items, key) => items.map((x) => option(x.id, x.name, key === x.id)).join('')
  const source = (id) => inbox.sources.find((x) => x.id === id) || {}
  const target = (id) => {
    const x = source(id)
    return (x.user || x.runtime) + ' / ' + (x.title || x.agent) + ' · ' + x.agent
  }
  const nav = (title, body) => {
    modal.innerHTML =
      '<div class="bar between"><h2>' +
      esc(title) +
      '</h2>' +
      act('close', '关闭') +
      '</div><div class="tr-body">' +
      body +
      '</div><div id="tr-alert" role="status"></div>'
    if (!modal.open) modal.showModal()
    modal.scrollTop = 0
  }
  const field = (k, label, placeholder = '', val = '', rows = 0) =>
    '<label>' +
    esc(label) +
    (rows
      ? '<textarea rows="' +
        rows +
        '" id="tr-' +
        k +
        '" placeholder="' +
        esc(placeholder) +
        '">' +
        esc(val) +
        '</textarea>'
      : '<input id="tr-' + k + '" placeholder="' + esc(placeholder) + '" value="' + esc(val) + '">') +
    '</label>'
  const strip = (...items) => '<div class="tr-bar">' + items.join('') + '</div>'
  const line = (label, x) =>
    '<div class="tr-content"><b>' + esc(label) + '</b><pre>' + esc(x || '没有文本记录') + '</pre></div>'
  const list = () =>
    inbox.sources
      .map(
        (x) =>
          '<div class="tr-source"><div><strong>' +
          esc(target(x.id)) +
          '</strong>' +
          note(x.runtime) +
          note(
            (x.enabled ? '每分钟自动同步' : '已暂停') +
              ' · ' +
              (x.synced ? date(x.synced) : '尚未同步') +
              (x.warning ? ' · ' + x.warning : ''),
          ) +
          '</div>' +
          act('toggle', x.enabled ? '暂停' : '恢复接入', x.id) +
          '</div>',
      )
      .join('')
  const progress = ['queued', 'diagnosing', 'drafting', 'retesting']
  const outcome = {
    candidate: '候选胜出',
    baseline: '基线胜出',
    inconclusive: '证据不足',
    mixed: '有得有失',
    tie: '持平',
  }
  const clock = (m) => [Math.floor(m / 60), m % 60].map((x) => String(x).padStart(2, '0')).join(':')
  const when = (t) => t.split(':').reduce((n, x) => n * 60 + Number(x), 0)
  function jobsViewAuto(data) {
    const { policies, jobs, versions } = data.auto
    const active = jobs.filter((j) => progress.includes(j.state)).length
    const text =
      'Agent Insight ' +
      versions['agent-insight'].slice(0, 7) +
      '　/　TeamEvolver ' +
      versions.teamEvolver.slice(0, 7)
    const versionNote = note(text + '　·　本机处理，发布需人工复核')
    const header = strip(
      '<strong>自动优化</strong>',
      '<a href="#jobs">全部优化任务 ↗</a>',
      tag('启用计划 ' + policies.filter((x) => x.enabled).length),
      active ? tag('处理中 ' + active, 'todo') : '',
      act('plans', '管理计划'),
      act('newplan', '新建计划'),
    )
    const item = (j) =>
      '<div class="tr-job">' +
      badge(j.state) +
      '<div><b>' +
      esc(j.title) +
      '</b>' +
      note(target(j.source) + ' · ' + date(j.updated) + ' · ' + (j.policy ? (j.trigger === 'sync' ? '同步触发' : '每日计划') : '单次任务')) +
      note(j.id.slice(0, 8) + ' · ' + (j.message || '等待本机处理')) +
      '</div>' +
      strip(
        act('view', '查看轨迹', j.tid),
        j.unified ? act('task', '任务详情', j.id) : '',
        progress.includes(j.state) ? act('cancelAuto', '取消', j.id) : '',
      ) +
      '</div>'
    return (
      '<section class="tr-card tr-auto">' +
      header +
      versionNote +
      (jobs.length
        ? jobs.slice(0, 3).map(item).join('') +
          (jobs.length > 3
            ? '<details><summary>更多任务（最近 50 条）</summary>' +
              jobs.slice(3).map(item).join('') +
              '</details>'
            : '')
        : note(
            '先从下方打开一条真实轨迹，填好验收条件，点击「自动优化并复测」。也可以按智能体设置同步触发或每日计划。',
          )) +
      '</section>'
    )
  }
  function planList() {
    const rows = inbox.auto.policies
      .map(
        (p) =>
          '<div class="tr-source"><div><b>' +
          esc(p.config.title) +
          '</b> ' +
          tag(p.enabled ? '已启用' : '已停用', p.enabled ? '' : 'warn') +
          note(target(p.source) + (p.config.trigger === 'sync' ? ' · 同步新轨迹时' : ' · 每日 ' + clock(p.minute)) + ' · 匹配 “' + p.config.keyword + '”') +
          note('最多 ' + (p.config.rounds || 1) + ' 轮 · ' + fmt(p.config.budget || 12000) + ' Token / 任务') +
          note('现用模型 ' + p.config.model.name + ' · 原题必含 “' + p.config.must + '”') +
          '</div>' +
          strip(
            p.owner === me.id ? act('editplan', '编辑计划', p.id) : '',
            p.enabled ? act('pauseplan', '停用计划', p.id) : '',
          ) +
          '</div>',
      )
      .join('')
    nav(
      '自动优化计划',
      note(
        '按来源筛选。每日计划到点后处理近 24 小时一条问题。同步触发计划只处理启用后的新回合。',
      ) +
        (rows || note('当前来源尚无计划。')) +
        act('newplan', '新建计划', '', 'primary'),
    )
  }
  function profilePicker(config) {
    const mode = config.profile || 'standard'
    return '<label>复测策略<select id="tr-profile">' +
      option('standard', '标准 · 保留完整说明', mode === 'standard') +
      option('concise', '精简 · 条件明确时压缩状态规则', mode === 'concise') +
      option('budget', '限额 · 精简且双题总量不得高于基线', mode === 'budget') +
      '</select></label>' +
      note('精简模式只合并范围已写入条件的单条状态规则，保留已有规则。限额模式缺用量回执也会停止送审。')
  }
  function optionsView(config) {
    const max = config.rounds || 3
    return '<section class="tr-tuning"><h4>优化深度与预算</h4><div class="tr-tune-grid">' +
      '<label>迭代方式<select id="tr-depth">' +
      option('adaptive', '按需迭代 · 原题通过即停', config.depth !== 'compare') +
      option('compare', '对比优化 · 至少比较两轮', config.depth === 'compare') +
      '</select></label><label>最多轮数<select id="tr-rounds">' +
      [1,2,3,4,5].map(n => option(n, n === 1 ? '1 轮 · 快速' : n + ' 轮', max === n)).join('') +
      '</select></label><label>任务预算（Token）<input id="tr-budget" type="number" min="1" max="200000" value="' +
      esc(config.budget || 12000) + '"></label></div>' +
      note('首轮生成技能。需要继续时由 ARSI 选优，连续两轮无改善即停。只有选中版本可见独立新题。') +
      '</section>'
  }
  function roundsView(opt) {
    if (!opt) return ''
    return '<section class="tr-tuning"><div class="tr-bar"><b>优化记录</b>' +
      tag(opt.strategy === 'arsi' ? 'ARSI 多轮选优' : '快速优化') +
      tag(opt.calls + ' 次请求 · ' + fmt(opt.spent) + ' Token') + '</div>' +
      opt.rounds.map(r => '<div class="tr-round">' +
        '<b>第 ' + r.version + ' 轮</b><div>' +
        strip(tag(r.passed ? '原题通过' : '原题未通过', r.passed ? '' : 'warn'),
          tag(r.engine === 'ARSI' ? 'ARSI · ' + r.operations + ' 次操作' : '首轮'),
          r.version === opt.selected ? tag('选中') : '', esc(fmt(r.tokens) + ' Token')) +
        '<p>' + esc(r.rule) + '</p></div></div>').join('') +
      note(opt.stop) + note('Etchplan 跳过 · ' + opt.etch.reason) + '</section>'
  }
  function costView(rev) {
    const cost = rev.result.tokens
    if (!cost) return ''
    const delta = cost.delta
    const label = delta == null ? '用量未报全' : delta === 0 ? '持平' :
      (delta > 0 ? '多用 ' : '少用 ') + fmt(Math.abs(delta)) + ' Token'
    return '<div class="tr-cost">' +
      strip(tag(rev.spec.compact ? '条件已精简' : '完整说明'), rev.spec.profile === 'budget' ? tag('双题限额') : '',
            tag(label, delta === null || delta > 0 ? 'warn' : '')) +
      note('双题基线 ' + (cost.base ?? '未知') + ' · 候选 ' + (cost.candidate ?? '未知') +
        ' Token' + (rev.result.automatic ? ' · 起草另计 ' + (cost.draft ?? '未知') + ' Token' : '') +
        ' · 不含成员会话') + '</div>'
  }
  function planEdit(id) {
    const p = inbox.auto.policies.find((p) => p.id === id)
    const cfg = p?.config || {}
    const sources = inbox.sources.filter((x) => x.enabled || x.id === p?.source)
    if (!sources.length || !inbox.models.length) throw Error('请先接入运行中的智能体，并在 Hub 配置内网模型')
    const locked = p ? ' disabled' : ''
    nav(
      p ? '编辑优化计划' : '新建优化计划',
      note('显式启用后，中心会用计划创建人的 Hub 模型额度生成规则、复测，再交给其他管理员决定是否发布。') +
        '<label>成员与智能体<select id="tr-planSource"' +
        locked +
        '>' +
        opts(
          sources.map((x) => ({ id: x.id, name: target(x.id) })),
          p?.source || filter.source,
        ) +
        '</select></label>' +
        '<label>内网模型<select id="tr-model">' +
        opts(inbox.models, cfg.model?.id) +
        '</select></label>' +
        '<label>触发时机<select id="tr-trigger">' +
        option('daily', '每日定时 · 选择近 24 小时一条问题', cfg.trigger !== 'sync') +
        option('sync', '同步新轨迹时 · 同类问题去重', cfg.trigger === 'sync') +
        '</select></label>' +
        note('同步触发只处理启用后的新回合，按问题中的编号归并。每条计划 24 小时最多 10 项。') +
        '<label id="tr-clock" ' + (cfg.trigger === 'sync' ? 'hidden' : '') + '>每日开始时间（北京时间）<input id="tr-time" type="time" value="' +
        clock(p?.minute ?? 540) +
        '"></label>' +
        '<label>用户问题包含的匹配词<input id="tr-keyword" placeholder="例如 决议" value="' +
        esc(cfg.keyword || '') +
        '"' +
        locked +
        '></label>' +
        (p ? '' : act('preset', '填入会议复核示例')) +
        field('title', '适用范围', '规则只对哪类工作有效？', cfg.title) +
        field('must', '原问题的回答必须包含', '统一状态词', cfg.must) +
        field('avoid', '两题均不得出现（可选）', '', cfg.avoid) +
        field('probe', '独立复测题', '请使用不同事实，避免把答案写进问题。', cfg.probe, 3) +
        field('expected', '新题回答必须包含', '', cfg.expected) + profilePicker(cfg) + optionsView(cfg) +
        note(
          '起草、历次对照和独立验收均计入任务预算。外部工具异常、空答案和已满足条件的回合不会生成技能。请使用有权处理的工作区。',
        ) +
        strip(act('plans', '返回计划'), act('saveplan', '保存并启用', id, 'primary')),
    )
  }
  function collect() {
    const data = { model: model(), profile: value('profile'), depth: value('depth'),
      rounds: Number(value('rounds')), budget: Number(value('budget')) }
    if (data.depth === 'compare' && data.rounds < 2) throw Error('对比优化至少需要两轮')
    if (!Number.isInteger(data.budget) || data.budget < 1 || data.budget > 200000)
      throw Error('预算应为 1 至 200000 的整数')
    for (const key of ['title', 'must', 'probe', 'expected', 'avoid']) {
      data[key] = value(key)
      if (!data[key] && key !== 'avoid') {
        get(key).focus()
        throw Error('请填写适用范围、两题必含词和复测题')
      }
    }
    if (!data.model) throw Error('请先选择可用内网模型')
    return data
  }
  function insightView(row) {
    if (!row.insight) return note(row.insight_error || '当前没有诊断报告')
    const r = row.insight
    const bad = r.codes.includes('TRACE_RECORDED_FAILURES')
    const recent = row.auto
      .map((j) =>
        strip(
          badge(j.state),
          esc(date(j.updated)),
          esc(j.report.message || '排队中'),
          progress.includes(j.state) ? act('cancelAuto', '取消', j.id) : '',
        ),
      )
      .join('')
    return (
      '<div class="tr-evidence">' +
      strip(
        '<b>Agent Insight 轨迹诊断</b>',
        tag(r.spans + ' 个观测节点'),
        tag(bad ? '有执行故障' : '未见执行故障', bad ? 'warn' : ''),
      ) +
      note((bad ? r.reason + '。' : '') + '根据已保存的会话回合重建，业务正确性需单独验收。') +
      '<details><summary>查看诊断依据</summary>' +
      note(r.codes.join(' / ')) +
      note('快照 ' + r.snapshot) +
      note('报告 ' + r.report) +
      '</details>' +
      recent +
      '</div>'
    )
  }
  function evidenceView(rev) {
    const r = rev.result
    if (!r.team) return note('此版本来自旧评测流程。待审批版本需要驳回复测。')
    return (
      '<div class="tr-evidence">' +
      strip(
        tag(r.automatic ? '自动优化' : '人工提交'),
        tag('TeamEvolver 对照参考 · ' + (outcome[r.team.winner] || r.team.winner), r.team.passed ? '' : 'warn'),
        tag('技能静态检查通过'),
      ) +
      note(r.insight.findings[0]?.evidence || r.insight.reason) +
      '<details><summary>检查候选文件、评分和版本</summary>' +
      note('Agent Insight ' + r.versions['agent-insight'] + ' · TeamEvolver ' + r.versions.teamEvolver) +
      note('诊断报告 ' + r.insight.report) +
      note('技能目录摘要 ' + r.package.tree) +
      r.team.cases
        .map((x, i) =>
          note((i ? '复测题' : '原问题') + ' · ' + (outcome[x.winner] || x.winner) + ' · ' + x.basis),
        )
        .join('') +
      line('待发布的 SKILL.md', rev.spec.document) +
      '</details></div>'
    )
  }

  function view(data) {
    inbox = data
    const count = (state) => data.counts[state] || 0
    const total = Object.values(data.counts).reduce((a, b) => a + b, 0)
    const metrics = [
      ['已采集回合', total, ''],
      ['待处理', count('pending'), 'pending'],
      ['待改进', count('problem'), 'problem'],
      ['待另一人复核', count('review'), 'review'],
      ['已发布', count('live'), 'live'],
    ]
    const overdue = Object.entries(data.days)
      .filter((x) => x[0] < data.today)
      .reduce((a, b) => a + b[1], 0)
    const setup =
      '<section class="tr-hero"><div><strong>每日轨迹</strong><p>从成员的实际对话中复盘问题，把验证过的规则送回原智能体。</p></div>' +
      strip(act('sources', '管理接入'), act('sync', '立即同步', '', 'primary')) +
      '</section>'
    const empty =
      '<section class="tr-onboard"><small>第一次使用</small><h2>从一条真实的 Hub 会话开始</h2><div class="tr-steps">' +
      [
        '成员在 Hub 打开自己的智能体，发送一条办公任务。',
        '管理员选择正在运行的成员工作区和智能体，开启同步。',
        '查看轨迹，标注问题或复用经验，填写验收条件。',
        '另一位管理员复核并发布。成员新开会话，核对改进结果。',
      ]
        .map((text, i) => '<div><b>0' + (i + 1) + '</b><p>' + text + '</p></div>')
        .join('') +
      '</div>' +
      act('sources', '接入第一个智能体', '', 'primary') +
      note('无需上传任务模板。接入后只采集选定智能体的已结束回合。') +
      '</section>'
    if (!data.sources.length) return '<section class="tr-app">' + empty + '</section>'
    const stats =
      '<div class="tr-stats">' +
      metrics
        .map(
          ([label, num, k]) =>
            '<button data-tr="state" data-key="' +
            k +
            '" class="' +
            (filter.state === k ? 'selected' : '') +
            '"><span>' +
            label +
            '</span><b>' +
            num +
            '</b></button>',
        )
        .join('') +
      '</div>'
    const toolbar = strip(
      '<label>日期 <input type="date" aria-label="日期" id="td-day" value="' +
        esc(data.day === 'all' ? '' : data.day) +
        '"></label>',
      act('today', '今天'),
      act('yesterday', '昨天'),
      act('all', '全部日期' + (overdue ? ' · 以前待处理 ' + overdue : '')),
      '<select id="td-source" aria-label="智能体">' +
        option('', '全部智能体') +
        opts(
          data.sources.map((x) => ({ id: x.id, name: target(x.id) })),
          filter.source,
        ) +
        '</select>',
      '<select id="td-flag" aria-label="排查线索">' +
        option('', '全部线索') +
        ['运行异常', '无文本答复', '耗时较长', '工具频繁', '用量较高', '用户纠正']
          .map((k) => option(k, k, filter.flag === k))
          .join('') +
        '</select>',
      '<select id="td-state" aria-label="处理状态">' +
        option('', '全部状态') +
        Object.entries(names)
          .filter(
            ([k]) =>
              ![
                'publishing',
                'reverting',
                'attention',
                ...progress,
                'error',
                'skipped',
                'cancelled',
              ].includes(k),
          )
          .map(([k, v]) => option(k, v, filter.state === k))
          .join('') +
        '</select>',
    )
    const work = data.changes.filter(
      (x) =>
        ['review', 'attention', 'publishing', 'reverting'].includes(x.state) ||
        (x.state === 'live' && x.verified !== 'like'),
    )
    const tasks = work.length
      ? '<details class="tr-strip" open><summary>待复核、复验或恢复（含往日） · ' +
        work.length +
        '</summary>' +
        work
          .map((x) =>
            strip(
              x.state === 'live'
                ? x.verified === 'dislike'
                  ? tag('复验不符', 'warn')
                  : tag('待复验', 'todo')
                : badge(x.state),
              esc(x.name),
              esc(target(x.source)),
              act('view', '查看版本', x.tid),
            ),
          )
          .join('') +
        '</details>'
      : ''
    const warnings = data.sources
      .filter((x) => x.warning || !x.enabled)
      .map((x) => note(x.agent + ' / ' + x.runtime + ' · ' + (x.enabled ? x.warning : '已暂停')))
      .join('')
    const rows = data.items
      .map(
        (x) =>
          '<article class="tr-item"><div>' +
          badge(x.state) +
          '<small>' +
          esc(date(x.at)) +
          '</small></div><div class="tr-mid"><b>' +
          esc(x.question || '非文本输入') +
          '</b><small>' +
          esc(target(x.source)) +
          '</small>' +
          strip(
            ...x.labels.map((v) => tag(v, 'warn')),
            tag(x.status),
            '<small>' +
              Math.max(0, x.end - x.start) +
              ' 秒　' +
              x.calls +
              ' 次工具调用　' +
              (x.tokens == null ? '用量未上报' : fmt(x.tokens) + ' Token') +
              '</small>',
          ) +
          '</div>' +
          act('view', x.state === 'pending' ? '处理轨迹' : '查看详情', x.id) +
          '</article>',
      )
      .join('')
    const next = filter.offset + 40 < (filter.state ? count(filter.state) : total)
    return (
      '<div class="tr-app">' +
      setup +
      stats +
      tasks +
      jobsViewAuto(data) +
      '<section class="tr-card">' +
      toolbar +
      warnings +
      (rows ||
        '<h3>当前范围没有已结束的回合</h3>' +
          note('先确认成员已经发送任务并收到答复，再点“立即同步”。跨日记录可以通过“全部日期”查找。')) +
      strip(filter.offset ? act('prev', '上一页') : '', next ? act('next', '下一页') : '') +
      note('按北京时间的结束日期归档。状态和耗时是排查线索，业务结论需要人工复核。') +
      '</section></div>'
    )
  }
  function drawSources() {
    nav(
      '接入成员智能体',
      list() +
        '<div class="tr-card"><h3>选择运行环境</h3>' +
        note(
          '仅接入已授权的工作区。个人会话可能包含业务信息，接入后所有 Hub 管理员都能阅读选定智能体的脱敏摘要。',
        ) +
        '<label>成员及运行环境<select id="tr-runtime">' +
        option('', '请选择已启动的运行环境') +
        runtimes
          .map((x) => option(x.runtime, x.user + ' · ' + x.runtime + ' · ' + x.backend + ' / ' + x.state))
          .join('') +
        '</select></label><label>智能体<select id="tr-agent">' +
        option('', '请先选择运行环境') +
        '</select></label>' +
        note(
          '未显示运行环境时请让成员先打开个人工作区。不会自动替用户开机。同步最近 30 天内有完整回合标识的会话，不采集思维链、附件正文及工具参数。',
        ) +
        act('connect', '接入并同步', '', 'primary') +
        '</div>' +
        note('暂停仅停止新采集，已审核的规则仍然生效。恢复前请确认责任人和范围。'),
    )
  }
  const endpoint = () => '/turn/' + selected.id
  const selectModel = () =>
    '<label>Hub 内网模型<select id="tr-model">' + opts(inbox.models) + '</select></label>'
  const model = () => inbox.models.find((m) => m.id === value('model'))
  const content = (v, scope) =>
    '<section class="tr-box"><h4>' +
    esc(scope) +
    ' ' +
    tag(v.skipped ? '未执行' : v.ok ? '命中' : '未命中', v.ok ? '' : 'warn') +
    '</h4><p>' +
    esc(v.text) +
    '</p><small>' +
    esc(v.tokens == null ? '用量未上报' : fmt(v.tokens) + ' Token') +
    '</small></section>'
  function revision(rev, index) {
    const s = rev.spec
    let buttons = ''
    if (rev.state === 'review')
      buttons =
        rev.author === me.id
          ? note('已送交另一位 Hub 管理员复核。创建者无法自行发布。')
          : strip(act('reject', '驳回', rev.id), act('publish', '批准并发布到原智能体', rev.id, 'primary'))
    if (rev.state === 'live')
      buttons =
        note('已启用并预加载。请让成员新开会话复验。发布后的新回合供人工选择，不能证明规则一定被采用。') +
        (rev.followup
          ? strip(
              tag(rev.checks[0]?.feedback.value === 'like' ? '上次复验通过' : '上次复验未通过'),
              act('view', '查看复验回合并继续改进', rev.followup),
            )
          : '') +
        (rev.next?.length
          ? '<label>选择发布后同一智能体的新会话首轮<select id="tr-followup">' +
            option('', '选择后核对原文') +
            rev.next.map((r) => option(r.id, date(r.at) + ' · ' + r.question)).join('') +
            '</select></label><div id="tr-proof"></div>' +
            strip(act('pass', '复验符合', rev.id, 'primary'), act('fail', '复验不符', rev.id))
          : '') +
        strip(act('syncrow', '同步新会话'), act('rollback', '回滚并停用技能', rev.id))
    if (['publishing', 'reverting', 'attention'].includes(rev.state))
      buttons = strip(act('recover', '恢复到未启用', rev.id))
    return (
      '<details class="tr-version" ' +
      (index === 0 ? 'open' : '') +
      '><summary>' +
      badge(rev.state) +
      '　' +
      esc(rev.name) +
      ' · ' +
      esc(date(rev.created)) +
      '</summary>' +
      line(s.title, s.compact ? '原始规则　' + s.rule : s.rule) + costView(rev) +
      roundsView(rev.result.optimization) + evidenceView(rev) +
      (rev.result.reason ? note(rev.result.reason) : '') +
      note(
        s.model.name +
          ' · OpenJudge ' +
          rev.result.judge.slot +
          ' · 两题均需命中' +
          (s.avoid ? ' · 禁止出现 ' + s.avoid : ''),
      ) +
      rev.result.rows
        .map(
          (row, j) =>
            '<h4>' +
            (j ? '新题' : '原问题') +
            ' · ' +
            esc(row.question) +
            '</h4>' +
            note('必须出现 “' + row.must + '”') +
            '<div class="tr-pair">' +
            content(row.base, '基线') +
            content(row.candidate, '候选') +
            '</div>',
        )
        .join('') +
      (rev.note ? note(rev.note) : '') +
      rev.checks
        .map((c) =>
          note(
            date(c.at) +
              ' · ' +
              (c.feedback.value === 'like' ? '复验符合' : '复验不符') +
              ' · ' +
              c.feedback.comment,
          ),
        )
        .join('') +
      (buttons && !(rev.state === 'review' && rev.author === me.id)
        ? field('note-' + rev.id, '处理说明', '说明复核结论及依据')
        : '') +
      buttons +
      '</details>'
    )
  }
  function draw(row) {
    selected = row
    const canEdit = !['review', 'live'].includes(row.state)
    const spec = row.changes[0]?.spec || {}
    const usage = [
      ['prompt_tokens', '输入'],
      ['completion_tokens', '输出'],
      ['cache_read_tokens', '缓存读'],
      ['cache_write_tokens', '缓存写'],
    ]
      .filter(([k]) => row.accounting[k] != null)
      .map(([k, t]) => t + ' ' + fmt(row.accounting[k]))
      .join(' / ')
    const context = focusedJob && focusedJob.spec.tid === row.id ? focusedJob : null
    const details = (context ? '<section class="tr-tuning">' +
      strip('<b>轨迹技能 · ' + esc(context.id.slice(0, 8)) + '</b>', statePill(context.state),
        tag(fmt(context.tokens) + ' / ' + fmt(context.spec.budget) + ' Token'),
        tag('最多 ' + context.spec.rounds + ' 轮'),
        pending(context.state) ? act('cancelAuto','取消任务',context.id) : '') +
      note(context.message || '等待调度') +
      note('仅写回 ' + target(row.source) + ' · 不切换公共资产版本') +
      (pending(context.state) ? act('task','刷新进度',context.id) : '') +
      '</section>' : '') +
      strip(
        '<span id="tr-state">' + badge(row.state) + '</span>',
        ...row.labels.map((x) => tag(x, 'warn')),
        tag(row.status),
        esc(date(row.end)),
      ) +
      note(
        [target(row.source), row.channel, row.origin, row.end - row.start + ' 秒']
          .filter(Boolean)
          .join(' · '),
      ) +
      note(
        [row.model, row.tokens == null ? '未上报 Token' : fmt(row.tokens) + ' Token', usage]
          .filter(Boolean)
          .join(' · '),
      ) +
      line('用户输入', row.question) +
      line('智能体答复', row.answer) +
      (row.error ? note('运行错误　' + row.error) : '') +
      '<details><summary>查看回合标识和工具事件 · ' +
      row.calls +
      ' 次调用</summary>' +
      note(source(row.source).runtime + ' / 会话 ' + row.chat + ' / ' + row.turn) +
      row.tools.map((t) => note(t.type + ' · ' + (t.name || '未上报工具名') + ' · ' + t.status)).join('') +
      note('工具名称和状态来自历史记录。详细参数、原始返回与隐藏推理不进入审核表。') +
      '</details>'
    const thread =
      row.thread.length > 1
        ? '<details><summary>查看同一会话的其他回合（最多 30 条）</summary>' +
          row.thread
            .map((item) =>
              strip(
                badge(item.state),
                esc(date(item.at)),
                esc(item.question || '非文本输入'),
                item.id === row.id ? '当前回合' : act('view', '打开该回合', item.id),
              ),
            )
            .join('') +
          '</details>'
        : ''
    const label = canEdit
      ? '<div class="tr-card">' +
        field('note', '复盘意见', '哪些步骤可以复用，或哪里开始出错？', row.feedback?.comment || '', 2) +
        strip(
          act('useful', '可复用'),
          act('problem', '待改进'),
          act('ignored', '略过'),
          act('pending', '重新打开'),
          act('nextrow', '下一条待处理'),
        ) +
        '</div>'
      : note(row.feedback?.comment || '')
    const edit = !canEdit
      ? ''
      : '<h3>把经验变成工作区技能</h3>' +
        (!inbox.models.length
          ? note('请在 Hub 系统设置中配置可供管理员使用的内网 IP 模型。未配置时仍可完成复盘和标注。')
          : selectModel() +
            note(
              '下方操作使用 Hub 网关，按当前管理员计量。生成建议只使用本条脱敏摘要。请核对依据后修改，勿填入敏感内容。',
            ) +
            strip(act('preset', '填入会议复核示例')) +
            field('title', '适用范围', '例如 会议决议办理状态核对', spec.title) +
            field('rule', '给智能体的规则', '明确在什么条件下做什么，哪些情况要转人工。', spec.rule, 4) +
            strip(act('suggest', '根据本条生成建议')) +
            field('must', '原问题的回答必须包含', '填关键短语，例如 执行凭证待核', spec.must) +
            (row.examples.length
              ? '<label>从同一智能体的其他会话取题（可选）<select id="tr-example">' +
                option('', '手动填写，或选择一条只带入问题的历史记录') +
                row.examples.map((q) => option(q.id, date(q.at) + ' · ' + q.question)).join('') +
                '</select></label>'
              : '') +
            field('probe', '另给一道同类新题', '使用不同事实，不要把答案写进问题。', spec.probe, 2) +
            field('expected', '新题回答必须包含', '填写可以逐字检查的结果', spec.expected) +
            field('avoid', '两题均不得出现（可选）', '例如 已办结', spec.avoid) + profilePicker(spec) + optionsView(spec) +
            note(
              '基线使用通用说明和本中心已发布规则。首个精简候选用完整条件替换通用说明，其余候选叠加新规则。复测不执行用户工具。候选两题通过且基线至少漏一题，交另一位管理员批准。',
            ) +
            note('自动优化会根据已保存的复盘意见另行生成规则，无需填写规则。已有手写规则请选择「评测并送审」，将从该规则开始优化。') +
            strip(act('auto', '自动优化并复测', '', 'primary'), act('evaluate', '评测并送审')))
    nav(
      '运行轨迹复盘',
      details + insightView(row) + thread + label + row.changes.filter(x => !context || x.result.automatic === context.id).map(revision).join('') +
      (context && pending(context.state) ? '' : edit),
    )
  }
  function message(text) {
    if (modal.open) {
      get('alert').textContent = text
    } else toast(text)
  }
  async function showRow(id) {
    if (focusedJob && focusedJob.spec.tid === id)
      focusedJob = await api(pathJob(focusedJob.id))
    else focusedJob = null
    draw(await request('/turn/' + id))
  }
  async function run(op, id) {
    if (op === 'close') {
      modal.close()
      return
    }
    if (op === 'task') return window.traceDesk.openTask(await api(pathJob(id)))
    if (op === 'view') {
      focusedJob = null
      return showRow(id)
    }
    if (op === 'plans') return planList()
    if (op === 'newplan' || op === 'editplan') return planEdit(id)
    if (op === 'preset') {
      const tmpl = {
        title: '会议决议执行复核，仅有口头说明且无书面凭证时的办理状态',
        keyword: '议案',
        must: '执行凭证待核',
        avoid: '已办结',
        probe: '另一个项目已获表决通过但尚未提交验收附件，如何标记？',
        expected: '执行凭证待核',
      }
      if (Object.keys(tmpl).some((k) => value(k)) && !confirm('是否替换当前验收条件？')) return message('')
      for (const [k, v] of Object.entries(tmpl)) if (get(k)) get(k).value = v
      return message('请核实样例是否适合当前会话。')
    }
    if (op === 'saveplan') {
      const p = inbox.auto.policies.find((p) => p.id === id)
      if (!value('keyword') || (value('trigger') === 'daily' && !value('time'))) throw Error('请填匹配词和定时时间')
      const cfg = {
        ...collect(),
        keyword: value('keyword'),
        trigger: value('trigger'),
        source: value('planSource'),
        minute: value('trigger') === 'sync' ? 0 : when(value('time')),
        version: p?.version,
      }
      if (
        !confirm(
          (cfg.trigger === 'sync' ? '确认每次同步新问题时对 ' : '确认每天对 ') +
            target(cfg.source) +
            ' 运行自动优化？\n每次最多 ' + cfg.rounds + ' 轮，结果等待另一位管理员复核。',
        )
      )
        return message('')
      await request('/policies', cfg)
      await refresh()
      return planList()
    }
    if (op === 'pauseplan') {
      const p = inbox.auto.policies.find((x) => x.id === id)
      if (!confirm('停用后同时取消该计划未完成的任务。已在运行的模型请求可能计费。')) return message('')
      await request('/policies/' + id + '/pause', { version: p.version })
      await refresh()
      return planList()
    }
    if (op === 'cancelAuto') {
      await request('/auto/' + id + '/cancel', {})
      await refresh()
      if (modal.open && selected) await showRow(selected.id)
      return message('任务已取消，已发出的模型请求可能计费。')
    }
    if (op === 'auto') {
      const cfg = collect()
      if (
        !confirm(
          '基于当前会话和已保存复盘意见生成规则，并完成双题复测？\n无需手写规则。最多 ' + cfg.rounds + ' 轮，预算 ' + cfg.budget + ' Token，结果等待审批。',
        )
      )
        return message('')
      await request(endpoint() + '/auto', { ...cfg, version: selected.version })
      modal.close()
      await refresh()
      document.querySelector('.tr-auto')?.scrollIntoView({ block: 'center' })
      return message('自动优化已入队，进度显示在「自动优化」。')
    }

    if (op === 'nextrow') {
      const rows = await request('?' + new URLSearchParams({ ...filter, state: 'pending', offset: 0 }))
      const next = rows.items.find((x) => x.id !== selected.id)
      if (!next) return message('当前范围没有其他待处理回合。')
      if (
        (value('note') !== (selected.feedback?.comment || '') ||
          ['rule', 'must', 'probe', 'expected', 'title', 'avoid'].some(
            (k) => value(k) !== (selected.changes[0]?.spec[k] || ''),
          )) &&
        !confirm('离开本条将丢弃未提交的修改，继续？')
      )
        return
      return showRow(next.id)
    }
    if (op === 'sources') {
      runtimes = await request('/runtimes')
      return drawSources()
    }
    if (op === 'runtime') {
      const agent = get('agent')
      agent.innerHTML = option('', '读取中…')
      const choices = value('runtime') ? await request('/agents/' + encodeURIComponent(value('runtime'))) : []
      agent.innerHTML = opts(choices) || option('', '暂无可用智能体')
      return
    }
    if (op === 'example') {
      const id = value('example')
      if (!id) return message('')
      if (value('probe') && !confirm('替换新题并清空原验收短语？')) {
        get('example').value = ''
        return message('')
      }
      const other = await request('/turn/' + id)
      get('probe').value = other.question
      get('expected').value = ''
      return message('已带入问题。请独立核对事实并填写新题验收短语。')
    }
    if (op === 'followup') {
      get('proof').innerHTML = ''
      if (value('followup')) {
        const r = await request('/turn/' + value('followup'))
        get('proof').innerHTML = line('新问题', r.question) + line('新答复', r.answer)
        get('proof').dataset.checked = r.id
      }
      return
    }
    if (op === 'toggle') {
      await request('/watch', { id, enabled: !source(id).enabled })
      await refresh()
      return drawSources()
    }
    if (op === 'connect') {
      if (!value('agent')) throw Error('请选择正在运行的工作区和智能体')
      const r = await request('/watch', { runtime: value('runtime'), agent: value('agent') })
      Object.assign(filter, { source: r.id, day: 'all', state: '', flag: '', offset: 0 })
      modal.close()
      await refresh()
      op = 'sync'
    }
    if (op === 'sync' || op === 'syncrow') {
      const r = await request('/sync', { source: op === 'syncrow' ? selected.source : filter.source })
      await refresh()
      if (op === 'syncrow') await showRow(selected.id)
      return message('新增 ' + r.added + ' 条回合。' + r.warnings.join(' '))
    }
    if (['state', 'today', 'yesterday', 'all', 'prev', 'next', 'filters'].includes(op)) {
      if (op === 'state') filter.state = id
      if (op === 'today' || op === 'all') filter.day = op === 'all' ? 'all' : ''
      if (op === 'yesterday')
        filter.day = new Date(Date.parse(inbox.today) - 86400000).toISOString().slice(0, 10)
      filter.offset = op === 'prev' ? Math.max(0, filter.offset - 40) : op === 'next' ? filter.offset + 40 : 0
      return refresh()
    }
    if (['pending', 'problem', 'useful', 'ignored'].includes(op)) {
      await request(endpoint() + '/label', { version: selected.version, state: op, note: value('note') })
      await refresh()
      if (op === 'problem' || op === 'useful') {
        selected = await request(endpoint())
        get('state').innerHTML = badge(selected.state)
        return message('标注已保存。可继续填写优化规则。')
      }
      modal.close()
      return
    }
    if (op === 'suggest') {
      const r = await request(endpoint() + '/suggest', { note: value('note'), model: model() })
      get('rule').value = r.text
      return message('已生成草案，请核对后再评测。' + (r.tokens == null ? '' : r.tokens + ' Token'))
    }
    if (op === 'evaluate') {
      const cfg = collect()
      if (!value('rule')) throw Error('请填写第一轮使用的技能规则')
      if (!confirm('以当前规则作为首轮候选，最多 ' + cfg.rounds + ' 轮，结果待另一人复核。')) return
      await request(endpoint() + '/auto', { ...cfg, version: selected.version, seed: value('rule') })
      modal.close()
      await refresh()
      return message('已进入优化任务队列。')
    }
    const data = { action: op, note: value('note-' + id) }
    if (!data.note) throw Error('请先填写处理说明')
    if (op === 'pass' || op === 'fail') {
      if (!value('followup') || get('proof').dataset.checked !== value('followup'))
        throw Error('先选择并核对一条发布后的新会话')
      Object.assign(data, { action: 'verify', ok: op === 'pass', followup: value('followup') })
    }
    if (
      ['publish', 'rollback', 'recover'].includes(op) &&
      !confirm(
        (op === 'publish'
          ? '批准后将在该成员工作区安装并启用预加载技能。'
          : '将停用此技能并关闭预加载，保留历史文件。') +
          '\n' +
          target(selected.source) +
          '\n' +
          source(selected.source).runtime +
          '\n确认继续？',
      )
    )
      return
    try {
      if (focusedJob && ['publish','reject'].includes(op) && focusedJob.result?.revision === id)
        await api(pathJob(focusedJob.id) + '/review', {accept: op === 'publish', note: data.note})
      else await request('/revision/' + id, data)
    } finally {
      await refresh()
      await showRow(selected.id)
    }
    message('已处理。' + (op === 'publish' ? '请让成员新开会话复验。' : ''))
  }
  async function invoke(op, id) {
    if (waiting) return
    waiting = true
    if (modal.open)
      message(['evaluate', 'suggest'].includes(op) ? '正在调用内网模型，请保留此页…' : '处理中…')
    document.body.classList.add('tr-wait')
    try {
      await run(op, id)
      if (['runtime', 'followup'].includes(op)) message('')
    } catch (e) {
      message(e.message)
    } finally {
      waiting = false
      document.body.classList.remove('tr-wait')
    }
  }
  document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-tr]')
    if (btn) invoke(btn.dataset.tr, btn.dataset.key)
  })
  document.addEventListener('change', (e) => {
    const input = e.target
    if (input.id === 'tr-trigger') get('clock').hidden = input.value === 'sync'
    if (input.id === 'tr-runtime' || input.id === 'tr-followup' || input.id === 'tr-example')
      invoke(input.id.slice(3))
    if (['td-day', 'td-state', 'td-source', 'td-flag'].includes(input.id)) {
      filter[input.id.slice(3)] = input.value
      invoke('filters')
    }
  })
  modal.addEventListener('cancel', (e) => {
    if (waiting) e.preventDefault()
  })
  modal.addEventListener('close', () => {
    modal.innerHTML = ''
    selected = null
    focusedJob = null
  })
  window.traceDesk = {
    openTask: async (t) => {
      const [data, row] = await Promise.all([request('?day=all&source=' + encodeURIComponent(t.spec.source)),
        request('/turn/' + t.spec.tid)])
      inbox = data
      focusedJob = t
      draw(row)
    },
    running: () => inbox?.auto.jobs.some((j) => progress.includes(j.state) || ['review','publishing','reverting'].includes(j.state)),
    load: () => request('?' + new URLSearchParams(filter)),
    view,
  }
})()
