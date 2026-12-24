import React, {useEffect, useMemo, useRef, useState} from 'react'
import { Check, ChevronLeft, ChevronRight, CircleHelp, Clock3, Cpu, Minus, Pause,
  Play, Plus, Scan, Send, TriangleAlert, UserRound } from 'lucide-react'
import { Paper, clockAt, deltaTime, shortStamp } from './BankPath'
import './thread.css'

const home = {k:1,x:0,y:0}
const clamp = (n,low,high) => Math.min(Math.max(n,low),high)
const value = x => x !== undefined && x !== null && x !== ''
const text = (...values) => values.filter(value).join(' ')
const when = row => Date.parse(row.sent_at || row.accepted_at)
const compareTime = (a,b) => (when(a) || 0) - (when(b) || 0)

// Compare only two sends of one document issued by the same process run.
// A reused PID or an absent identifier is not an identity match.
function scope(rows, main) {
  const keys = ['document','run_id','actor','program']
  const candidates = rows.filter(row => row !== main && row.tx !== main.tx &&
    value(row.tx) && value(main.tx) && value(row.sent_at) && value(main.sent_at) &&
    keys.every(k => value(main[k]) && row[k] === main[k]) && row.node === main.node)
  const score = row => (row.ticket && row.ticket === main.ticket ? 4 : 0) +
    (row.recipient === main.recipient ? 2 : 0) + (row.permission !== main.permission ? 1 : 0)
  const distance = row => Math.abs(when(row)-when(main))
  candidates.sort((a,b) => score(b)-score(a) || distance(a)-distance(b))
  return candidates.length ? [main,candidates[0]].sort(compareTime) : [main]
}

function schedule(branches) {
  const marks = new Map()
  function add(at, kind) {
    const ms = Date.parse(at)
    if (!Number.isFinite(ms)) return
    if (!marks.has(ms) || kind === 'limit') marks.set(ms,{ms,kind,at})
  }
  for (const row of branches) {
    add(row.sent_at,'send')
    add(row.accepted_at,'receive')
  }
  const end = Math.max(...marks.keys())
  for (const row of branches) if (row.ticket && Date.parse(row.valid_until) <= end)
    add(row.valid_until,'limit')
  return [...marks.values()].sort((a,b) => a.ms-b.ms)
}

function describe(row,tick) {
  const at = Date.parse(row.sent_at), accepted = Date.parse(row.accepted_at)
  const sent = Number.isFinite(at) && at <= tick
  const recorded = value(row.receipt) && (accepted <= tick || (!Number.isFinite(accepted) && tick===Infinity))
  const confirmed = sent && recorded && row.attribution === 'linked' && accepted >= at
  const future = !sent && !recorded && tick !== Infinity
  const late = row.permission === 'expired'
  const age = late && deltaTime(row.sent_at,row.valid_until)
  const pending = Object.hasOwn(row, 'receipt') ? 'Нет квитанции' : 'Нет данных о приёме'
  const status = future ? 'Ещё нет события' : !recorded ? pending :
    !confirmed ? 'Связь не доказана' : late ? age ? '+' + age + ' после срока' : 'После срока' :
    row.permission === 'early' ? 'Раньше срока' : row.permission === 'allowed' ? 'В срок' : 'Права неясны'
  const tone = !confirmed ? 'unknown' : late || row.permission === 'early' ? 'bad' :
    row.permission === 'allowed' ? 'ok' : 'unknown'
  return {sent,recorded,confirmed,tone,status,future}
}

function trace(path, gap, color, active) {
  return <g data-tone={color} className="art-wire" data-active={active}>
    <path d={path} strokeWidth={active ? 8 : 4} opacity={active ? .095 : .035} vectorEffect="non-scaling-stroke"/>
    <path d={path} strokeWidth={active ? 1.9 : 1.4} opacity={active ? .95 : .71}
      strokeDasharray={gap ? '4 6' : undefined} vectorEffect="non-scaling-stroke"/>
    {!gap && active && <path className="art-run" d={path} pathLength="100"/>}
  </g>
}

