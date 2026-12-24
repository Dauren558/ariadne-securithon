import React, { useEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, ArrowRight, ArrowUpRight, Box, Check, ChevronDown, CircleCheck, Clock3,
  FileCheck2, FileSearch, LoaderCircle, Minus, RefreshCw, RotateCcw, Save } from 'lucide-react'
import { Modal } from '../common'
import { useSize, useDrag } from './Frame'
import Glyph from './Glyph'

const actionLabel = {initial:'Первое решение', revoke:'Отзыв G7', grant:'Право C8 для D842', reset:'Исходные права'}
const effectLabel = {
  initial:'Первое решение',reopened:'Возврат в работу',closed:'Снова закрыто',
  basis_changed:'Другое основание',untouched:'Не затронуто',unchanged:'Без изменений'
}
const tones = {ok:'#70d8bd', risk:'#ff9383', neutral:'#95a8bc', change:'#99c5ec', gap:'#f1ba70'}
const keyOf = d => d.status === 'review' ? d.complete ? 'risk' : 'gap' :
  d.effect === 'untouched' ? 'neutral' : d.effect === 'basis_changed' ? 'change' : 'ok'
const labelOf = d => d.status === 'review' ? 'Нужна проверка' : 'Закрыто'
const mm = s => {
  const value = /^(\d\d):(\d\d)$/.exec(s || '')
  return value ? Number(value[1])*60 + Number(value[2]) : NaN
}
const clamp = (value,min,max) => Math.min(max,Math.max(min,value))
const fmt = n => [Math.floor(n/60),n%60].map(x=>String(x).padStart(2,'0')).join(':')
const nextTime = head => Math.min(1439,mm(head.known_at)+3)

async function request(path='', body, signal) {
  const response = await fetch('/api/revisions'+path, {
    signal, cache:'no-store',
    ...(body ? {method:'POST',headers:{'Content-Type':'application/json','X-Episteme':'local'},
      body:JSON.stringify(body)} : {})
  })
  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    const message = typeof data?.detail === 'string' ? data.detail :
      response.status === 409 ? 'Реестр изменился. Загружаю актуальную версию.' : 'Не удалось прочитать реестр решений.'
    throw Object.assign(new Error(message),{status:response.status})
  }
  return data
}

function settings(head, action='revoke') {
  return {action, base_version:head.version, complete:action==='reset' ? true : head.complete,
    ...(action==='reset' ? {} : {effective_at: action==='grant' ? head.grant_at || '12:02' : head.revoked_at || '12:00'})}
}

function question(state, document) {
  if (!state.preview) return 'Объясни ' + document + ' по версии ' + state.version
  return [
    'Объясни ' + document + '.',
    state.action === 'reset' ? 'Восстановить исходные права.' : null,
    state.revoked_at && 'Отзыв G7 с ' + state.revoked_at + '.',
    state.grant_at && 'Добавить право C8 с ' + state.grant_at + '.',
    state.complete ? 'Реестр полный.' : 'Реестр неполный.'
  ].filter(Boolean).join(' ')
}

function chooseAxis(cases) {
  const minutes = cases.map(c => mm(c.received_at))
  const start = Math.min(...minutes)-1, end = Math.max(...minutes)+1
  const percent = n => 100 * clamp((n-start)/(end-start),0,1)
  return {start,end,percent,ticks:Array.from({length:end-start+1},(_,i)=>start+i)}
}

function Rights({values=[],lost=[]}) {
  return <span className="rv-rights">
    {lost.map(name => <del key={name} title={'Право '+name+' больше не подходит'}>{name}</del>)}
    {values.map(name => <span key={name} title={'Действует '+name}>{name}</span>)}
    {!values.length && !lost.length && <em>Нет</em>}
  </span>
}

function Outcome({entry}) {
  const Icon = entry.effect === 'untouched' ? Minus :
    entry.status === 'review' ? AlertCircle : entry.effect === 'basis_changed' ? RefreshCw : CircleCheck
  return <span className="rv-outcome" style={{'--rv-tone':tones[keyOf(entry)]}}>
    <Icon size={15}/><span>{entry.status==='review' ? 'На проверку' : labelOf(entry)}</span>
  </span>
}

