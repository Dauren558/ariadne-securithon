import React,{useEffect,useState,useRef} from 'react'
import {createRoot} from 'react-dom/client'
import {Activity, Database, ArrowDownToLine, ArrowUpRight, BrainCircuit, Check, ChevronDown, ChevronRight, CircleCheck, Clock3, FileJson2, FlaskConical, GitFork, Info, ListChecks, ListTree, LockKeyhole, Menu, Network, ScanEye, Search, Server, ShieldAlert, ShieldCheck, ShieldQuestion, Signal, Timer, X} from 'lucide-react'
import {api, Modal, icon, verdict, severity, time, code, probes, duration, rows} from './common'
import Graph from './Graph'
import {Lab} from './Lab'
import './style.css'
import Console from './Console'
import './console.css'
import History from './History'
import './history.css'
import {Overview,Proof,Work,states} from './Desk'
import {LayoutDashboard, NotebookPen} from 'lucide-react'
import './desk.css'
import Studio from './Studio'
import Home,{Navigation} from './Home'
import './guide.css'
import BankWorkspace from './BankWorkspace'
import Glyph from './visual/Glyph'
import './ocean.css'
import './case-theme.css'
import './demo.css'
import Confidence from './Confidence'

const Guide=React.lazy(()=>import('./Guide'))
const Demo=React.lazy(()=>import('./Demo'))
const MobileBank=React.lazy(()=>import('./MobileBank'))
const query=new URLSearchParams(location.search)
const hosted=import.meta.env.VITE_HOSTED==='1'
const initialPage=query.get('demo')==='1'?'demo':query.has('source')?(query.get('source').startsWith('bank')?'bank':'studio'):['case','tables','overview'].includes(query.get('page'))?query.get('page'):'home'


const vIcon={attack:ShieldAlert, false_positive:ShieldCheck, review:ShieldQuestion}
function Status({value,full}) {
  const Icon=vIcon[value]
  return <span className={'status '+value}>{full?<Icon size={16}/>:<i className="dot"/>}
    {full&&value==='false_positive'?'Ложное срабатывание':verdict[value]}</span>
}

function Queue({cases,current,select,open,close}) {
  const chosen=useRef(null)
  useEffect(()=>{chosen.current?.scrollIntoView({block:'nearest'})},[current,open])
  const [filter,setFilter]=useState('all'), [search,setSearch]=useState('')
  const filtered=cases.filter(c=>(c.verdict===filter||filter==='all') &&
    (c.title+' '+code(c.number)+' '+c.node).toLowerCase().includes(search.toLowerCase().trim()))
  return <>
    {open&&<button className="shade" onClick={close} aria-label="Свернуть список"/>}
    <aside className={open?'open':''}>
      <div className="queue-head">
        <div className="spread flex"><h2>Срабатывания <span className="count">{cases.length}</span></h2>
          <button className="mobile square" onClick={close} aria-label="Закрыть список"><X size={17}/></button>
        </div>
        <label className="search"><Search size={16}/><input aria-label="Поиск" placeholder="Поиск по делу или узлу" value={search} onChange={e=>setSearch(e.target.value)}/>
          {search&&<button onClick={()=>setSearch('')} aria-label="Сбросить поиск"><X size={14}/></button>}</label>
        <div className="filters">
          {Object.entries({all:'Все',attack:'Атаки',false_positive:'Ложные',review:'Проверка'}).map(([k,v])=>
            <button key={k} aria-pressed={filter===k} onClick={()=>setFilter(k)}>{v}</button>)}
        </div>
      </div>
      <div className="queue">
        {filtered.map(c=>{
          const Icon=icon[c.rule]
          return <button ref={current===c.id?chosen:null} key={c.id} onClick={()=>select(c.id)} className={'case '+(current===c.id?'current':'')}>
            <div className="spread flex"><span className="mono soft">{code(c.number)}</span>
              <Status value={c.verdict}/><time>{time(c.at)}</time></div>
            <strong>{c.title}</strong>
            <div className="flex meta"><Icon size={14}/>{c.node}<b>·</b>{duration(c.elapsed_ms)}{c.state!=='new'&&<span>{states[c.state]}</span>}</div>
          </button>
        })}
        {!filtered.length&&<p className="placeholder">{cases.length?'Нет совпадений':'Запустите сценарий в лаборатории'}</p>}
      </div>
      <div className="foot"><LockKeyhole size={14}/> Локальный стенд <span className="mono">v0.1</span></div>
    </aside>
  </>
}

