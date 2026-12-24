import React,{useEffect,useState} from 'react'
import {ArrowUpRight, ArrowRight, CircleAlert, FileSearch, GitCompareArrows, Plus, RefreshCw, Save, SearchCheck, ShieldAlert, ShieldCheck, Signal, Timer} from 'lucide-react'
import {api, Modal, code, time, duration, verdict, icon, severity} from './common'

export const states={new:'Новое',working:'В работе',escalated:'Передано',closed:'Закрыто'}
const colors={attack:'risk',false_positive:'ok',review:'unknown'}
const grade={critical:4,high:3,medium:2,low:1}
const date=t=>new Date(t).toLocaleDateString('ru-RU',{day:'numeric',month:'short'})+' · '+time(t)

export function Overview({cases,select,lab}){
  const [filter,setFilter]=useState('open'),[node,setNode]=useState('all')
  const count=k=>cases.filter(c=>c.verdict===k).length
  const active=cases.filter(c=>c.state!=='closed')
  const nodes=Array.from(new Set(cases.map(c=>c.node))).sort()
  const values=[
    ['open','Открытые дела',active.length,FileSearch,'blue'],
    ['attack','Атаки',count('attack'),ShieldAlert,'risk'],
    ['review','Нужна проверка',count('review'),CircleAlert,'unknown'],
    ['false_positive','Ложные тревоги',count('false_positive'),ShieldCheck,'ok']
  ]
  const recent=cases.filter(c=>(filter==='all'||(filter==='open'?c.state!=='closed':c.verdict===filter))&&(node==='all'||node===c.node))
  recent.sort((a,b)=>(a.state==='closed')-(b.state==='closed')||grade[b.severity]-grade[a.severity]||b.number-a.number)
  const max=cases.length?Math.max(...cases.map(c=>c.elapsed_ms)):0
  const latest=cases.slice(0,30).reverse()
  return <div className="overview">
    <div className="case-top"><h1>Обзор смены</h1><button className="secondary" onClick={lab}><Plus size={16}/>Новый сценарий</button></div>
    <p>Последние дела · {cases.length} из архива. Статистика обновляется при поступлении новых сигналов.</p>
    <div className="metrics">{values.map(([k,title,n,Icon,tone])=>
      <button key={k} className={'card metric '+tone} aria-pressed={filter===k} onClick={()=>setFilter(filter===k?'all':k)}>
        <span><Icon size={18}/>{n}</span><strong>{title}</strong>
      </button>)}</div>
    <div className="overview-mid">
      <section className="card">
        <div className="panel-title"><h3><Signal size={17}/>Активность по узлам</h3><span className="soft">Дел</span></div>
        {!nodes.length&&<p>После первого сигнала здесь появится узел.</p>}
        {nodes.map(k=>{
          const set=cases.filter(c=>c.node===k)
          return <button key={k} className={'load-row '+(node===k?'selected':'')} onClick={()=>setNode(k===node?'all':k)}>
            <span className="mono">{k}</span>
            <span className="tracks">{Object.keys(colors).map(v=>{
              const n=set.filter(c=>c.verdict===v).length
              return n?<i className={colors[v]} key={v} title={verdict[v]+' · '+n} style={{flex:n}}/>:null
            })}</span><span>{set.length}</span>
          </button>
        })}
        <div className="metric-key">{Object.keys(colors).map(k=><span key={k}><i className={'dot '+colors[k]}/>{verdict[k]}</span>)}</div>
      </section>
      <section className="card">
        <div className="panel-title"><h3><Timer size={18}/>Время расследования</h3><span className={max<60000?'ok':'risk'}>{cases.filter(x=>x.elapsed_ms<60000).length} из {cases.length} вовремя</span></div>
        <div className="time-chart">{latest.map(c=><button key={c.id} onClick={()=>select(c.id)} className={colors[c.verdict]} style={{height:Math.max(5,c.elapsed_ms/Math.max(max,1)*100)+'%'}} title={code(c.number)+' · '+duration(c.elapsed_ms)}/>)}</div>
        <div className="metric-key spread"><span>До {latest.length} последних дел</span><span>Максимум по выборке · {duration(max)}</span></div>
      </section>
    </div>
    <section className="card priority">
      <div className="panel-title"><h3>Очередь по критичности <span className="count">{recent.length}</span></h3>
        <button className="text-link" onClick={()=>{setNode('all');setFilter('all')}}>Все дела</button></div>
      {recent.map(c=>{
        const Icon=icon[c.rule]
        return <button className="priority-row" key={c.id} onClick={()=>select(c.id)}>
          <span className="soft mono">{code(c.number)}</span>
          <strong><Icon size={16}/>{c.title}</strong>
          <span className="mono">{c.node}</span>
          <span className={colors[c.verdict]}>{verdict[c.verdict]}</span>
          <span className={c.severity}>{severity[c.severity]}</span>
          <span>{states[c.state]}</span><ArrowUpRight size={15}/>
        </button>})}
      {!recent.length&&<p>В этой выборке нет дел. Измените фильтр или запустите новый сценарий.</p>}
    </section>
  </div>
}