function Timeline({state,selected,pick,ruler,changeTime}) {
  const {cases}=state
  const {start,end,percent,ticks} = useMemo(()=>chooseAxis(cases),[cases])
  const mark = mm(ruler?.time)
  const point = percent(mark)
  return <div className="rv-table" role="group" aria-label="Время приёма и основания решений">
    <div className="rv-columns rv-legend">
      <span>Выписка</span>
      <div className="rv-rail">
        {(!ruler || point>=28) && <span className="rv-end" style={{left:0}}>{fmt(start)}</span>}
        {(!ruler || point<=72) && <span className="rv-end" style={{right:0}}>{fmt(end)}</span>}
        {ruler && <div className="rv-marker" style={{left:point+'%'}}
          data-edge={point<24?'start':point>76?'end':'center'}>
          <span>{mark<start?'← ':''}{ruler.name} {ruler.time}{mark>end?' →':''}</span>
        </div>}
        {changeTime && <input type="range" min={start} max={end} step={1}
          value={clamp(mark,start,end)} aria-label="Время изменения права на шкале"
          aria-valuetext={ruler.time} title="Переместите отметку времени"
          onChange={e=>changeTime(fmt(Number(e.target.value)))}/>}
      </div>
      <span>Права</span><span>Решение</span>
    </div>
    <div className="rv-tracks">
      {cases.map(c => {
        const position = percent(mm(c.received_at))
        const tone = tones[keyOf(c)]
        const touched = ruler && (c.lost.includes(ruler.name) || c.added.includes(ruler.name) ||
          c.rights.includes(ruler.name) || c.previous_rights.includes(ruler.name))
        return <button type="button" key={c.document} className="rv-columns rv-case"
          style={{'--rv-tone':tone}} onClick={()=>pick(c.document)}
          aria-label={c.document+', '+c.received_at+', '+labelOf(c)}
          aria-pressed={selected===c.document}>
          <span className="rv-id"><strong>{c.document}</strong><small>{c.receipt} → {c.recipient}</small></span>
          <span className="rv-rail">
            <span className="rv-baseline"/>
            {ticks.map(t=><i className="rv-tick" key={t} style={{left:percent(t)+'%'}}/>)}
            {ruler && <i className="rv-cutline" style={{left:point+'%'}}/>}
            {touched && <i className="rv-difference" style={{left:Math.min(point,position)+'%',width:Math.abs(point-position)+'%'}}/>}
            <span className="rv-knot" style={{left:position+'%'}}><i/><time>{c.received_at}</time></span>
          </span>
          <Rights values={c.rights} lost={c.lost}/>
          <span className="rv-decision"><Outcome entry={c}/>
            <small>{effectLabel[c.effect]}</small>
          </span>
        </button>
      })}
    </div>
  </div>
}

