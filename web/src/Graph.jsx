import React, { useId, useMemo, useState } from 'react'
import { Check, Cpu, Database, FileCheck2, FileText, Globe2, KeyRound, Minus, Plus,
  Scan, Server, ShieldCheck, UserRound, FileSearch, CircleHelp, TriangleAlert } from 'lucide-react'
import { colors, Frame, Tool, useDrag, useSize } from './visual/Frame'
import { graphModel } from './visual/model'

const icons = {
  process: Cpu, node: Server, logins: UserRound, permit: FileCheck2, files: FileText,
  network: Globe2, receipt: Database, release: ShieldCheck, mfa: KeyRound
}
const origin = { zoom: 1, x: 0, y: 0 }
const clamp = (n, min, max) => Math.max(min, Math.min(max, n))
const label = { ok:'Без отклонений', risk:'Отклонение', unknown:'Неясно', info:'Контекст' }
const sourceLabel = {receipt:'Квитанция', network:'Сеть', permit:'Заявка'}

function Vertex({ point, selected, faded, select, preview }) {
  const Icon = icons[point.icon]
  const Status = {ok:Check, risk:TriangleAlert, unknown:CircleHelp}[point.tone]
  const center = point.key === 'process'
  return <button className={'evg-vertex' + (center ? ' evg-hub' : '')}
    style={{left:point.x, top:point.y, '--evg-ink':colors[point.tone]}}
    data-faded={faded} aria-pressed={selected}
    title={point.name + ' · ' + point.label + ' · ' + label[point.tone] + '\n' + point.detail}
    aria-label={[point.name, point.label, label[point.tone]].join(', ')}
    onMouseEnter={() => preview(point.key)} onMouseLeave={() => preview(null)}
    onClick={() => select(point)}>
    <span className="evg-glyph">
      <Icon size={center ? 32 : 22} strokeWidth={1.65}/>
      {Status && <span className="evg-mark"><Status size={12} strokeWidth={2.5}/></span>}
    </span>
    <span className="evg-name">{point.name}</span>
    <span className="evg-desc">{point.label}</span>
  </button>
}

function Wire({ point, hub, faded, active, id, compact }) {
  const isLeft = point.x < hub.x
  const a = isLeft ? point : hub, b = isLeft ? hub : point
  const mid = (a.x + b.x) / 2
  const y = (a.y + b.y) / 2
  const path = 'M' + a.x + ' ' + a.y + ' C' + mid + ' ' + a.y + ' ' + mid + ' ' +
    b.y + ' ' + b.x + ' ' + b.y
  const color = point.linked ? colors[point.tone] : colors.unknown
  const gradient = id + point.key
  const width = Math.round(point.edge.length * 6.3 + 20)
  const end = point.linked && (point.link || point.receipt)
  return <g className="evg-wire" data-faded={faded} data-active={active}>
    <defs>
      <linearGradient id={gradient} x1={a.x} x2={b.x} y1="0" y2="0" gradientUnits="userSpaceOnUse">
        <stop offset="0" stopColor={isLeft ? color : colors[hub.tone]}/>
        <stop offset={isLeft ? '.43' : '.57'} stopColor={color}/>
        <stop offset="1" stopColor={isLeft ? colors[hub.tone] : color}/>
      </linearGradient>
    </defs>
    <path d={path} stroke={color} strokeWidth={active ? 9 : 5} opacity={active ? .09 : .035} fill="none"/>
    <path d={path} stroke={'url(#' + gradient + ')'} fill="none" strokeWidth={active ? 2 : 1.4}
      opacity={active ? 1 : .64} strokeDasharray={point.linked ? undefined : '4 5'}/>
    {!compact && <g transform={'translate(' + mid + ' ' + y + ')'}>
      <rect width={width} x={-width / 2} y="-10" height="20" rx="7"
        stroke={color} strokeOpacity={active ? .5 : .19} fill="#0c1721"/>
      <text textAnchor="middle" x={end ? -3 : 0} y="3.8" fill={color}>{point.edge}</text>
      {end && <path d={'M' + (width/2-10) + ' -3l3 3-3 3'} fill="none" stroke={color}/>}
    </g>}
  </g>
}

