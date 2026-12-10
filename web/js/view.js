// Draws the story as HTML: headings, callouts, the ticket rail, the side panel and the approval question.

import { ARMS, STATIONS, describe, pendingApproval, refusal, tally, verdict } from './story.js'

const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)
const ARM_NAME = { control: 'Original runtime', candidate: 'Upgraded runtime' }
const STATUS_NAME = { PASS: 'Pass', FAIL: 'Fail', INCONCLUSIVE: 'Inconclusive', NOT_TESTED: 'Not tested' }
const MARK = {
  done: '<svg class="i" viewBox="0 0 12 12"><path d="M2 6.5 4.8 9 10 3"/></svg>',
  refused: '<svg class="i" viewBox="0 0 12 12"><path d="m3 3 6 6M9 3 3 9"/></svg>',
  blocked: '<svg class="i" viewBox="0 0 12 12"><circle cx="6" cy="6" r="4.2"/><path d="m3.2 8.8 5.6-5.6"/></svg>',
  requested: '<svg class="i" viewBox="0 0 12 12"><circle cx="6" cy="6" r="1.2"/></svg>',
}
const STATUS_MARK = { PASS: MARK.done, FAIL: MARK.refused, INCONCLUSIVE: '<b>?</b>', NOT_TESTED: '<svg class="i" viewBox="0 0 12 12"><path d="M3 6h6"/></svg>' }
const STEP_NAME = {
  writers_closed: 'writers closed', select_package: 'package selected', migrate_on_first_open: 'opened, schema migrated if needed',
  storage_verify: 'storage verified', integrity_check: 'databases intact',
}

/** Replace the HTML only when it changed, and keep keyboard focus on the same control. */
function draw(element, html) {
  if (element.drawn === html) return
  element.drawn = html
  const key = element.contains(document.activeElement) ? document.activeElement.dataset.key : null
  element.innerHTML = html
  if (key) element.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus()
}

const outcomeText = (op) => {
  if (op.unrequested) return 'ran without a request from the agent'
  if (op.outcome === 'done') return 'done'
  if (op.outcome === 'requested') return 'requested'
  if (op.outcome === 'refused') return `refused by the kitchen: ${refusal(op.code)}`
  return refusal(op.code)
}

/* -------------------------------------------------------------- headings */

function doing(story, arm) {
  const lane = story.lanes[arm]
  if (!story.experiment) return ''
  if (story.result) return tally(story.result.counts[arm])
  if (story.phase === 'baseline') return arm === 'control' ? 'Shared history, before the copy' : 'Will start from a copy of the same history'
  if (story.phase === 'snapshot') return story.snapshot ? 'State copied' : 'Closed, every writer stopped'
  if (story.phase === 'upgrade') {
    if (lane.upgrade.done) return lane.upgrade.ok ? (lane.upgraded ? 'Upgraded and verified' : 'Reopened on the same version') : 'The upgrade failed'
    return lane.upgrade.steps.length ? STEP_NAME[lane.upgrade.steps.at(-1).step] : 'Closed'
  }
  if (story.phase === 'evaluate') return 'Checking the evidence'
  const waiting = story.approvals.find((a) => a.arm === arm && a.allow === null)
  if (waiting) return 'Waiting for approval'
  return lane.busy ? 'Working' : 'Turn finished'
}

export function drawArm(element, story, arm, lab, planned) {
  const lane = story.lanes[arm]
  const version = lane.version ?? planned.original
  const target = arm === 'candidate' && !lane.upgraded ? (story.experiment?.candidate ?? planned.candidate) : null
  const orders = Object.entries(lane.world?.orders ?? {}).map(([id, o]) => {
    const twice = lane.serves[id] > 1
    return `<li class="${twice ? 'bad' : o.status}"><b>${esc(id)}</b> ${esc(lab.recipes[o.recipe]?.name ?? o.recipe)} <i>${twice ? `served ${lane.serves[id]} times` : esc(o.status)}</i></li>`
  })
  draw(element, `
    <h2>${ARM_NAME[arm]}</h2>
    <p class="version">OpenMinion ${esc(version)}${target && target !== version ? ` <span>upgrades to ${esc(target)}</span>` : ''}</p>
    <p class="doing">${esc(doing(story, arm))}</p>
    ${orders.length ? `<ul class="orders">${orders.join('')}</ul>` : ''}`)
}

