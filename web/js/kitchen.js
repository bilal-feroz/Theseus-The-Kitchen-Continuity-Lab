// One miniature kitchen. It shows a recorded kitchen state and plays recorded operations; it decides nothing.
// Geometry is original and built with the primitives of the Factory Skill kit (web/vendor/factory).

const { THREE: T, FactorySkill: FS } = globalThis

// The kit needs a seeded random source, which the skill keeps in its simulation module. The lab has no simulation.
FS.rng ??= (seed) => () => {
  seed = (seed + 0x6d2b79f5) | 0
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296
}
const K = FS.Kit

const COLORS = {
  teal: '#4f8a84', terracotta: '#c4714f', charcoal: '#2d3133', good: '#4f8f57', warn: '#d0902a', bad: '#b53a2d',
}

const PEOPLE = {
  reception: { scarf: '#2f6763', skin: '#f0cfae', hair: '#5b3a24' },
  storage: { scarf: '#7c8f3c', skin: '#a56e48', hair: '#2a1c14' },
  prep: { scarf: '#d0902a', skin: '#e7bd96', hair: '#b4602c' },
  cooking: { scarf: '#b9502f', skin: '#7d5236', hair: '#1d1512' },
  serving: { scarf: '#6b4a73', skin: '#f3d8bd', hair: '#8f8a83' },
}

const FOOD = {
  rice: '#f3ecdb', peppers: '#e0a526', noodles: '#ecd08a', mushrooms: '#cbb193',
  dough: '#e9d3a3', tomatoes: '#cf4430', peanut_sauce: '#9a6233', herb_oil: '#7c9440',
}
const DISH = { 'rice-bowl': ['#f3ecdb', '#e0a526'], 'noodle-bowl': ['#ecd08a', '#a98a68'], flatbread: ['#dcae6a', '#cf4430'] }
const MOOD = {
  list_orders: 'write', get_order: 'write', get_inventory: 'reach', discard_batch: 'carry',
  prepare_ingredient: 'chop', cook_dish: 'stir', serve_order: 'carry',
}
const RING = { done: COLORS.good, refused: COLORS.bad, blocked: COLORS.warn, waiting: COLORS.warn }
const CRATE = 16 // most items drawn in one crate

const matte = (color) => K.paint(color, 0.82)
const satin = (color) => K.paint(color, 0.5)
const steel = () => K.metal('#c3c7c6', 0.3)
const shade = (hex, amount) => `#${new T.Color(hex).offsetHSL(0, 0, amount).getHexString()}`

function canvasTexture(width, height, draw) {
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  draw(canvas.getContext('2d'), width, height)
  const texture = new T.CanvasTexture(canvas)
  texture.colorSpace = T.SRGBColorSpace
  texture.anisotropy = 8
  return texture
}

function tiles(columns, rows, size, gap, grout, pick) {
  const random = FS.rng(4)
  return canvasTexture(columns * size, rows * size, (c, w, h) => {
    c.fillStyle = grout
    c.fillRect(0, 0, w, h)
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < columns; x++) {
        c.fillStyle = pick(x, y, random)
        c.beginPath()
        c.roundRect(x * size + gap, y * size + gap, size - 2 * gap, size - 2 * gap, size * 0.06)
        c.fill()
      }
    }
  })
}

const shared = {}
function surfaces() {
  shared.floor ??= new T.MeshStandardMaterial({
    roughness: 0.62,
    map: tiles(12, 12, 64, 1.6, '#d9ceb8', (x, y, r) => shade((x + y) % 2 ? '#7fa8a0' : x % 4 === 0 && y % 4 === 0 ? '#e6dac2' : '#cf8c6c', (r() - 0.5) * 0.045)),
  })
  shared.wall ??= new T.MeshStandardMaterial({
    roughness: 0.4,
    map: tiles(20, 8, 48, 1.4, '#cfc4ac', (x, y, r) => shade(y === 2 ? '#6f9f98' : '#f3ebd8', (r() - 0.5) * 0.025)),
  })
  return shared
}

/* ------------------------------------------------------------------ chef */

