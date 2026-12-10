// The stage without WebGL: the same interface as Stage, drawn as two plain floor plans.

import { ARMS, STATIONS, describe, refusal } from './story.js'

export class FlatStage {
  constructor(canvas, { onPick }) {
    this.root = document.createElement('div')
    this.root.className = 'flat'
    this.root.innerHTML = ARMS.map((arm) => `<div class="plan" data-arm="${arm}">${Object.entries(STATIONS).map(([id, s]) => `<button type="button" data-station="${id}"><b>${s.name}</b><span></span></button>`).join('')}</div>`).join('')
    canvas.replaceWith(this.root)
    this.root.addEventListener('click', (e) => {
      const button = e.target.closest('[data-station]')
      onPick(button && { arm: button.parentElement.dataset.arm, station: button.dataset.station })
    })
  }

  #station(arm, station) {
    return this.root.querySelector(`[data-arm="${arm}"] [data-station="${station}"]`)
  }

  show(arm, lane) {
    this.root.querySelector(`[data-arm="${arm}"]`).classList.toggle('upgraded', lane.upgraded)
    for (const id of Object.keys(STATIONS)) {
      const op = lane.stations[id]
      const button = this.#station(arm, id)
      button.className = op?.outcome ?? ''
      button.lastElementChild.textContent = op ? `${describe(op.tool, op.args)}${op.outcome === 'done' ? '' : `: ${refusal(op.code)}`}` : 'Nothing yet'
    }
  }

  play(arm, event) {
    for (const id of Object.keys(STATIONS)) this.#station(arm, id).toggleAttribute('data-active', id === event.station)
  }

  clear() {
    for (const button of this.root.querySelectorAll('[data-active]')) button.removeAttribute('data-active')
  }

  locate() {
    return null
  }

  resetView() {}

  update() {}
}