// X = document, Y = event time, Z = recipient. The knowledge version only
// replaces evidence and the plane of the correction, never event coordinates.
function Layers({state,selected,pick,ruler}) {
  const [frame,{width,height}]=useSize()
  const [camera,setCamera]=useState({yaw:-.32,tilt:.2})
  const down = useDrag((dx,dy)=>setCamera(c=>({
    yaw:clamp(c.yaw-dx/260,-.72,.72),tilt:clamp(c.tilt+dy/350,.02,.5)
  })))
  const {start,end,percent}=chooseAxis(state.cases)
  const {yaw,tilt}=camera
  const tx=width*.535, ty=height*.5
  const sx=(width-135)/2, sy=(height-72)/2
  const point=(x,t,z)=>{
    const u=x*Math.cos(yaw)-z*Math.sin(yaw)
    const depth=x*Math.sin(yaw)+z*Math.cos(yaw)
    return [tx+u*sx,ty+sy*((1-percent(t)/50)*Math.cos(tilt)+depth*Math.sin(tilt)*.55)]
  }
  const corners=t=>[[-1,-.23],[1,-.23],[1,.23],[-1,.23]].map(([x,z])=>point(x,t,z))
  const path=t=>corners(t).map(xy=>xy.join(',')).join(' ')
  const recipient=[...new Set(state.cases.map(c=>c.recipient))]
  const positions=state.cases.map((c,i)=>{
    const x=-.82+1.64*i/Math.max(1,state.cases.length-1)
    const z=recipient.length===1 ? 0 : -.16+.32*recipient.indexOf(c.recipient)/(recipient.length-1)
    return {c,at:point(x,mm(c.received_at),z),lo:point(x,start,z),hi:point(x,end,z)}
  })
  const cut=mm(ruler?.time)
  return <div className="rv-layers" ref={frame} {...down} role="group" aria-label="Время приёма по высоте. Поворачивайте мышью.">
    <svg width={width} height={height} aria-hidden="true">
      <path d={'M27 '+(height-34)+'V30m-4 4 4-5 4 5'} stroke="#658196" fill="none"/>
      <text x="9" y="18">{fmt(end)}</text><text x="9" y={height-13}>{fmt(start)}</text>
      {[start,...new Set(state.cases.map(c=>mm(c.received_at))),end].map(t=>
        <polygon points={path(t)} key={t} stroke="#718da4" strokeOpacity=".26" fill="#5d93ac" fillOpacity=".024"/>)}
      {ruler && <polygon points={path(cut)} stroke="#f1ba70" strokeOpacity=".8" fill="#f1ba70" fillOpacity=".105"/>}
      {positions.map(({c,lo,hi,at})=><g key={c.document}>
        <line x1={lo[0]} y1={lo[1]} x2={hi[0]} y2={hi[1]} stroke="#869eb8" strokeOpacity=".43" strokeDasharray="3 4"/>
        <line x1={lo[0]} y1={lo[1]} x2={at[0]} y2={at[1]} stroke={tones[keyOf(c)]} strokeWidth="2"/>
        <circle cx={at[0]} cy={at[1]} r="5" fill={tones[keyOf(c)]}/>
      </g>)}
    </svg>
    {ruler && <span className="rv-flag" style={{top:point(-1,cut,.23)[1]}}>{ruler.name} {ruler.time}</span>}
    {positions.map(({c,at})=><button key={c.document} className="rv-point"
      aria-pressed={selected===c.document} onClick={()=>pick(c.document)} title={c.reason}
      data-bottom={at[1]>height-55}
      style={{left:at[0],top:at[1],'--rv-tone':tones[keyOf(c)]}}>
      <strong>{c.document}</strong><time>{c.received_at}</time>
    </button>)}
    <button className="rv-fit" title="Сбросить ракурс" aria-label="Сбросить ракурс" onClick={()=>setCamera({yaw:-.32,tilt:.2})}><RotateCcw size={15}/></button>
  </div>
}

