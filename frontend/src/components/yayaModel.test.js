// @vitest-environment node
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { AnimationMixer, LoopOnce, MeshBasicMaterial, Vector3 } from 'three'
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
  expect(mesh.extras.targetNames).toEqual(['MouthOpen', 'MouthRound'])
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

it('keeps the inner sleeves from spanning the elbow with a single triangle', async () => {
  const { scene } = await loadRig()
  const { attributes: { position }, index } = scene.getObjectByName('Yaya').geometry
  let cuffTriangles = 0, longestSpan = 0
  for (let i = 0; i < index.count; i += 3) {
    const vertices = [index.getX(i), index.getX(i + 1), index.getX(i + 2)]
    if (!vertices.every(v => position.getY(v) > 0.40 && position.getY(v) < 0.52)) continue
    const x = vertices.map(v => Math.abs(position.getX(v)))
    const outer = Math.max(...x)
    // Cuff band in the bind pose. A shoulder-to-cuff triangle used to span 0.18 units.
    if (outer <= 0.218 || outer >= 0.255) continue
    cuffTriangles++
    longestSpan = Math.max(longestSpan, outer - Math.min(...x))
  }
  expect(cuffTriangles).toBeGreaterThan(0)
  expect(longestSpan).toBeLessThan(0.10)
})

it('rests with relaxed arms and loops a small weight shift with planted feet', async () => {
  const { scene, animations } = await loadRig()
  const skeleton = scene.getObjectByName('Yaya').skeleton
  const point = name => skeleton.getBoneByName(name).getWorldPosition(new Vector3())
  const clip = animations.find(a => a.name === 'Idle')
  const mixer = new AnimationMixer(scene)
  mixer.clipAction(clip).play()
  mixer.setTime(0)
  const wrist = point('R_Hand'), foot = point('R_Foot')
  expect(point('L_Hand').x - wrist.x).toBeLessThan(0.39)

  let handTravel = 0, footTravel = 0
  for (let i = 0; i < 24; i++) {
    mixer.setTime(clip.duration * i / 24)
    for (const side of ['L', 'R']) {
      const elbow = point(`${side}_Forearm`), hand = point(`${side}_Hand`)
      // A low wrist directly below the elbow lets each hand hang alongside the skirt.
      expect(hand.y).toBeLessThan(0.315)
      expect(Math.abs(hand.x - elbow.x)).toBeLessThan(0.030)
    }
    handTravel = Math.max(handTravel, point('R_Hand').distanceTo(wrist))
    footTravel = Math.max(footTravel, point('R_Foot').distanceTo(foot))
  }
  expect(handTravel).toBeGreaterThan(0.001)
  expect(handTravel).toBeLessThan(0.018)
  expect(footTravel).toBeLessThan(0.001)
  mixer.setTime(clip.duration - 0.001)
  expect(point('R_Hand').distanceTo(wrist)).toBeLessThan(0.001)
})

it('keeps the wrists clear of the skirt and face while waving and returning to rest', async () => {
  const { scene, animations } = await loadRig()
  const skeleton = scene.getObjectByName('Yaya').skeleton
  const wrists = ['R_Hand', 'L_Hand'].map(name => skeleton.getBoneByName(name))
  const rest = wrists.map(bone => bone.getWorldPosition(new Vector3()))
  const clip = animations.find(a => a.name === 'Wave')
  const mixer = new AnimationMixer(scene)
  const wave = mixer.clipAction(clip).setLoop(LoopOnce, 1)
  wave.clampWhenFinished = true
  wave.play()

  const position = new Vector3()
  let peak = 0, minSkirtClearance = Infinity, minFaceClearance = Infinity
  const frames = Math.ceil(clip.duration * 48)
  for (let i = 0; i <= frames; i++) {
    mixer.setTime(clip.duration * i / frames)
    for (const bone of wrists) {
      bone.getWorldPosition(position)
      // The skirt is 0.34 units wide. Raised wrists must also clear the lower cheek.
      if (position.y < 0.42) minSkirtClearance = Math.min(minSkirtClearance, Math.abs(position.x))
      if (position.y > 0.52) minFaceClearance = Math.min(minFaceClearance, Math.abs(position.x))
      if (bone === wrists[0]) peak = Math.max(peak, position.y)
    }
  }
  expect(rest.every(v => v.y < 0.38)).toBe(true)
  expect(peak).toBeGreaterThan(0.53)
  expect(minSkirtClearance).toBeGreaterThan(0.17)
  expect(minFaceClearance).toBeGreaterThan(0.19)
  wrists.forEach((bone, i) => expect(bone.getWorldPosition(position).distanceTo(rest[i])).toBeLessThan(0.001))
})
