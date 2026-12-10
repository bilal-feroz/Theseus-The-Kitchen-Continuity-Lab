# Factory Skill runtime

`kit.js`, `look.js` and `three.bundle.js` are unmodified copies from
[AirsupHQ/factory-skill](https://github.com/AirsupHQ/factory-skill), commit `9fde7554e6a30e77ea1008dec08f2ba8d8d37f27`
(MIT, see `LICENSE`). `three.bundle.js` contains three.js r185 (MIT, see `LICENSE-three.txt`).

THESEUS uses the kit's primitives, materials and mesh merging, and the tilt-shift look. The skill's discrete event
simulation (`des.js`), factory hall (`world.js`) and page (`app.js`) are left out on purpose: in this lab nothing may
move unless the agent changed the kitchen. What the skill generated before the adaptation is in `docs/factory`.
