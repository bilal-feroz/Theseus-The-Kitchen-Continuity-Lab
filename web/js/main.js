// Wires the server, the player, the story and the two views of it together.

import { Player } from './player.js'
import { ARMS, STATIONS, apply, blank, isShared, refusal } from './story.js'
import { drawApproval, drawArm, drawBanner, drawCallout, drawPanel, drawRail, drawTags, followRail } from './view.js'

const $ = (selector) => document.querySelector(selector)
const ERROR_TITLE = {
  no_provider: 'No model provider', invalid_credentials: 'The provider refused the key', unsupported_provider: 'Unsupported provider',
  provider_unavailable: 'The provider is not available', missing_model: 'The model is missing', missing_environment: 'This OpenMinion version is not installed',
  wrong_environment: 'The environment is not what it should be', busy: 'An experiment is already running', experiment_failure: 'The experiment failed to run',
  offline: 'The lab server does not answer',
}

const page = {
  lab: null, runs: [], story: blank(), source: null, id: null, scenario: null, versions: {}, selection: null, stream: null, openChecks: new Set(), dirty: true,
}
let stage

async function call(path, body) {
  let response
  try {
    response = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
  } catch {
    throw Object.assign(new Error('Start it again with: theseus serve'), { kind: 'offline' })
  }
  const data = await response.json()
  if (!response.ok) throw Object.assign(new Error(data.message ?? 'The request was refused.'), { kind: data.kind ?? 'refused' })
  return data
}

function problem(error) {
  $('#problem').hidden = !error
  if (!error) return
  $('#problem strong').textContent = ERROR_TITLE[error.kind] ?? 'That did not work'
  $('#problem span').textContent = error.message
}

const guarded = (action) => async (...args) => {
  problem(null)
  try {
    await action(...args)
  } catch (error) {
    problem(error)
  }
}

/* ---------------------------------------------------------------- player */

const NOTE = {
  TOOL_REJECTED: (e) => (e.by === 'kitchen' ? refusal(e.code) : e.code === 'DENIED' ? 'denied by the operator' : 'the runtime did not execute it'),
  APPROVAL_REQUESTED: () => 'needs approval',
}

function activity(lane, event) {
  const outcome = { TOOL_COMPLETED: 'done', TOOL_REQUESTED: 'requested', APPROVAL_REQUESTED: 'blocked', TOOL_REJECTED: event.by === 'kitchen' ? 'refused' : 'blocked' }[event.type]
  if (outcome && event.station) lane.active = { station: event.station, tool: event.tool, args: event.args, outcome, note: NOTE[event.type]?.(event) }
  else if (['TURN_STARTED', 'TURN_COMPLETED', 'RUNTIME_STATE_SAVED', 'EXPERIMENT_COMPLETED'].includes(event.type)) lane.active = null
}

const player = new Player({
  onEvent(event) {
    apply(page.story, event)
    for (const arm of ARMS) {
      if (!isShared(event) && event.arm !== arm) continue
      activity(page.story.lanes[arm], event)
      stage.show(arm, page.story.lanes[arm])
      stage.play(arm, event)
    }
    if (event.type === 'EXPERIMENT_COMPLETED') ended()
    page.dirty = true
  },
  onSeek(events) {
    page.story = blank()
    for (const event of events) apply(page.story, event)
    stage.clear()
    for (const arm of ARMS) stage.show(arm, page.story.lanes[arm])
    page.dirty = true
  },
})

function begin(source, id, scenario, versions) {
  page.stream?.close()
  Object.assign(page, { source, id, scenario, versions, story: blank(), selection: null, stream: null })
  player.load([])
  stage.clear()
  stage.resetView()
  for (const arm of ARMS) stage.show(arm, page.story.lanes[arm])
  page.dirty = true
}

/* ------------------------------------------------------------- live runs */

function listen(id) {
  const stream = new EventSource(`/api/experiments/${id}/events`)
  page.stream = stream
  stream.onmessage = ({ data }) => {
    const event = JSON.parse(data)
    player.push(event)
    if (event.type === 'EXPERIMENT_COMPLETED') stream.close()
    page.dirty = true
  }
  stream.addEventListener('failure', ({ data }) => {
    stream.close()
    page.source = 'failed'
    page.dirty = true
    problem(JSON.parse(data))
  })
  stream.onerror = () => {
    if (stream.readyState === EventSource.CLOSED && page.source === 'live' && !player.events.some((e) => e.type === 'EXPERIMENT_COMPLETED')) problem(Object.assign(new Error('The event stream was closed.'), { kind: 'offline' }))
  }
}

