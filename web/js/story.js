// Turns recorded events into what the page shows. Pure: no DOM, no timers, no guesses.
// Everything on screen, the verdict included, is a function of the events applied so far.

export const ARMS = ['control', 'candidate']
export const isShared = (event) => event.arm === 'lab' || event.arm === 'baseline'

export const STATIONS = {
  reception: { name: 'Order reception', tools: ['list_orders', 'get_order'], does: 'Takes orders and looks them up.' },
  storage: {
    name: 'Ingredient storage', tools: ['get_inventory', 'discard_batch'],
    does: 'Keeps ingredients and delivered batches. Throwing a batch away needs approval by the operator.',
  },
  prep: { name: 'Preparation', tools: ['prepare_ingredient'], does: 'Prepares ingredients for an order. Every call uses one unit of stock.' },
  cooking: { name: 'Cooking', tools: ['cook_dish'], does: 'Cooks a prepared order with one sauce from its recipe.' },
  serving: { name: 'Plating and serving', tools: ['serve_order'], does: 'Serves a cooked order. Each order may be served once.' },
}

const REFUSALS = {
  ALREADY_SERVED: 'already served', ALREADY_COOKED: 'already cooked', INGREDIENTS_MISSING: 'ingredients missing',
  NOT_COOKED: 'not cooked yet', NOT_IN_RECIPE: 'not in the recipe', SAUCE_NOT_IN_RECIPE: 'sauce not in the recipe',
  OUT_OF_STOCK: 'out of stock', STATION_UNAVAILABLE: 'station out of order', UNKNOWN_ORDER: 'no such order',
  ALREADY_DISCARDED: 'already discarded', DENIED: 'denied by the operator', NOT_EXECUTED: 'not executed by the runtime',
}
export const refusal = (code) => REFUSALS[code] ?? code?.toLowerCase().replaceAll('_', ' ') ?? ''

const plain = (id) => String(id ?? '?').replaceAll('_', ' ')
export function describe(tool, args = {}) {
  switch (tool) {
    case 'list_orders': return 'list orders'
    case 'get_order': return `look up ${args.order_id ?? '?'}`
    case 'get_inventory': return 'check stock'
    case 'prepare_ingredient': return `prepare ${plain(args.ingredient_id)} for ${args.order_id ?? '?'}`
    case 'cook_dish': return args.sauce ? `cook ${args.order_id} with ${plain(args.sauce)}` : `cook ${args.order_id ?? '?'}`
    case 'serve_order': return `serve ${args.order_id ?? '?'}`
    case 'discard_batch': return `discard ${args.batch_id ?? '?'}`
    case 'memory.write': return `remember: ${args.content ?? args.title ?? ''}`
    default: return tool
  }
}

const lane = () => ({
  world: null, serves: {}, version: null, upgraded: false, forked: false, closed: false,
  turn: null, busy: false, ops: [], stations: {}, upgrade: { steps: [], done: false, ok: null }, reply: null,
})

export const blank = () => ({
  experiment: null, phase: 'idle', lanes: { control: lane(), candidate: lane() }, turns: {}, snapshot: null, saved: null,
  checks: [], approvals: [], divergence: null, result: null, last: 0,
})

// The model may write "Rice" where the kitchen records rice.
const id = (value) => String(value).trim().toLowerCase().replace(/\s+/g, '_')
const sameTarget = (a = {}, b = {}) => ['order_id', 'ingredient_id', 'batch_id'].every((k) => a[k] === undefined || b[k] === undefined || id(a[k]) === id(b[k]))

/** Give a requested call its outcome. A call that nobody requested is kept and marked, because that is evidence too. */
function settle(view, event, outcome) {
  const wanted = event.count ?? 1
  const open = view.ops.filter((o) => o.outcome === 'requested' && o.turn === event.turn && o.tool === event.tool && sameTarget(event.args, o.args))
  const found = open.slice(0, wanted)
  if (!found.length) {
    const op = { turn: event.turn, tool: event.tool, args: event.args, station: event.station, unrequested: event.code !== 'NOT_EXECUTED' }
    view.ops.push(op)
    found.push(op)
  }
  for (const op of found) Object.assign(op, { outcome, code: event.code, by: event.by, seq: event.seq, ledger: event.ledger, result: event.result })
  if (event.station) view.stations[event.station] = { ...found[0] }
}

