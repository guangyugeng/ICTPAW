// Node 24, no transpiler or network. Upstream uses extensionless TS and JSON imports.
import { registerHooks } from 'node:module'
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'

const root = new URL('./upstream/agent-insight/packages/core/', import.meta.url).href
registerHooks({
  resolve(name, ctx, next) {
    if (ctx.parentURL?.startsWith(root) && name.startsWith('.')) {
      const url = new URL(name.endsWith('.json') ? name : name + '.ts', ctx.parentURL)
      if (!url.href.startsWith(root)) throw Error('outside pinned source')
      return { url: url.href, shortCircuit: true }
    }
    return next(name, ctx)
  },
  load(url, ctx, next) {
    if (url.startsWith(root) && url.endsWith('.json')) {
      const data = JSON.parse(readFileSync(new URL(url), 'utf8'))
      return { format: 'module', source: 'export default ' + JSON.stringify(data), shortCircuit: true }
    }
    return next(url, ctx)
  },
})
const moduleAt = (name) => import(root + 'diagnosis/application/' + name + '.ts')
const { createTraceDiagnostics, traceDiagnosticsAnalyzer } = await moduleAt('analyze-trace')
const { spanBundle } = await moduleAt('trace-diagnosis-source')
const { optimizationFindings } = await moduleAt('trace-diagnosis-optimization')
const hash = (value) => createHash('sha256').update(value).digest('hex')
const successful = (s) => ['success', 'succeeded', 'completed'].includes(s)
const fault = (s) => /fail|error|timed?_?out|interrupt|cancel|denied|reject|abort/i.test(s)

async function diagnose({ turn: r, contract: c }) {
  const traceId = r.id
  const start = String(BigInt(r.start) * 1000000000n),
    end = String(BigInt(r.end) * 1000000000n)
  const broken = !!r.error || !successful(r.status)
  // Do not invent call timings. Child events are points at their reported time, or
  // placed in their recorded order within the enclosing turn if the time is absent.
  const make = (n, name, attributes, bad, time) => ({
    traceId,
    spanId: hash(traceId + ':' + n).slice(0, 16),
    name,
    ...(n ? { parentSpanId: hash(traceId + ':0').slice(0, 16) } : {}),
    startTimeUnixNano: time ?? start,
    endTimeUnixNano: time ?? end,
    attributes: { ...attributes, 'otel.status_code': bad ? 'ERROR' : 'OK' },
  })
  const spans = [
    make(
      0,
      'QwenPaw',
      {
        kind: 'agent',
        'agent_insight.framework': 'qwenpaw',
        query: r.question,
        'agent_insight.session_root': true,
      },
      broken,
    ),
  ]
  const message = (role, content, at) =>
    make(spans.length, role, { role, interaction: { role, content } }, false, at)
  spans.push(message('user', r.question, start))
  const tools = r.tools || []
  for (const t of tools) {
    const at = t.at ? String(BigInt(t.at) * 1000000000n) : undefined
    spans.push(
      make(
        spans.length,
        t.name || t.type,
        {
          kind: t.type.endsWith('_output') ? 'tool_result' : 'tool',
          executionStatus: t.status,
          'qwenpaw.event_type': t.type,
        },
        fault(t.status),
        at,
      ),
    )
  }
  if (r.answer) spans.push(message('assistant', r.answer, end))
  const raw = Buffer.from(
    JSON.stringify({ format: 'agent-insight.trace-bundle', version: 2, traceId, spans }),
  )
  const artifact = { digest: hash(raw), sizeBytes: raw.length }
  const observation = {
    async getFrozenSnapshot(_, id, ref) {
      if (id !== traceId || ref.digest !== artifact.digest) throw Error('changed trace')
      return { artifact }
    },
  }
  let output
  const store = {
    async *read() {
      yield raw
    },
    async put(_, chunks) {
      const data = []
      for await (const buf of chunks) data.push(buf)
      const body = Buffer.concat(data)
      output = JSON.parse(body)
      return { digest: hash(body), sizeBytes: body.length }
    },
  }
  const result = await createTraceDiagnostics(observation, store)({}, [{ traceId, artifact }])
  const trajectory = spanBundle(traceId, spans)
  const session = trajectory.executions[0].session.interactions
  const codes = output.findings.map((f) => f.code)
  const event = tools.find((t) => fault(t.status))
  const infra = broken || event || codes.includes('TRACE_RECORDED_FAILURES')
  const missing = c && (!r.answer.includes(c.must) || (c.avoid && r.answer.includes(c.avoid)))
  let reason = infra
    ? '运行或工具异常，请先修复执行环境'
    : !r.answer || !r.question
      ? '缺少可复测的文本'
      : !c
        ? '尚未指定验收要求'
        : !missing
          ? '原回答已经满足指定要求'
          : ''
  const step = infra && event ? tools.indexOf(event) + 2 : spans.length - 1
  const ref = spans[step]
  // ICTPAW contributes explicit, localized findings. Upstream decides eligibility.
  const candidate = {
    step_index: step,
    fm_list: [
      {
        fm_type: infra ? 'tool.runtime' : 'judge.output_contract',
        name: reason || '输出与验收要求不一致',
        level: infra ? '高' : '中',
        confidence: 'high',
        evidence: [
          {
            event_id: ref.spanId,
            quote: infra ? event?.name || r.error || r.status : r.answer.slice(0, 200),
          },
        ],
        development: {
          root_cause: { step_index: step, note: reason || '末次可见答复没有通过管理员的字面验收' },
        },
        fix: {
          actions: reason ? [] : [{ dimension: 'skill', action: '补充相应业务条件与输出判定' }],
          verification: '原题与独立复测题均须通过',
        },
      },
    ],
  }
  const staged = optimizationFindings({
    trajectory: { events: spans.map((s, i) => ({ event_id: s.spanId, step_index: i })) },
    output: c || infra ? [candidate] : [],
  })
  const eligible =
    !reason && staged.findings.length === 1 && Object.values(staged.eligibility).every((x) => x === null)
  return {
    traceId,
    analyzer: traceDiagnosticsAnalyzer,
    spans: spans.length,
    interactions: session.length,
    codes,
    snapshot: artifact.digest,
    report: result.report.digest,
    eligible: !!eligible,
    reason: reason || (!eligible ? '缺少可追溯证据' : ''),
    findings: staged.findings,
    eligibility: staged.eligibility,
  }
}
const input = JSON.parse(readFileSync(0, 'utf8'))
process.stdout.write(JSON.stringify(await Promise.all(input.map(diagnose))))