async function ended() {
  if (page.source === 'live') page.source = 'writing'
  const { id } = page
  for (let tries = 0; tries < 20; tries++) {
    page.runs = await call('/api/evidence').catch(() => page.runs)
    if (page.runs.some((r) => r.id === id)) break
    await new Promise((resolve) => setTimeout(resolve, 500)) // the bundle is written right after the last event
  }
  if (page.source === 'writing' && page.id === id) page.source = 'finished'
  page.dirty = true
}

const chosen = () => Object.fromEntries(new FormData($('#setup')))
const scenarioOf = (id) => page.lab.scenarios.find((s) => s.id === id)

const run = guarded(async () => {
  const wanted = chosen()
  const { id } = await call('/api/experiments', { ...wanted, operator_approvals: true })
  begin('live', id, scenarioOf(wanted.scenario), wanted)
  listen(id)
})

const stop = guarded(() => call(`/api/experiments/${page.id}/stop`, {}))

const replay = guarded(async (id) => {
  const { manifest, scenario, events } = await call(`/api/evidence/${id}`)
  begin('replay', id, scenario, manifest)
  for (const name of ['scenario', 'original', 'candidate']) $(`#${name}`).value = manifest[name]
  player.load(events)
})

function reset() {
  problem(null)
  const wanted = chosen()
  begin(null, null, scenarioOf(wanted.scenario), wanted)
}

/* -------------------------------------------------------------- controls */

function fill(select, options, selected) {
  select.replaceChildren(...options.map(([value, text, disabled]) => Object.assign(new Option(text, value, false, value === selected), { disabled: Boolean(disabled) })))
}

function controls() {
  const { lab } = page
  fill($('#scenario'), lab.scenarios.map((s) => [s.id, s.title]), lab.scenarios[0].id)
  const versions = [...new Set([...lab.versions.installed, lab.versions.original, lab.versions.candidate])]
  const offered = versions.map((v) => [v, lab.versions.installed.includes(v) ? v : `${v} (not installed)`, !lab.versions.installed.includes(v)])
  fill($('#original'), offered, lab.versions.original)
  fill($('#candidate'), offered, lab.versions.candidate)
  const names = { ollama: 'Ollama, local', openai: 'OpenAI', openrouter: 'OpenRouter', cortensor: 'Cortensor router', scripted: 'Scripted policy, no model' }
  fill($('#provider'), lab.providers.map((p) => [p.name, `${names[p.name] ?? p.name}${p.problem ? ' (not ready)' : ''}`]), lab.default_provider)
}

$('#setup').addEventListener('submit', (e) => {
  e.preventDefault()
  if (page.source === 'live') stop()
  else run()
})
$('#setup').addEventListener('change', () => {
  if (page.source !== 'live') reset()
  const provider = page.lab.providers.find((p) => p.name === $('#provider').value)
  problem(provider?.problem ?? null)
})
$('#reset').addEventListener('click', reset)
$('#problem button').addEventListener('click', () => problem(null))
$('#speed').addEventListener('change', (e) => (player.speed = Number(e.target.value)))
$('#pause').addEventListener('click', () => {
  if (player.finished && page.source !== 'live') player.seek(0)
  player.paused = !player.paused
  page.dirty = true
})
$('#position').addEventListener('input', (e) => player.seek(Number(e.target.value)))

function select(selection) {
  page.selection = page.story.experiment ? selection : null
  page.dirty = true
}

$('#panel').addEventListener('click', (e) => {
  const button = e.target.closest('button')
  if (button?.dataset.replay) replay(button.dataset.replay)
  if (button?.dataset.action === 'overview') select(null)
})
$('#panel').addEventListener('toggle', (e) => {
  const id = e.target.dataset.check
  if (id) page.openChecks[e.target.open ? 'add' : 'delete'](id)
}, true)
$('#rail').addEventListener('click', (e) => {
  const button = e.target.closest('[data-seq]')
  if (!button) return
  const op = button.dataset.arm && page.story.lanes[button.dataset.arm].ops.find((o) => o.seq === Number(button.dataset.seq))
  if (op) select({ arm: button.dataset.arm, station: op.station, op })
  else select(null)
})
$('#approval').addEventListener('click', guarded(async (e) => {
  const answer = e.target.closest('[data-decide]')?.dataset.decide
  if (!answer) return
  const { turn, tool, args } = $('#approval').asked
  for (const button of $('#approval').querySelectorAll('button')) button.disabled = true
  $('#approval').drawn = null
  await call(`/api/experiments/${page.id}/approvals`, { turn, tool, batch_id: args.batch_id ?? null, allow: answer === 'allow' })
}))