function Evidence({data,inspect}) {
  const sorted=[...data.observations].sort((a,b)=>Number(data.evidence.includes(b.ref))-Number(data.evidence.includes(a.ref)))
  return <section className="card evidence">
    <div className="panel-title"><h3><ScanEye size={18}/>Доказательства <span className="count">{sorted.length}</span></h3>
      <a className="text-link" href={'/api/cases/'+data.alert.id} download={'case-'+data.alert.id+'.json'}><FileJson2 size={15}/>Отчёт JSON</a>
    </div>
    <div className="ev-row headings"><span>Проверка</span><span>Результат</span><span>Источник</span><span>ID факта</span><span/></div>
    {sorted.map(o=>{
      const Icon=icon[o.probe]
      return <button key={o.ref} className="ev-row" onClick={()=>inspect(o)}>
        <span className="ev-name"><Icon size={16}/>{o.label}</span>
        <span className="result"><i className={'dot '+o.state}/>{o.summary}</span>
        <span className="mono source">{o.source}</span>
        <span className="mono ref">{o.ref}</span><ChevronRight size={15}/>
      </button>
    })}
  </section>
}

function Decision({data,challenge,inspect}){
  const Icon=vIcon[data.verdict]
  const fact=r=>data.observations.find(o=>o.ref===r)
  return <section className="card decision">
    <h3><Glyph name="steps" size={19}/>Заключение агента</h3>
    <div className={'decision-title '+data.verdict}><Icon size={23}/>{data.verdict==='review'?'Нужен специалист':data.verdict==='attack'?'Атака подтверждена':'Ложное срабатывание'}</div>
    <p>{data.reason}</p>
    <div className="refs">{data.evidence.map(r=><button key={r} onClick={()=>inspect(fact(r))} title={fact(r)?.summary}>{fact(r)?.label}</button>)}</div>
    <Confidence key={data.alert.id} data={data} inspect={inspect} compact/>
    <hr/>
    <h3><ListChecks size={18}/>Ответные действия</h3>
    <ol>{data.actions.map((a,i)=><li key={i}>{a}</li>)}</ol>
    {data.verdict==='attack'&&(data.response?<div className="ok flex"><CircleCheck size={16}/>Сессия отозвана · {time(data.response.at)}</div>:
      <button disabled={!data.session_active} className="danger full" onClick={challenge}><LockKeyhole size={16}/>{data.session_active?'Завершить тестовый сеанс…':'Сессия истекла'}</button>)}
    {data.verdict==='attack'&&data.session_active&&<small>Откроется подтверждение. Записать решение можно отдельно.</small>}
  </section>
}

function Versions({data,inspect}){
  return <div className="versions">
    {data.model.state==='used'&&<div className="hint"><Glyph name="analysis" size={18}/>Модель предложила проверить версию «{data.model.alternative}». Дополнительный источник — {probes[data.model.check].toLowerCase()}.</div>}
    {data.hypotheses.map((h,i)=><div className="version" key={h.title}>
      <h3><span className="mono">{String(i+1).padStart(2,'0')}</span>{h.title}</h3>
      {['support','against'].map(k=><div key={k} className="refs"><span className={k==='support'?'ok':'risk'}>{k==='support'?'За':'Против'}</span>
        {h[k].length?h[k].map(r=>{
          const obs=data.observations.find(o=>o.ref===r)
          return <button key={r} onClick={()=>inspect(obs)} title={obs.summary}>{obs.label}</button>
        }):'—'}
      </div>)}
    </div>)}
    <p>Версии упорядочены по совместимости с наблюдениями. Повторная проверка одного факта не даёт версии лишнего голоса.</p>
  </div>
}

function Trace({data}){
  return <div className="trace">{rows(data).map(step=><details key={step.seq}>
    <summary>
      <span className="mono">{step.elapsed_ms==null?time(step.at):'+'+step.elapsed_ms+' мс'}</span>
      <i className={'dot '+(step.state||'blue')}/>
      <span><strong>{step.title}</strong>{step.why&&<small>{step.why}</small>}</span>
      <ChevronDown size={15}/>
    </summary>
    <pre>{JSON.stringify(step,null,2)}</pre>
  </details>)}</div>
}