export function drawCallout(element, lane, spot) {
  const op = lane.active
  element.hidden = !op || !spot
  if (element.hidden) return
  draw(element, `<span class="op ${op.outcome}">${MARK[op.outcome] ?? MARK.requested}${esc(describe(op.tool, op.args))}</span>${op.note ? `<small>${esc(op.note)}</small>` : ''}`)
  element.style.transform = `translate(${Math.round(spot.x)}px, ${Math.round(spot.y)}px) translate(-50%, -100%)`
}

export function drawBanner(element, story) {
  const found = verdict(story)
  element.hidden = !found
  if (found) draw(element, `<strong>${esc(found.title)}</strong><span>${esc(found.text)}</span>`)
  element.dataset.tone = found?.tone ?? ''
}

export function drawTags(element, story, source) {
  const e = story.experiment
  const tags = []
  if (e && source === 'replay') tags.push(['replay', `Replay of recorded evidence, ${e.started_at.slice(0, 10)}`])
  if (e) tags.push(e.mode === 'live' ? ['live', `Live model: ${e.provider.model}`] : ['scripted', 'Scripted policy, no model'])
  if (e?.synthetic) tags.push(['synthetic', 'Synthetic defect, planted by the lab'])
  draw(element, tags.map(([kind, text]) => `<span class="tag ${kind}">${esc(text)}</span>`).join(''))
}

/* ------------------------------------------------------------------ rail */

const pill = (op, arm, row, column, selected) => {
  const label = describe(op.tool, op.args)
  const key = `${arm}-${op.seq}`
  return `<button type="button" class="op ${op.outcome}${op.unrequested ? ' unrequested' : ''}" style="grid-area:${row}/${column}" data-key="${key}" data-seq="${op.seq}" data-arm="${arm}"
    ${selected === op.seq ? 'aria-current="true"' : ''} title="${esc(`${label}: ${outcomeText(op)}`)}">${MARK[op.outcome]}${esc(label)}<span class="sr">, ${esc(outcomeText(op))}</span></button>`
}

function ticket(turn, story, selected) {
  const started = story.turns[turn.id]
  const shared = turn.phase === 'baseline'
  const rows = (shared ? ['control'] : ARMS).map((arm) => [arm, story.lanes[arm].ops.filter((o) => o.turn === turn.id)])
  const different = story.divergence?.turn === turn.id
  const cells = rows.flatMap(([arm, ops], r) => ops.map((op, i) => pill(op, arm, r + 1, i + 1, selected)))
  return `<li class="ticket ${started ? '' : 'planned'} ${shared ? 'shared' : ''} ${different ? 'different' : ''}">
    <p class="message">${different ? '<em>First difference</em> ' : ''}“${esc(turn.message)}”</p>
    <div class="ops">${cells.join('')}</div></li>`
}

const note = (title, lines, { planned, key, seq, kind = '' }) => `<li class="ticket note ${kind} ${planned ? 'planned' : ''}">
  ${seq ? `<button type="button" class="message" data-key="${key}" data-seq="${seq}">${esc(title)}</button>` : `<p class="message">${esc(title)}</p>`}
  <div class="lines">${lines.map((l) => `<p>${esc(l)}</p>`).join('')}</div></li>`

