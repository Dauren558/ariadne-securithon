import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, FileSearch, Hand, Minus, Orbit, Pause, Play, Plus,
  RotateCcw, Scan, SkipForward } from 'lucide-react'
import { colors, Frame, Tool, useDrag, useSize } from './visual/Frame'
import { clock, historyModel } from './visual/model'
import { buildSpace, initialView, labelLayout, orbit, projection } from './visual/space'

function Segments({lines, project}) {
  return lines.map(({p,q,color,alpha,confirmed}, i) => {
    const [x1,y1] = project(p), [x2,y2] = project(q)
    return <line key={i} x1={x1} x2={x2} y1={y1} y2={y2} stroke={color} opacity={alpha}
      strokeWidth={confirmed ? 2.5 : undefined} strokeDasharray={confirmed ? 'none' : undefined}/>
  })
}

function SoftwareScene({world, camera}) {
  return <>
    {world.floors.map(({vertices, active, color}, i) => <polygon key={i}
      points={vertices.map(p => camera.project(p).join(',')).join(' ')}
      fill={color} fillOpacity={active ? .075 : .018}/>)}
    <Segments lines={world.bars} project={camera.project}/>
    {world.nodes.map(({at, color},i) => {
      const [cx,cy] = camera.project(at)
      return <circle key={i} cx={cx} cy={cy} r={i === world.nodes.length-1 ? 7 : 5} fill={color}/>
    })}
  </>
}

function useRenderer(world, camera) {
  const canvas = useRef(null)
  const [gpu, setGpu] = useState(null)
  useEffect(() => {
    const el = canvas.current
    let disposed = false, instance
    const lost = () => { if (!disposed) setGpu(null) }
    el.addEventListener('webglcontextlost', lost)
    async function prepare() {
      try {
        const context = el.getContext('webgl2', {alpha:true,antialias:true})
        if (!context) return
        const {createSpaceRenderer} = await import('./visual/renderer')
        if (disposed || context.isContextLost()) return
        instance = createSpaceRenderer(el, context)
        setGpu(instance)
      } catch { lost() }
    }
    prepare()
    return () => {
      disposed = true
      el.removeEventListener('webglcontextlost', lost)
      instance?.dispose()
    }
  }, [])
  useLayoutEffect(() => {
    if (gpu) {
      try { gpu.draw(world, camera) }
      catch { setGpu(null) }
    }
  }, [gpu, world, camera])
  return {canvas, gpu}
}

function Space({events, step, select, view, setView}) {
  const [ref, size] = useSize()
  const drag = useDrag((dx, dy) => setView(v => orbit(v, dx, dy)))
  const world = useMemo(() => buildSpace(events, step, colors), [events, step])
  const camera = useMemo(() => projection(size, view), [size, view])
  const points = labelLayout(world, camera)
  const {canvas, gpu} = useRenderer(world, camera)
  const axis = i => events.length === 1 ? size.height / 2 :
    size.height - 27 - (size.height - 54) * i / (events.length-1)
  function rotate(e) {
    const keys = { ArrowLeft:[-18,0], ArrowRight:[18,0], ArrowUp:[0,-12], ArrowDown:[0,12] }
    if (keys[e.key]) {
      e.preventDefault()
      setView(v => orbit(v, ...keys[e.key]))
    }
  }
  return <div className="evg-viewport evg-space" ref={ref} {...drag}
    role="group" tabIndex={0} onKeyDown={rotate}
    aria-label="Последовательность событий. Поворот мышью или клавишами со стрелками. Выберите событие, чтобы увидеть историю до этого момента.">
    <canvas ref={canvas} aria-hidden="true" style={{visibility:gpu?'visible':'hidden'}}/>
    <svg className="evg-world" aria-hidden="true">
      {!gpu && <SoftwareScene world={world} camera={camera}/>}
      <g stroke="#b4e3ee" strokeWidth="1.5" strokeDasharray="3 5" opacity=".76">
        <Segments lines={world.route} project={camera.project}/>
      </g>
      {points.filter(p => p.label).map(({label, xy:[x,y], color, index}) =>
        <line key={index} x1={x} y1={y} x2={x + label.left - 13 + label.width/2}
          y2={y + label.top - 1} stroke={color} strokeWidth="1" opacity=".38"/>)}
      <g className="evg-axis" textAnchor="middle">
        <path d={'M17 '+axis(0)+' V16 M13 21l4 -5 4 5'} fill="none" stroke="#5a7387"/>
        {events.map((_, i) => <circle key={i} cx="17" cy={axis(i)} r={step === i ? 4.2 : 2}
          fill={i <= step ? colors[events[i].tone] : '#405166'}/>)}
        <text x="17" y={axis(0)+19}>01</text>
        {events.length > 1 && <text x="17" y="10">{String(events.length).padStart(2,'0')}</text>}
      </g>
    </svg>
    {points.map(({xy, index, label, fact:event, color}) => <button key={index}
      className="evg-pin" style={{left:xy[0], top:xy[1], '--evg-ink':color}}
      aria-pressed={index === step} aria-label={event.title + ' ' + (event.time || clock(event.ms))}
      title={(event.time || clock(event.ms)) + ' · ' + event.detail} onClick={() => select(index)}>
      {label && <span className="evg-event" style={label}>{event.title}</span>}
    </button>)}
  </div>
}