function Filters({state,head,editor,onEdit,onBegin,onCommit,restore,disabled,historical,onCancel}) {
  const max=nextTime(head)
  const time = editor?.effective_at
  const valid = mm(time) <= max
  const adjust = dt => onEdit({...editor,effective_at:fmt(clamp((mm(time)||0) + dt,0,max))})
  if (!editor) return <div className="rv-config rv-locked">
    <span><FileCheck2 size={16}/>{actionLabel[state.action]} {state.effective_at && 'с '+state.effective_at}</span>
    <span>{state.complete ? 'Реестр полный' : 'Реестр неполный'}</span>
    <button type="button" className="rv-primary" onClick={historical ? restore : onBegin}>
      {historical ? 'К текущей версии':'Что если…'}<ArrowRight size={15}/>
    </button>
  </div>
  return <div className="rv-config">
    <label className="rv-kind">
      <Glyph name="settings" size={15}/>
      <select value={editor.action} aria-label="Тип уточнения" onChange={e=>onEdit(settings(head,e.target.value))}>
        <option value="revoke">Отозвать G7</option>
        <option value="grant">Выдать C8 для D842</option>
        <option value="reset">Восстановить права</option>
      </select>
      <ChevronDown size={14}/>
    </label>
    {editor.action!=='reset' && <>
      <div className="rv-clock">
        <span>с</span>
        <button type="button" title="На минуту раньше" aria-label="На минуту раньше" onClick={()=>adjust(-1)} disabled={mm(time)<=0}><Minus size={13}/></button>
        <input type="time" min="00:00" max={fmt(max)} value={time} aria-invalid={!valid}
          aria-label="С какого времени действует изменение"
          onChange={e=>onEdit({...editor,effective_at:e.target.value})}/>
        <button type="button" title="На минуту позже" aria-label="На минуту позже" onClick={()=>adjust(1)} disabled={mm(time)>=max}><Glyph name="plus" size={13}/></button>
      </div>
      <button type="button" className="rv-toggle" aria-pressed={editor.complete} onClick={()=>onEdit({...editor,complete:!editor.complete})}>
        <i>{editor.complete && <Check size={13}/>}</i>{editor.complete?'Реестр полный':'Реестр неполный'}
      </button>
    </>}
    <div className="rv-commands">
      <button type="button" className="rv-undo" title="Отменить пробный расчёт" aria-label="Отменить пробный расчёт" onClick={onCancel}><Glyph name="close" size={16}/></button>
      <button type="button" className="rv-primary" disabled={disabled} onClick={onCommit}><Save size={15}/>Записать версию</button>
    </div>
  </div>
}

function Changes({entry}) {
  return <div className="rv-changes">
    {entry.previous_verdict && <><div><small>Было</small><Rights values={entry.previous_rights}/></div><ArrowRight size={15}/></>}
    <div><small>{entry.previous_verdict?'Стало':'Основание'}</small><Rights values={entry.rights}/></div>
  </div>
}

function Evidence({entry,state,onAsk,openTrace,disabled}) {
  const tone=tones[keyOf(entry)]
  return <div className="rv-evidence" style={{'--rv-tone':tone}}>
    <div className="rv-note" aria-live="polite">
      <div className="rv-name"><FileCheck2 size={18}/><strong>{entry.document}</strong>
        <span>{entry.receipt} в {entry.received_at}</span><small>{{low:"Низкая",medium:"Средняя",high:"Высокая"}[entry.severity]} критичность</small>
      </div>
      <h2>{entry.status==='review' ? entry.complete ? 'Нужна проверка' : 'Не хватает данных' :
        entry.effect==='basis_changed' ? 'Основание изменилось' : entry.effect==='untouched' ? 'Дело не затронуто' :
          entry.effect==='closed' ? 'Дело закрыто' : 'Ложное срабатывание'}</h2>
      <p>{entry.reason}</p>
      <Changes entry={entry}/>
      <div className="rv-next"><small>Что проверить</small><p>{entry.next_action}</p></div>
    </div>
    <div className="rv-evidence-actions">
      <button type="button" className="rv-action" onClick={openTrace} disabled={disabled}>
        <FileSearch size={16}/>Ход проверки
      </button>
      <button type="button" className="rv-ask" onClick={()=>onAsk(question(state,entry.document))} disabled={disabled}>
        <Glyph name="chat" size={16}/>Спросить аналитика<ArrowUpRight size={14}/>
      </button>
    </div>
  </div>
}