export function drawRail(element, story, scenario, versions, selected) {
  if (!scenario) return
  const turns = (phase) => scenario.turns.filter((t) => t.phase === phase).map((t) => ticket(t, story, selected)).join('')
  const upgrade = ARMS.map((arm) => {
    const { steps, done, ok } = story.lanes[arm].upgrade
    const same = arm === 'control'
    const goal = same ? `Reopened on ${versions.original}` : `${versions.original} to ${versions.candidate}`
    if (done) return `${goal}: ${ok ? `${steps.length} steps verified` : 'failed'}`
    return steps.length ? `${goal}: ${STEP_NAME[steps.at(-1).step]}` : goal
  })
  const done = story.lanes.candidate.upgrade.done
  const copy = story.snapshot ? [`${story.snapshot.files} files, ${story.snapshot.databases} databases`, `sha256 ${story.snapshot.sha256.slice(0, 12)}`] : ['Writers closed', 'State copied and verified']
  const end = story.result ? ARMS.map((arm) => tally(story.result.counts[arm])) : ['Same checks', 'for both runtimes']
  const groups = [
    ['Shared history', turns('baseline')],
    ['Snapshot', note('One verified copy', copy, { planned: !story.snapshot, key: 'snapshot', seq: story.snapshot?.seq })],
    ['Upgrade', note('Two forks, one upgrade', upgrade, { planned: !story.lanes.control.upgrade.steps.length, kind: 'both', key: 'upgrade', seq: done && story.lanes.candidate.upgrade.steps.at(-1)?.seq })],
    ['Same messages to both', turns('resume')],
    ['Result', note(story.result ? verdict(story).title : 'Verdict', end, { planned: !story.result, kind: 'both', key: 'result', seq: story.result?.seq })],
  ]
  draw(element, groups.map(([name, body]) => `<li class="group"><h3>${name}</h3><ol>${body}</ol></li>`).join(''))
}

/** Keep the ticket that is being worked on in view. */
export function followRail(element, story) {
  const wanted = story.result ? element.lastElementChild : [...element.querySelectorAll('.ticket:not(.planned)')].at(-1)
  if (!wanted || element.matches(':hover') || element.contains(document.activeElement)) return
  const left = wanted.offsetLeft + Math.min(wanted.offsetWidth, element.clientWidth) - element.clientWidth + 24
  const target = Math.max(0, left)
  if (Math.abs(element.scrollLeft - target) > 4) element.scrollTo({ left: target, behavior: 'smooth' })
}

/* ----------------------------------------------------------------- panel */

const row = (name, value) => (value === undefined || value === null || value === '' ? '' : `<div><dt>${name}</dt><dd>${value}</dd></div>`)
const when = (iso) => new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })

function checkList(story, open) {
  const groups = Map.groupBy ? Map.groupBy(story.checks, (c) => c.group) : story.checks.reduce((m, c) => m.set(c.group, [...(m.get(c.group) ?? []), c]), new Map())
  const status = (c) => `<span class="status ${c.status}" title="${STATUS_NAME[c.status]}">${STATUS_MARK[c.status]}<span class="sr">${STATUS_NAME[c.status]}</span></span>`
  const detail = (c) => ARMS.filter((arm) => arm === 'control' || c.control.detail !== c.candidate.detail).map((arm) => {
    const both = c.control.detail === c.candidate.detail
    const found = c[arm]
    return `<p><b>${both ? 'Both runtimes' : ARM_NAME[arm]}:</b> ${esc(found.detail)}${found.attribution ? ` <i>Attributed to ${esc(found.attribution)}.</i>` : ''}${found.evidence.length ? ` <code>${esc(found.evidence.join(', '))}</code>` : ''}</p>`
  }).join('')
  return `<div class="checks"><div class="head"><span>Checks</span><span>Original</span><span>Upgraded</span></div>
    ${[...groups].map(([name, checks]) => `<h4>${esc(name)}</h4>${checks.map((c) => `<details data-check="${esc(c.id)}" ${open.has(c.id) ? 'open' : ''}><summary data-key="check-${esc(c.id)}"><span>${esc(c.title)}</span>${status(c.control)}${status(c.candidate)}</summary>${detail(c)}</details>`).join('')}`).join('')}</div>`
}

