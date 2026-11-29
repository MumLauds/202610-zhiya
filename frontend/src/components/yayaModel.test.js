// @vitest-environment node
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { AnimationMixer, LoopOnce, MeshBasicMaterial, Ray, Vector3 } from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { expect, it } from 'vitest'

function readPositions(model, binary, accessorIndex) {
  const accessor = model.accessors[accessorIndex]
  const offset = entry => binary.byteOffset + (model.bufferViews[entry.bufferView].byteOffset ?? 0) + (entry.byteOffset ?? 0)
  const out = new Float32Array(accessor.count * 3)
  if (accessor.bufferView !== undefined) out.set(new Float32Array(binary.buffer, offset(accessor), out.length))
  if (accessor.sparse) {
    const { count, indices, values } = accessor.sparse
    const IndexArray = { 5121: Uint8Array, 5123: Uint16Array, 5125: Uint32Array }[indices.componentType]
    const destinations = new IndexArray(binary.buffer, offset(indices), count)
    const data = new Float32Array(binary.buffer, offset(values), count * 3)
    destinations.forEach((index, i) => out.set(data.subarray(i * 3, i * 3 + 3), index * 3))
  }
  return out
}

it('brings the central mouth opening into contact at rest and releases it for speech', () => {
  const bytes = readFileSync(resolve('public/assets/mascot/yaya-reading.glb'))
  const jsonEnd = 20 + bytes.readUInt32LE(12)
  const model = JSON.parse(bytes.toString('utf8', 20, jsonEnd))
  const binary = bytes.subarray(jsonEnd + 8)
  const mesh = model.meshes[0]
  const face = mesh.primitives[0]
  const rest = readPositions(model, binary, face.attributes.POSITION)
  const jaw = readPositions(model, binary, face.targets[mesh.extras.targetNames.indexOf('MouthOpen')].POSITION)
  const closedHeights = [], openHeights = []
  // Fixed landmarks inside the central lip opening of this rig, in its full-open pose.
  for (let i = 0; i < rest.length; i += 3) {
    const x = rest[i] + jaw[i], y = rest[i + 1] + jaw[i + 1], z = rest[i + 2] + jaw[i + 2]
    if (Math.abs(x) < .008 && y > .552 && y < .576 && z > .15) {
      openHeights.push(y)
      closedHeights.push(rest[i + 1])
    }
  }
  expect(openHeights.length).toBeGreaterThan(20)
  expect(Math.max(...openHeights) - Math.min(...openHeights)).toBeGreaterThan(.017)
  expect(Math.max(...closedHeights) - Math.min(...closedHeights)).toBeLessThan(.0008)
})

it('blinks on a single face mesh by changing only its painted texture', () => {
  const bytes = readFileSync(resolve('public/assets/mascot/yaya-reading.glb'))
  const model = JSON.parse(bytes.toString('utf8', 20, 20 + bytes.readUInt32LE(12)))
  expect(model.meshes).toHaveLength(1)
  const [mesh] = model.meshes
  expect(mesh.primitives).toHaveLength(1)
  expect(mesh.extras.targetNames).toEqual(['MouthOpen', 'MouthRound', 'SkirtRelease'])
  const [face] = mesh.primitives
  const open = model.materials[face.material]
  const variants = model.extensions.KHR_materials_variants.variants
  const textures = new Set([open.pbrMetallicRoughness.baseColorTexture.index])
  const paintedLight = new Set([open.emissiveTexture.index])
  for (const closure of [25, 50, 75, 100]) {
    const variant = variants.findIndex(item => item.name === `Eyes_${closure}`)
    const mapping = face.extensions.KHR_materials_variants.mappings.find(item => item.variants.includes(variant))
    const painted = structuredClone(model.materials[mapping.material])
    textures.add(painted.pbrMetallicRoughness.baseColorTexture.index)
    paintedLight.add(painted.emissiveTexture.index)
    painted.name = open.name
    painted.emissiveTexture.index = open.emissiveTexture.index
    painted.pbrMetallicRoughness.baseColorTexture.index = open.pbrMetallicRoughness.baseColorTexture.index
    expect(painted).toEqual(open)
  }
  expect(textures.size).toBe(5)
  expect(paintedLight.size).toBe(5)
})

async function loadRig() {
  const bytes = readFileSync(resolve('public/assets/mascot/yaya-reading.glb'))
  // Skinning and clip playback use the shipped GLB. Only image decoding needs a browser.
  const loader = new GLTFLoader().register(() => ({
    name: 'testPlainMaterial', loadMaterial: () => new MeshBasicMaterial(),
  }))
  return loader.parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), '')
}