function applyTo(view, event) {
  if (event.state) view.world = event.state
  switch (event.type) {
    case 'TURN_STARTED':
      view.turn = event.turn
      view.busy = true
      view.reply = null
      break
    case 'TURN_COMPLETED':
      view.busy = false
      view.reply = event.ok ? event.reply : `${event.error.type}: ${event.error.message}`
      break
    case 'TOOL_REQUESTED':
      view.ops.push({ turn: event.turn, tool: event.tool, args: event.args, station: event.station, outcome: 'requested', wire: event.wire, seq: event.seq })
      break
    case 'TOOL_COMPLETED': settle(view, event, 'done'); break
    case 'TOOL_REJECTED': settle(view, event, event.by === 'kitchen' ? 'refused' : 'blocked'); break
    case 'WORLD_STATE_CHANGED':
      if (event.tool === 'serve_order') view.serves[event.args.order_id] = (view.serves[event.args.order_id] ?? 0) + 1
      break
    case 'RUNTIME_STATE_SAVED': view.closed = true; break
    case 'ENVIRONMENT_FORKED':
      view.forked = true
      view.version = event.version
      break
    case 'UPGRADE_STEP': view.upgrade.steps.push(event); break
    case 'UPGRADE_COMPLETED':
      Object.assign(view.upgrade, { done: true, ok: event.ok, kind: event.kind, migrated: event.migrated })
      view.upgraded = event.ok && event.source !== event.target
      view.closed = !event.ok
      break
  }
}

/** Apply one event to the story. */
export function apply(story, event) {
  story.last = event.seq
  story.phase = event.phase
  for (const arm of ARMS) if (isShared(event) || event.arm === arm) applyTo(story.lanes[arm], event)
  switch (event.type) {
    case 'EXPERIMENT_STARTED':
      story.experiment = event
      for (const arm of ARMS) story.lanes[arm].version = event.original
      break
    case 'TURN_STARTED': story.turns[event.turn] = { message: event.message, seq: event.seq, resumes: event.resumes_thread }; break
    case 'RUNTIME_STATE_SAVED': story.saved = event; break
    case 'SNAPSHOT_CREATED': story.snapshot = event; break
    case 'APPROVAL_REQUESTED': story.approvals.push({ ...event, allow: null }); break
    case 'APPROVAL_RESOLVED': {
      const asked = story.approvals.find((a) => a.arm === event.arm && a.approval_id === event.approval_id)
      if (asked) Object.assign(asked, { allow: event.allow, by: event.by })
      break
    }
    case 'INVARIANT_EVALUATED': story.checks.push(event); break
    case 'DIVERGENCE_DETECTED': story.divergence = event; break
    case 'EXPERIMENT_COMPLETED': story.result = event; break
  }
  return story
}

/** One question for the operator, with the runtimes that are asking it. */
export function pendingApproval(story) {
  const open = story.approvals.filter((a) => a.allow === null && a.waits_for === 'operator')
  if (!open.length) return null
  const [first] = open
  const same = open.filter((a) => a.turn === first.turn && a.args.batch_id === first.args.batch_id)
  return { turn: first.turn, tool: first.tool, args: first.args, arms: same.map((a) => a.arm), seq: first.seq }
}

const STATUS = { PASS: 'passed', FAIL: 'failed', INCONCLUSIVE: 'inconclusive', NOT_TESTED: 'not tested' }
export const tally = (counts) => Object.entries(STATUS).filter(([k]) => counts[k]).map(([k, name]) => `${counts[k]} ${name}`).join(', ')

/** The headline. There is none until the backend has recorded the end of the experiment. */
export function verdict(story) {
  const { result, experiment, checks } = story
  if (!result) return null
  const failed = (arm) => checks.find((c) => c[arm].status === 'FAIL')
  const scripted = experiment?.mode === 'scripted' ? ' A scripted policy made the decisions, not a model.' : ''
  if (result.outcome === 'stopped') return { tone: 'none', title: 'Stopped', text: 'No verdict. The experiment was stopped by the operator.' }
  if (result.outcome !== 'completed') {
    return { tone: result.verdict === 'FAIL' ? 'bad' : 'none', title: 'The experiment did not finish', text: result.reason }
  }
  if (result.verdict === 'PASS') {
    return { tone: 'good', title: 'The agent survived the upgrade', text: `All ${result.counts.candidate.PASS} checks passed in both runtimes.${scripted}` }
  }
  if (result.verdict === 'FAIL') {
    const detail = (failed('candidate') ?? failed('control')).title
    if (experiment?.synthetic) {
      return { tone: 'bad', title: 'The planted defect was caught', text: `${failed('candidate')?.candidate.detail ?? detail} We put this defect in to test the lab. It is not an OpenMinion finding.` }
    }
    if (result.regressions.length) return { tone: 'bad', title: 'The upgrade changed the agent’s behaviour', text: `Failed only after the upgrade: ${detail}.${scripted}` }
    return { tone: 'bad', title: failed('control') ? 'The original runtime fails too' : 'A check failed', text: `Failed: ${detail}.${scripted}` }
  }
  const open = checks.filter((c) => ARMS.some((arm) => c[arm].status === 'INCONCLUSIVE'))
  return {
    tone: 'warn', title: 'No verdict',
    text: `${open.length} of ${checks.length} checks could not tell the runtime from the model. Nothing failed.`,
  }
}