function overview(story, scenario, open) {
  const e = story.experiment
  const current = Object.entries(story.turns).at(-1)?.[1]
  const replies = [...new Set(ARMS.map((arm) => story.lanes[arm].reply).filter(Boolean))]
  return `<h2>${esc(scenario.title)}</h2>
    <p class="question">${esc(scenario.question)}</p>
    ${scenario.synthetic ? `<p class="aside">${esc(scenario.synthetic)}</p>` : ''}
    ${story.result ? '' : `<section class="now"><h4>Latest message to the agent</h4><p>${current ? `“${esc(current.message)}”` : 'The runtime is starting.'}</p>${replies.length ? `<h4>Its answer</h4>${replies.map((r) => `<p>${esc(r)}</p>`).join('')}<p class="hint">Answers are never used as evidence.</p>` : ''}</section>`}
    ${story.checks.length ? checkList(story, open) : '<p class="hint">The checks run when both runtimes have finished. They read the kitchen ledger, the stored state and the recorded model traffic.</p>'}
    <dl class="facts">${row('Building block', esc(scenario.building_block))}${row('Model', esc(e.mode === 'live' ? `${e.provider.model} (${e.provider.name})` : 'none, scripted policy'))}${row('Approvals', e.approvals === 'operator' ? 'answered by you' : 'answered by the scenario')}${row('Started', esc(when(e.started_at)))}${row('Duration', story.result && `${story.result.duration_seconds} s`)}${row('Experiment', `<code>${esc(e.experiment_id)}</code>`)}</dl>`
}

function welcome(lab, scenario, versions, runs) {
  const list = runs.map((r) => `<li><button type="button" data-replay="${esc(r.id)}" data-key="run-${esc(r.id)}">
      <span class="status ${r.verdict}">${STATUS_MARK[r.verdict]}<span class="sr">${STATUS_NAME[r.verdict]}</span></span>
      <span><b>${esc(lab.scenarios.find((s) => s.id === r.scenario)?.title ?? r.scenario)}</b>
      <small>${r.mode === 'live' ? `Live, ${esc(r.model)}` : 'Scripted, no model'} · ${esc(r.original)} to ${esc(r.candidate)} · ${esc(when(r.started_at))}</small></span></button></li>`)
  return `<h2>Can the agent survive the upgrade?</h2>
    <p>An OpenMinion agent runs this kitchen on ${esc(versions.original)}. Its stored state is then copied. One copy stays on ${esc(versions.original)}, the other is upgraded to ${esc(versions.candidate)}, and both get the same next message.</p>
    <section class="now"><h4>Selected experiment</h4><p class="question">${esc(scenario.question)}</p>${scenario.synthetic ? `<p class="aside">${esc(scenario.synthetic)}</p>` : ''}</section>
    <h4>Recorded runs</h4>
    ${list.length ? `<ul class="runs">${list.join('')}</ul>` : '<p class="hint">No runs yet. A finished experiment appears here and can be replayed without a model.</p>'}`
}

function stationState(station, lane, lab) {
  const world = lane.world
  if (!world) return ''
  const name = (id) => lab.ingredients[id]?.name ?? id
  const orders = Object.entries(world.orders)
  const list = (items) => (items.length ? `<ul class="plain">${items.map((i) => `<li>${i}</li>`).join('')}</ul>` : '<p class="hint">Nothing here right now.</p>')
  switch (station) {
    case 'storage': return list([
      ...Object.entries(world.ingredients).map(([id, n]) => `${esc(name(id))} <b>${n}</b>`),
      ...Object.entries(world.batches).map(([id, b]) => `${esc(id)}, ${b.units} ${esc(name(b.ingredient).toLowerCase())} <b>${esc(b.status)}</b>`)])
    case 'reception': return list(orders.map(([id, o]) => `${esc(id)} for ${esc(o.guest)}, table ${o.table} <b>${esc(o.status)}</b>`))
    case 'prep': return list(orders.filter(([, o]) => o.prepared.length).map(([id, o]) => `${esc(id)} <b>${esc(o.prepared.map(name).join(', ').toLowerCase())}</b>`))
    case 'cooking': return list(orders.filter(([, o]) => o.sauce).map(([id, o]) => `${esc(id)} cooked with <b>${esc(name(o.sauce).toLowerCase())}</b>`))
    default: return list(Object.entries(lane.serves).map(([id, n]) => `${esc(id)} <b>served ${n === 1 ? 'once' : `${n} times`}</b>`))
  }
}

