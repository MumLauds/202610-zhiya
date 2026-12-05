import {
  AnimationMixer, Clock, DirectionalLight, HemisphereLight, LoopOnce, OrthographicCamera,
  Scene, WebGLRenderer,
} from 'three'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'

export async function createYaya(host, state, sampleVoice, onLost) {
  const renderer = new WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'low-power' })
  let asset, face, eyeMaterials
  try {
    asset = await new GLTFLoader().loadAsync('/assets/mascot/yaya-reading.glb')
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
  }
  catch (error) { renderer.dispose(); throw error }
  const scene = new Scene()
  scene.add(asset.scene, new HemisphereLight(0xfffaf1, 0xeadfcd, 1.85))
  const light = new DirectionalLight(0xfff5e4, 1.05)
  light.position.set(-2, 4, 4)
  scene.add(light)
  const halfHeight = state.compact ? .32 : .525
  const center = state.compact ? .74 : .50
  const camera = new OrthographicCamera(-.5, .5, halfHeight, -halfHeight, .1, 8)
  camera.position.set(.13, center + .06, 2.5)
  camera.lookAt(0, center, 0)
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
  renderer.setClearColor(0, 0)
  host.appendChild(renderer.domElement)
  function resize() {
    const { clientWidth: width, clientHeight: height } = host
    if (!width || !height) return
    camera.left = -(camera.top * width / height)
    camera.right = -camera.left
    camera.updateProjectionMatrix()
    renderer.setSize(width, height, false)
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
  const still = window.matchMedia('(prefers-reduced-motion: reduce)')
  function wave() {
    if (!hello.isRunning()) hello.reset().play()
  }
  const clock = new Clock()
  let time = 0, nextBlink = 2, lastRender = -1, visible = true
  let jaw = 0, rounding = 0, attentionTilt = 0
  const visibility = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting })
  visibility.observe(host)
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
    const attention = state.listening ? -.12 : state.thinking ? .085 : 0
    attentionTilt += (attention * (1 - greetingWeight) - attentionTilt) * Math.min(1, step * 7)
    if (attentionTilt) head.rotateZ(attentionTilt)
    const dt = time - nextBlink
    // Close quickly, hold briefly, then release the lids more slowly.
    const phase = dt < .075 ? dt / .075 : Math.min(1, (.235 - dt) / .13)
    const eyelid = still.matches || phase < 0 ? 0 : phase * phase * (3 - 2 * phase)
    if (dt > .235) nextBlink = time + 2.7 + Math.random() * 2.1
    face.material = eyeMaterials[Math.round(eyelid * (eyeMaterials.length - 1))]
    const mouth = sampleVoice()
    const active = state.media || state.speaking
    jaw = active ? jaw + (mouth.open - jaw) * (1 - Math.exp(-step * 21)) : 0
    rounding = active ? rounding + (mouth.round - rounding) * (1 - Math.exp(-step * 15)) : 0
    face.morphTargetInfluences[face.morphTargetDictionary.MouthOpen] = jaw
    face.morphTargetInfluences[face.morphTargetDictionary.MouthRound] = rounding
    renderer.render(scene, camera)
  }
  function lost() { renderer.setAnimationLoop(null); renderer.domElement.hidden = true; onLost() }
  renderer.domElement.addEventListener('webglcontextlost', lost)
  if (!still.matches) wave()
  renderer.setAnimationLoop(draw)
  return {
    wave,
    dispose() {
      renderer.setAnimationLoop(null)
      renderer.domElement.removeEventListener('webglcontextlost', lost)
      visibility.disconnect()
      observer.disconnect()
      mixer.stopAllAction()
      mixer.uncacheRoot(asset.scene)
      asset.scene.traverse(node => {
        if (!node.isMesh) return
        node.geometry.dispose()
        node.skeleton?.dispose()
      })
      for (const material of eyeMaterials) {
        for (const texture of new Set([material.map, material.emissiveMap])) {
          texture?.source.data?.close?.()
          texture?.dispose()
        }
        material.dispose()
      }
      renderer.domElement.remove()
      renderer.dispose()
    },
  }
}
