import {
  AnimationMixer, Clock, DirectionalLight, HemisphereLight, LoopOnce, OrthographicCamera,
  Scene, WebGLRenderer,
} from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'

let modelBytes
function modelData() {
  modelBytes ??= fetch('/assets/mascot/yaya-reading.glb').then(response => {
    if (!response.ok) throw new Error('芽芽模型加载失败')
    return response.arrayBuffer()
  }).catch(error => { modelBytes = null; throw error })
  return modelBytes
}

export async function createYaya(host, state, sampleVoice, onLost, isCurrent) {
  const data = await modelData()
  if (!isCurrent()) return null
  let renderer, asset, face, eyeMaterials
  try {
    asset = await new GLTFLoader().parseAsync(data, '/assets/mascot/')
    asset.scene.traverse(node => {
      if (node.morphTargetDictionary?.MouthOpen !== undefined) face = node
    })
    const { meshes, primitives } = asset.parser.associations.get(face)
    const primitive = asset.parser.json.meshes[meshes].primitives[primitives]
    const { mappings } = primitive.extensions.KHR_materials_variants
    const variants = asset.parser.json.extensions.KHR_materials_variants.variants
    eyeMaterials = [face.material, ...await Promise.all([25, 50, 75, 100].map(closure => {
      const variant = variants.findIndex(item => item.name === `Eyes_${closure}`)
      const mapping = mappings.find(item => item.variants.includes(variant))
      return asset.parser.getDependency('material', mapping.material)
    }))]
    if (!isCurrent()) { disposeModel(); return null }
    renderer = new WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'low-power' })
  } catch (error) { disposeModel(); throw error }
  const scene = new Scene()
  scene.add(asset.scene, new HemisphereLight(0xfffaf1, 0xeadfcd, 1.85))
  const light = new DirectionalLight(0xfff5e4, 1.05)
  light.position.set(-2, 4, 4)
  scene.add(light)
  const halfHeight = .55
  const center = .50
  const camera = new OrthographicCamera(-.5, .5, halfHeight, -halfHeight, .1, 8)
  camera.position.set(.13, center + .06, 2.5)
  camera.lookAt(0, center, 0)
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
  renderer.setClearColor(0, 0)
  host.appendChild(renderer.domElement)
  const still = window.matchMedia('(prefers-reduced-motion: reduce)')
  function resize() {
    const { clientWidth: width, clientHeight: height } = host
    if (!width || !height) return
    camera.left = -(camera.top * width / height)
    camera.right = -camera.left
    camera.updateProjectionMatrix()
    renderer.setSize(width, height, false)
    if (still.matches && !document.hidden) renderer.render(scene, camera)
  }
  const observer = new ResizeObserver(resize)
  observer.observe(host)
  resize()
  const head = asset.scene.getObjectByName('Head')
  const animatedHead = head.quaternion.clone()
  const mixer = new AnimationMixer(asset.scene)
  const idle = mixer.clipAction(asset.animations.find(clip => clip.name === 'Idle')).play()
  const hello = mixer.clipAction(asset.animations.find(clip => clip.name === 'Wave'))
  hello.setLoop(LoopOnce, 1)
  function wave() {
    if (!still.matches && !hello.isRunning()) hello.reset().play()
  }
  const clock = new Clock()
  let time = 0, nextBlink = 2, lastRender = -1, visible = true
  let jaw = 0, rounding = 0, attentionTilt = 0
  let contextLost = false
  function updateLoop() {
    clock.start()
    const onScreen = !contextLost && visible && !document.hidden
    renderer.setAnimationLoop(onScreen && !still.matches ? draw : null)
    if (onScreen && still.matches) {
      hello.stop()
      head.quaternion.copy(animatedHead)
      face.material = eyeMaterials[0]
      face.morphTargetInfluences[face.morphTargetDictionary.MouthOpen] = 0
      face.morphTargetInfluences[face.morphTargetDictionary.MouthRound] = 0
      renderer.render(scene, camera)
    }
  }
  const visibility = window.IntersectionObserver && new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting
    updateLoop()
  })
  visibility?.observe(host)
  document.addEventListener('visibilitychange', updateLoop)
  still.addEventListener('change', updateLoop)
  function draw() {
    const delta = Math.min(clock.getDelta(), .1)
    if (!visible || document.hidden) return
    time += delta
    if (time - lastRender < 1 / 30) return
    const step = Math.min(.1, time - lastRender)
    lastRender = time
    idle.paused = still.matches
    const t = hello.time + step
    const blend = hello.isRunning() ? Math.max(0, Math.min(1, t / .22, (hello.getClip().duration - t) / .32)) : 0
    const greetingWeight = blend * blend * (3 - 2 * blend)
    hello.setEffectiveWeight(greetingWeight)
    idle.setEffectiveWeight(1 - greetingWeight)
    // The FBX animates the head too. Apply the listening tilt on top of this frame's pose.
    head.quaternion.copy(animatedHead)
    mixer.update(step)
    animatedHead.copy(head.quaternion)
    const attention = still.matches ? 0 : state.listening ? -.12 : state.thinking ? .085 : state.speaking ? -.055 : 0
    attentionTilt += (attention * (1 - greetingWeight) - attentionTilt) * Math.min(1, step * 7)
    if (attentionTilt) head.rotateZ(attentionTilt)
    const dt = time - nextBlink
    // Close quickly, hold briefly, then release the lids more slowly.
    const phase = dt < .075 ? dt / .075 : Math.min(1, (.235 - dt) / .13)
    const eyelid = still.matches || phase < 0 ? 0 : phase * phase * (3 - 2 * phase)
    if (dt > .235) nextBlink = time + 2.7 + Math.random() * 2.1
    face.material = eyeMaterials[Math.round(eyelid * (eyeMaterials.length - 1))]
    const mouth = sampleVoice()
    const active = !still.matches && state.speaking
    jaw = active ? jaw + (mouth.open - jaw) * (1 - Math.exp(-step * 21)) : 0
    rounding = active ? rounding + (mouth.round - rounding) * (1 - Math.exp(-step * 15)) : 0
    face.morphTargetInfluences[face.morphTargetDictionary.MouthOpen] = jaw
    face.morphTargetInfluences[face.morphTargetDictionary.MouthRound] = rounding
    renderer.render(scene, camera)
  }
  function lost() {
    contextLost = true
    updateLoop()
    renderer.domElement.hidden = true
    onLost()
  }
  function disposeModel() {
    const materials = new Set(eyeMaterials)
    const textures = new Set()
    asset?.scene.traverse(node => {
      if (!node.isMesh) return
      node.geometry.dispose()
      node.skeleton?.dispose()
      for (const material of [node.material].flat()) materials.add(material)
    })
    for (const material of materials) {
      for (const value of Object.values(material)) if (value?.isTexture) textures.add(value)
      material.dispose()
    }
    const bitmaps = new Set()
    for (const texture of textures) {
      bitmaps.add(texture.source.data)
      texture.dispose()
    }
    for (const bitmap of bitmaps) bitmap?.close?.()
  }
  renderer.domElement.addEventListener('webglcontextlost', lost)
  if (!still.matches) wave()
  updateLoop()
  return {
    wave,
    ready: () => !contextLost,
    dispose() {
      renderer.setAnimationLoop(null)
      renderer.domElement.removeEventListener('webglcontextlost', lost)
      visibility?.disconnect()
      document.removeEventListener('visibilitychange', updateLoop)
      still.removeEventListener('change', updateLoop)
      observer.disconnect()
      mixer.stopAllAction()
      mixer.uncacheRoot(asset.scene)
      disposeModel()
      renderer.domElement.remove()
      renderer.dispose()
      renderer.forceContextLoss()
    },
  }
}