function Trace({entry,state}) {
  const relevant = state.trace.filter(t=>!t.document || t.document === entry.document)
  return <div className="rv-report">
    <p>{entry.reason}</p>
    <Changes entry={entry}/>
    <dl className="rv-meta">
      <dt>Получатель</dt><dd>{entry.recipient}</dd>
      <dt>Квитанция</dt><dd>{entry.receipt} в {entry.received_at}</dd>
      <dt>Вердикт</dt><dd>{entry.verdict==='review'?'Нужна проверка специалиста':'Ложное срабатывание'}</dd>
      <dt>Решение</dt><dd>{labelOf(entry)} · v{entry.decision_version} от {entry.known_at}</dd>
      <dt>Реестр прав</dt><dd>v{entry.registry_version} · {entry.complete?'полный':'неполный'}</dd>
      <dt>Источник</dt><dd>{entry.refs.join(', ') || 'Нет ссылок'}</dd>
    </dl>
    {entry.supports?.length>0 && <><h3>На чём основано решение</h3>
      {entry.supports.map(s=><details key={s.right}>
        <summary>Разрешение {s.right}</summary>
        <p>{s.required.join(', ')}</p>
      </details>)}</>}
    <h3>Что проверил аналитик</h3>
    {!entry.checked && <p>Повторная проверка этой выписки не запускалась.</p>}
    {relevant.map(s=><div className="rv-log" key={s.seq}>
      <time>{s.at}</time><div>{s.detail}{s.refs?.length>0 && <small>{s.refs.join(', ')}</small>}</div>
    </div>)}
    {entry.question && <><h3>Вопрос для уточнения</h3><p>{entry.question}</p></>}
    {entry.next_action && <><h3>Дальнейшее действие</h3><p>{entry.next_action}</p></>}
  </div>
}

function Versions({head,selected,read}) {
  return <div className="rv-report rv-versions">
    {head.history.slice().reverse().map(v=>
      <button type="button" key={v.version} onClick={()=>read(v.version)} aria-current={selected===v.version}>
        <time>{v.known_at}<small>v{v.version}</small></time>
        <span><strong>{actionLabel[v.action]} {v.effective_at && 'с '+v.effective_at}</strong>
          <span>{v.summary}</span><small>{v.complete?'Полный реестр':'Неполный реестр'}</small></span>
        <ArrowRight size={15}/>
      </button>)}
  </div>
}

function Confirm({state,save,cancel,posting}) {
  return <div className="rv-report">
    <p><strong>{actionLabel[state.action]}{state.effective_at && ' с ' + state.effective_at}.</strong> {state.complete ?
      'Полнота реестра подтверждена.' : 'Реестр отмечен неполным.'}</p>
    <p>Уточнение будет записано в {state.known_at}. Версия {state.base_version} останется в истории.</p>
    <div className="rv-confirm-list">{state.cases.map(c=><div key={c.document}>
      <strong>{c.document}</strong><Rights values={c.rights} lost={c.lost}/><Outcome entry={c}/>
    </div>)}</div>
    <div className="rv-buttons">
      <button type="button" className="rv-action" disabled={posting} onClick={cancel}>Отмена</button>
      <button type="button" className="rv-primary" disabled={posting} onClick={save}>
        {posting ? 'Сохраняю…':'Подтвердить запись'}
      </button>
    </div>
  </div>
}

function CorrectionView({state,draft,onEdit,disabled,selected,pick,onAsk,dialog}) {
  const [layers,setLayers] = useState(false)
  const entry = state.cases.find(c=>c.document===selected) || state.cases[0]
  const action = draft?.action ?? state.action
  const time = draft ? draft.effective_at : state.effective_at
  const ruler = time && (action==='revoke' || action==='grant') ?
    {name:action==='revoke'?'G7':'C8',time} : null
  const changeTime = draft && ruler ? time=>onEdit({...draft,effective_at:time}) : null
  return <div className="rv-work">
    <div className="rv-chart">
      <div className="rv-axis-tools">
        <div className="rv-label"><Clock3 size={15}/>Время приёма</div>
        {ruler && <span className="rv-caption">{action==='revoke' ? 'Отзыв' : 'Выдача'} {ruler.name} с {ruler.time}</span>}
        <div className="rv-mode">
          <button type="button" aria-pressed={!layers} onClick={()=>setLayers(false)}><Glyph name="steps" size={14}/>Шкала</button>
          <button type="button" aria-pressed={layers} onClick={()=>setLayers(true)}><Box size={14}/>Слои 3D</button>
        </div>
      </div>
      {layers ? <Layers {...{state,selected,pick,ruler}}/> :
        <Timeline {...{state,selected,pick,ruler,changeTime}}/>}
      <div className="rv-stats">
        <span>Проверено <b>{state.counts.checked} из {state.cases.length}</b></span>
        <span>Изменилось основание <b>{state.counts.basis_changed}</b></span>
        <span>На проверку <b>{state.counts.review}</b></span>
      </div>
    </div>
    <Evidence entry={entry} state={state} disabled={disabled} onAsk={onAsk} openTrace={()=>dialog('trace')}/>
  </div>
}