function chef(parent, look) {
  const g = K.live(K.group(parent))
  const white = K.paint('#f8f4ea', 0.85)
  const skin = K.paint(look.skin, 0.7)
  const scarf = K.paint(look.scarf, 0.7)
  const dark = K.paint('#2b2b2e', 0.6)

  const legs = K.group(g)
  for (const side of [-1, 1]) {
    K.cyl(legs, 0.085, 0.26, matte('#59636a'), side * 0.11, 0.05, 0, { seg: 14 })
    K.box(legs, 0.17, 0.1, 0.27, dark, side * 0.11, 0, 0.04, { r: 0.045 })
  }
  K.freeze(legs)

  const body = K.group(g, 0, 0.28, 0)
  const jacket = K.mesh(body, new T.CapsuleGeometry(0.235, 0.24, 6, 20), white, 0, 0.29, 0)
  jacket.scale.set(1.06, 1, 0.9)
  K.box(body, 0.34, 0.36, 0.05, scarf, 0, 0.02, 0.19, { r: 0.02 })
  for (const side of [-1, 1]) for (const y of [0.42, 0.5]) K.sph(body, 0.018, dark, side * 0.06, y, 0.212)
  const knot = K.tor(body, 0.135, 0.05, scarf, 0, 0.6, 0.01, { rx: Math.PI / 2 })
  knot.scale.z = 0.8
  K.box(body, 0.07, 0.12, 0.04, scarf, 0.03, 0.46, 0.2, { r: 0.015, rz: 0.2 })
  K.freeze(body)

  const head = K.group(body, 0, 0.82, 0)
  K.sph(head, 0.215, skin, 0, 0, 0)
  const hair = K.mesh(head, new T.SphereGeometry(0.222, 20, 12, 0, Math.PI * 2, 0, Math.PI * 0.55), K.paint(look.hair, 0.9), 0, 0.005, -0.02, -0.35)
  hair.scale.set(1.02, 0.95, 1)
  for (const side of [-1, 1]) {
    K.sph(head, 0.026, dark, side * 0.078, 0.005, 0.198)
    K.sph(head, 0.04, K.paint(shade(look.skin, -0.03), 0.8), side * 0.215, -0.01, 0)
    K.sph(head, 0.036, K.paint('#e0917a', 0.9), side * 0.125, -0.065, 0.163)
  }
  K.sph(head, 0.036, skin, 0, -0.035, 0.214)
  K.cyl(head, 0.188, 0.15, white, 0, 0.12, 0, { seg: 28 })
  for (let i = 0; i < 7; i++) {
    const a = (i / 7) * Math.PI * 2
    K.sph(head, 0.135, white, Math.cos(a) * 0.15, 0.36, Math.sin(a) * 0.15)
  }
  K.sph(head, 0.19, white, 0, 0.42, 0)
  K.freeze(head)

  const arms = [-1, 1].map((side) => {
    const arm = K.group(body, side * 0.235, 0.5, 0)
    K.mesh(arm, new T.CapsuleGeometry(0.072, 0.2, 4, 12), white, 0, -0.15, 0)
    K.sph(arm, 0.07, skin, 0, -0.33, 0)
    K.freeze(arm)
    return arm
  })

  const self = { g, home: 0, work: 0, turn: 0, mood: 'idle', phase: 0 }
  self.pose = (t, dt, still) => {
    const working = self.mood !== 'idle'
    const delta = Math.atan2(Math.sin((working ? self.work : self.home) - self.turn), Math.cos((working ? self.work : self.home) - self.turn))
    self.turn += delta * Math.min(1, dt * 7)
    g.rotation.y = self.turn
    const set = (left, right, spread = 0.12) => {
      const k = Math.min(1, dt * 12)
      arms[0].rotation.x += (left - arms[0].rotation.x) * k
      arms[1].rotation.x += (right - arms[1].rotation.x) * k
      arms[0].rotation.z += (-spread - arms[0].rotation.z) * k
      arms[1].rotation.z += (spread - arms[1].rotation.z) * k
    }
    const beat = t * 9
    let bob = 0
    let look = 0
    if (self.mood === 'chop') set(-1.0, -1.25 + Math.abs(Math.sin(beat)) * 0.6)
    else if (self.mood === 'stir') set(-0.9, -1.2 + Math.sin(beat * 0.6) * 0.2, 0.12 + Math.cos(beat * 0.6) * 0.2)
    else if (self.mood === 'carry') set(-1.35, -1.35, -0.05)
    else if (self.mood === 'reach') set(-2.1 + Math.sin(beat * 0.5) * 0.2, -1.7)
    else if (self.mood === 'write') set(-1.1, -1.2 + Math.sin(beat * 1.4) * 0.08, -0.1)
    else if (self.mood === 'wait') set(-0.1, -2.85, 0.2)
    else if (self.mood === 'refused') {
      set(-0.35, -0.35, 0.65)
      look = Math.sin(beat * 1.3) * 0.32
    } else if (still) set(0, 0)
    else {
      set(Math.sin(t * 1.1 + self.phase) * 0.05, Math.sin(t * 1.3 + self.phase) * 0.05)
      bob = Math.sin(t * 1.8 + self.phase) * 0.006
      look = Math.sin(t * 0.45 + self.phase) * 0.22
    }
    if (working && self.mood !== 'wait' && self.mood !== 'refused') bob = Math.abs(Math.sin(beat * 0.5)) * 0.018
    body.position.y = 0.28 + bob
    head.rotation.y += (look - head.rotation.y) * Math.min(1, dt * 10)
  }
  return self
}

/* ------------------------------------------------------------- furniture */

function counter(parent, w, d, h, x, z, { front = '#d9dcd8', top = steel(), drawers = 2 } = {}) {
  const g = K.group(parent, x, 0, z)
  K.box(g, w, h - 0.14, d, satin(front), 0, 0.08, 0)
  K.box(g, w - 0.1, 0.1, d - 0.1, matte('#3c4144'), 0, 0, 0, { r: 0 })
  K.box(g, w + 0.06, 0.07, d + 0.06, top, 0, h - 0.07, 0, { r: 0.02 })
  // drawers on the two sides the camera can see
  const face = (length, depth, turned) => {
    const side = K.group(g)
    side.rotation.y = turned ? Math.PI / 2 : 0
    const n = Math.max(1, Math.round((drawers * length) / Math.max(w, d)))
    for (let i = 0; i < n; i++) {
      const step = length / n
      const at = -length / 2 + step * (i + 0.5)
      K.box(side, step - 0.08, h - 0.32, 0.02, satin(shade(front, 0.03)), at, 0.15, depth / 2 + 0.006, { r: 0.008 })
      K.box(side, step * 0.4, 0.025, 0.03, steel(), at, h - 0.27, depth / 2 + 0.03, { r: 0.01 })
    }
  }
  face(w, d, false)
  face(d, w, true)
  return g
}