/* --------------------------------------------------------------- drawing */

function refresh() {
  const { story, lab, scenario, versions, source } = page
  for (const arm of ARMS) drawArm($(`.arm[data-arm="${arm}"]`), story, arm, lab, versions)
  drawBanner($('#banner'), story)
  drawTags($('#tags'), story, source)
  drawRail($('#rail'), story, scenario, versions, page.selection?.op?.seq)
  drawPanel($('#panel'), { story, scenario, selection: page.selection, lab, versions, open: page.openChecks, runs: page.runs.filter((r) => r.source === 'recorded').sort((a, b) => (b.mode === 'live') - (a.mode === 'live')).concat(page.runs.filter((r) => r.source === 'local').slice(0, 8)) })
  drawApproval($('#approval'), story, lab, source === 'live')
  const running = source === 'live'
  $('#go').textContent = running ? 'Stop' : 'Run experiment'
  $('#go').classList.toggle('danger', running)
  for (const field of $('#setup').querySelectorAll('select')) field.disabled = running
  $('#reset').disabled = running || !story.experiment
  const ready = (source === 'finished' || source === 'replay') && page.id
  $('#export').toggleAttribute('aria-disabled', !ready)
  if (ready) $('#export').href = `/api/evidence/${page.id}/download`
  else $('#export').removeAttribute('href')
  const total = player.events.at(-1)?.seq ?? 0
  $('#playback').hidden = !total
  $('#position').max = total
  $('#position').value = story.last
  $('#pause').textContent = player.finished && source !== 'live' ? 'Play again' : player.paused ? 'Play' : 'Pause'
  $('#count').textContent = `Event ${story.last} of ${total}${running ? ' so far' : ''}`
  followRail($('#rail'), story)
}

let before = performance.now()
function frame(now) {
  const dt = Math.min(0.1, (now - before) / 1000)
  before = now
  player.tick(dt)
  stage.update(dt, player.paused ? 0 : player.speed)
  if (page.dirty) {
    page.dirty = false
    refresh()
  }
  for (const arm of ARMS) {
    const lane = page.story.lanes[arm]
    drawCallout($(`.callout[data-arm="${arm}"]`), lane, lane.active && STATIONS[lane.active.station] && stage.locate(arm, lane.active.station))
  }
  requestAnimationFrame(frame)
}

/** Without one, browsers refuse WebGL or draw it in software, at less than a frame per second. */
function hasGraphicsCard() {
  const gl = document.createElement('canvas').getContext('webgl2', { failIfMajorPerformanceCaveat: true })
  const info = gl?.getExtension('WEBGL_debug_renderer_info')
  return Boolean(gl) && !/swiftshader|llvmpipe|softpipe|basic render/i.test(info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : '')
}

async function createStage() {
  const canvas = $('#stage canvas')
  const options = { onPick: (found) => select(found) }
  const wanted = new URLSearchParams(location.search).get('view') !== 'flat'
  const supported = wanted && hasGraphicsCard()
  const { Stage } = supported ? await import('./stage.js') : {}
  if (Stage) {
    try {
      return new Stage(canvas, options)
    } catch (error) {
      console.warn('3D view not available:', error.message)
    }
  }
  const { FlatStage } = await import('./flat.js')
  document.body.classList.add('is-flat')
  return new FlatStage($('#stage canvas'), options)
}

async function start() {
  try {
    ;[page.lab, page.runs] = await Promise.all([call('/api/lab'), call('/api/evidence')])
  } catch (error) {
    problem(error)
    return
  }
  await document.fonts.load('800 20px "Schibsted Grotesk"')
  stage = await createStage()
  controls()
  reset()
  const current = page.lab.current
  const wanted = new URLSearchParams(location.search).get('replay')
  if (current?.status === 'running') {
    begin('live', current.id, scenarioOf(current.scenario), current)
    listen(current.id)
  } else if (wanted) await replay(wanted)
  document.body.classList.add('is-ready')
  requestAnimationFrame(frame)
}

// For tests/test_browser.py and for debugging.
globalThis.theseus = { page, player, get stage() { return stage } }
start()