export function Proof({data,inspect,select,fail}){
  const [related,setRelated]=useState(null),[index,choose]=useState(0)
  const [experiment,setExperiment]=useState(false)
  useEffect(()=>{
    let current=true
    api('cases/'+data.alert.id+'/related').then(r=>{if(current)setRelated(r)}).catch(fail)
    return ()=>{current=false}
  },[data.alert.id])
  const other=related?.matches[index]
  const source=ref=>data.observations.find(o=>o.ref===ref)
  return <section className="card proof">
    <div className="panel-title"><h3><SearchCheck size={18}/>Как агент пришёл к выводу</h3>
      <button className="secondary" onClick={()=>setExperiment(true)}><RefreshCw size={14}/>Перепроверить</button></div>
    <div className="proof-grid">
      <div className="proof-facts">
        {(data.explanation||data.evidence.map(ref=>{
          const o=source(ref)
          return {title:o.label,text:o.summary,refs:[ref],state:o.state}
        })).map((entry,i)=>
          <div className="proof-line" key={i}>
            <span className={'step-index '+entry.state}>{i+1}</span>
            <div><b>{entry.title}</b><p>{entry.text}</p>
            <div className="refs">{entry.refs.map(ref=>source(ref)&&<button key={ref} onClick={()=>inspect(source(ref))}>{source(ref).label}</button>)}</div></div>
          </div>)}
        {!data.evidence.length&&<p>Для вывода пока недостаточно данных.</p>}
      </div>
      <div className="related">
        <h3><GitCompareArrows size={17}/>Похожие дела</h3>
        {other?<><select aria-label="Сравнить с делом" value={index} onChange={e=>choose(Number(e.target.value))}>
          {related.matches.map((m,i)=><option value={i} key={m.id}>{code(m.number)} · {verdict[m.verdict]} · {time(m.at)}</option>)}
        </select>
        <div className="difference heading"><span>Признак</span><span>{code(other.number)}</span><span>{code(data.number)} · сейчас</span></div>
        {other.changed.map(row=><div key={row.field} className="difference">
          <span>{row.field}</span><span>{row.previous||'Нет данных'}</span><b>{row.current||'Нет данных'}</b>
        </div>)}
        {!other.changed.length&&<p>Проверенные признаки совпадают.</p>}
        <p>Совпадает · {other.same.map(x=>x.toLowerCase()).join(', ')}.</p>
        <button className="text-link" onClick={()=>select(other.id)}>Открыть {code(other.number)}<ArrowRight size={14}/></button>
        </>:<p>Пока нет других дел с тем же узлом или учётной записью.</p>}
      </div>
    </div>
    {experiment&&<Experiment data={data} close={()=>setExperiment(false)}/>}
  </section>
}