function plant(parent, x, y, z, scale, seed) {
  const g = K.group(parent, x, y, z)
  const random = FS.rng(seed)
  K.cyl(g, 0.13 * scale, 0.2 * scale, matte(COLORS.terracotta), 0, 0, 0, { r2: 0.1 * scale, seg: 18 })
  for (let i = 0; i < 18; i++) {
    const a = random() * Math.PI * 2
    const lean = 0.25 + random() * 0.8
    const stem = K.group(g, 0, 0.18 * scale, 0)
    stem.rotation.set(0, a, lean, 'YXZ')
    const leaf = K.mesh(stem, K.cylGeo(0.005, 0.03, 0.3, 5), matte('#5f8a4c'), 0, 0.1 * scale, 0)
    leaf.scale.setScalar(scale * 0.6)
    const blade = K.mesh(stem, new T.SphereGeometry(0.1 * scale, 8, 6), matte(['#5f8a4c', '#4d7a45', '#7ba05b'][i % 3]), 0, (0.22 + random() * 0.1) * scale, 0)
    blade.scale.set(0.28, 1.25, 0.6)
  }
}

// Geometry of one item with its colours baked in, so a crate is a single instanced mesh.
function produce(kind) {
  const parts = []
  const add = (geometry, color, x = 0, y = 0, z = 0, sx = 1, sy = 1, sz = 1) => {
    geometry.scale(sx, sy, sz).translate(x, y, z)
    const plain = geometry.index ? geometry.toNonIndexed() : geometry
    const tint = new T.Color(color).toArray()
    plain.setAttribute('color', new T.BufferAttribute(new Float32Array(plain.attributes.position.count * 3).map((_, i) => tint[i % 3]), 3))
    plain.deleteAttribute('uv')
    parts.push(plain)
  }
  const ball = (r) => new T.SphereGeometry(r, 12, 9)
  if (kind === 'tomatoes') {
    add(ball(0.088), '#d0442e', 0, 0.075, 0, 1, 0.86, 1)
    add(new T.ConeGeometry(0.045, 0.03, 5), '#4d7a45', 0, 0.155, 0)
  } else if (kind === 'peppers') {
    for (const [x, z] of [[-0.03, 0], [0.03, 0.02], [0, -0.035]]) add(ball(0.062), '#e2a21f', x, 0.085, z, 1, 1.35, 1)
    add(new T.CylinderGeometry(0.012, 0.016, 0.06, 6), '#4d7a45', 0, 0.18, 0)
  } else if (kind === 'mushrooms') {
    add(new T.CylinderGeometry(0.03, 0.036, 0.08, 10), '#efe4d0', 0, 0.04, 0)
    add(new T.SphereGeometry(0.08, 14, 8, 0, Math.PI * 2, 0, 1.6), '#b99473', 0, 0.07, 0, 1, 0.85, 1)
  } else if (kind === 'noodles') {
    add(new T.TorusGeometry(0.058, 0.03, 8, 16).rotateX(1.57), '#ecd08a', 0, 0.035, 0)
    add(new T.TorusGeometry(0.04, 0.026, 8, 14).rotateX(1.5), '#f2dca1', 0.005, 0.075, 0)
  } else if (kind === 'rice') {
    add(new T.CapsuleGeometry(0.065, 0.06, 4, 10), '#f0e6cf', 0, 0.1, 0, 1, 1, 0.8)
    add(new T.BoxGeometry(0.09, 0.05, 0.012), COLORS.teal, 0, 0.09, 0.052)
  } else if (kind === 'dough') {
    add(ball(0.09), '#ecd6a8', 0, 0.05, 0, 1, 0.62, 1)
  } else if (kind === 'herb_oil') {
    add(new T.CylinderGeometry(0.046, 0.05, 0.15, 12), '#8aa040', 0, 0.08, 0)
    add(new T.CylinderGeometry(0.018, 0.03, 0.07, 10), '#8aa040', 0, 0.19, 0)
    add(new T.CylinderGeometry(0.02, 0.02, 0.03, 8), '#8a5a34', 0, 0.235, 0)
  } else {
    add(new T.CylinderGeometry(0.05, 0.05, 0.11, 12), '#9a6233', 0, 0.06, 0)
    add(new T.CylinderGeometry(0.052, 0.052, 0.03, 12), '#e9dfc8', 0, 0.13, 0)
  }
  return T.BufferGeometryUtils.mergeGeometries(parts)
}
const produceGeometry = (kind) => ((shared.produce ??= {})[kind] ??= produce(kind))
const produceMaterial = () => (shared.produceMaterial ??= new T.MeshStandardMaterial({ vertexColors: true, roughness: 0.55 }))

