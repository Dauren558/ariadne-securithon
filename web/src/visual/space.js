/* Orthographic world in metres of drawing space. Both renderers share the
 * same camera and points, including the projected targets of the HTML buttons. */
export const W = 1.98, D = .72, H = .94
export const initialView = {yaw: -.41, pitch: .29, zoom: 1}
export function orbit(view, dx, dy) {
  return {...view, yaw: view.yaw - dx / 135,
    pitch: Math.max(.065, Math.min(1.26, view.pitch + dy / 155))}
}
export function projection({width, height}, {yaw, pitch, zoom}) {
  const c = Math.cos(yaw), s = Math.sin(yaw)
  const up = Math.sin(pitch), front = Math.cos(pitch)
  const screenHeight = H * front + (W * Math.abs(s) + D * Math.abs(c)) * up
  const scale = zoom * Math.min((width - 60) / 4.3, (height - 48) / (2 * screenHeight))
  const camera = [s * front, up, c * front]
  function project([x,y,z]) {
    return [width / 2 + scale * (x * c - z * s),
      height / 2 - scale * (y * front - (x * s + z * c) * up)]
  }
  return {camera, project, width, height, scale}
}

export function buildSpace(events, step, colors) {
  const levels = events.map((_, i) => events.length === 1 ? 0 : H * (2 * i / (events.length - 1) - 1))
  const nodes = events.slice(0, step + 1).map((e, i) => ({
    at:[e.x, levels[i], e.z], color:colors[e.tone], fact:e, index:i
  }))
  const floors = [], bars = [], route = []
  const add = (p, q, color, alpha) => bars.push({ p, q, color, alpha })
  const corners = y => [[-W,y,-D],[W,y,-D],[W,y,D],[-W,y,D]]
  const base = corners(-H), roof = corners(H)
  base.forEach((point, i) => add(point, roof[i], '#6aa9c6', .27))
  for (let i = 0; i <= step; i++) {
    const y = levels[i], active = i === step
    const vertices = corners(y)
    const color = active ? nodes[i].color : '#81b7df'
    floors.push({vertices, y, active, color})
    vertices.forEach((point, n) => add(point, vertices[(n + 1) % 4], color, active ? .57 : .18))
    if (!active && i > 0) continue
    for (let j = 1; j < 12; j++) {
      const x = W * (j / 6 - 1)
      add([x,y,-D],[x,y,D], color, .12)
    }
    for (let j = 1; j < 5; j++) {
      const z = D * (j / 2.5 - 1)
      add([-W,y,z],[W,y,z], color, .12)
    }
  }
  const ends = new Map()
  nodes.forEach(({at, color, fact}, i) => {
    const [x,y,z] = at
    add([x,y,z],[x,-H,z], color, .27)
    if (fact.branch != null) {
      // A journal is a set of independent transfers. Never draw a trail
      // between adjacent timestamps belonging to different transactions.
      if (fact.stage === 'send') ends.set(fact.branch, at)
      if (fact.stage === 'accept' && fact.linked && ends.has(fact.branch))
        route.push({p:ends.get(fact.branch), q:at, color, confirmed:true})
    } else if (i) route.push({p:nodes[i - 1].at, q:at})
  })
  return {nodes, floors, bars, route}
}

// Prefer labels for the newest events. Never cover another selectable point.
export function labelLayout(world, camera) {
  const projected = world.nodes.map(n => ({...n, xy:camera.project(n.at)}))
  const boxes = projected.map(({xy:[x,y]}) => [x-12, y-12, x+12, y+12])
  const intersects = ([x1,y1,x2,y2]) => boxes.some(([a,b,c,d]) =>
    x1 < c && x2 > a && y1 < d && y2 > b)
  for (let i = projected.length - 1; i >= 0; i--) {
    const point = projected[i]
    const [x,y] = point.xy
    const title = point.fact.title
    const w = Math.min(158, Math.ceil(20 + title.length * 6.6))
    const sides = [[17,-12],[-17-w,-12],[-w/2,-40],[-w/2,16]]
    if (x > camera.width / 2) sides.reverse()
    const dxEdge = Math.max(30-x, Math.min(-w/2,camera.width-8-x-w))
    sides.push([dxEdge,-45],[dxEdge,20],[-w+12,-43],[-12,19])
    // Try the slack above/below a point before dropping its label. Keep
    // selectable nodes unobscured at every camera angle.
    for (const dy of [-27,4,-36,12]) sides.push([17,dy],[-w-17,dy])
    for (const [dx,dy] of sides) {
      const bounds = [x+dx-3,y+dy-3,x+dx+w+3,y+dy+27]
      if (bounds[0] < 25 || bounds[1] < 1 || bounds[2] > camera.width - 4 ||
          bounds[3] > camera.height - 1 || intersects(bounds)) continue
      point.label = {left:13+dx,top:13+dy,width:w}
      boxes.push(bounds)
      break
    }
  }
  return projected
}