function Diagram({ model, selected, select, view, setView }) {
  const [preview, setPreview] = useState(null)
  const id = useId().replace(/[^a-zA-Z0-9]/g, '')
  const [ref, { width, height }] = useSize()
  const drag = useDrag((x, y) => setView(v => ({
    ...v,
    x: clamp(v.x + x, -width * v.zoom * .43, width * v.zoom * .43),
    y: clamp(v.y + y, -height * v.zoom * .43, height * v.zoom * .43)
  })))
  const rows = Math.max(model.left.length, model.right.length)
  const place = (column, left) => column.map((p, index) => ({
    ...p, x: width * (left ? .155 : .845),
    y: (index + .5) * height / column.length - 15
  }))
  const hub = { ...model.center, x: width * .5, y: height * .5 - 18 }
  const nodes = [...place(model.left, true), ...place(model.right, false)]
  const focus = preview || selected.key
  const faded = key => focus !== 'process' && focus !== key
  return <div className="evg-viewport evg-diagram" ref={ref} {...drag} role="group"
    aria-label="Карта связей. Выберите объект и откройте запись внизу."
    style={{'--evg-min':Math.max(290, rows * 105) + 'px'}}>
    <div className="evg-layer" style={{ transform:
      'translate(' + view.x + 'px,' + view.y + 'px) scale(' + view.zoom + ')' }}>
      <svg width="100%" height="100%" className="evg-wires" aria-hidden="true">
        {nodes.map(point => <Wire key={point.key} point={point} hub={hub} id={id}
          compact={width < 475} faded={faded(point.key)} active={focus===point.key}/>)}
      </svg>
      {[...nodes, hub].map(point => <Vertex key={point.key} point={point} select={select}
        preview={setPreview} selected={selected.key===point.key}
        faded={point !== hub && faded(point.key)}/>)}
    </div>
  </div>
}

export default function Graph({ report, inspect }) {
  const model = useMemo(() => graphModel(report), [report])
  const [expanded, setExpanded] = useState(false)
  const [view,setView] = useState(origin)
  const [key,setKey] = useState('process')
  const selected = [...model.left, ...model.right].find(point => point.key === key) || model.center
  const facts = selected.facts.filter(Boolean)
  const open = fact => { if (fact) inspect(fact) }
  const zoom = step => setView(v => ({ ...v, zoom: clamp(v.zoom + step, .7, 2) }))
  const toggle = () => { setView(origin); setExpanded(v => !v) }
  return <Frame title="Связи события" expanded={expanded} toggle={toggle}
    caption={<>
      <span><i className="evg-dot" style={{background:colors.risk}}/>Отклонение</span>
      <span><i className="evg-gap"/>Связь не доказана</span>
    </>}
    tools={<>
      <Tool title="Отдалить" Icon={Minus} onClick={() => zoom(-.15)} disabled={view.zoom <= .7}/>
      <button className="evg-percent" onClick={() => setView(origin)}
        title="Исходный масштаб">{Math.round(view.zoom * 100)}%</button>
      <Tool title="Приблизить" Icon={Plus} onClick={() => zoom(.15)} disabled={view.zoom >= 2}/>
      <Tool title="Сбросить масштаб" Icon={Scan} onClick={() => setView(origin)}/>
    </>}>
    <Diagram model={model} selected={selected} select={point => {
      if (point.key === selected.key) open(facts[0])
      else setKey(point.key)
    }} view={view} setView={setView}/>
    <div className="evg-dock" style={{'--evg-ink':colors[selected.tone]}}>
      <div className="evg-summary" aria-live="polite">
        <strong>{selected.name}</strong>
        <span title={selected.detail}>{selected.detail}</span>
      </div>
      <div className="evg-links">{facts.map((fact, i) =>
        <button key={i} className="evg-source" title={fact.label || 'Данные срабатывания'} onClick={() => open(fact)}>
          <FileSearch size={15}/>{facts.length > 1 ? sourceLabel[fact.probe] || fact.label : 'Исходная запись'}
        </button>)}
      </div>
    </div>
  </Frame>
}