export default function RevisionDesk({onAsk,initialDocument='D842'}) {
  const [head,setHead] = useState(null)
  const [record,setRecord] = useState(null)
  const [draft,setDraft] = useState(null)
  const [trial,setTrial] = useState(null)
  const [editing,setEditing] = useState(false)
  const [selected,pick] = useState(initialDocument || 'D842')
  const [panel,dialog] = useState('')
  const [message,setMessage] = useState('')
  const [error,fail] = useState('')
  const [pending,setPending] = useState(false)
  const [busy,setBusy] = useState(false)
  const [posting,setPosting] = useState(false)
  const ticket = useRef(0)
  const postLock = useRef(false)

  function adopt(value, initial=false) {
    const offer = initial && value.version===1
    setHead(value); setRecord(value); setTrial(null)
    setDraft(offer ? settings(value) : null); setEditing(offer)
    setPending(offer)
  }
  async function load(initial=false,notice='') {
    const n = ++ticket.current
    setBusy(true);setMessage('');fail(notice);dialog('');setPending(false)
    setDraft(null);setTrial(null);setEditing(false)
    try {
      const value = await request()
      if (n===ticket.current) adopt(value,initial)
    } catch (e) { if (n===ticket.current) fail(e.message) }
    finally { if (n===ticket.current) setBusy(false) }
  }
  useEffect(()=>{load(true);return ()=>{ticket.current++}},[])
  useEffect(()=>{pick(initialDocument || 'D842')},[initialDocument])

  function edit(value) {
    setMessage('');fail('');setPending(true);setEditing(true);setDraft(value);dialog('')
  }
  function cancel() {
    setRecord(head); setTrial(null); setDraft(null); setEditing(false)
    setPending(false);fail('');setMessage('')
  }
  useEffect(()=>{
    if (!draft || !head) return
    const at=mm(draft.effective_at)
    if (draft.action!=='reset' && (!Number.isFinite(at) || at>nextTime(head))) {
      setPending(false);fail('Укажите время от 00:00 до '+fmt(nextTime(head))+'.')
      return
    }
    const controller = new AbortController()
    const id = setTimeout(async()=>{
      try {
        const result=await request('/preview',draft,controller.signal)
        if (!controller.signal.aborted) {setTrial(result);setPending(false)}
      } catch(e) {
        if (controller.signal.aborted) return
        if (e.status===409) {load(false,e.message);return}
        fail(e.message);setPending(false)
      }
    },125)
    return ()=>{controller.abort();clearTimeout(id)}
  },[draft,head])

  async function read(version) {
    if (busy || posting) return
    dialog(''); setMessage('');fail('')
    if (version===head.version) {setEditing(false);setRecord(head);return}
    const n=++ticket.current
    setBusy(true)
    try {
      const value=await request('?version='+version)
      if (n!==ticket.current) return
      if (value.head_version!==head.version) {
        await load(false,'Появилась новая версия. Откройте историю ещё раз.');return
      }
      setRecord(value);setEditing(false)
    } catch(e) { if(n===ticket.current) fail(e.message) }
    finally { if(n===ticket.current)setBusy(false) }
  }

  async function save() {
    if (postLock.current || !ready || panel!=='confirm') return
    postLock.current=true;setPosting(true)
    try {
      const value=await request('/commit',{...trial.proposal,confirm:true})
      adopt(value);dialog('')
      setMessage(value.duplicate ? 'Уточнение уже записано. Новая версия не создана.' :
        'Сохранена версия '+value.version+' от '+value.known_at+'. Предыдущие решения доступны в истории.')
    } catch(e) {
      dialog('')
      if (e.status===409) await load(false,e.message)
      else fail(e.message)
    } finally {postLock.current=false;setPosting(false)}
  }

  if (!head) return <div className="rv-desk rv-empty">
    {error ? <><span role="alert">{error}</span>
      <button className="rv-action" onClick={()=>load(true)}>Попробовать снова</button></> :
      <><LoaderCircle className="rv-spin" size={20}/>Читаю версии реестра…</>}
  </div>
  const historical = !editing && record.version !== head.version
  const state = editing ? trial || head : record
  const entry = state.cases.find(c=>c.document===selected) || state.cases[0]
  const ready = Boolean(editing && !error && !pending && !busy && !posting && trial?.proposal &&
    trial.base_version===head.version && draft.action===trial.action &&
    (draft.effective_at || null)===trial.effective_at && draft.complete===trial.complete)
  const showTrial = () => {
    if (!draft || error) edit(settings(head,head.revoked_at && !head.grant_at ? 'grant':'revoke'))
    else {setEditing(true);fail('');setMessage('')}
  }
  const prior = head.history.find(v=>v.version===record.base_version)
  const before = historical ? record : draft ? head : prior
  const afterTime = draft ? fmt(nextTime(head)) : head.known_at
  return <div className="rv-desk">
    <div className="rv-top">
      <h1>Пересмотр решений</h1>
      <div className="rv-known">
        <span><Clock3 size={14}/>Известно на</span>
        {before && <button type="button" aria-pressed={!editing && before.version===record.version}
          disabled={busy} onClick={()=>read(before.version)}>{before.known_at}</button>}
        <button type="button" aria-pressed={draft ? editing : !historical} disabled={busy}
          onClick={draft ? showTrial : ()=>read(head.version)}>
          {afterTime}{draft && <small>Пробный расчёт</small>}
        </button>
      </div>
      <button type="button" className="rv-history" disabled={busy} onClick={()=>dialog('history')}>
        <Glyph name="history" size={16}/>История<span>{head.history.length}</span>
      </button>
    </div>
    <Filters state={state} head={head} editor={editing?draft:null} historical={historical}
      onEdit={edit} onBegin={showTrial} onCommit={()=>dialog('confirm')} onCancel={cancel}
      restore={()=>read(head.version)} disabled={!ready}/>
    {(error || message) && <div className="rv-notice" role={error?'alert':'status'} data-error={Boolean(error)}>
      {error || message}
      {error && <button type="button" onClick={()=>editing ? edit({...draft}) : load(false)}>Обновить</button>}
      <button type="button" aria-label="Закрыть уведомление" onClick={()=>{if(error && editing)cancel();else fail('');setMessage('')}}><Glyph name="close" size={15}/></button>
    </div>}
    <div className="rv-stage" aria-busy={busy || pending} data-stale={Boolean(editing && (error || pending))}>
      <CorrectionView {...{state,selected,pick,onAsk,dialog}} draft={editing ? draft : null}
        onEdit={edit} disabled={busy || pending || Boolean(error && editing)}/>
      {(busy || pending) && <div className="rv-busy"><LoaderCircle size={15} className="rv-spin"/>
        {pending?'Сверяю права…':'Загружаю версию…'}</div>}
    </div>
    {panel==='history' && <Modal title="История реестра" close={()=>dialog('')}>
      <Versions head={head} selected={state.version} read={read}/>
    </Modal>}
    {panel==='trace' && <Modal title={'Проверка '+entry.document} close={()=>dialog('')}>
      <Trace state={state} entry={entry}/>
    </Modal>}
    {panel==='confirm' && trial && <Modal title="Записать уточнение в реестр?" close={()=>!posting && dialog('')}>
      <Confirm state={trial} save={save} cancel={()=>dialog('')} posting={posting}/>
    </Modal>}
  </div>
}