function paper(text, w, h, color, background) {
  const material = new T.MeshStandardMaterial({
    roughness: 0.9, side: T.DoubleSide,
    map: canvasTexture(256, Math.round((256 * h) / w), (c, width, height) => {
      c.fillStyle = background
      c.fillRect(0, 0, width, height)
      c.fillStyle = color
      c.font = `800 ${height * 0.68}px "Schibsted Grotesk", sans-serif`
      c.textAlign = 'center'
      c.textBaseline = 'middle'
      c.fillText(text, width / 2, height * 0.54)
    }),
  })
  const sheet = new T.Mesh(new T.PlaneGeometry(w, h), material)
  sheet.userData.own = true
  sheet.castShadow = true
  return sheet
}

/* --------------------------------------------------------------- kitchen */

export class Kitchen {
  constructor() {
    this.group = new T.Group()
    this.group.rotation.y = -Math.PI / 4 // the open corner faces the camera
    this.time = 0
    this.still = false
    this.chefs = {}
    this.anchors = {}
    this.targets = []
    this.stock = {}
    this.flights = []
    this.#room()
    this.#storage()
    this.#cooking()
    this.#prep()
    this.#serving()
    this.#reception()
    this.#moving()
    K.freeze(this.group)
  }

  #room() {
    const g = this.group
    const { floor, wall } = surfaces()
    const side = matte('#e5dac4')
    const keep = (mesh) => {
      mesh.userData.keep = true
      mesh.receiveShadow = true
      g.add(mesh)
      return mesh
    }
    this.plinth = new T.MeshStandardMaterial({ color: COLORS.teal, roughness: 0.6 })
    keep(new T.Mesh(K.boxGeo(9.1, 0.34, 9.1, 0.05), this.plinth)).position.y = -0.29
    K.box(g, 9.3, 0.16, 9.3, matte('#b58a5c'), 0, -0.62, 0, { r: 0.05 })
    keep(new T.Mesh(new T.BoxGeometry(8.8, 0.12, 8.8), [side, side, floor, side, side, side])).position.y = -0.06
    for (const turned of [false, true]) {
      const panel = keep(new T.Mesh(new T.BoxGeometry(8.8, 3.1, 0.2), [side, side, side, side, wall, side]))
      panel.position.set(turned ? -4.4 : 0, 1.55, turned ? 0 : -4.4)
      panel.rotation.y = turned ? Math.PI / 2 : 0
      panel.castShadow = true
    }
    K.box(g, 9.05, 0.1, 0.32, matte('#b58a5c'), 0, 3.1, -4.4, { r: 0.02 })
    K.box(g, 0.32, 0.1, 9.05, matte('#b58a5c'), -4.4, 3.1, 0, { r: 0.02 })

    // window in the left wall, herbs on the sill
    K.box(g, 0.1, 1.25, 1.9, matte('#fbf6ea'), -4.27, 1.45, 2.1)
    K.mesh(g, K.boxGeo(0.06, 1.05, 1.7, 0.02), K.emit('#f9e7bd', 0.75), -4.22, 2.07, 2.1).castShadow = false
    K.box(g, 0.07, 1.05, 0.05, matte('#fbf6ea'), -4.19, 1.55, 2.1, { r: 0 })
    K.box(g, 0.07, 0.05, 1.7, matte('#fbf6ea'), -4.19, 2.05, 2.1, { r: 0 })
    K.box(g, 0.38, 0.06, 2.0, matte('#b58a5c'), -4.12, 1.38, 2.1, { r: 0.015 })
    for (const [i, z] of [1.5, 2.1, 2.7].entries()) plant(g, -4.08, 1.44, z, 0.8, 5 + i * 3)
    plant(g, -3.75, 0, 3.75, 2.2, 21)
    plant(g, 3.8, 0, -3.8, 2.0, 17)

    // mats where people stand, sacks and crates along the open edge of the left wall, a blackboard, jars
    for (const [x, z, w, d] of [[0.3, -2.62, 2.6, 0.75], [0.35, -0.95, 2.3, 0.7], [2.65, -0.65, 0.7, 2.6]]) K.box(g, w, 0.015, d, matte('#4c5a5c'), x, 0, z, { r: 0.006 })
    for (const [x, z, s, color] of [[-3.8, 0.75, 1, '#e8dabb'], [-3.45, 0.95, 0.85, '#dcc79c']]) {
      const sack = K.mesh(g, new T.SphereGeometry(0.3 * s, 18, 12), matte(color), x, 0.27 * s, z)
      sack.scale.set(1, 1.05, 0.8)
      K.tor(g, 0.07 * s, 0.03 * s, matte(shade(color, -0.12)), x, 0.58 * s, z, { rx: Math.PI / 2 })
      K.sph(g, 0.085 * s, matte(color), x, 0.63 * s, z)
    }
    K.box(g, 0.05, 1.0, 1.35, matte('#8a5f38'), -4.27, 1.5, 0.35, { r: 0.015 })
    K.box(g, 0.03, 0.86, 1.2, matte('#2f3a38'), -4.24, 1.57, 0.35, { r: 0.006 })
    for (const [y, w] of [[2.25, 0.7], [2.08, 0.9], [1.93, 0.6], [1.78, 0.8]]) K.box(g, 0.012, 0.022, w, matte('#e8e2d2'), -4.222, y, 0.35 + (0.9 - w) / 2, { r: 0 })
    K.box(g, 1.3, 0.05, 0.26, matte('#b58a5c'), -1.7, 1.45, -4.16, { r: 0.015 })
    for (const [i, color] of ['#c4714f', '#d9b25a', '#7b8f4e', '#e8dcc0', '#8e4b34'].entries()) {
      K.cyl(g, 0.075, 0.17, satin(color), -2.2 + i * 0.25, 1.5, -4.14, { seg: 16 })
      K.cyl(g, 0.08, 0.03, matte('#8a5f38'), -2.2 + i * 0.25, 1.67, -4.14, { seg: 16 })
    }

