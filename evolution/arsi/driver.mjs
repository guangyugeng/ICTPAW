// Offline, single experiment. Only opaque candidate ids and scores cross this boundary.
import { createInterface } from 'node:readline'
import { writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const { Manager, Registry, defineContract } = await import(pathToFileURL(process.argv[2]))
const lines = createInterface({ input: process.stdin, crlfDelay: Infinity })[Symbol.asyncIterator]()
async function read() {
  const next = await lines.next()
  if (next.done) throw Error('Peer disconnected')
  return JSON.parse(next.value)
}
const send = (message) => process.stdout.write(JSON.stringify(message) + '\n')
const { rounds, baseline } = await read()
if (!Number.isInteger(rounds) || rounds < 1 || rounds > 12 || !/^[a-f0-9]{64}$/.test(baseline))
  throw Error('Invalid experiment')
const root = process.cwd()
const registry = new Registry()
const manager = new Manager({ registry, rootDirectory: root })
const schema = { type: 'object' }
const configSchema = { ...schema, additionalProperties: false }
const denied = async () => {
  throw Error('This application cannot deploy')
}

registry.registerApplication({
  id: 'hub.assets',
  configSchema,
  actions: {
    async initialize(_, context) {
      const artifact = await context.artifacts.putJson({ kind: 'hub-asset', sha256: baseline })
      return {
        action: 'initialize',
        target: {},
        capabilities: [],
        initialCandidateRef: await context.recordCandidate(artifact, null),
      }
    },
    validate: denied,
    commit: denied,
    acquire: denied,
    release: denied,
  },
})
let sequence = 0
const requirements = {},
  bindings = {}
for (const op of ['measure', 'propose', 'select', 'verify']) {
  const id = 'hub.' + op
  const contract = defineContract({
    id: 'contract.hub-' + op,
    input_schema: schema,
    output_schema: schema,
  })
  requirements[op] = { contract: contract.id }
  bindings[op] = { plugin: id, config: {} }
  registry.registerOperation({
    id,
    configSchema,
    contract,
    async create() {
      return {
        async execute(data) {
          const n = ++sequence
          send({ op, data, n })
          const response = await read()
          if (response.n !== n || typeof response.result !== 'object') throw Error('Invalid receipt')
          return response.result
        },
        async dispose() {},
      }
    },
  })
}
const invoke = (id, use, args) => ({ id, type: 'invoke', use, with: args })
const remember = (id, reference) => ({ id, type: 'state', state: { best: reference } })
const policy = {
  schemaVersion: 'rsi.policy/v1',
  id: 'policy.hub',
  input_schema: schema,
  output_schema: schema,
  require: requirements,
  state_schema: { type: 'object', properties: { best: { type: 'object' } }, required: ['best'] },
  state: { best: {} },
  steps: [
    invoke('initial', 'measure', { version: 0 }),
    remember('init', '${{ steps.initial.output }}'),
    {
      id: 'search',
      type: 'loop',
      maxIterations: rounds,
      steps: [
        invoke('generate', 'propose', { parent: '${{ state.best.version }}' }),
        invoke('trial', 'measure', { version: '${{ steps.generate.output.version }}' }),
        invoke('choose', 'select', { best: '${{ state.best }}', trial: '${{ steps.trial.output }}' }),
        remember('update', '${{ steps.choose.output }}'),
      ],
    },
    invoke('gate', 'verify', { version: '${{ state.best.version }}' }),
  ],
  output: '${{ steps.gate.output }}',
}
const recipe = {
  schemaVersion: 'rsi.recipe/v1',
  id: 'hub',
  watchdog: false,
  memory: false,
  reflection: false,
  application: { plugin: 'hub.assets', config: {} },
  policy: { id: policy.id, config: {}, input: {} },
  bindings,
  budget: { operations: 3 + rounds * 3, elapsedWallMs: 7200000 },
}

try {
  const path = (name) => join(root, name + '.yaml')
  await writeFile(path('policy'), JSON.stringify(policy))
  registry.registerPolicy(policy.id, path('policy'))
  await writeFile(path('recipe'), JSON.stringify(recipe))
  const experiment = await manager.run(path('recipe'), { id: 'evolution' })
  const cost = await manager.facts.read('budgets', 'evolution')
  send({ done: experiment.output, operations: cost.operations })
} finally {
  await manager.dispose()
  await registry.dispose()
  await lines.return()
  process.stdin.destroy()
}
