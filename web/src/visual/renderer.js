import {
  AmbientLight, BufferGeometry, DirectionalLight, DoubleSide, Group, LineBasicMaterial, LineSegments,
  Mesh, MeshBasicMaterial, MeshPhongMaterial, OrthographicCamera, PlaneGeometry, Scene,
  SphereGeometry, Vector3, WebGLRenderer
} from 'three'
import { W, D } from './space'

export function createSpaceRenderer(canvas, context) {
  const renderer = new WebGLRenderer({canvas, context, antialias:true, alpha:true})
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
  const scene = new Scene(), eye = new OrthographicCamera(-1,1,1,-1,.1,40)
  const light = new DirectionalLight(0xffffff,2.15)
  light.position.set(-3, 6, 3)
  const plot = new Group()
  scene.add(light, new AmbientLight(0xc3ddff,1.3), plot)
  const clear = () => {
    for (const object of plot.children) {
      object.geometry.dispose()
      object.material.dispose()
    }
    plot.clear()
  }
  let previous, width, height
  const build = world => {
    clear()
    const groups = new Map()
    for (const {p,q,color,alpha} of world.bars) {
      const key = color + ':' + alpha
      if (!groups.has(key)) groups.set(key, {color, alpha, points:[]})
      groups.get(key).points.push(new Vector3(...p), new Vector3(...q))
    }
    for (const {color,alpha,points} of groups.values()) {
      plot.add(new LineSegments(new BufferGeometry().setFromPoints(points),
        new LineBasicMaterial({color, transparent:true, opacity:alpha, depthWrite:false})))
    }
    for (const {y,active,color} of world.floors) {
      const floor = new Mesh(new PlaneGeometry(W*2,D*2),
        new MeshBasicMaterial({color, side:DoubleSide, transparent:true,
          opacity:active ? .072 : .017, depthWrite:false}))
      floor.position.y = y
      floor.rotation.x = -Math.PI/2
      plot.add(floor)
    }
    for (const {at, color, index} of world.nodes) {
      const ball = new Mesh(new SphereGeometry(index === world.nodes.length - 1 ? .072 : .052, 24, 16),
        new MeshPhongMaterial({color,emissive:color,emissiveIntensity:.4,shininess:66}))
      ball.position.set(...at)
      plot.add(ball)
    }
  }
  return {
    draw(world, camera) {
      if (previous !== world) { build(world); previous = world }
      if (width !== camera.width || height !== camera.height) {
        width = camera.width; height = camera.height
        renderer.setSize(width, height, false)
      }
      eye.right = width / (2*camera.scale)
      eye.left = -eye.right
      eye.top = height / (2*camera.scale)
      eye.bottom = -eye.top
      eye.position.set(...camera.camera).multiplyScalar(10)
      eye.lookAt(0,0,0)
      eye.updateProjectionMatrix()
      renderer.render(scene, eye)
    },
    dispose() {
      clear()
      renderer.dispose()
    }
  }
}