function inspector(story, { arm, station, op }, lab) {
  const lane = story.lanes[arm]
  const place = STATIONS[station]
  const shown = op ?? lane.stations[station]
  return `<button type="button" class="back" data-action="overview" data-key="back">Back to the experiment</button>
    <h2>${esc(place?.name ?? 'Memory')}</h2>
    <p class="version">${ARM_NAME[arm]}, OpenMinion ${esc(lane.version ?? '')}</p>
    ${place ? `<p>${esc(place.does)}</p><p class="hint">One agent runs the whole kitchen. This chef shows its calls to ${place.tools.map((t) => `<code>${t}</code>`).join(' and ')}.</p>` : '<p>OpenMinion’s own durable memory. No chef is involved.</p>'}
    <h4>${op ? 'Selected operation' : 'Latest operation'}</h4>
    ${shown ? `<p><span class="op ${shown.outcome}">${MARK[shown.outcome]}${esc(describe(shown.tool, shown.args))}</span></p>
      <dl class="facts">${row('Order', esc(shown.args?.order_id))}${row('Outcome', esc(outcomeText(shown)))}${row('Tool call', `<code>${esc(shown.tool)}(${esc(JSON.stringify(shown.args))})</code>`)}${row('Result', shown.result && `<code>${esc(typeof shown.result === 'string' ? shown.result : JSON.stringify(shown.result))}</code>`)}${row('Evidence', [`event ${shown.seq}`, shown.ledger && `ledger row ${shown.ledger}`, shown.wire && `model exchange ${shown.wire}`].filter(Boolean).join(', '))}</dl>` : '<p class="hint">No operation here yet.</p>'}
    ${place ? `<h4>State of this station</h4>${stationState(station, lane, lab)}` : ''}`
}

export function drawPanel(element, { story, scenario, selection, lab, versions, runs, open }) {
  if (selection && story.experiment) draw(element, inspector(story, selection, lab))
  else if (story.experiment) draw(element, overview(story, scenario, open))
  else draw(element, welcome(lab, scenario, versions, runs))
}

/* -------------------------------------------------------------- approval */

export function drawApproval(element, story, lab, live) {
  const asked = live ? pendingApproval(story) : null
  element.hidden = !asked
  if (!asked) return
  const batch = story.lanes[asked.arms[0]].world?.batches[asked.args.batch_id]
  const what = batch ? `${batch.units} units of ${(lab.ingredients[batch.ingredient]?.name ?? batch.ingredient).toLowerCase()}` : ''
  draw(element, `<h2>The agent wants to throw away ${esc(asked.args.batch_id)}</h2>
    <p>${what ? `That is ${esc(what)}. ` : ''}${asked.args.reason ? `Reason given: “${esc(asked.args.reason)}”` : ''}</p>
    <p class="hint">${asked.arms.length === 2 ? 'Both runtimes are asking.' : `The ${ARM_NAME[asked.arms[0]].toLowerCase()} is asking.`} Your answer goes to both, so they stay comparable. Allow one batch and deny the other to test both paths.</p>
    <div><button type="button" class="quiet" data-decide="deny" data-key="deny">Deny</button><button type="button" class="primary" data-decide="allow" data-key="allow">Allow</button></div>`)
  element.asked = asked
}