it('retains the original cuff openings where the sleeves meet the hands', async () => {
  const { scene } = await loadRig()
  const positions = scene.getObjectByName('Yaya').geometry.attributes.position
  const vertex = new Vector3()
  // FBX landmarks at the wrist openings, in reader coordinates.
  for (const xyz of [
    [-.249756, .435303, .046143], [.249756, .435303, .046143],
  ]) {
    const landmark = new Vector3(...xyz)
    let closest = Infinity
    for (let i = 0; i < positions.count; i++) {
      closest = Math.min(closest, vertex.fromBufferAttribute(positions, i).distanceTo(landmark))
    }
    expect(closest).toBeLessThan(.00001)
  }
})

it('lets the right skirt panel open as the waving hand lifts and settle as it lowers', async () => {
  const { scene, animations } = await loadRig()
  const mesh = scene.getObjectByName('Yaya')
  const release = mesh.morphTargetDictionary.SkirtRelease
  const delta = mesh.geometry.morphAttributes.position[release]
  const rest = mesh.geometry.attributes.position
  let maxMovement = 0
  for (let i = 0; i < delta.count; i++) {
    const movement = Math.hypot(delta.getX(i), delta.getY(i), delta.getZ(i))
    if (movement === 0) continue
    expect(rest.getX(i)).toBeLessThan(0)
    expect(rest.getY(i)).toBeLessThan(.42)
    maxMovement = Math.max(maxMovement, movement)
  }
  expect(maxMovement).toBeGreaterThan(.02)

  const mixer = new AnimationMixer(scene)
  const wave = mixer.clipAction(animations.find(a => a.name === 'Wave')).setLoop(LoopOnce, 1)
  wave.clampWhenFinished = true
  wave.play()
  for (const [time, expected] of [[0, 0], [111 / 24, 1], [wave.getClip().duration, 0]]) {
    mixer.setTime(time)
    expect(mesh.morphTargetInfluences[release]).toBeCloseTo(expected)
  }
})

it('keeps both palms visible beside the skirt in the opening idle pose', async () => {
  const { scene, animations } = await loadRig()
  const mesh = scene.getObjectByName('Yaya')
  const mixer = new AnimationMixer(scene)
  mixer.clipAction(animations.find(a => a.name === 'Idle')).play()
  mixer.setTime(0)
  scene.updateMatrixWorld(true)
  // Surface landmarks on the two palms in this FBX. Cast toward the front camera.
  const rays = [28294, 1217].map(i => new Ray(mesh.getVertexPosition(i, new Vector3()), new Vector3(0, 0, 1)))
  const { index, attributes: { position } } = mesh.geometry
  const hit = new Vector3()
  let tested = 0
  for (let i = 0; i < index.count; i += 3) {
    const ids = [index.getX(i), index.getX(i + 1), index.getX(i + 2)]
    if (!ids.every(v => position.getY(v) > .22 && position.getY(v) < .42)) continue
    const [a, b, c] = ids.map(v => mesh.getVertexPosition(v, new Vector3()))
    tested++
    for (const ray of rays) {
      if (ray.intersectTriangle(a, b, c, false, hit)) throw new Error('Fabric covers the idle palm')
    }
  }
  expect(tested).toBeGreaterThan(0)
})

it.each([
  ['Idle', 369, [
    [1, 'Hip', [.004533, .360417, .033655]],
    [94, 'Head', [.018842, .534124, .051231]],
    [181, 'R_Hand', [-.107542, .305035, .069532]],
    [277, 'L_Hand', [.123896, .309521, .070224]],
    [369, 'R_Hand', [-.104574, .306619, .078708]],
  ]],
  ['Wave', 142, [
    [1, 'R_Hand', [-.100725, .306112, .085177]],
    [85, 'R_Hand', [.059967, .486746, .163632]],
    [112, 'R_Hand', [-.148048, .567062, .130517]],
    [142, 'R_Hand', [-.094817, .293751, .090520]],
  ]],
])('plays the original %s motion at its source timing', async (name, lastFrame, landmarks) => {
  const { scene, animations } = await loadRig()
  const skeleton = scene.getObjectByName('Yaya').skeleton
  const clip = animations.find(a => a.name === name)
  const mixer = new AnimationMixer(scene)
  const action = mixer.clipAction(clip).setLoop(LoopOnce, 1)
  action.clampWhenFinished = true
  action.play()

  // World-space samples from idle and wave_goodbye_02 in the supplied FBX, at 24 fps.
  expect(skeleton.bones).toHaveLength(41)
  expect(clip.duration).toBeCloseTo((lastFrame - 1) / 24, 5)
  for (const [frame, bone, xyz] of landmarks) {
    mixer.setTime((frame - 1) / 24)
    const actual = skeleton.getBoneByName(bone).getWorldPosition(new Vector3())
    expect(actual.distanceTo(new Vector3(...xyz))).toBeLessThan(.00001)
  }
})
