// Sets the pace at which recorded events appear. It never changes, drops or invents one.
// Live runs and replays use the same player: only the source of the events differs.

import { ARMS, isShared } from './story.js'

// How long an event stays on stage at normal speed, in seconds. Waiting for a model is not replayed.
const HOLD = {
  EXPERIMENT_STARTED: 0.5, ORDER_RECEIVED: 0.5, TURN_STARTED: 1.2, TURN_COMPLETED: 0.5, TOOL_REQUESTED: 0.15,
  TOOL_COMPLETED: 1.0, TOOL_REJECTED: 1.3, WORLD_STATE_CHANGED: 0.45, APPROVAL_REQUESTED: 1.0, APPROVAL_RESOLVED: 0.9,
  RUNTIME_STATE_SAVED: 1.0, SNAPSHOT_CREATED: 1.8, ENVIRONMENT_FORKED: 0.5, UPGRADE_STARTED: 0.4, UPGRADE_STEP: 0.4,
  UPGRADE_COMPLETED: 0.9, DIVERGENCE_DETECTED: 1.0, INVARIANT_EVALUATED: 0.05, EXPERIMENT_COMPLETED: 0,
}

export class Player {
  /** `onEvent(event)` is called once per event, `onSeek(events)` with every event up to the chosen one. */
  constructor({ onEvent, onSeek }) {
    this.onEvent = onEvent
    this.onSeek = onSeek
    this.speed = 1
    this.load([])
  }

  load(events) {
    this.events = []
    this.lanes = Object.fromEntries(ARMS.map((arm) => [arm, { queue: [], at: 0, hold: 0 }]))
    this.paused = false
    for (const event of events) this.push(event)
  }

  push(event) {
    if (this.events.length && event.seq <= this.events.at(-1).seq) return // a reconnect repeats nothing
    this.events.push(event)
    for (const arm of ARMS) if (isShared(event) || event.arm === arm) this.lanes[arm].queue.push(event)
  }

  get finished() {
    return ARMS.every((arm) => this.lanes[arm].at >= this.lanes[arm].queue.length)
  }

  /** The two runtimes play side by side. An event that concerns both waits until both have arrived at it. */
  tick(dt) {
    if (this.paused) return
    for (const arm of ARMS) this.lanes[arm].hold = Math.max(0, this.lanes[arm].hold - dt * this.speed)
    for (let moved = true; moved; ) {
      moved = false
      for (const arm of ARMS) {
        const lane = this.lanes[arm]
        const event = lane.queue[lane.at]
        if (!event || lane.hold > 0) continue
        if (isShared(event)) {
          if (!ARMS.every((a) => this.lanes[a].hold === 0 && this.lanes[a].queue[this.lanes[a].at] === event)) continue
          for (const a of ARMS) this.#advance(this.lanes[a], event)
        } else this.#advance(lane, event)
        this.onEvent(event)
        moved = true
      }
    }
  }

  #advance(lane, event) {
    lane.at += 1
    lane.hold = HOLD[event.type] ?? 0.3
  }

  /** Jump to the moment right after event `seq` and stay there. */
  seek(seq) {
    const shown = this.events.filter((e) => e.seq <= seq)
    for (const arm of ARMS) {
      const lane = this.lanes[arm]
      const next = lane.queue.findIndex((e) => e.seq > seq)
      lane.at = next < 0 ? lane.queue.length : next
      lane.hold = 0
    }
    this.paused = true
    this.onSeek(shown)
  }
}