function Workspace({data,inspect,challenge,work,select,fail,explore}){
  const [tab,setTab]=useState(0)
  const tabs=[[Network,'Граф событий'],[Clock3,'Время'],[GitFork,'Версии'],[ListTree,'Журнал шагов']]
  const id=data.alert.id
  return <>
    <div className="case-top">
      <div className="flex crumbs"><span className="mono">ДЕЛО {code(data.number)}</span><i>/</i>
        <Server size={14}/>{data.alert.node}<i>/</i><Clock3 size={14}/>{time(data.alert.occurred_at)}</div>
      <div className="flex">
        <button title="Задать вопрос по этому делу" aria-label="Спросить по делу" className="secondary" onClick={explore}><Glyph name="chat" size={16}/>Спросить по делу</button>
        <button className="secondary work-btn" onClick={work}><NotebookPen size={15}/>{data.state==='new'?'Записать решение':states[data.state]}</button>
        <a className="secondary" aria-label="Скачать JSONL" href={'/api/cases/'+id+'/trace'} download><ArrowDownToLine size={16}/>Скачать JSONL</a>
      </div>
    </div>
    <div className="title-line"><h1>{data.title}</h1><Status value={data.verdict} full/></div>
    <div className="stats flex">
      <span className={data.severity}><Signal size={16}/> {severity[data.severity]}</span>
      <i/><span><Timer size={16}/>{duration(data.elapsed_ms)} <em>/ 60 с</em></span>
      <i/><span><ScanEye size={16}/>{data.observations.length} проверок</span>
      {hosted&&<span>{data.environment==='worker'?'Учебный процесс и сеть':'Симуляция датчиков'}</span>}
      <span>{data.model?.state==='used'?data.model.name:'Без языковой модели'}</span>
      <i/><span><GitFork size={16}/>{data.hypotheses.length} версий</span>
    </div>
    <div className="workspace">
      <div className="stack">
        <section className="card core">
          <div className="tabs">{tabs.map(([Icon,label],i)=><button key={label} aria-pressed={i===tab} onClick={()=>setTab(i)}><Icon size={16}/>{label}</button>)}</div>
          {tab===0?<Graph report={data} inspect={inspect}/>:tab===1?<History data={data} inspect={inspect}/>:tab===2?<Versions data={data} inspect={inspect}/>:<Trace data={data}/>}
        </section>
      </div>
      <Decision data={data} inspect={inspect} challenge={challenge}/>
    </div>
    <Proof data={data} inspect={inspect} select={select} fail={fail}/>
    <Evidence data={data} inspect={inspect}/>
  </>
}

function Details({item,data,close}){
  if(item==='node')return <Modal title="Затронутый узел" close={close}><pre>{JSON.stringify(data.alert,null,2)}</pre></Modal>
  const test=data.sensitivity.find(s=>s.ref===item.ref)
  return <Modal title={item.label} close={close}>
    <div className={'flex '+item.state}><i className="dot"/>{item.summary}</div>
    <p className="mono">{item.ref} · {item.source} · {time(item.collected_at)}</p>
    {test&&<div className="hint"><Info size={17}/>Если исключить этот факт, вердикт — «{verdict[test.without]}».</div>}
    {item.probe==='receipt'&&item.raw?.receipts?.map(r=>{
      const links=data.observations.find(o=>o.probe==='network')?.raw?.links?.filter(l=>l.service===r.service)||[]
      const send=links.length===1?links[0].tx:null
      return <div key={r.receipt} className="ar-receipt">
      <b>Квитанция {r.receipt}</b> · {time(r.accepted_at)}
      <div>{r.service==='stage'?'stage · получатель вне разрешённого маршрута':r.service==='vault'?'vault · разрешённое хранилище':r.service}</div>
      <small>{r.bytes?.toLocaleString('ru-RU')} байт</small>
      <div className="ar-pair"><span>В журнале отправки<b>{send||'Нет точных данных'}</b></span>
      <span>В квитанции<b>{r.tx||'Номер отсутствует'}</b></span></div>
      <b className={send&&send===r.tx?'ok':'unknown'}>{!send||!r.tx?'Нельзя связать записи по номеру':send===r.tx?'Номера совпали':'Номера различаются'}</b>
    </div>})}
    <details><summary>Данные источника и запрос агента</summary>
    <pre>{JSON.stringify(item.raw,null,2)}</pre>
    {item.error&&<p className="unknown">Причина пропуска · {item.error}</p>}
    <h3>Запрос агента</h3>
    <pre>{JSON.stringify(item.query,null,2)}</pre></details>
  </Modal>
}

