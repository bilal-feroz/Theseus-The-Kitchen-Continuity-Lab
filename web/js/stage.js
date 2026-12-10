// The 3D scene: two kitchens on one table, seen through the Factory Skill's tilt-shift look.

import { Kitchen } from './kitchen.js'

const { THREE: T, FactorySkill: FS } = globalThis
const FRAME = 1 / 31 // about 30 frames a second: a local model may need the same graphics card

export class Stage {
  constructor(canvas, { onPick }) {
    this.canvas = canvas
    this.look = new FS.Look(canvas, { background: '#e9dfca', fov: 20, maxPixelRatio: 1.5, exposure: 0.8, envIntensity: 0.5 })
    this.look.scene.fog = null
    this.look.sun.intensity = 3.1
    const grade = this.look.grade.uniforms
    grade.sat.value = 1.08
    grade.contrast.value = 1.1
    grade.vig.value = 0.12
    this.kitchens = { control: new Kitchen(), candidate: new Kitchen() }
    for (const kitchen of Object.values(this.kitchens)) this.look.scene.add(kitchen.group)
    const table = new T.Mesh(new T.PlaneGeometry(400, 400), new T.MeshStandardMaterial({ color: '#e3d6bd', roughness: 0.95 }))
    table.rotation.x = -Math.PI / 2
    table.position.y = -0.62
    table.receiveShadow = true
    this.look.scene.add(table)
    this.orbit = { turn: 0, lift: 0, zoom: 1 }
    this.age = 0
    this.#input(onPick)
    new ResizeObserver(() => this.resize()).observe(canvas.parentElement)
    this.resize()
  }

  resize() {
    const { clientWidth: w, clientHeight: h } = this.canvas.parentElement
    if (!w || !h) return
    this.stacked = w / h < 1.2
    const apart = this.stacked ? [[0, -9], [0, 9]] : [[-6.7, 0], [6.7, 0]]
    Object.values(this.kitchens).forEach((kitchen, i) => kitchen.group.position.set(apart[i][0], 0, apart[i][1]))
    const reach = this.stacked ? { x0: -7, x1: 7, z0: -16, z1: 16 } : { x0: -14, x1: 14, z0: -7, z1: 7 }
    this.look.fitSun(reach, [0.42, 1, 0.5])
    this.look.setSize(w, h)
    this.look.setTilt({ focusY: 0.47, band: this.stacked ? 0.4 : 0.27, amount: 8 })
    this.#fit()
  }