function Experiment({data,close}){
  const [hide,setHide]=useState([]),[lose,setLose]=useState(false)
  const [result,setResult]=useState(null),[error,setError]=useState('')
  const receipt=data.observations.find(o=>o.probe==='receipt'&&o.raw.receipts?.at(-1)?.tx)
  useEffect(()=>{
    let valid=true
    setResult(null);setError('')
    api('cases/'+data.alert.id+'/replay',{hide,lose_receipt_link:lose}).then(r=>{if(valid)setResult(r)}).catch(e=>{if(valid)setError(e.message)})
    return ()=>{valid=false}
  },[hide,lose])
  return <Modal title="Перепроверка вывода" close={close}>
    <p>Снимите отметку с факта. Агент пересчитает решение на копии сохранённых данных. Исходное дело останется прежним.</p>
    <div className="checks">{data.observations.filter(o=>o.state!=='unknown').map(o=>
      <label key={o.ref}><input type="checkbox" checked={!hide.includes(o.ref)} onChange={e=>{
        if(receipt?.ref===o.ref)setLose(false)
        setHide(e.target.checked?hide.filter(r=>r!==o.ref):[...hide,o.ref])
      }}/>{o.label}</label>
    )}</div>
    {receipt&&!hide.includes(receipt.ref)&&<label className="lose"><input type="checkbox" checked={lose} onChange={e=>setLose(e.target.checked)}/>Скрыть номер последней передачи</label>}
    {error&&<p className="risk">{error}</p>}
    {result&&<div className="experiment-result">
      <h3><span>{verdict[data.verdict]}</span><ArrowRight size={15}/><span className={colors[result.verdict]}>{verdict[result.verdict]}</span></h3>
      <p>{result.reason}</p>
      {result.deliveries.map(d=><div className="spread flex" key={d.receipt}>
        <b>{d.recipient}</b><span className={d.attribution==='linked'?'ok':'unknown'}>{d.attribution==='linked'?'Отправитель установлен':'Связь не подтверждена'}</span>
      </div>)}
      {!result.modified&&<small>{result.same_verdict?'Контрольная сумма проверена. Вердикт воспроизведён.':'Новая проверка дала другой результат. Сравните версии правил.'}</small>}
    </div>}
    <button className="secondary full" onClick={()=>{setHide([]);setLose(false)}}>Вернуть все факты</button>
  </Modal>
}

export function Work({data,save,close}){
  const [note,setNote]=useState(''),[state,setState]=useState(data.state==='new'?'working':data.state)
  const [error,setError]=useState(''),[busy,setBusy]=useState(false)
  async function send(){
    setBusy(true)
    try{
      const next=await api('cases/'+data.alert.id+'/work',{state,note,revision:data.worklog.length})
      save(next);close()
    }catch(e){setError(e.message);setBusy(false)}
  }
  return <Modal title={'Работа с делом '+code(data.number)} close={close}>
    <p>Решение аналитика попадёт в журнал. Оно не меняет вердикт агента и не влияет на тестовый узел.</p>
    {data.worklog.map(e=><div className="log-note" key={e.revision}><span>{date(e.at)} · {e.title}</span><p>{e.note}</p></div>)}
    <div className="seg">{Object.keys(states).slice(1).map(k=>
      <button key={k} className={state===k?'selected':''} onClick={()=>setState(k)}>{states[k]}</button>
    )}</div>
    <textarea rows={4} maxLength={480} aria-label="Заметка аналитика" placeholder={state==='closed'?'Укажите причину закрытия':'Заметка для следующей смены'} value={note} onChange={e=>setNote(e.target.value)}/>
    {error&&<p className="risk">{error}</p>}
    <button className="primary full" disabled={busy||(state==='closed'&&!note.trim())} onClick={send}><Save size={16}/>Сохранить решение</button>
  </Modal>
}