function Branch({row, flags, y, selected, faded, highlight, open, choose}) {
  const {sent,recorded,confirmed,tone,status,future} = flags
  const Status = confirmed ? tone === 'ok' ? Check : tone === 'bad' ? TriangleAlert : CircleHelp : CircleHelp
  const transfer = sent ? row.tx || 'Отправка' : future ? 'Позже' : 'Нет отправки'
  const receipt = recorded ? row.receipt : null
  return <div className="art-branch" data-tone={tone} data-faded={faded} data-future={future}
    data-selected={selected} style={{top:y/3+'%'}} onMouseEnter={() => highlight(row)}
    onMouseLeave={() => highlight(null)}>
    <button type="button" className="art-send" disabled={!sent}
      aria-label={text('Отправка',transfer,sent ? clockAt(row.sent_at) : null)}
      title={sent ? text(transfer,row.sent_at,row.ticket) : transfer} onClick={() => open(row,'transfers')}>
      <span><Send size={14}/>{transfer}</span><time>{sent ? clockAt(row.sent_at) : '—'}</time>
    </button>
    <button type="button" className="art-bridge" disabled={future}
      title="Выбрать передачу" aria-label={text('Выбрать',transfer)} aria-pressed={selected}
      onClick={() => choose(row)}>{confirmed && <ChevronRight size={14}/>}</button>
    <button type="button" className="art-destination" disabled={future}
      aria-label={future ? status : text(row.recipient,receipt,status)} title={future ? status : text(row.recipient,receipt,
        recorded ? row.accepted_at : null,status)}
      onClick={() => open(row,recorded ? 'receipts' : undefined)}>
      <strong>{future ? 'Получатель' : row.recipient || 'Нет адресата'}</strong>
      <span className="art-stamp"><Status size={13}/>{status}</span>
      {receipt && <span className="art-code">{receipt}<time>{clockAt(row.accepted_at)}</time></span>}
    </button>
  </div>
}

function Stage({branches,main,tick,open,choose,view,setView}) {
  const drag = useRef(null)
  const [highlight,setHighlight] = useState(null)
  const current = highlight || main
  const dual = branches.length === 2
  const flags = branches.map(r => describe(r,tick))
  const deadline = main.ticket && main.valid_until &&
    branches.every(row => row.ticket === main.ticket && row.valid_until === main.valid_until)
  const mid = dual ? 150 : deadline ? 176 : 150
  const level = i => dual ? i === 0 ? 71 : 229 : mid
  const down = e => {
    if (e.button !== 0 || !e.isPrimary || e.target.closest('button')) return
    e.currentTarget.setPointerCapture(e.pointerId)
    drag.current = {x:e.clientX,y:e.clientY,view}
  }
  const move = e => {
    if (!drag.current || !e.isPrimary) return
    const {x,y,view:v} = drag.current
    const w = e.currentTarget.clientWidth * v.k/2, h = e.currentTarget.clientHeight*v.k/2
    setView({...v,x:clamp(v.x+e.clientX-x,-w,w),y:clamp(v.y+e.clientY-y,-h,h)})
  }
  const stop = () => { drag.current = null }
  return <div className="art-stage" onPointerDown={down} onPointerMove={move}
    onPointerCancel={stop} onLostPointerCapture={stop} onPointerUp={stop}>
    <div className="art-world" style={{transform:'translate('+view.x+'px,'+view.y+'px) scale('+view.k+')'}}>
      <svg className="art-wires" viewBox="0 0 1000 300" preserveAspectRatio="none" fill="none" aria-hidden="true">
        {trace('M50 72 V228',!main.actor || !main.run_id,'sky',false)}
        {trace('M211 228 C272 228 259 ' + mid + ' 351 ' + mid,!main.run_id || !main.document,'gold',true)}
        {branches.map((row,i) => {
          const y = level(i), f = flags[i], active = current === row && !f.future
          const branch = 'M351 '+mid+' C471 '+mid+' 428 '+y+' 565 '+y
          return <g key={i} opacity={f.future ? .18 : highlight && !active ? .45 : 1}>
            {trace(branch,!f.sent || !row.document,'gold',active)}
            {trace('M565 '+y+' H739',!f.confirmed,f.tone,active)}
          </g>
        })}
      </svg>
      <button className="art-person art-source" title={text(main.actor,main.node)}
        onClick={() => open(main,'processes')}>
        <span><UserRound size={18}/></span><span><strong>{main.actor || 'Нет имени'}</strong>
          <small>{main.node || 'Нет узла'}</small></span>
      </button>
      <button className="art-program art-source" title={text(main.run_id,main.program,main.pid)}
        onClick={() => open(main,'processes')}>
        <span><Cpu size={18}/></span><span><strong>{main.program || 'Нет программы'}</strong>
          <small>{main.pid ? 'PID ' + main.pid : 'Нет PID'}</small></span>
      </button>
      <button className="art-file" style={{top:mid/3+'%'}} title={text(main.document,main.filename)}
        onClick={() => open(main,'documents')}><Paper/><strong>{main.document || 'Документ'}</strong></button>
      {branches.map((row,i) => <Branch key={i} row={row} flags={flags[i]} y={level(i)}
        selected={row===main} faded={highlight && highlight!==row} highlight={setHighlight} open={open} choose={choose}/>)}
      {deadline && <div className="art-cut" data-dual={dual}>
        <button type="button" title={text('Срок разрешения',main.ticket,main.valid_until)}
          onClick={() => open(main,'approvals')}><Clock3 size={13}/>
          {main.ticket} до {shortStamp(main.valid_until,main.sent_at)}</button>
      </div>}
    </div>
  </div>
}