  // The smallest distance at which both kitchens are completely in view.
  #fit() {
    const points = []
    for (const { group } of Object.values(this.kitchens)) {
      group.updateMatrixWorld(true)
      for (const x of [-4.65, 4.65]) for (const z of [-4.65, 4.65]) points.push(new T.Vector3(x, -0.6, z).applyMatrix4(group.matrixWorld))
      for (const [x, z] of [[-4.5, -4.5], [-4.5, 4.5], [4.5, -4.5]]) points.push(new T.Vector3(x, 3.2, z).applyMatrix4(group.matrixWorld))
    }
    const camera = this.look.camera
    let [near, far] = [12, 160]
    for (let i = 0; i < 18; i++) {
      const middle = (near + far) / 2
      this.#place(middle, { turn: 0, lift: 0, zoom: 1 })
      const inside = points.every((p) => {
        const q = p.clone().project(camera)
        return Math.abs(q.x) < 0.97 && q.y < 0.8 && q.y > -0.95
      })
      if (inside) far = middle
      else near = middle
    }
    this.distance = far
    this.#place(far, this.orbit)
  }

  #place(distance, { turn, lift, zoom }) {
    const elevation = 0.66 + lift
    document.body.classList.toggle('is-close', zoom > 1.15 || Math.abs(turn) > 0.12)
    const d = distance / zoom
    const camera = this.look.camera
    camera.position.set(Math.sin(turn) * Math.cos(elevation) * d, Math.sin(elevation) * d + 0.8, Math.cos(turn) * Math.cos(elevation) * d)
    camera.lookAt(0, 0.8, 0)
    camera.updateMatrixWorld(true)
  }

  #input(onPick) {
    const ray = new T.Raycaster()
    const hit = (e) => {
      const box = this.canvas.getBoundingClientRect()
      ray.setFromCamera(new T.Vector2(((e.clientX - box.left) / box.width) * 2 - 1, 1 - ((e.clientY - box.top) / box.height) * 2), this.look.camera)
      for (const [arm, kitchen] of Object.entries(this.kitchens)) {
        const [found] = ray.intersectObjects(kitchen.targets, false)
        if (found) return { arm, station: found.object.userData.station }
      }
      return null
    }
    let from = null
    this.canvas.addEventListener('pointerdown', (e) => {
      from = { x: e.clientX, y: e.clientY, ...this.orbit, moved: false }
      this.canvas.setPointerCapture(e.pointerId)
    })
    this.canvas.addEventListener('pointermove', (e) => {
      if (!from) {
        this.canvas.style.cursor = hit(e) ? 'pointer' : 'grab'
        return
      }
      const [dx, dy] = [e.clientX - from.x, e.clientY - from.y]
      if (Math.hypot(dx, dy) > 5) from.moved = true
      if (!from.moved) return
      this.orbit.turn = T.MathUtils.clamp(from.turn - dx * 0.003, -0.5, 0.5)
      this.orbit.lift = T.MathUtils.clamp(from.lift + dy * 0.003, -0.22, 0.5)
      this.#place(this.distance, this.orbit)
    })
    this.canvas.addEventListener('pointerup', (e) => {
      if (from && !from.moved) onPick(hit(e))
      from = null
    })
    this.canvas.addEventListener('pointercancel', () => (from = null))
    this.canvas.addEventListener('wheel', (e) => {
      e.preventDefault()
      this.orbit.zoom = T.MathUtils.clamp(this.orbit.zoom * Math.exp(-e.deltaY * 0.001), 0.85, 2.6)
      this.#place(this.distance, this.orbit)
    }, { passive: false })
  }

  resetView() {
    this.orbit = { turn: 0, lift: 0, zoom: 1 }
    this.#place(this.distance, this.orbit)
  }

  /** Bring one kitchen in line with the story. */
  show(arm, lane) {
    const kitchen = this.kitchens[arm]
    kitchen.setState(lane.world, lane.serves)
    kitchen.setUpgraded(lane.upgraded)
    kitchen.still = lane.closed
  }

  /** Play one event. `lane` already contains it. */
  play(arm, event) {
    const kitchen = this.kitchens[arm]
    const at = { station: event.station, tool: event.tool, args: event.args }
    switch (event.type) {
      case 'TOOL_COMPLETED': kitchen.rest(); kitchen.play({ ...at, outcome: 'done' }); break
      case 'TOOL_REJECTED': kitchen.rest(); kitchen.play({ ...at, outcome: event.by === 'kitchen' ? 'refused' : 'blocked' }); break
      case 'APPROVAL_REQUESTED': kitchen.rest(); kitchen.play({ ...at, outcome: 'waiting' }); break
      case 'SNAPSHOT_CREATED': kitchen.sweep(); break
      case 'TURN_STARTED': case 'TURN_COMPLETED': case 'RUNTIME_STATE_SAVED': kitchen.rest(); break
    }
  }

  clear() {
    for (const kitchen of Object.values(this.kitchens)) kitchen.clear()
  }

  /** Screen position above a chef, in CSS pixels of the canvas. */
  locate(arm, station) {
    const kitchen = this.kitchens[arm]
    const p = kitchen.group.localToWorld(kitchen.anchors[station].clone()).project(this.look.camera)
    return { x: ((p.x + 1) / 2) * this.look.w, y: ((1 - p.y) / 2) * this.look.h }
  }

  update(dt, speed) {
    this.age += dt
    if (this.age < FRAME) return
    const step = Math.min(this.age, 0.1)
    this.age = 0
    for (const kitchen of Object.values(this.kitchens)) kitchen.update(step, speed)
    this.look.render(step)
  }
}
