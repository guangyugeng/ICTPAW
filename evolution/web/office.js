/* Offline office workshop. Templates enter the normal reviewed editor. No background submissions. */
;(() => {
  'use strict'
  const root = document.querySelector('#office')
  if (!root || !window.officeFixtures) return
  const embedded = root.tagName === 'DIALOG',
    { lessons, ledgers, sources } = window.officeFixtures
  const html = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
    )
  const one = (s) => root.querySelector(s)
  const btn = (op, title, cls = '') =>
    '<button type="button" data-op="' + op + '" class="' + cls + '">' + title + '</button>'
  const list = (items) => '<ol>' + items.map((x) => '<li>' + x + '</li>').join('') + '</ol>'
  const hint = (s, warn = false) => '<div class="ohint ' + (warn ? 'owarn' : '') + '">' + s + '</div>'
  const box = (label, val, id) =>
    '<div class="osample"><div><b>' +
    label +
    '</b>' +
    btn('copy-' + id, '复制') +
    '</div><pre tabindex="0" id="' +
    id +
    '">' +
    html(val) +
    '</pre></div>'
  const title = (h, p = '') => '<h3>' + h + '</h3>' + (p ? '<p>' + p + '</p>' : '')
  const sourceNames = {
    nasa: 'D 版规范 · 89 页',
    guide: '培训材料 · 343 页',
    old: 'C 版矩阵',
    change: '章程修订表 · 73 页',
    board: '董事会决议 · 4 页',
    notice: '股东会通知 · 8 页',
    vote: '表决结果 · 4 页',
    hk: '香港公告 · 3 页',
    policy: '募集资金制度 · 9 页',
  }
  const scenarios = {
    req: {
      name: '长 PDF 需求管理',
      label: '需求',
      key: 'SWE-086',
      headline: '新规范发布后，哪些测试用例要重查？',
      intro:
        '你负责软件需求基线。把规范正文、附录 C、培训材料和旧版矩阵按 SWE 编号关联。交付一份可查到原页的变更清单，不能只按关键字出现次数建需求。',
      sources: ['nasa', 'guide', 'old'],
      counts: '130 条正文要求　·　5 处章节迁移　·　3 个仅见于 D 版的编号',
      materials: [
        '锁定版本。D 版 PDF 共 89 页。先记下版本、文件指纹和 PDF 阅读器显示的页码。第 11–43 页是本例正文区间，第 55–78 页是附录 C。不要用页脚的印刷页码替换 PDF 页号。',
        '按正文中的 [SWE-编号] 找当前条款，再用同一编号查附录。例 SWE-053 在正文第 32 页 4.1.5，矩阵第 70 页，培训第 156 页。保留三份来源，重复命中的同一页只保留一次。',
        '用 SWE 编号连接 C、D 两版矩阵。共同 97 个，其中 5 个章节迁移。2 个只见于 C 版，3 个只见于 D 版。第 2 章的 30 条要求不适用矩阵，不要把空值全部报成缺失。',
        '试运行用 SWE-086。C 版 5.2.1，D 版 5.2，正文第 40 页、矩阵第 75 页、培训第 261 页。把相关追溯链接交测试负责人复核，只有在比过条文后才决定是否重写测试。',
      ],
      chips: ['SWE-086', 'SWE-150', 'SWE-210', 'SWE-155', 'SWE-053'],
      exercise: 'SWE-086 的编号没变，章节从 5.2.1 变成 5.2。该怎样处置？',
      options: ['删除旧要求并新增一条', '保留同一编号，重查关联测试和引用', '只改页码，直接声明要求不变'],
      answer: 1,
      why: '两个版本均有同一编号。章节变化触发影响分析，单凭编号和章节不能判断正文语义。SWE-150 属于第 2 章，矩阵为空符合适用规则。',
      caution:
        '培训讲义中出现的 SWE-110 不在本次 D 版正文清单内。记录为跨来源疑点，不能直接转为正式需求。旧版独有的两行保留历史状态。',
      sort: '来源顺序固定为 01 旧矩阵、02 新正文、03 新矩阵、04 培训。页号补齐三位。一个输入只放一个需求号，跨版本证据分别保留。',
      labels:
        'M 表示章节迁移，N 表示旧章节为空，S 表示两版章节相同。仅交给模型已有 D 版章节且适用矩阵的条目。旧版独有项和第 2 章由人工另列。',
      expected:
        'SWE-086 的模型建议为 M。导出前检查正文页 40、矩阵页 75、培训页 261 和两版章节。测试责任人应补上测试编号与复核证据。',
      negative: '只去重会让最先检索到的培训行排到正文之前。对照 SOP 的来源序号检查错误。',
      deliver: '变更影响清单',
      fields: ['正文差异', '关联测试编号', '复验结论', '基线版本'],
      handoff: '需求管理员 → 测试负责人 → 配置管理员',
      done: '测试负责人核查链接和测试覆盖，补上测试用例号、复核结论和凭证。配置管理员再建立新基线。未核对正文的条目继续标为待复核。',
      owner: '测试负责人',
    },
    policy: {
      name: '企业制度换版',
      label: '制度',
      key: '083',
      headline: '新旧第 134 条同号，能沿用旧引用吗？',
      intro:
        '你负责把章程修订、配套制度生效条件和下游表单一起核对。先复原跨页对照行，再区分新增、删除、修订和更名。最后检查审批依据与旧链接。',
      sources: ['change', 'policy', 'board', 'vote'],
      counts: '156 项章程变动　·　23 项配套制度　·　3 个异常条号',
      materials: [
        '打开章程修订公告，前 3 页记录制度清单，第 4–73 页核查修订对照表。原表 221 个片段中有 65 个续行，合为 156 项。以修订行和版本为键，保留起止页。先合并续行，再读条号。',
        '第 83 行在第 45 页，新增第一百三十四条。第 94 行跨第 48–49 页，删除旧第一百三十四条。分别建两行。查新条文涉及的审计委员会事项，排查指向旧条文的流程与模板，不能自动把旧链接指向同号新条。',
        '对照 23 项制度。序号 1–17 经董事会通过生效，18–23 需要股东会通过。第 8、11 项更名并废止旧版，登记旧名称和替代入口。序号 20《募集资金管理制度》关联议案 2.03，须回查 2025-12-05 的股东会结果。',
        '遇到第 110、111、115 行的异常写法，保留“第一五十二条”“第一五三条”“第一五七条”及原页。暂停自动映射，在第 53–57 页核对原件并向制度负责人确认。',
      ],
      chips: ['083', '094', '110', '制度 08', '制度 20'],
      exercise: '第 83 行和第 94 行都出现第 134 条，台账应该留几行？',
      options: ['保留两行，分别登记新增和删除', '合并为一行修订', '只保留新条，删除旧版历史'],
      answer: 0,
      why: '同号没有建立语义继承关系。主键用版本和修订行，不能只用条号。第 83 行试运行负责新增，第 94 行在留出集中检验删除。',
      caution:
        '表内的“无”表示原表明确新增或删除，不等于 OCR 漏字。字段缺失、条号异常或无法判断是否续行时，应先补证。实训不会替你发布正式制度。',
      sort: '行号补齐三位。01 记录旧条，02 记录新条，03 记录证据页。两页续行要保留两个页号，不能把续页当作另一次修订。',
      labels:
        'A 表示新增，D 表示删除，R 表示修订。只有原表已明确、条号无歧义的对照行才能使用本模板。模型按行分类，不能决定制度是否生效。',
      expected:
        '第 83 行的模型建议为 A。台账中旧条为“无”，新条为“第一百三十四条”，证据页 45。核对第 94 行仍为删除，异常条号仍待复核。',
      negative:
        '只去重会颠倒新旧侧和证据页。打开失败分析，查第 94 行的旧条、新条及两页来源是否仍按字段顺序排列。',
      deliver: '换版及引用清单',
      fields: ['受影响的表单或链接', '替代入口', '发布日期', '历史存档号'],
      handoff: '制度专员 → 制度归口部门 → 流程维护人',
      done: '核对批准主体与日期，列出受影响表单、旧链接和培训材料。下架旧入口前保存历史副本与替代路径。三处异常需单独有人签核，模型建议不能作为制度生效凭证。',
      owner: '制度归口部门',
    },
    vote: {
      name: '会议决议跟踪',
      label: '会议',
      key: '2.03',
      headline: '议案已经通过，执行事项可以销号吗？',
      intro:
        '你是会议秘书。串联董事会、股东会通知、境内决议与香港公告，逐项核对票数。把表决阶段和执行状态分成两列，给缺凭证的事项安排后续复核。',
      sources: ['board', 'notice', 'vote', 'hk'],
      counts: '7 项议案　·　4 份来源　·　逐项复算票数和比例',
      materials: [
        '以会议日期和议案编码作联合标识。先从 2025-10-30 董事会决议找提请事项，再从 11-13 披露的通知确认正式议程。通知落款 11-12，落款、披露和开会日期分开记录。',
        '用 2025-12-05 股东会结果核对 1.00、2.01 至 2.06 七项。2.03 对应《募集资金管理制度》，与换版案例的制度序号 20 相连。境内决议第 3 页与香港公告第 3 页第 (4) 项相互核对。',
        '取全体股东数据。2.03 的同意 3,984,891,181 股，反对 955,195,787 股，弃权 14,137,098 股。三数相加应为 4,954,224,066。用同意票除以合计，乘 100 后保留四位小数，得到 80.4342%。',
        '把“表决通过”写入表决列。公开材料没有办理凭证，执行列保留“执行凭证待核”。训练中带有“已核验”的记录为模拟情况，不是公告披露事实。确认责任人与期限后才能判断逾期。',
      ],
      chips: ['2.03', '1.00', '2.01', '2.06'],
      exercise: '2.03 已通过，执行部门只发来口头说明，没有验收凭证。下一步选哪项？',
      options: ['直接办结', '退回未表决', '保留通过状态，执行标记待补凭证'],
      answer: 2,
      why: '正确路径是 P。票数能证明表决结果，办理完成仍要有可追溯的执行材料和复核意见。不能把口头说明升级为已核验。',
      caution:
        '演练时可把期限设为 2025-12-12、核对日设为 2025-12-15。两者是教学假设。没有核实责任人和期限时，正式清单留空，不自动发催办消息。',
      sort: '议案编码保留两位小数，日期统一用 YYYY-MM-DD。一项议案一组。先按完整行去重，再按日期排序，不得把通知和决议合并为同一事件。',
      labels:
        'W 表示未表决，P 表示已通过、执行凭证待核，C 表示通过且凭证已核验，可进入结办复核。否决、延期和撤销超出模板范围，交人工核查。',
      expected:
        '2.03 的模型建议为 P。台账应同时显示通过、80.4342% 和执行凭证待核。不要补写没有来源的负责人、期限或确认日期。',
      negative:
        '只去重会把 12 月的通过结果置于 10 月提请之前，打乱时间线。严格匹配能发现顺序回退，关键词包含检查可能漏掉。',
      deliver: '决议执行跟踪表',
      fields: ['办理进展', '实际完成日期', '验收日期', '延期依据'],
      handoff: '会议秘书 → 执行部门 → 验收复核人',
      done: '核对票数与来源后，单独登记责任人、约定期限、凭证编号和复核人。执行完成要补上可核实的材料。延期、退回或重新审议要追加事件，不覆盖原议案。',
      owner: '会议秘书',
    },
  }
  const nav = [
    '开始前',
    '原件与复核',
    '证据 SOP',
    '失败演练',
    '模型判断',
    '台账 Skill',
    '审批与试用',
    '交付与回滚',
    '常见问题',
  ]
  const headings = [
    '先把第一次运行做对',
    '对照原件，做一次业务判断',
    '让中心自动整理证据',
    '亲手拦下一次错误优化',
    '用模型辅助判断处置路径',
    '把已核记录交给受管技能',
    '由另一位管理员复核并试用',
    '移交台账，验证可以撤回',
    '根据界面状态排查',
  ]
  const keys = ['req', 'policy', 'vote'],
    taskAt = { 2: 'sop', 3: 'stop', 4: 'prompt', 5: 'skill' }
  let group = 'req',
    stage = 0,
    kind = 'sop',
    match = ''
  const info = () => scenarios[group],
    record = () => lessons[group][kind]
  const path = '<b>＋ 新建优化 → 导入任务或 Batch</b>'
  const modes = {
    repair: '修正与复测',
    sop: 'SOP 流程',
    stop: 'SOP 反例',
    prompt: 'Prompt 判断',
    skill: 'Skill 技能',
  }
  const topics = {
    repair: '边界复测',
    sop: '证据 SOP',
    stop: '拦截反例',
    prompt: '模型判断',
    skill: '台账 Skill',
  }
  const progress = new Set()
  const seen = () => group + '-' + stage
  const big = (txt) => '<span class="okey">' + html(txt) + '</span>'
  const intro = () =>
    title('开始前准备两名管理员') +
    list([
      '用浏览器打开单位提供的 Hub 站点。登录管理员 A，点页面右下角“自进化中心 ↗”。找不到入口时在同一站点打开 <code>/hub/evolution</code>。普通成员可以核对材料，但不能提交、审批或试运行。',
      '用另一个浏览器配置文件或无痕窗口登录管理员 B。不要在同一浏览器配置文件的两个标签中切换账号，登录状态会互相覆盖。只有一名管理员时，可以做到“待审批”，再交给另一名管理员继续。',
      '看标题下方是否有“后台已连接”。进入“组件管理”，确认 QwenPaw、AgentScope SOP、OpenJudge、Etchplan、ARSI 五项都有版本，没有“未就绪”。已验收的组合无需再提交。“验证所选组合”会创建独立组件任务，审批可能改变默认组合。',
      '看到“规则模式 · 未配置模型”仍可完成 SOP、失败演练和 Skill。只有第 5 步模型判断需要已配置的内网模型。不要把密钥写进提示词、样本或任务文件。',
    ]) +
    title('第一次建议先完成一次 SOP 闭环') +
    '<p>先看原件与复核，提交证据 SOP，跳到“审批与试用”，再回来做失败演练和台账 Skill。模型任务可选。默认用脱敏练习标识，先在测试 Hub 操作。任何提交、批准或回滚都需要你在原生页面确认。</p>' +
    hint(
      embedded
        ? '“填入新建优化”会打开平台原生表单，不会直接排队。提交后重新点“办公实训”即可回到当前步骤。'
        : '这是可离线阅读的练习册。下载任务 JSON 后，另开实际 Hub，按“＋ 新建优化 → 导入任务或 Batch”选中该文件。此页不连接模型，不代替平台运行。',
    ) +
    title('本例要交付什么', info().intro) +
    '<p><b>' +
    info().deliver +
    '</b>　' +
    info().handoff +
    '</p>' +
    title('先认识 4 个名词') +
    list([
      '基线 V0 就是当前做法。V1 是准备替换它的候选。',
      '训练集是优化时允许参考的例题，留出集是选完版本后才使用的考题。最后的试运行另用一条未参与评分的记录。',
      'SOP 安排步骤，Skill 将校核过的步骤制成可复用技能，Batch 执行受管动作。Prompt 负责模型判断。三者分开提交，当前流程由人交接。',
      'ARSI 组织提案与比较，OpenJudge 核对参考答案，Etchplan 核查确定性步骤轨迹。各组件由平台调用，无需逐一登录。',
    ])
  function ledger() {
    const [columns, ...rows] = ledgers[group]
    const results = rows.filter(
      (r) =>
        !match ||
        r.join(' ').toLowerCase().includes(match.toLowerCase()) ||
        (group === 'policy' &&
          (r[0] === '制度' ? '制度 ' + String(r[1]).padStart(2, '0') : String(r[1]).padStart(3, '0')) ===
            match),
    )
    const cells = (row, tag) =>
      '<tr>' + row.map((v) => '<' + tag + '>' + html(v) + '</' + tag + '>').join('') + '</tr>'
    one('#omatches').textContent = '匹配 ' + results.length + ' / ' + rows.length + ' 行'
    one('#oledger').innerHTML = results.length
      ? '<table><thead>' +
        cells(columns, 'th') +
        '</thead><tbody>' +
        results
          .slice(0, 12)
          .map((row) => cells(row, 'td'))
          .join('') +
        '</tbody></table>'
      : '<p>没有该编号。请清空筛选，或按来源检查是否属于本次基线。</p>'
  }
  function simulate() {
    const choices = (id, label, opts) =>
      '<label>' +
      label +
      '<select id="' +
      id +
      '">' +
      opts.map(([k, v]) => '<option value="' + k + '">' + html(v) + '</option>').join('') +
      '</select></label>'
    const dateField = (id, label, v) =>
      '<label>' + label + '<input type="date" id="' + id + '" value="' + v + '"></label>'
    let titleText, description, fields
    if (group === 'req') {
      titleText = '试一试 · 章节移动会影响哪些测试？'
      description =
        '选择追溯关系。TR-17、TR-25 为教学测试编号，未写入公开台账。切换核验结果，观察能否关闭变更。'
      fields =
        choices(
          'okey',
          '需求',
          ['SWE-086', 'SWE-210', 'SWE-150', 'SWE-155', 'SWE-053'].map((v) => [v, v]),
        ) +
        choices('overdict', '正文比对', [
          ['pending', '尚未对照'],
          ['delta', '存在实质变更'],
          ['same', '已核实文字等价'],
        ])
    } else if (group === 'policy') {
      titleText = '试一试 · 按指定日期重建当时的制度清单'
      description =
        '先选 2025-11-13，再选 2025-12-05。看第 20 项是否需要等待股东会通过。这个演练只比较配套制度，不推断 156 行章程的生效日。'
      fields =
        dateField('owhen', '截至', '2025-11-13') +
        btn('later', '切到股东会当日') +
        btn('earlier', '切到通知日')
    } else {
      titleText = '试一试 · 已通过事项是否逾期？'
      description = '以下为模拟期限与验收条件。先看逾期，再清空期限或切换凭证状态。系统只给跟踪建议。'
      fields =
        dateField('odue', '约定期限', '2025-12-12') +
        dateField('owhen', '核对日', '2025-12-15') +
        choices('oproof', '执行材料', [
          ['none', '无凭证'],
          ['file', '已有材料但未核验'],
          ['verified', '已核验且验收通过'],
        ])
    }
    return (
      title(titleText, description) +
      '<div id="osim" class="obuttons">' +
      fields +
      '</div><div id="oadvice" role="status"></div>'
    )
  }
  function advise() {
    const panel = one('#oadvice')
    if (!panel) return
    if (group === 'req') {
      const id = one('#okey').value,
        e = one('#overdict').value
      const row = ledgers.req.find((r) => r[0] === id)
      const msg = {
        'SWE-150': '第 2 章不适用附录矩阵，核对组织职责和适用记录。',
        'SWE-155': '只见于旧矩阵，先查是否迁移、删除或重编号，暂不删除关联测试。',
        'SWE-210': '只见于 D 版矩阵，先补适用性分析和验收映射。',
      }[id]
      const links = id === 'SWE-086' ? 'TR-17、TR-25' : 'TR-25'
      panel.innerHTML = hint(
        html(id) +
          '　' +
          html(row[6]) +
          '。' +
          (msg ||
            '旧章节 ' +
              html(row[1]) +
              '，新章节 ' +
              html(row[2]) +
              '。关联 ' +
              links +
              '。' +
              (e === 'pending'
                ? '先对照正文，再决定是否更新测试。'
                : e === 'delta'
                  ? '修订测试和追溯链接，重跑后补证。'
                  : '保留已有测试内容，核对并更新引用，交配置管理员复核。')),
      )
    } else if (group === 'policy') {
      const d = one('#owhen').value
      if (!d) {
        panel.innerHTML = hint('请先选择观察日期。', true)
        return
      }
      const rules = ledgers.policy.filter((r) => r[0] === '制度')
      const available = rules.filter((r) => r[6].slice(-10) <= d)
      const count = available.filter((r) => r[4] === '更名并废止旧版').length
      panel.innerHTML = hint(
        '截至 ' +
          html(d) +
          '，23 项中已有 ' +
          available.length +
          ' 项达到公告所列生效条件，另有 ' +
          (23 - available.length) +
          ' 项尚未到达。涉及更名并废止旧版 ' +
          count +
          ' 项。' +
          (available.some((r) => r[1] === 20)
            ? '第 20 项已见议案 2.03 通过记录，下一步核对发布凭证。'
            : d < '2025-10-30'
              ? '尚未到本次董事会决议日。'
              : '第 20 项仍待股东会通过，不能提前覆盖旧版。'),
      )
    } else {
      const d = one('#owhen').value,
        due = one('#odue').value,
        proof = one('#oproof').value
      let msg
      if (!d) msg = '先选择核对日。'
      else if (d < '2025-12-05') msg = '观察日早于表决日，不能用后来的通过记录判断执行状态。'
      else if (due && due < '2025-12-05') msg = '期限早于本次通过日，请先核对安排。'
      else if (proof === 'verified')
        msg = '模拟材料已核验，转交结办复核。仍需登记真实凭证编号和最终签核，不自动销号。'
      else {
        const days = due ? Math.round((Date.parse(d) - Date.parse(due)) / 86400000) : null
        msg =
          '已通过，' +
          (proof === 'file' ? '材料待核验。' : '执行凭证待补。') +
          (days === null
            ? '期限未明确，暂不判定逾期。'
            : days > 0
              ? '已超过模拟期限 ' + days + ' 个自然日，提醒责任人并登记新的跟踪节点。'
              : days === 0
                ? '今天到期，核实进展。'
                : '距离期限还有 ' + -days + ' 个自然日。')
      }
      panel.innerHTML = hint(msg)
    }
  }
  root.addEventListener('change', (e) => {
    if (e.target.closest('#osim')) advise()
  })

  function materials() {
    const t = info()
    return (
      title('先用这批已整理的公开材料') +
      '<p>' +
      t.counts +
      '</p>' +
      '<div class="obuttons">' +
      t.sources
        .map(
          (k) =>
            '<a target="_blank" rel="noopener noreferrer" href="' +
            html(sources[k]) +
            '">' +
            sourceNames[k] +
            ' ↗</a>',
        )
        .join('') +
      '</div>' +
      '<p>上方链接需要联网，内网练习可直接使用下表。它来自固定版本的公开资料，页号是 PDF 页码。全量原件、解析步骤和摘要见配套包中的溯源说明。</p>' +
      list(t.materials) +
      title('从清单中找证据') +
      '<div class="obuttons"><label>搜索 <input id="ofind" placeholder="编号、条号或名称" value="' +
      html(match) +
      '"></label>' +
      t.chips.map((x, i) => btn('chip-' + i, x)).join('') +
      btn('clear', '全部') +
      '</div>' +
      '<div class="omuted"><span id="omatches" aria-live="polite"></span>　最多预览 12 行，可横向滚动。导出包含全部行。</div><div class="ogrid" tabindex="0" id="oledger"></div>' +
      '<div class="obuttons">' +
      btn('csv', '导出' + t.deliver + ' CSV', 'oaccent') +
      '</div>' +
      (group === 'req'
        ? '<p>台账共 132 行，包括 D 版正文 130 条，以及只见于旧矩阵的 2 条，后者保留历史记录。</p>'
        : group === 'policy'
          ? '<p>章程行号和配套制度序号各自独立。制度栏的原件页指修订公告中的制度清单页。</p>'
          : '<p>议案编码必须保留两位小数。用电子表格的“从文本或 CSV 导入”打开，把议案列设为文本，以免 1.00 变成 1。</p>' +
            title(
              '动手复算 2.03',
              '先按原始票数复算，再把反对票改少一股。即使赞成率看起来相同，也必须暂停入账。',
            ) +
            '<div class="obuttons">' +
            ['同意票', '反对票', '弃权票']
              .map(
                (v, i) =>
                  '<label>' +
                  v +
                  '<input id="on' +
                  i +
                  '" inputmode="numeric" value="' +
                  [3984891181, 955195787, 14137098][i] +
                  '"></label>',
              )
              .join('') +
            btn('calc', '复算') +
            btn('alter', '反对票少一股') +
            btn('resetcount', '恢复') +
            '</div><div id="oresult" role="status"></div>') +
      simulate() +
      hint(t.caution, true) +
      title('轮到你判断', t.exercise) +
      '<div class="oquiz">' +
      t.options.map((v, i) => btn('quiz-' + i, i + 1 + '　' + v)).join('') +
      '</div><div id="oanswer" role="status"></div>'
    )
  }
  function compareCounts() {
    const counts = [0, 1, 2].map((i) => one('#on' + i).value.trim())
    const out = one('#oresult')
    if (!counts.every((v) => /^\d{1,11}$/.test(v))) {
      out.innerHTML = hint('请逐栏输入不带逗号的非负整数。', true)
      return
    }
    const [a, b, c] = counts.map(Number),
      sum = a + b + c,
      delta = sum - 4954224066
    const matches = a === 3984891181 && b === 955195787 && c === 14137098
    out.innerHTML = hint(
      '总股数 ' +
        sum.toLocaleString('zh-CN') +
        '，与公告合计相差 ' +
        delta +
        ' 股。' +
        (sum ? '按录入合计复算赞成率 ' + ((100 * a) / sum).toFixed(4) + '%。' : '') +
        (matches
          ? '三栏及总数与公告一致，执行凭证仍待核。'
          : '暂停入账。逐列核对全体股东数据、香港公告 For / Against / Abstain 和议案顺序。'),
      !matches,
    )
  }
  function taskButtons() {
    return (
      '<div class="obuttons">' +
      (embedded ? btn('fill', '填入新建优化', 'oaccent') : '') +
      btn('task', '下载任务 JSON', embedded ? '' : 'oaccent') +
      btn('trial', '下载试运行对照') +
      '</div>'
    )
  }
  function lesson() {
    const t = info(),
      x = record(),
      a = x.task,
      neg = kind === 'stop',
      model = kind === 'prompt' || kind === 'repair',
      skill = kind === 'skill'
    const explain = {
      repair:
        '使用独立资产标识。将上一轮短提示词设为这轮基线。把一条容易混淆的旧留出记录移到训练中，另用 4 条新模拟记录验收，再用第 5 条试运行。新旧留出集不同，不比较两轮的总分来宣称提升。请比较本轮 V0 和 V1。' +
        t.labels,
      sop: t.sort,
      stop: t.negative,
      prompt: t.labels,
      skill:
        '把复核过的字段组成一个 JSON 对象。Skill 负责压缩和封装，不会修正错误票数、推断生效日期或改写业务判断。只输入一个对象，不能先套一层数组。',
    }
    const good = neg
      ? '预期为“未通过”。V1 在有序训练集上仍全对，但在乱序留出集上会丢失顺序。必须保留 4 条失败证据，禁止审批。'
      : model
        ? '模型输出必须与参考字母严格一致。先看候选有无回退，再看 Token。没有严格改善或出现错判，保留原版。不同模型和修订号可能产生不同结果。'
        : '预期 V0、V1 留出集均为 4/4，步骤从 3 步减至 2 步，Token 为 0。Etchplan 应显示“已回放 4 条”。' +
          (skill
            ? '还要看到“Make Skill · 已在隔离工作区验证”，展开核对整批执行 4 条。'
            : '原始输入约定每条证据本身干净，最前和最后没有多余空白。')
    const direct = embedded
      ? '点“填入新建优化”。也可以下载文件，用下述导入方式。'
      : '点“下载任务 JSON”。在真实 Hub 打开 ' + path + '，选择刚才下载的文件。'
    return (
      (model
        ? '<div class="obuttons">' +
          btn('phase-prompt', '第一轮 · 压缩提示词', kind === 'prompt' ? 'oaccent' : '') +
          btn('phase-repair', '第二轮 · 修正后复测', kind === 'repair' ? 'oaccent' : '') +
          '</div>'
        : '') +
      '<div class="oflag">' +
      modes[kind] +
      '　/　' +
      (model ? '需要已配置模型' : '不调用模型') +
      '</div>' +
      title(a.title, explain[kind]) +
      hint(
        neg
          ? '仅在测试环境做反例。这个任务有独立标识，不会修改正常 SOP。'
          : model
            ? '可选练习。未配置内网模型时直接去“台账 Skill”。示例给出一个指定候选，运行仍会调用模型并消耗 Token。'
            : '本例使用独立测试标识，不影响已有业务资产。若同名资产已生效，请换用新的练习标识。',
      ) +
      '<div class="oflow"><div>基线 V0<code>' +
      html(a.base.steps.join(' → ')) +
      '</code></div><div>候选 V1<code>' +
      html(a.candidates[0].steps.join(' → ')) +
      '</code></div></div>' +
      (model
        ? box('V0 提示词', a.base.prompt, 'op0') + box('V1 提示词', a.candidates[0].prompt, 'op1')
        : '<p>' +
          (skill
            ? 'JSON 解析本身允许对象外的首尾空白。去掉 trim，保留压缩 JSON 与加方括号。'
            : neg
              ? '本次只移除排序。训练集故意全部预排序，专门测试留出集能否发现顺序问题。'
              : '指定候选去掉 trim，保留逐行去重和排序。若来源中有首尾空格，需要把这些输入也加入训练与验收，不能照搬本例。') +
          '</p>') +
      title('把任务带进平台') +
      taskButtons() +
      list([
        direct,
        '确认任务名称为“' +
          a.title +
          '”，资产标识为 ' +
          big(a.name) +
          '。多名学员同时练习时，可在末尾加自己的小写英文后缀，如 <code>-t01</code>。记下实际标识，审批和试运行仍用这个名字。',
        '优化类型选“' +
          { sop: 'SOP 流程', prompt: 'Prompt 提示词', skill: 'Skill 技能' }[a.kind] +
          '”。自动提案保留“规则搜索”。展开“指定候选版本（可选）”，确认恰有一项，平台本轮优先使用它。' +
          (model ? '“规则搜索”只决定提案来源，工具序列中的 model 步骤仍然调用模型。' : ''),
        '核对迭代轮数 <b>1</b>，留出集最低得分 <b>1</b>，任务 Token 预算 <b>' +
          a.budget +
          '</b>，OpenJudge 规则为“严格匹配”。' +
          (model
            ? '取消“强制 Etchplan 回放”，模型步骤无法编译为确定性轨迹。'
            : '勾选“强制 Etchplan 回放”，需要至少 5 条成功训练轨迹和至少 2 个确定性步骤。'),
        '训练集 6 条，留出集 4 条。下方第 1 条训练样本可用来检查是否选对文件。不要把最后的试运行输入加入训练集。点“保存模板”可下载当前配置，只有“提交优化”会执行。',
        '点“提交优化”一次。弹出的详情会从排队进入运行中。可先关闭，去“优化任务”按实际标识找回，点击“详情”。不要因等待重复提交。',
      ]) +
      '<details><summary>查看训练示例和参考输出</summary>' +
      box('训练样本 1 · 输入', a.training[0].input, 'oi') +
      box('训练样本 1 · 参考', a.training[0].expected, 'oe') +
      '</details>' +
      title('怎样读结果') +
      list([
        '在“多版本比较”对照 V0 和 V1。先看训练与留出得分，再看 Token 和步骤。没有参与留出评测的版本显示横线。',
        '展开“失败分析”和“逐条评测”，对照输入、参考与实际输出。若 V0 正确的任何留出样本在 V1 出错，即使平均分不低也不能通过。',
        good,
      ]) +
      (neg
        ? hint(
            '修复演练时，返回“证据 SOP”，使用它的完整候选和混合顺序训练集。若已发布相同标识，另起一个实验名。“重试”会照原配置再跑，无法修正排序遗漏。',
            true,
          )
        : hint(
            '进入“待审批”后，点下方按钮，按两名管理员的步骤完成审批和试运行。若“未通过”，转到常见问题。',
          ) +
          '<div class="obuttons">' +
          btn('go-6', '查看审批与试运行', 'oaccent') +
          '</div>') +
      (model
        ? title('再练一次自动改写') +
          list([
            '另存练习副本，使用新标识。保留 model 步骤。自动提案改为“内网模型改写”，指定候选改为 <code>[]</code>，轮数先设 1。检查授权和预算后再提交。',
            '模型可用当前提示词和最多 3 条截断训练样例提出改写。只在训练中选优，最终用独立留出集把关。多轮改写需另计提案消耗。',
            '若要在已批准版本上改进，从“生效版本 → 继续优化”进入，不要用初版覆盖生效基线。用新留出题，旧错题只作训练。',
          ])
        : '')
    )
  }
  function review() {
    if (kind === 'stop') kind = 'sop'
    const t = info(),
      x = record(),
      name = x.task.name
    return (
      '<p>先选与你提交的任务相同的类型。三个任务分别审批，不能用 SOP 的输入试运行 Skill。</p>' +
      '<div class="obuttons">' +
      ['sop', 'prompt', 'repair', 'skill']
        .map((k) => btn('pick-' + k, topics[k], k === kind ? 'oaccent' : ''))
        .join('') +
      '</div>' +
      title('管理员 A · 交出复核信息') +
      list([
        '打开“优化任务 → 详情”，找 ' +
          big(name) +
          '。若改过标识，请按实际名称查找。把任务 ID 前 8 位、版本号、留出得分和需核对的例外交给 B。',
        '确认当前状态是“待审批”。提交人看不到批准按钮是正常的。若是“未通过”，点“失败分析”，不要让 B 去审批队列找这条记录。',
      ]) +
      title('管理员 B · 独立审批') +
      list([
        '登录另一账号，打开“审批队列”，核对创建人、标识和 ID。必要时先点“刷新”。点对应行“复核”。',
        '看“多版本比较”中的训练和留出得分、Token、步骤，展开“逐条评测”确认没有正确样本回退。打开“版本锁定与输入”检查组件版本和提示词。' +
          (kind === 'prompt' || kind === 'repair'
            ? '核对模型修订和分类字母，不只看节省率。'
            : '确认 Etchplan 已回放 4 条。' +
              (kind === 'skill' ? '打开 Make Skill，核对整批执行结果。' : '')),
        '确认符合要求才点“批准生效”，填写处理说明后点“确认”。若证据不充分，点“驳回”写明哪条材料需补充。批准只激活中心里的受管版本，不会批准业务事项或覆盖成员工作区。',
      ]) +
      box(
        '处理说明范例 · 复核通过后按实际情况修改',
        '已核对' +
          t.label +
          '案例的基线、独立留出样本、工具与版本。仅批准在测试范围内试用。业务结果另行复核。',
        'onote',
      ) +
      title('管理员 A 或 B · 用未参与训练的记录试运行') +
      list([
        '点“关闭”，进入“生效版本”。核对资产标识 ' + big(name) + ' 与当前修订号。点击对应卡片的“试运行”。',
        '把下面的“输入文本”原样复制到试运行框，不要复制标题、引号外壳、参考输出或 Markdown 代码围栏。点“开始运行”。',
        '状态为“已完成”时，对照“受管版本输出”，展开“步骤轨迹”检查每一步。' +
          (kind === 'prompt' || kind === 'repair'
            ? '若多出句号、解释或换行，也可能无法通过严格匹配。'
            : '核对页面是否提示 Etchplan 已复核运行轨迹。'),
      ]) +
      box('输入文本 · ' + (kind === 'repair' ? '模拟-5' : t.key), x.trial.input, 'oinput') +
      box('期望的受管版本输出', x.trial.expected, 'oexpect') +
      '<div class="obuttons">' +
      (embedded ? btn('run', '打开试运行并填入示例', 'oaccent') : '') +
      btn('trial', '下载输入与参考') +
      '</div>' +
      title('把实际输出粘到这里复核', '仅比较本题的测试输出。不会将输入上传或写入浏览器存储。') +
      '<textarea id="ocheck" aria-label="粘贴实际输出" rows="3" placeholder="从受管版本输出复制完整文本"></textarea>' +
      '<div class="obuttons">' +
      btn('compare', '逐字对照') +
      btn('clearcheck', '清空') +
      '</div><div id="odiff" role="status"></div>' +
      hint(
        kind === 'repair'
          ? '这条新模拟题的参考字母是 ' +
              x.trial.expected +
              '。通过后还要回到原案例检查业务材料，模拟题不能替代正式凭证。'
          : t.expected,
      ) +
      title(
        '如何把结果交给下一步',
        (kind === 'sop'
          ? '从有序证据里提取判定字段，人工核对版本或日期，再用“模型判断”页的试运行格式填写。'
          : kind === 'prompt' || kind === 'repair'
            ? '将字母对照规则还原为业务结论，由人核验后再准备台账对象。不同意模型判断时保留原证据，登记为错例。'
            : '单元素数组用于移交已复核记录。逐项检查键名和数据类型后，下载清单并填写追踪列。') +
          ' 这三个资产独立运行，上一项的整段输出不能直接作为下一项输入。',
      )
    )
  }
  function finish() {
    const t = info()
    return (
      title('先完成业务交接', t.handoff) +
      hint(t.done) +
      '<div class="obuttons">' +
      btn('csv', '下载' + t.deliver + ' CSV', 'oaccent') +
      btn('reviewlog', '下载验收记录表') +
      '</div>' +
      '<p>在 CSV 中按实际材料补充' +
      t.fields.join('、') +
      '。另填责任人、约定期限、凭证编号、复核人和复核状态。没有依据的字段保留空白。下载的是公开资料核对底稿，不会自动写入业务系统。</p>' +
      title('导出与保留证据') +
      list([
        '进入“生效版本”，点资产的“导出”。ZIP 中的 asset.json 是批准的资产声明。Skill 另含 SKILL.md 和 scripts/evolution.batch.json，已验证的确定性流程还可含 etchplan.draft.json。',
        '“保存模板”下载的是任务定义和评测样本。“导出”下载的是批准过的受管版本。导入资产或 Batch 仅替换部分设置，提交前必须重新检查训练集和留出集。不要把受管工具直接复制到没有同名工具的个人环境。',
        '在“操作记录”查创建、审批、运行与回滚记录。记录 ID、版本、复核人和业务例外。最近 100 条操作可见，重要验收凭证及时按单位规定留存。',
      ]) +
      title('做第二轮优化，保留第一轮对照') +
      list([
        '从“生效版本 → 继续优化”进入。系统带入已批准版本作为基线，并清空指定候选。先保存当前模板，再另选没出现过的验收样本。不要回填第一轮已知错误的答案来充当独立验收。',
        '本例可追加边界条件。' +
          {
            req: '在同一需求中增加两个培训页、重复页、只有旧版的记录。核查未适用项是否被错误标缺失。',
            policy: '选取一条跨页修订、一组同号异义条款和乱序来源。异常条号先走人工核验，不送普通分类模板。',
            vote: '增加同一天的不同事件、票数差一股、凭证未核验和延期四种情况。日期相同时先定义次序字段。',
          }[group],
        '先检查实际错误，再决定改动。若候选没有改善，保留现行版本。“未通过”有时恰好说明原版本已足够精简。原始编号相同但内容不同的材料要当作两个证据，不能做模糊去重。',
      ]) +
      title('按平台口径计算优化收益') +
      list([
        '点“Token 分析”，分开读模型提案、训练和验收、试运行。确定性步骤不调用模型，0 Token 正常。应报告减少一步且质量不降，不能宣称模型费用节省 100%。',
        '同一留出集的基线总量减候选总量就是留出节省。每条平均节省等于该差值除以留出条数。优化总用量除以每条平均节省，向上取整得到预计回本次数。差值非正时不计算回本。',
        '教学算例。四条留出从 400 降至 240，平均每条少 40。如训练与验收合计 1,600，预计还需 40 次相似执行。不要把算例或先前长文对照的 117,842 Token 当作本次任务收益。',
      ]) +
      title('测试结束时如何撤回') +
      list([
        '先导出需要归档的版本。在“生效版本”核对资产名和 R 号，点“回滚”，写明原因，点“确认回滚”。只对自己的练习资产操作，别点默认组件组合。',
        '首个版本回滚后应显示“已撤回”，这张卡片不再提供“试运行”。若有前一批准版本，指针回到前版，修订号仍递增。用同一输入复核恢复版本，再到“操作记录”查 rollback。',
        '夜间计划只用于长期任务。若需周期优化，从已批准优化任务详情打开“夜间计划”，检查北京时间、样本与单次预算。练习不用保存计划。已有计划可在“夜间计划 → 编辑”取消启用并保存。任务仍需人工审批。',
      ])
    )
  }
  function help() {
    return [
      [
        '看不到入口，或出现 401、403',
        '确认使用同一 Hub 站点，重新登录有效管理员账号。普通成员没有管理权限。若只有旧版页面，用离线手册下载 JSON 后按原生入口导入。',
      ],
      [
        '“后台未运行”或组件显示“未就绪”',
        '先停止提交。运维检查后台进程、版本目录、组件摘要和访问权限。组件更新应在完整构建后登记新目录，重新验证组合。不要替换仍在任务运行中的文件。',
      ],
      [
        '导入文件失败或返回 422',
        '选任务 JSON，不要上传 ZIP、PDF、CSV 或试运行对照。每组 1–100 条。输入最多 2,048 字符，参考最多 4,096 字符。输入去除首尾空白后全任务唯一。用双引号和有效 JSON，文件不超过 180,000 字节。',
      ],
      [
        '排队、取消、执行失败',
        '冷启动要加载组件。先刷新原 ID，避免重复提交。排队中可取消，运行中等待安全边界。失败时看“执行记录”，检查预算、模型与版本。如需改参数用“复制优化”另建任务，原样再跑才用“重试”。',
      ],
      [
        '留出集未通过',
        '先看“失败分析”里的输入、参考和输出。严格匹配会区分标点、换行和次序。训练正确可能只是训练样本太整齐。把失败样本转作开发例题，再补未见过的留出集。不要直接降门槛。',
      ],
      [
        '没有批准按钮或提示 409',
        '核对提交者与审批者为不同管理员，且该任务仍为“待审批”。同名资产或组件代次变化时先刷新，再核对版本。若已发布过同名资产，应从“继续优化”进入。',
      ],
      [
        '无模型或没有用量',
        '规则任务不需要模型。模型任务由运维配置内网端点和修订号。服务需要返回实际输入、输出及总量。没有端点时先完成两种确定性资产，勿把外部 API 地址或密钥粘入模板。',
      ],
      [
        'Etchplan 未通过',
        '确定性流程需至少 5 条成功训练轨迹、至少 2 个确定性步骤和可独立回放的留出输入。模型步骤不属于这一类。不可只为通过验收关闭业务要求的回放。',
      ],
      [
        '长 PDF 怎样换成自己的材料',
        '在获授权的文档环境提取文本并校验扫描页，保留文件版本、页号、业务主键。按相同实体分组，先拆完整段或跨页表，再按需选字段。经脱敏和人工标注后分别替换训练集、留出集与试运行记录。不要把整份敏感文件塞入试运行框。',
      ],
      [
        'Excel 把编号改成数字',
        '通过“数据 → 从文本或 CSV”导入 UTF-8 文件，议案编码、行号和条款编号列都设为文本。以原始资料核对导出的零和小数位。',
      ],
    ]
      .map(([q, a]) => '<details><summary>' + q + '</summary><p>' + a + '</p></details>')
      .join('')
  }
  function draw() {
    if (taskAt[stage] && !(stage === 4 && kind === 'repair')) kind = taskAt[stage]
    const t = info()
    const body = [intro, materials, lesson, lesson, lesson, lesson, review, finish, help][stage]()
    const count = nav.filter((_, i) => progress.has(group + '-' + i)).length
    root.innerHTML =
      '<div class="ohead"><div><span>QwenPaw Hub　/　' +
      (embedded ? '自进化中心' : '离线练习册') +
      '</span><strong>办公实训</strong></div><div class="obuttons">' +
      (embedded ? btn('exit', '返回中心') : btn('print', '打印当前步骤')) +
      '</div></div>' +
      '<div class="otopics">' +
      keys
        .map((k, i) =>
          btn('case-' + k, '0' + (i + 1) + '　' + scenarios[k].name, k === group ? 'ocurrent' : ''),
        )
        .join('') +
      '</div>' +
      '<div class="olayout"><div class="orail"><div class="omuted">阅读进度　' +
      count +
      ' / ' +
      nav.length +
      '</div>' +
      nav
        .map((text, i) =>
          btn(
            'go-' + i,
            '<span>' + (progress.has(group + '-' + i) ? '✓' : i + 1) + '</span>' + text,
            stage === i ? 'oactive' : '',
          ),
        )
        .join('') +
      '</div>' +
      '<div class="opage"><div class="okicker">' +
      t.name +
      '　/　步骤 ' +
      (stage + 1) +
      ' / ' +
      nav.length +
      '</div>' +
      '<h2 tabindex="-1">' +
      (stage === 0 ? t.headline : headings[stage]) +
      '</h2>' +
      body +
      '<div class="oend">' +
      (stage ? btn('back', '上一步') : '') +
      btn('read', progress.has(seen()) ? '已读 ✓' : '标记已读') +
      (stage < 8
        ? btn('next', '下一步 · ' + nav[stage + 1], 'oaccent')
        : btn('go-0', '回到起点', 'oaccent')) +
      '</div>' +
      '<p class="omuted">进度仅在本页标记已读，不代表任务已提交、验收或批准。刷新页面会清空阅读进度。</p></div></div><div id="omsg" role="status" hidden></div>'
    if (stage === 1) {
      ledger()
      advise()
      if (group === 'vote') compareCounts()
    }
    root.scrollTop = 0
    if (!embedded) window.scrollTo(0, 0)
  }
  let messageTimer
  function tell(text) {
    const el = one('#omsg')
    el.hidden = false
    el.textContent = text
    clearTimeout(messageTimer)
    messageTimer = setTimeout(() => {
      el.hidden = true
    }, 4400)
  }
  function saveFile(filename, data, type = 'application/json') {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([data], { type }))
    a.download = filename
    root.append(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(a.href), 30000)
  }
  function csv(name, rows) {
    const field = (v) => '"' + String(v ?? '').replace(/"/g, '""') + '"'
    saveFile(
      name + '.csv',
      '\ufeff' + rows.map((r) => r.map(field).join(',')).join('\r\n') + '\r\n',
      'text/csv;charset=utf-8',
    )
  }
  async function copy(id) {
    const el = one('#' + id)
    try {
      await navigator.clipboard.writeText(el.textContent)
      tell('已复制。请粘贴到对应的输入框。')
    } catch {
      const r = document.createRange()
      r.selectNodeContents(el)
      const s = window.getSelection()
      s.removeAllRanges()
      s.addRange(r)
      tell('已选中文字。请按 Ctrl+C 或使用系统复制。')
    }
  }
  function outputDiff() {
    const a = one('#ocheck').value,
      b = record().trial.expected
    let i = 0
    while (i < a.length && a[i] === b[i]) i++
    one('#odiff').innerHTML =
      a === b
        ? hint('逐字匹配。请再确认使用了正确的资产标识和修订号。')
        : hint(
            !a
              ? '请先粘贴试运行输出。'
              : '未匹配。第 ' +
                  (i + 1) +
                  ' 个字符开始不同。' +
                  (a.trim() === b ? '请排查首尾空白。' : '检查字段次序、换行、标点及当前选中的任务类型。'),
            true,
          )
  }
  root.addEventListener('input', (e) => {
    if (e.target.id === 'ofind') {
      match = e.target.value.trim()
      ledger()
    }
    if (e.target.id === 'ocheck') one('#odiff').textContent = ''
    if (/^on[012]$/.test(e.target.id)) one('#oresult').textContent = '数字已变动，请重新复算。'
  })
  root.addEventListener('click', async (e) => {
    const op = e.target.closest('[data-op]')?.dataset.op
    if (!op) return
    const x = record(),
      t = info(),
      id = x.task.name
    if (op === 'exit') {
      root.close()
      return
    }
    if (op === 'print') {
      window.print()
      return
    }
    if (op.startsWith('copy-')) return copy(op.slice(5))
    if (op === 'task') return saveFile(id + '.json', JSON.stringify(x.task, null, 2) + '\n')
    if (op === 'trial')
      return saveFile(
        id + '-trial.txt',
        '【仅复制下面的输入文本】\n' + x.trial.input + '\n\n【参考输出】\n' + x.trial.expected + '\n',
        'text/plain;charset=utf-8',
      )
    if (op === 'reviewlog')
      return csv(group + '-acceptance', [
        [
          '类型',
          '实际标识',
          '任务 ID',
          '基线得分',
          '候选得分',
          '基线用量',
          '候选用量',
          '优化总用量',
          '复核人',
          '修订号',
          '试运行结果',
          '处置说明',
        ],
        ...Object.keys(topics).map((k) => [topics[k], lessons[group][k].task.name, ...Array(10).fill('')]),
      ])
    if (op === 'csv') {
      const fields = [...info().fields, '责任人', '约定期限', '凭证编号', '复核人', '复核状态']
      return csv(
        group + '-ledger',
        ledgers[group].map((r, i) => [...r, ...(i ? Array(fields.length).fill('') : fields)]),
      )
    }
    if (op === 'fill' && embedded) {
      if ((kind === 'prompt' || kind === 'repair') && !config?.model) {
        tell('当前未配置内网模型。请先练习 SOP 和 Skill。')
        return
      }
      if (!me || !config?.worker) {
        tell('先确认管理员登录状态及后台连接。')
        return
      }
      root.close()
      editor(JSON.parse(JSON.stringify(x.task)), true)
      return
    }
    if (op === 'run' && embedded) {
      try {
        const state = await api('/overview')
        const active = state.releases.find((r) => r.name === id && r.job)
        if (!active) {
          tell('未找到生效中的 ' + id + '。如果改过名称，请返回生效版本，手动选择并粘贴。')
          return
        }
        const d = await api(pathJob(active.job))
        if (d.spec?.title !== x.task.title || d.kind !== x.task.kind) {
          tell('现行任务与练习标识不一致。请核对版本后手动操作。')
          return
        }
        if (!root.open || record() !== x) return
        root.close()
        await action('execute', id)
        document.querySelector('#input').value = x.trial.input
      } catch {
        if (root.open) tell('无法打开示例。请核对账号与生效版本。')
      }
      return
    }
    if (op === 'compare') return outputDiff()
    if (op === 'clearcheck') {
      one('#ocheck').value = ''
      one('#odiff').textContent = ''
      return
    }
    if (op.startsWith('chip-') || op === 'clear') {
      match = op === 'clear' ? '' : t.chips[Number(op.slice(5))]
      one('#ofind').value = match
      ledger()
      return
    }
    if (op.startsWith('quiz-')) {
      const good = Number(op.slice(5)) === t.answer
      one('#oanswer').innerHTML = hint((good ? '判断正确。' : '请再核对。') + t.why, !good)
      return
    }
    if (op === 'later' || op === 'earlier') {
      one('#owhen').value = op === 'later' ? '2025-12-05' : '2025-11-13'
      advise()
      return
    }
    if (op === 'alter') one('#on1').value = '955195786'
    if (op === 'resetcount') [3984891181, 955195787, 14137098].forEach((v, i) => (one('#on' + i).value = v))
    if (['alter', 'resetcount', 'calc'].includes(op)) return compareCounts()
    if (op.startsWith('phase-')) kind = op.slice(6)
    if (op.startsWith('pick-')) kind = op.slice(5)
    if (op.startsWith('case-')) {
      group = op.slice(5)
      stage = 0
      kind = 'sop'
      match = ''
    }
    if (op.startsWith('go-')) stage = Number(op.slice(3))
    if (op === 'read') {
      if (progress.has(seen())) progress.delete(seen())
      else progress.add(seen())
      const y = embedded ? root.scrollTop : window.scrollY
      draw()
      if (embedded) root.scrollTop = y
      else window.scrollTo(0, y)
      return
    }
    if (op === 'next') {
      progress.add(seen())
      stage++
    }
    if (op === 'back') stage--
    draw()
  })
  if (embedded)
    document.querySelector('#office-open').addEventListener('click', () => {
      if (!me || root.open) return
      draw()
      root.showModal()
    })
  else draw()
})()