function MapView({branches,main,ordered,choose,inspect}) {
  const [view,setView] = useState(home)
  const [playing,setPlaying] = useState(false)
  const marks = useMemo(() => schedule(branches),[branches])
  const last = marks.length - 1
  const [index,setIndex] = useState(last)
  const step = Math.min(index,last)
  const tick = step === last ? Infinity : marks[step]?.ms
  const current = ordered.indexOf(main)
  const seek = n => { setPlaying(false);setIndex(n) }
  const zoom = d => setView(v => ({...v,k:clamp(v.k+d,.65,2.4)}))
  const open = (row,table) => { setPlaying(false); choose(row); inspect(row,table) }
  useEffect(() => {
    if (!playing) return
    if (step >= last) { setPlaying(false); return }
    const timer = setTimeout(() => setIndex(step+1),1350)
    return () => clearTimeout(timer)
  },[playing,step,last])
  function navigate(i) {
    setPlaying(false);setView(home);setIndex(last);choose(ordered[i])
  }
  return <div className="art-path">
    <div className="art-head">
      {ordered.length>1 && <div className="art-pages">
        <button aria-label="Предыдущая передача" disabled={current<=0} onClick={() => navigate(current-1)}><ChevronLeft size={15}/></button>
        <span>{current+1} / {ordered.length}</span>
        <button aria-label="Следующая передача" disabled={current<0 || current>=ordered.length-1}
          onClick={() => navigate(current+1)}><ChevronRight size={15}/></button>
      </div>}
      <button className="art-title" onClick={() => open(main,'documents')} title={main.filename || main.document}>
        <span>{main.filename || main.document || 'Имя не указано'}</span>
      </button>
      <div className="art-zoom">
        <button aria-label="Уменьшить" title="Уменьшить" onClick={() => zoom(-.18)} disabled={view.k<=.65}><Minus size={14}/></button>
        <button aria-label="Увеличить" title="Увеличить" onClick={() => zoom(.18)} disabled={view.k>=2.4}><Plus size={14}/></button>
        <button aria-label="По центру" title="По центру" onClick={() => setView(home)}><Scan size={14}/></button>
      </div>
    </div>
    <Stage main={main} branches={branches} tick={tick} open={open} choose={choose} view={view} setView={setView}/>
    <div className="art-time">
      <button className="art-play" aria-label={playing?'Пауза':'Воспроизвести события'} disabled={last<1}
        onClick={() => {if(step===last)setIndex(0);setPlaying(!playing)}}>
        {playing?<Pause size={13}/>:<Play size={13} fill="currentColor"/>}
      </button>
      <time title={marks[step]?.at}>{clockAt(marks[step]?.at) || '—'}</time>
      <div className="art-range">
        <div aria-hidden="true"><i style={{width:(step / Math.max(1,last))*100+'%'}}/>
          {marks.map((m,i) => <span key={i} data-kind={m.kind} style={{left:(i/Math.max(last,1))*100+'%'}}/>)}
        </div>
        <input aria-label="Срез событий" type="range" min={0} max={Math.max(last,0)}
          value={Math.max(step,0)} disabled={last<1} onChange={e=>seek(+e.target.value)}
          aria-valuetext={clockAt(marks[step]?.at) || 'Нет времени'}/>
      </div>
      <button className="art-all" onClick={() => seek(last)}>Все события</button>
    </div>
  </div>
}

export default function ThreadMap({rows=[],focus,choose,inspect}) {
  const ordered = useMemo(() => [...rows].sort(compareTime),[rows])
  const main = focus || ordered[0]
  const branches = useMemo(() => main ? scope(rows,main) : [],[rows,main])
  if (!main) return null
  const key = JSON.stringify(branches.map(r => [r.tx,r.sent_at,r.receipt,r.accepted_at]))
  return <div className="art-map" role="group" aria-label="Путь документа">
    <MapView key={key} {...{branches,main,ordered,choose,inspect}}/>
  </div>
}