export function Playback({events, inspect, journal = false}) {
  const [view,setView] = useState(initialView)
  const [expanded, setExpanded] = useState(false)
  const [position,setPosition] = useState(events.length - 1)
  const [playing,play] = useState(false)
  const last = events.length - 1
  const step = Math.min(position,last)
  const current = events[step]
  const displayTime = current.time || clock(current.ms)
  useEffect(() => {
    if (!playing) return
    if (step >= last) { play(false); return }
    const timer = setTimeout(() => setPosition(step + 1), 1400)
    return () => clearTimeout(timer)
  }, [playing,step,last])
  const select = i => { play(false); setPosition(i) }
  const advance = () => {
    if (step === last) setPosition(0)
    play(!playing)
  }
  const zoom = delta => setView(v => ({ ...v, zoom:Math.min(1.65,Math.max(.7,v.zoom+delta)) }))
  return <Frame title="Время событий" expanded={expanded} toggle={() => setExpanded(value => !value)}
    caption={<>
      <span title={'Чем выше точка, тем позже событие. Интервал между слоями условный. ' +
        (journal ? 'Линия связывает отправку с проверенной квитанцией.' :
          'Пунктир показывает порядок событий, причинность не установлена.')}>
        <Orbit size={16} color={colors.ok}/>Порядок событий ↑
      </span>
      <span><Hand size={13}/>Вращайте мышью</span>
    </>} tools={<>
      <Tool title="Отдалить" Icon={Minus} onClick={() => zoom(-.15)} disabled={view.zoom <= .7}/>
      <Tool title="Приблизить" Icon={Plus} onClick={() => zoom(.15)} disabled={view.zoom >= 1.65}/>
      <Tool title="Сбросить ракурс" Icon={Scan} onClick={() => setView(initialView)}/>
    </>}>
    <Space events={events} step={step} select={select} view={view} setView={setView}/>
    <div className="evg-transport">
      <Tool title="С начала" Icon={RotateCcw} disabled={!step} onClick={() => select(0)}/>
      <Tool title="Назад" Icon={ChevronLeft} disabled={!step} onClick={() => select(step-1)}/>
      <Tool title={playing?'Пауза':'Проиграть'} className="evg-tool evg-play" Icon={playing?Pause:Play}
        onClick={advance} disabled={last === 0}/>
      <Tool title="Вперёд" Icon={ChevronRight} disabled={step === last} onClick={() => select(step+1)}/>
      <Tool title="Все события" Icon={SkipForward} disabled={step === last} onClick={() => select(last)}/>
      <div className="evg-slider">
        <div className="evg-rail" aria-hidden="true">
          <i style={{width:(step / Math.max(last,1))*100+'%'}}/>
          {events.map((event, i) => <span key={i} style={{
            background:i <= step ? colors[event.tone] : '#4e6474',
            left:(i / Math.max(last,1))*100+'%'}}/>)}
        </div>
        <input type="range" aria-label="Момент истории" min={0} max={last} value={step}
          disabled={last === 0}
          aria-valuetext={'До ' + displayTime + ', ' + current.title}
          onChange={e => select(+e.target.value)}/>
      </div>
      <span className="evg-times">
        <strong>до {displayTime}</strong>{step + 1} / {events.length}
      </span>
    </div>
    <div className="evg-dock" style={{'--evg-ink':colors[current.tone]}}>
      <div className="evg-summary" aria-live="polite">
        <strong title={current.detail}>{current.title} · {current.detail}</strong>
        {journal ? <span title={current.context}>{current.context}</span> :
          <span>Событие {displayTime} · Сбор {clock(current.fact.collected_at)}</span>}
      </div>
      <button className="evg-source" onClick={() => {
        play(false)
        if (journal) setExpanded(false)
        inspect(current.fact)
      }}>
        <FileSearch size={15}/>{journal ? 'Строка журнала' : 'Исходная запись'}
      </button>
    </div>
  </Frame>
}

export default function History({data, inspect}) {
  const events = useMemo(() => historyModel(data), [data])
  if (!events.length) return <div className="hint">Нет событий с подтверждённым временем.</div>
  return <Playback key={data.alert?.id} events={events} inspect={inspect}/>
}