function App({locked,logout,bankScope}){
  const [page,setPage]=useState(initialPage),[work,setWork]=useState(false)
  const [request,askCase]=useState(null)
  const tables=page==='tables'
  const [help,guide]=useState(query.has("guide")),[series,setSeries]=useState(()=>{try{return JSON.parse(sessionStorage.getItem('ariadne.batch'))}catch{return null}})
  const activePage=useRef(page)
  activePage.current=page
  useEffect(()=>{
    if(series)try{sessionStorage.setItem('ariadne.batch',JSON.stringify(series))}catch{}
  },[series])
  const bankPath=useRef(initialPage==='bank'?location.search:'?source=bank')
  const sourcePath=useRef(initialPage==='studio'?location.search:'?source=office')
  const [caseDetail,setCaseDetail]=useState(null)
  function hideGuide(){
    guide(false)
    const url=new URL(location.href)
    if(url.searchParams.has("guide")){url.searchParams.delete("guide");history.replaceState(history.state,'',url)}
  }
  function go(next,id=null){
    if(page==='bank')bankPath.current=location.search
    if(page==='studio')sourcePath.current=location.search
    setOpen(false)
    if(next!=='studio')askCase(null)
    const key=id||data?.alert.id
    const to=next==='home'?'':next==='demo'?'?demo=1':next==='bank'?bankPath.current:next==='studio'?sourcePath.current:'?page='+next+(key&&next==='case'?'&id='+key:'')
    if(page!==next)window.history.pushState(next==='home'&&id?{view:'summary',batch:!!series?.ids.includes(id),active:id}:{},'','/'+to)
    else if(next==='case')window.history.replaceState({},'','/'+to)
    setPage(next)
  }
  function viewCase(id){go('case',id);select(id)}
  function explore(id){go('studio');askCase({id})}
  function openLab(index=null){
    if(!demo.length||busy)return
    const previous=index?.rule?index:null
    setLab({initial:previous?1:Number.isInteger(index)&&demo[index]?index:null,previous})
  }
  useEffect(()=>{
    function back(){location.reload()}
    window.addEventListener('popstate',back)
    return()=>window.removeEventListener('popstate',back)
  },[])
  const [cases,setCases]=useState([]),[data,setData]=useState(null),[demo,setDemo]=useState([])
  const [open,setOpen]=useState(false),[lab,setLab]=useState(false),[error,setError]=useState('')
  const [busy,setBusy]=useState(null),[live,setLive]=useState(null),[detail,setDetail]=useState(null)
  const [approval,setApproval]=useState(null),[loading,setLoading]=useState(true)
  const main=useRef(null),sequence=useRef(0)
  useEffect(()=>{main.current?.scrollTo(0,0)},[page])
  const fail=e=>setError(e.message)
  function refresh(){
    api('cases').then(list=>setCases(list)).catch(()=>{})
  }
  useEffect(()=>{
    const timer=setInterval(()=>{if(!document.hidden&&!busy)refresh()},7000)
    return ()=>clearInterval(timer)
  },[busy])
  async function select(id){
    const ticket=++sequence.current
    setOpen(false)
    try{
      const d=await api('cases/'+id)
      if(ticket===sequence.current){setData(d);main.current?.scrollTo(0,0);if(page==='overview')go('case',id);if(page==='case'&&activePage.current==='case')window.history.replaceState({},'','/?page=case&id='+id)}
    }catch(e){fail(e)}
  }
  useEffect(()=>{
    Promise.all([api('cases'),api('lab/demo')]).then(async ([list,examples])=>{
      setCases(list);setDemo(examples)
      if(initialPage==='home'&&(query.has('lab')||query.has('jury'))&&examples.length>1){
        setLab({initial:1});window.history.replaceState(window.history.state,'','/')
      }
      if(series&&!series.ids.some(id=>list.some(c=>c.id===id))){setSeries(null);try{sessionStorage.removeItem('ariadne.batch')}catch{}}
      const first=list.find(c=>c.id===(query.get('id')||history.state?.active))||list[0]
      if(first)await select(first.id)
    }).catch(fail).finally(()=>setLoading(false))
  },[])
  useEffect(()=>{
    if(!busy?.id)return
    let current=true
    const timer=setInterval(()=>api('live').then(r=>{if(current)setLive(r.find(v=>v.alert.id===busy.id))}).catch(()=>{}),250)
    return ()=>{current=false;clearInterval(timer)}
  },[busy])
  async function run(activities,tourStart=null){
    if(busy||!activities.length)return
    setLab(false);setError('')
    if(!tourStart)go('home')
    const started=tourStart||Date.now(),ids=[],visibleMs=[]
    const single=activities.length===1
    const saved=single?(series?.total===6&&series.ids.length===6?{started:series.started,ids:series.ids,total:6,visibleMs:series.visibleMs}:series?.saved):null
    const batch={started,total:activities.length,activity:single?activities[0]:null,saved}
    setSeries({...batch,ids:[],visibleMs:[]})
    const ticket=++sequence.current
    try{
      for(const [i,activity] of activities.entries()){
        const startedAt=performance.now()
        const progress={index:i+1,total:activities.length,rule:activity.rule}
        setLive(null);setBusy(progress)
        let result, snapshot
        if(hosted){
          const run=await api('lab/run?include_list=true',activity)
          result=run.report||run
          snapshot=run.cases
        }else{
          const trigger=await api('lab/events',activity)
          setBusy({...progress,id:trigger.id})
          result=await api('alerts',trigger)
        }
        ids.push(result.alert.id)
        if(activePage.current==='home'&&sequence.current===ticket)setData(result)
        setCases(snapshot||await api('cases'))
        visibleMs.push(Math.round(performance.now()-startedAt))
        setSeries({...batch,ids:[...ids],visibleMs:[...visibleMs]})
      }
    }catch(e){fail(e)}finally{setBusy(null);setLive(null)}
  }
  const challenge=()=>api('cases/'+data.alert.id+'/challenge',{}).then(setApproval).catch(fail)
  async function approve(){
    const {nonce,action}=approval
    setApproval(null)
    try{setData(await api('cases/'+data.alert.id+'/approve',{nonce,action,confirm:true}));refresh()}catch(e){fail(e)}
  }
  return <>
    <Navigation page={page} go={go} count={cases.length} lab={()=>openLab()} help={()=>guide(true)} {...{busy,locked,logout}}/>
    <div id="work-area" tabIndex="-1">
    {page==='home'&&<Home restoreSeries={()=>{if(series?.saved){setSeries(series.saved);history.pushState({tour:series.saved.started},'','/?demo=1');setPage('demo')}}} help={()=>guide(true)} {...{cases,data,select,lab:openLab,run,demo,loading,busy,live,series,go,hosted}} open={viewCase} ask={explore} inspect={(item,d)=>{setCaseDetail(d);setDetail(item)}}/>}
    {page==='demo'&&<React.Suspense fallback={<div className="ar-wait" role="status">Открываю показ…</div>}>
      <Demo {...{cases,series,run,demo,loading,busy,live,go,hosted}} lab={()=>openLab(1)} open={viewCase} inspect={(item,d)=>{setCaseDetail(d);setDetail(item)}}/>
    </React.Suspense>}
    {page==='studio'&&<Studio request={request} cases={cases} openCase={viewCase}/>}
    {page==='bank'&&<div className="studio"><BankWorkspace fixed={bankScope}/></div>}
    {['case','tables','overview'].includes(page)&&<>
    <div className="ar-subbar">
     <button className="back-summary" onClick={()=>go('home',data?.alert.id)}>← К сводке</button>
     <button className="mobile" aria-label="Открыть срабатывания" onClick={()=>setOpen(true)}><Menu size={17}/></button>
     <button aria-pressed={page==='case'} onClick={()=>go('case')}>Расследования</button>
     <button aria-pressed={page==='overview'} onClick={()=>go('overview')}>Обзор</button>
     <button aria-pressed={tables} onClick={()=>go('tables')}>Таблицы стенда</button>
     <button disabled={!demo.length||!!busy} onClick={()=>openLab()}><Glyph name="lab" size={16}/>Стенд</button>
    </div>
    <div className="body">
      <Queue cases={cases} current={data?.alert.id} select={viewCase} open={open} close={()=>setOpen(false)}/>
      <main ref={main}>
        {page==='overview'?<Overview cases={cases} select={select} lab={()=>openLab()}/>:
        tables?<Console key={data?.alert.id} data={data} cases={cases}/>:data?<Workspace key={data.alert.id} data={data} inspect={setDetail} challenge={challenge}
          explore={()=>explore(data.alert.id)} work={()=>setWork(true)} select={select} fail={fail}/>:
          !loading&&<div className="empty">
            <img width="60" src="/mark.svg?v=thread2" alt=""/>
            <h1>Первое расследование</h1>
            <p>Запустите три пары похожих срабатываний или задайте собственные условия в лаборатории.</p>
            <button className="primary" disabled={!demo.length} onClick={()=>run(demo)}><FlaskConical/>Запустить 6 сценариев</button>
          </div>}
      </main>
    </div>
    </>}
    </div>
    {help&&<React.Suspense fallback={<div role="status" className="ar-wait">Открываю справку…</div>}><Guide ready={!!demo.length} busy={!!busy} hasCase={!!data} close={hideGuide}
     start={()=>{hideGuide();run(demo)}} lab={()=>{hideGuide();openLab(1)}}
     ask={()=>{hideGuide();explore(data.alert.id)}}/></React.Suspense>}
    {lab&&<Lab initial={lab.initial} previous={lab.previous} hosted={hosted} demo={demo} close={()=>setLab(false)} run={run}/>}
    {work&&<Work data={data} close={()=>setWork(false)} save={next=>{setData(next);refresh()}}/>}
    {detail&&<Details item={detail} data={caseDetail||data} close={()=>{setDetail(null);setCaseDetail(null)}}/>}
    {approval&&<Modal title="Отозвать тестовую сессию?" close={()=>setApproval(null)}>
      <p>Узел <b>{approval.node}</b> · сессия <b className="mono">{approval.session}</b>.</p>
      <p>Сервис стенда пометит сессию неактивной. Подтверждение попадёт в журнал дела. Действие нельзя отменить.</p>
      <div className="flex end"><button className="secondary" onClick={()=>setApproval(null)}>Отмена</button>
        <button className="danger" onClick={approve}><Check size={16}/>Подтверждаю отзыв</button></div>
    </Modal>}
    {error&&<div className="error" role="alert">{error}<button onClick={()=>setError('')}><X size={16}/></button></div>}
  </>
}
function Entry(){
 const [session,setSession]=useState(null),[error,fail]=useState(''),[pending,wait]=useState(false)
 const mobile=query.get('mobile')==='1'
 useEffect(()=>{
   if(mobile)return
   const expired=()=>setSession({enabled:true,authenticated:false})
   window.addEventListener('operator-expired',expired)
   api('operator/status').then(setSession).catch(e=>fail(e.message))
   return()=>window.removeEventListener('operator-expired',expired)
 },[])
 if(mobile)return <React.Suspense fallback={<div className="ar-wait">Открываю банк…</div>}>
   <MobileBank onExit={()=>location.assign('/')} onInspect={id=>location.assign('/?source=bank&view=live&event='+encodeURIComponent(id))}/>
 </React.Suspense>
 if(session?.authenticated)return <App bankScope={session.profile} locked={session.enabled} logout={()=>api('operator/logout',{}).then(setSession).catch(()=>location.reload())}/>
 const login=async e=>{
   e.preventDefault()
   const form=e.currentTarget
   fail('');wait(true)
   try{setSession(await api('operator/login',{password:form.elements.password.value}))}
   catch(err){fail(err.message);form.elements.password.select()}finally{wait(false)}
 }
 if(!session)return <div className="ar-wait">{error||'Открываю рабочее место…'}{error&&<button onClick={()=>location.reload()}>Повторить</button>}</div>
 return <div className="ar-login">
   <form onSubmit={login}>
    <img src="/mark.svg?v=ocean" alt="Ariadne" width="44" height="42"/>
    <h1>Вход аналитика</h1><p>Доступ к делам и учебному банку</p>
    <input name="username" autoComplete="username" readOnly value="Аналитик" aria-label="Пользователь"/>
    <label>Пароль<input autoComplete="current-password" name="password" type="password" required maxLength={256} autoFocus/></label>
    {error&&<span role="alert">{error}</span>}
    <button className="hm-button" disabled={pending}>{pending?'Проверяю…':'Открыть рабочее место'}<ArrowUpRight size={17}/></button>
    <a href="/?mobile=1">Войти как клиент Нить Банка</a>
   </form>
 </div>
}
class Recovery extends React.Component{
  state={failed:false}
  static getDerivedStateFromError(){return {failed:true}}
  render(){
    if(!this.state.failed)return this.props.children
    return <div className="ar-login"><div className="ar-retry" role="alert">
      <h2>Не удалось открыть раздел</h2>
      <p>Обновите страницу или вернитесь на главную. Сохранённые дела останутся в архиве.</p>
      <button className="hm-button" onClick={()=>location.reload()}>Обновить страницу</button>
      <a href="/">Вернуться на главную →</a>
    </div></div>
  }
}
createRoot(document.getElementById('root')).render(<Recovery><Entry/></Recovery>)