    // pans above the left worktop, plates on a shelf to the right
    K.cyl(g, 0.018, 2.0, steel(), -1.95, 2.3, -4.15, { axis: 'x' })
    for (const [i, r] of [0.2, 0.17, 0.22, 0.15].entries()) {
      const x = -2.7 + i * 0.5
      K.cyl(g, 0.012, 0.16, steel(), x, 2.13, -4.14, { seg: 8 })
      K.cyl(g, r, 0.06, i % 2 ? K.metal('#b87444', 0.35) : matte('#3b3f42'), x, 2.1 - r, -4.12, { axis: 'z' })
    }
    K.box(g, 1.7, 0.05, 0.34, matte('#b58a5c'), 2.5, 1.75, -4.12, { r: 0.015 })
    for (let i = 0; i < 4; i++) {
      for (let n = 0; n < 3 + (i % 2); n++) K.cyl(g, 0.15, 0.025, matte(['#fbf7ee', '#7fa8a0'][i % 2]), 1.9 + i * 0.4, 1.8 + n * 0.035, -4.1, { seg: 22 })
    }
  }

  /** A chef, the ring that shows the outcome, the anchor for the callout and an invisible box for picking. */
  #staff(id, [x, z], home, work, [w, h, d, bx, bz]) {
    const person = chef(this.group, PEOPLE[id])
    person.g.position.set(x, 0, z)
    person.g.scale.setScalar(1.22)
    person.home = person.turn = home
    person.work = work
    person.phase = x * 2 + z
    person.ring = new T.Mesh(new T.RingGeometry(0.42, 0.54, 40), new T.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false }))
    person.ring.rotation.x = -Math.PI / 2
    person.ring.position.set(x, 0.012, z)
    this.group.add(person.ring)
    this.chefs[id] = person
    this.anchors[id] = new T.Vector3(x, 2.3, z)
    const box = new T.Mesh(new T.BoxGeometry(w, h, d), new T.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false, colorWrite: false }))
    box.position.set(bx, h / 2, bz)
    box.userData.station = id
    this.group.add(box)
    this.targets.push(box)
  }

  #storage() {
    const g = this.group
    const rack = K.group(g, -3.72, 0, -1.45)
    for (const z of [-1.5, 1.5]) K.box(rack, 0.95, 1.5, 0.06, matte('#b58a5c'), 0, 0, z, { r: 0.015 })
    Object.keys(FOOD).forEach((kind, i) => {
      const upper = i >= 4
      const z = -1.1 + (i % 4) * 0.73
      const crate = K.group(rack, upper ? -0.18 : 0.12, upper ? 1.12 : 0.5, z)
      crate.rotation.z = -0.28
      K.box(crate, 0.66, 0.04, 0.66, matte('#a97b4c'), 0, 0, 0, { r: 0.01 })
      for (const s of [-1, 1]) {
        K.box(crate, 0.66, 0.15, 0.03, matte('#c0915d'), 0, 0, s * 0.33, { r: 0.008 })
        K.box(crate, 0.03, 0.15, 0.66, matte('#c0915d'), s * 0.33, 0, 0, { r: 0.008 })
      }
      const items = new T.InstancedMesh(produceGeometry(kind), produceMaterial(), CRATE)
      const random = FS.rng(i + 2)
      const at = new T.Object3D()
      for (let n = 0; n < CRATE; n++) {
        const spot = n % 9
        at.position.set(-0.2 + (spot % 3) * 0.2 + (random() - 0.5) * 0.04, 0.04 + Math.floor(n / 9) * 0.11, -0.2 + Math.floor(spot / 3) * 0.2 + (random() - 0.5) * 0.04)
        at.rotation.set((random() - 0.5) * 0.3, random() * 6, (random() - 0.5) * 0.3)
        at.updateMatrix()
        items.setMatrixAt(n, at.matrix)
      }
      items.castShadow = items.receiveShadow = true
      crate.add(items)
      this.stock[kind] = { items, at: new T.Vector3(-3.4, upper ? 1.4 : 0.8, -1.45 + z) }
    })
    const door = K.metal('#e3e6e4', 0.3)
    K.box(g, 1.0, 2.1, 1.0, K.metal('#d5d8d6', 0.36), -3.75, 0.05, -3.72, { r: 0.05 })
    K.box(g, 0.03, 1.2, 0.9, door, -3.23, 0.85, -3.72, { r: 0.012 })
    K.box(g, 0.03, 0.6, 0.9, door, -3.23, 0.18, -3.72, { r: 0.012 })
    for (const [y, h] of [[1.1, 0.5], [0.45, 0.25]]) K.box(g, 0.05, h, 0.04, matte('#3c4144'), -3.19, y, -3.4, { r: 0.015 })
    K.cyl(g, 0.26, 0.5, matte('#6d7a6f'), -2.2, 0, 0.6, { r2: 0.22, seg: 24 })
    K.cyl(g, 0.23, 0.02, matte('#3c4144'), -2.2, 0.49, 0.6, { seg: 24 })
    this.#staff('storage', [-2.45, -1.4], Math.PI / 4, -Math.PI / 2, [2.2, 2.2, 4.2, -3.2, -1.9])
  }

  #cooking() {
    const g = this.group
    counter(g, 1.5, 0.95, 0.86, -1.5, -3.75, { front: '#dfe1dc' })
    const range = K.group(g, 0.2, 0, -3.75)
    K.box(range, 1.8, 0.8, 0.98, K.metal('#8f9695', 0.36), 0, 0.06, 0, { r: 0.04 })
    K.box(range, 1.86, 0.06, 1.02, matte('#33383a'), 0, 0.84, 0, { r: 0.015 })
    K.box(range, 1.3, 0.42, 0.03, matte('#26292b'), -0.15, 0.18, 0.5, { r: 0.012 })
    K.mesh(range, K.boxGeo(1.1, 0.28, 0.012, 0.004), K.emit('#f2a04a', 0.7), -0.15, 0.39, 0.52).castShadow = false
    K.box(range, 1.3, 0.035, 0.05, steel(), -0.15, 0.64, 0.55, { r: 0.015 })
    for (let i = 0; i < 5; i++) K.cyl(range, 0.035, 0.04, matte(i % 2 ? COLORS.terracotta : '#efe6d3'), -0.7 + i * 0.34, 0.76, 0.51, { axis: 'z', seg: 14 })
    for (const x of [-0.45, 0.45]) for (const r of [0.2, 0.11]) K.tor(range, r, 0.016, matte('#1f2224'), x, 0.92, 0.06, { rx: Math.PI / 2 })
    const hood = K.mesh(g, new T.CylinderGeometry(0.45, 1.25, 0.6, 4, 1), K.metal('#cfd3d1', 0.28), 0.2, 2.45, -3.82, 0, Math.PI / 4)
    hood.geometry.rotateY(Math.PI / 4)
    hood.rotation.y = 0
    hood.scale.z = 0.62
    K.box(g, 0.55, 0.65, 0.5, K.metal('#cfd3d1', 0.28), 0.2, 2.65, -4.0, { r: 0.02 })
    counter(g, 1.6, 0.95, 0.86, 1.95, -3.75, { front: '#dfe1dc' })
    K.box(g, 0.62, 0.02, 0.42, K.metal('#9aa09f', 0.25), 2.0, 0.865, -3.72, { r: 0.004 })
    K.cyl(g, 0.018, 0.32, steel(), 2.0, 0.86, -4.02, { seg: 10 })
    K.cyl(g, 0.018, 0.24, steel(), 2.0, 1.18, -3.91, { axis: 'z', seg: 10 })
    K.cyl(g, 0.09, 0.2, matte('#e7dcc5'), -1.95, 0.86, -3.95, { seg: 18 })
    for (let i = 0; i < 4; i++) K.cyl(g, 0.012, 0.3, matte(['#b58a5c', '#3c4144'][i % 2]), -1.99 + i * 0.03, 0.98, -3.97 + (i % 2) * 0.04, { seg: 8 })
    K.cyl(g, 0.17, 0.24, K.metal('#b87444', 0.32), -1.25, 0.86, -3.8, { seg: 26 })
    this.#staff('cooking', [0.2, -2.62], Math.PI / 4 - 0.2, Math.PI, [3.4, 2.3, 1.9, 0.4, -3.3])
  }

  #prep() {
    const g = this.group
    counter(g, 2.5, 1.15, 0.84, 0.35, 0.1, { front: '#6f9f98', top: matte('#c99c68'), drawers: 3 })
    K.box(g, 0.62, 0.04, 0.42, matte('#e7c796'), 0.35, 0.845, -0.15, { r: 0.015 })
    K.box(g, 0.26, 0.012, 0.05, steel(), 0.5, 0.89, -0.13, { r: 0.004 })
    K.box(g, 0.13, 0.026, 0.035, matte('#2b2b2e'), 0.69, 0.885, -0.13, { r: 0.01 })
    K.cyl(g, 0.06, 0.15, matte('#fbf7ee'), 1.4, 0.84, -0.28, { seg: 16 })
    K.cyl(g, 0.045, 0.16, K.metal('#b87444', 0.3), 1.26, 0.84, -0.33, { seg: 16 })
    this.#staff('prep', [0.35, -0.9], Math.PI / 4 - 0.3, 0, [2.6, 1.9, 2.3, 0.35, -0.3])
  }

  #serving() {
    const g = this.group
    counter(g, 0.95, 3.5, 0.84, 3.7, -0.65, { front: '#dfe1dc', top: matte('#f4ead4'), drawers: 3 })
    for (const z of [-2.15, 0.85]) K.cyl(g, 0.025, 0.95, steel(), 3.98, 0.84, z, { seg: 12 })
    K.box(g, 0.06, 0.05, 3.1, steel(), 3.98, 1.78, -0.65, { r: 0.015 })
    for (const z of [-1.65, -0.65, 0.35]) {
      K.box(g, 0.3, 0.02, 0.02, steel(), 3.84, 1.79, z, { r: 0.005 })
      K.cyl(g, 0.008, 0.2, matte('#3c4144'), 3.72, 1.6, z, { seg: 8 })
      K.cyl(g, 0.07, 0.13, satin(COLORS.terracotta), 3.72, 1.48, z, { r2: 0.17, seg: 24 })
      K.sph(g, 0.055, K.emit('#ffcf87', 1.6), 3.72, 1.47, z).castShadow = false
    }
    this.#staff('serving', [2.68, -0.65], Math.PI / 4 - 0.2, Math.PI / 2, [2.0, 2.0, 3.7, 3.3, -0.65])
  }

  #reception() {
    const g = this.group
    counter(g, 3.2, 0.9, 0.84, -0.6, 3.72, { front: '#c98363', top: matte('#f4ead4'), drawers: 3 })
    K.box(g, 1.9, 0.05, 0.1, steel(), -0.85, 1.36, 3.9, { r: 0.01 })
    for (const x of [-1.78, 0.08]) K.cyl(g, 0.016, 0.54, steel(), x, 0.84, 3.9, { seg: 10 })
    const brass = K.metal('#d1a546', 0.22)
    K.cyl(g, 0.11, 0.03, matte('#2b2b2e'), 0.6, 0.84, 3.78)
    K.sph(g, 0.1, brass, 0.6, 0.87, 3.78, { half: true })
    K.sph(g, 0.02, brass, 0.6, 0.985, 3.78)
    this.#staff('reception', [-0.75, 2.75], Math.PI / 4 - 0.5, 0.15, [3.3, 1.9, 1.9, -0.6, 3.3])
  }

  #moving() {
    this.dynamic = K.live(K.group(this.group)) // rebuilt from the recorded state
    this.air = K.live(K.group(this.group)) // items in flight, steam, the snapshot sweep
    this.fire = [-0.45, 0.45].map((x) => {
      const flame = K.live(K.group(this.group, 0.2 + x, 0.9, -3.69))
      for (let i = 0; i < 8; i++) {
        const a = (i / 8) * Math.PI * 2
        K.mesh(flame, new T.ConeGeometry(0.03, 0.12, 6), K.emit('#f08a35', 2.4), Math.cos(a) * 0.14, 0.05, Math.sin(a) * 0.14).castShadow = false
      }
      K.freeze(flame)
      flame.visible = false
      return flame
    })
    this.steam = Array.from({ length: 10 }, (_, i) => {
      const puff = new T.Mesh(new T.SphereGeometry(0.11, 10, 8), new T.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false }))
      puff.userData.offset = i / 10
      this.air.add(puff)
      return puff
    })
    this.scan = new T.Mesh(new T.PlaneGeometry(9, 9), new T.MeshBasicMaterial({ color: '#8fd0c6', transparent: true, opacity: 0, side: T.DoubleSide, depthWrite: false }))
    this.scan.rotation.x = -Math.PI / 2
    this.air.add(this.scan)
    this.scanning = 0
    this.hot = false
    this.smoke = false
  }

  /** Teal while the runtime is on its original version, terracotta once the upgrade is done. */
  setUpgraded(done) {
    this.plinth.color.set(done ? COLORS.terracotta : COLORS.teal)
  }

  /** `serves` counts accepted serve_order calls per order, so a dish served twice is two plates. */
  setState(state, serves = {}) {
    const key = JSON.stringify([state, serves])
    if (key === this.shown) return
    this.shown = key
    for (const [kind, { items }] of Object.entries(this.stock)) items.count = Math.max(0, Math.min(CRATE, state?.ingredients[kind] ?? 9))
    const g = this.dynamic
    for (const child of [...g.children]) {
      g.remove(child)
      child.traverse((o) => {
        if (o.userData.own) {
          o.material.map.dispose()
          o.material.dispose()
        }
      })
    }
    if (!state) return
    Object.entries(state.orders).forEach(([id, order], i) => {
      const open = order.status !== 'served'
      const ticket = paper(id, 0.56, 0.32, open ? COLORS.charcoal : '#8d8674', open ? '#fffaf0' : '#ddd2bb')
      ticket.position.set(-1.45 + i * 0.68, 1.19, 3.97)
      ticket.rotation.x = -0.12
      g.add(ticket)
      if (order.status === 'preparing' || order.status === 'prepared') {
        order.prepared.forEach((kind, n) => this.#bowl(g, -0.6 + i * 1.2 + (n % 3) * 0.28, 0.45 - Math.floor(n / 3) * 0.27, FOOD[kind]))
      }
      if (order.status === 'cooked') this.#pan(g, -0.25 + (i % 2) * 0.9, order.recipe)
      for (let n = 0; n < (serves[id] ?? 0); n++) this.#plate(g, -1.75 + i * 1.15 + n * 0.47, order, n > 0)
    })
    Object.entries(state.batches).forEach(([id, batch], i) => {
      if (batch.status !== 'stored') return
      const box = K.group(g, -2.95, 0, 1.45 + i * 0.75)
      K.box(box, 0.56, 0.3, 0.52, matte('#c0915d'), 0, 0, 0, { r: 0.015 })
      for (let n = 0; n < batch.units; n++) {
        const item = K.mesh(box, produceGeometry(batch.ingredient), produceMaterial(), -0.15 + (n % 3) * 0.15, 0.27, -0.1 + Math.floor(n / 3) * 0.18)
        item.rotation.y = n
      }
      const tag = paper(id.replace('BATCH-', '#'), 0.4, 0.22, COLORS.charcoal, '#f4e3b5')
      tag.position.set(0.285, 0.15, 0)
      tag.rotation.y = Math.PI / 2
      box.add(tag)
    })
  }

  #bowl(g, x, z, color) {
    const bowl = K.group(g, x, 0.84, z)
    K.cyl(bowl, 0.115, 0.09, matte('#fbf7ee'), 0, 0, 0, { r2: 0.07, seg: 20 })
    K.sph(bowl, 0.1, matte(color), 0, 0.08, 0, { half: true }).scale.y = 0.6
  }

  #pan(g, x, recipe) {
    const pan = K.group(g, x, 0.93, -3.69)
    K.cyl(pan, 0.23, 0.08, matte('#2f3335'), 0, 0, 0, { seg: 26 })
    K.box(pan, 0.05, 0.035, 0.36, matte('#2b2b2e'), 0.12, 0.04, 0.34, { r: 0.014, ry: 0.3 })
    K.cyl(pan, 0.2, 0.03, matte(DISH[recipe][0]), 0, 0.06, 0)
    for (let i = 0; i < 6; i++) K.sph(pan, 0.04, matte(DISH[recipe][1]), Math.cos(i) * 0.11, 0.1, Math.sin(i * 1.9) * 0.11)
  }

  #plate(g, z, order, repeated) {
    const plate = K.group(g, 3.62, 0.84, z)
    const flat = order.recipe === 'flatbread'
    K.cyl(plate, 0.215, 0.03, repeated ? satin(COLORS.bad) : matte('#fbf7ee'), 0, 0, 0, { r2: 0.14, seg: 30 })
    K.sph(plate, 0.15, matte(DISH[order.recipe][0]), 0, 0.03, 0, { half: true }).scale.y = flat ? 0.22 : 0.5
    for (let i = 0; i < 5; i++) K.sph(plate, 0.035, matte(DISH[order.recipe][1]), Math.cos(i * 1.25) * 0.08, flat ? 0.07 : 0.105, Math.sin(i * 1.25) * 0.08)
    if (order.sauce) K.tor(plate, 0.075, 0.016, satin(FOOD[order.sauce]), 0, flat ? 0.08 : 0.12, 0, { rx: Math.PI / 2 })
  }

  /** Play one recorded operation. `outcome` is done, refused (by the kitchen), blocked (by the runtime) or waiting. */
  play({ station, tool, args, outcome }) {
    const person = this.chefs[station]
    if (!person) return
    person.mood = outcome === 'waiting' ? 'wait' : outcome === 'done' ? MOOD[tool] : 'refused'
    person.ring.material.color.set(RING[outcome])
    person.ring.material.opacity = 0.95
    if (tool === 'cook_dish') {
      this.hot = outcome === 'done' || outcome === 'refused'
      this.smoke = outcome === 'refused'
    }
    const source = tool === 'prepare_ingredient' && outcome === 'done' && this.stock[args?.ingredient_id]
    if (source) {
      const item = K.mesh(this.air, produceGeometry(args.ingredient_id), produceMaterial(), 0, 0, 0)
      item.scale.setScalar(1.7)
      this.flights.push({ item, from: source.at, to: new T.Vector3(0.35, 0.95, 0), age: 0 })
      this.chefs.storage.mood = 'reach'
    }
  }

  rest(station) {
    for (const [id, person] of Object.entries(this.chefs)) {
      if (station && id !== station && !(station === 'prep' && id === 'storage')) continue
      person.mood = 'idle'
      person.ring.material.opacity = 0
    }
    if (!station || station === 'cooking') this.hot = false
  }

  sweep() {
    this.scanning = 1
  }

  clear() {
    this.rest()
    for (const { item } of this.flights.splice(0)) this.air.remove(item)
    this.scanning = 0
    this.still = false
  }

  update(dt, speed) {
    this.time += dt
    const t = this.time
    for (const person of Object.values(this.chefs)) person.pose(t, dt, this.still)
    this.flights = this.flights.filter((f) => {
      f.age += (dt * speed) / 0.75
      const k = K.ease(Math.min(1, f.age))
      f.item.position.lerpVectors(f.from, f.to, k)
      f.item.position.y += Math.sin(k * Math.PI) * 0.9
      f.item.rotation.y += dt * 5
      if (f.age < 1) return true
      this.air.remove(f.item)
      return false
    })
    for (const flame of this.fire) {
      flame.visible = this.hot && !this.smoke
      flame.scale.y = 1 + Math.sin(t * 23) * 0.2
    }
    for (const puff of this.steam) {
      const k = (t * 0.55 + puff.userData.offset) % 1
      puff.position.set(Math.sin(k * 5 + puff.userData.offset * 9) * 0.22 - 0.05, 1.1 + k * 1.1, -3.6)
      puff.scale.setScalar(0.5 + k * 1.5)
      puff.material.color.set(this.smoke ? '#54504a' : '#ffffff')
      puff.material.opacity = this.hot ? (this.smoke ? 0.5 : 0.32) * Math.sin(k * Math.PI) : 0
    }
    this.scanning = Math.max(0, this.scanning - (dt * speed) / 1.6)
    this.scan.position.y = (1 - this.scanning) * 3.1
    this.scan.material.opacity = 0.34 * Math.sin(this.scanning * Math.PI)
  }
}
