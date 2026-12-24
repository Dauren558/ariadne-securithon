import React,{useEffect,useState,useRef} from 'react'
import {time,code,duration,verdict,severity,icon,api,rules,probes} from './common'
import {ArrowUpRight,ChevronRight,Play,Download,Check,SlidersHorizontal,ArrowRight,ChevronDown,TriangleAlert,FileCheck2,HelpCircle} from 'lucide-react'
import Confidence from './Confidence'
import Glyph from './visual/Glyph'
import {download} from './atlas'

const nav=[['home','Главная','/'],['case','Дела','/?page=case'],['bank','Данные банка','/?source=bank'],['studio','Источники','/?source=office']]
const casePages=['overview','case','tables']
const verdicts={...verdict,false_positive:'Ложное срабатывание',review:'Нужна проверка'}
const labels={all:'Все сигналы',attack:'Атаки',review:'На проверку',false_positive:'Ложные'}
const scenario={transfer:'Выгрузка',change:'Конфигурация',access:'Вход'}
const stateTitle={new:'Новое',working:'В работе',escalated:'Передано',closed:'Закрыто'}

export function Navigation({page,go,count,lab,busy,locked,logout,help}){
 const [menu,show]=useState(false)
 useEffect(()=>{
  if(!menu)return
  const close=e=>{if((e.type==='keydown'&&e.key==='Escape')||(e.type==='pointerdown'&&!e.target.closest('.ar-tools')))show(false)}
  document.addEventListener('keydown',close);document.addEventListener('pointerdown',close)
  return()=>{document.removeEventListener('keydown',close);document.removeEventListener('pointerdown',close)}
 },[menu])
 function link(e,k){
  if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return
  e.preventDefault();show(false);go(k)
 }
 return <div className="ar-bar">
  <a className="ar-skip" href="#work-area">Перейти к содержимому</a>
  <div className="ar-top">
   <a className="ar-brand" href="/" onClick={e=>link(e,'home')} aria-label="Ariadne, главная"><img src="/mark.svg?v=ocean" alt="" width="32" height="31"/>Ariadne</a>
   <nav aria-label="Основные разделы">
    {nav.map(([k,name,href])=><a key={k} href={href} onClick={e=>link(e,k)} aria-current={page===k||k==='case'&&casePages.includes(page)?'page':undefined}>{name}{k==='case'&&count>0&&<small>{count}</small>}</a>)}
   </nav>
   <div className="ar-tail">
    {busy&&page!=='home'&&page!=='demo'&&<button className="ar-job" onClick={()=>go('home')}>Разбор {busy.index}/{busy.total}</button>}
    <a className="ar-mobile" href="/?mobile=1"><Glyph name="bank" size={17}/>Нить Банк<ArrowUpRight size={14}/></a>
    <button className="ar-help" aria-label="Как это работает" title="Как это работает" onClick={help}><HelpCircle size={19}/><span>Как это работает</span></button>
    <div className="ar-tools">
     <button className="ar-user" aria-expanded={menu} aria-label="Меню аналитика" onClick={()=>show(!menu)}><span>АН</span><ChevronDown size={14}/></button>
     {menu&&<div className="ar-dropdown" onClick={()=>show(false)}>
      <strong>Аналитик</strong><small>{locked?'Вход выполнен':'Локальный учебный стенд'}</small>
      <button onClick={help}>Как пользоваться</button>
      <button onClick={()=>go('overview')}>Статистика дел</button>
      <button onClick={()=>go('tables')}>Таблицы стенда</button>
      <button disabled={!!busy} onClick={lab}>Новый сценарий</button>
      {locked&&<button onClick={logout}>Завершить сеанс</button>}
     </div>}
    </div>
   </div>
  </div>
 </div>
}

function Outcome({value,short}){
 const Icon=value==='attack'?TriangleAlert:value==='review'?HelpCircle:FileCheck2
 return <span className={'hm-verdict '+value}><Icon size={15} aria-hidden="true"/>{short?verdict[value]:verdicts[value]}</span>
}

function Speed({cases,current,onSelect}){
 const recent=cases.slice(0,18).reverse()
 const max=Math.max(...cases.map(c=>c.elapsed_ms))
 const delta=recent.length>1?236/(recent.length-1):0
 const points=recent.map((c,i)=>[recent.length===1?120:10+i*delta,44-(c.elapsed_ms/Math.max(...recent.map(c=>c.elapsed_ms),1))*34])
 if(!cases.length)return <div className="hm-speed"><b>До 60 секунд</b><span>Лимит на один вердикт</span></div>
 const trace=points.map(([x,y],i)=>(i?'L':'M')+x+' '+y).join(' ')
 return <div className="hm-speed">
  <div><span>Самый долгий разбор</span><b className={max>60000?'slow':''}>{duration(max)} <small>из 60 с</small></b></div>
  <svg width="258" height="54" viewBox="0 0 258 54" role="img" aria-label={'Длительность разбора последних дел, максимум в выборке '+duration(max)}>
   <defs><linearGradient id="hm-fill" x1="0" x2="0" y1="0" y2="1"><stop stopColor="#00d4ff" stopOpacity=".36"/><stop offset="1" stopColor="#00d4ff" stopOpacity="0"/></linearGradient></defs>
   <path d="M10 44H246M10 27H246M10 10H246" stroke="#7998c5" strokeDasharray="2 5" opacity=".45"/>
   <path d={trace+' L'+points.at(-1)[0]+' 53 L'+points[0][0]+' 53 Z'} fill="url(#hm-fill)"/>
   <path d={trace} fill="none" stroke="#37d8ff" strokeWidth="2.1" strokeLinejoin="round"/>
   {points.map(([x,y],i)=><g key={recent[i].id} onClick={()=>onSelect(recent[i].id)}>
    <circle cx={x} cy={y} r={current===recent[i].id?4.5:2.8} fill={current===recent[i].id?'white':'#142d4e'} stroke="#47deff" strokeWidth="2"/>
    <circle cx={x} cy={y} r="9" fill="transparent" style={{cursor:'pointer'}}><title>{code(recent[i].number)} · {duration(recent[i].elapsed_ms)}</title></circle>
   </g>)}
  </svg>
 </div>
}

function Reading({data,open,inspect,ask,single=false}){
 if(!data)return <div className="hm-loading" role="status">Читаю материалы дела…</div>
 const facts=data.evidence.map(ref=>data.observations.find(o=>o.ref===ref)).filter(Boolean)
 return <div className="hm-reading">
   <div className="hm-overline"><span>Дело {code(data.number)}</span><span>{data.alert.node}</span><span>{time(data.alert.occurred_at)}</span>
    <a className="hm-download" href={'/api/cases/'+data.alert.id+'/trace'} download title="Скачать журнал шагов" aria-label="Скачать журнал в JSONL"><Download size={15}/> JSONL</a>
   </div>
   <h2>{data.title}</h2>
   <div className="hm-result"><Outcome value={data.verdict}/><span>Уровень угрозы · {({critical:"критический",high:"высокий",medium:"средний",low:"низкий"})[data.severity]}</span></div>
   <p className="hm-reason">{data.reason}</p>
   <div className="hm-runtime"><span>{data.environment==='simulated'||data.observations.some(o=>o.source?.startsWith('demo.'))?'Симуляция датчиков':'Учебный процесс и сеть'}</span>
    <span>{data.model?.state==='used'?'Модель · '+data.model.name:data.model?.state==='fallback'?'Резервный план · модель не ответила':'Планировщик без модели'}</span></div>
   {data.deliveries?.some(r=>!r.tx)&&<button className="hm-missing" onClick={()=>inspect(data.observations.find(o=>o.probe==='receipt'))}>Нет номера в квитанции · Сверить отправку <ChevronRight size={15}/></button>}
   <div className="hm-facts" aria-label="Источники вывода">{facts.map(f=><button key={f.ref} onClick={()=>inspect(f)} title={f.summary}><i data-state={f.state}/>{f.label}<ArrowUpRight size={12}/></button>)}</div>
   {data.observations.some(o=>o.state==="unknown")&&<p className="hm-gap">Не удалось проверить · {data.observations.filter(o=>o.state==="unknown").map(o=>o.label).join(", ")}</p>}
   {!single&&<Confidence key={data.alert.id} data={data} inspect={inspect} compact/>}
   <div className="hm-next"><strong>Рекомендация</strong><p>{data.verdict==='attack'?(data.response?'Тестовый сеанс завершён. ':'Сверьте доказательства и решите, завершать ли тестовый сеанс на '+data.alert.node+'. ')+data.actions.slice(1).join(' '):data.actions.join(' ')}</p>
    {data.verdict==='attack'&&!data.response&&<small>Сеанс продолжит работу до вашего подтверждения в деле.</small>}
   </div>
   <div className="hm-open"><button className="hm-button" onClick={open}>Открыть дело <ArrowRight size={16}/></button><button onClick={ask}><Glyph name="chat" size={16}/>Спросить по делу</button></div>
   <details className="hm-origin"><summary>Как агент выбрал проверки · {data.observations.length} за {duration(data.elapsed_ms)}</summary>
    <p>{data.model.state==='used'?'Модель предложила проверить версию «'+data.model.alternative+'». Предложенный источник — '+probes[data.model.check]+'.':'Агент составил план по правилам.'} Вывод основан на записях из доступных источников.</p>
    {data.trace.filter(s=>s.kind==='plan').map(s=><div key={s.seq}><b>{s.title}</b> · {s.why}</div>)}
   </details>
 </div>
}

const Compare=React.lazy(()=>import('./Compare'))
function Summary({list,select}){
 const [comparing,compare]=useState(false)
 const pairs={}
 for(const c of list){
  if(pairs[c.rule]||c.verdict!=='attack')continue
  const other=list.find(b=>c.rule===b.rule&&c.node===b.node&&b.verdict==='false_positive')
  if(other)pairs[c.rule]=[c,other]
 }
 const [saving,set]=useState(false),[error,fail]=useState('')
 async function exportTrace(){
  set(true);fail('')
  try{
   const steps=[]
   for(const entry of list){
    const res=await fetch('/api/cases/'+entry.id+'/trace')
    if(!res.ok)throw Error('Не удалось прочитать журнал '+code(entry.number))
    steps.push(...(await res.text()).trim().split('\n').map(s=>JSON.parse(s)))
   }
   download(steps,'ariadne-'+list.length+'-cases.jsonl',true)
  }catch(e){fail(e.message)}finally{set(false)}
 }
 return <>
 {comparing&&Object.keys(pairs).length>0&&<React.Suspense fallback={<div className="hm-loading" role="status">Открываю сравнение…</div>}><Compare {...{pairs,select,Outcome,scenario}} close={()=>compare(false)}/></React.Suspense>}
 <div className="hm-export"><span>Показано дел · {list.length}</span>
  {Object.keys(pairs).length>0&&<button className="hm-compare" onClick={()=>compare(true)}>Сравнить похожие сигналы <ArrowRight size={14}/></button>}
  <button disabled={saving} onClick={exportTrace}><Download size={15}/>{saving?'Собираю журналы…':'Скачать шаги JSONL'}</button>{error&&<span role="alert">{error}</span>}</div>
 <div className="hm-matrix">
  <div className="hm-summary-row hm-legend"><span>Сигнал</span><span>Вердикт</span><span>Основание</span><span>Рекомендация</span><span>Время</span></div>
  {list.map(c=><button className="hm-summary-row" key={c.id} onClick={()=>select(c.id)}>
   <span><strong>{scenario[c.rule]}</strong><small>{code(c.number)} · {c.node}</small><span className="hm-row-link">Открыть разбор ›</span></span>
   <span><Outcome value={c.verdict} short/><small>{severity[c.severity]}</small></span>
   <span>{c.reason}</span><span>{c.responded?'Тестовый сеанс завершён.':c.verdict==='attack'?'Проверить доказательства и решить, завершать ли сеанс на '+c.node+'.':c.recommendation}</span><strong>{duration(c.elapsed_ms)}</strong>
  </button>)}
 </div></>
}

export default function Home({cases,data,select,open,ask,inspect,lab,run,demo,loading,busy,live,series,help,go,hosted,restoreSeries}){
 const [filter,setFilter]=useState(history.state?.filter||'all'),[query,search]=useState(history.state?.query||''),[view,setView]=useState(history.state?.view||'list')
 const [batch,setBatch]=useState(history.state?.batch??!!series)
 const [local,pick]=useState(null)
 const chosen=useRef(null)
 const current=batch&&series?series.ids.map(id=>cases.find(c=>c.id===id)).filter(Boolean):cases
 const filtered=current.filter(c=>(filter==='all'||filter===c.verdict)&&[code(c.number),c.node,c.title,c.reason,verdicts[c.verdict]].join(' ').toLowerCase().includes(query.toLowerCase().trim()))
 const active=filtered.find(c=>c.id===data?.alert.id)||filtered[0]
 const matched=data?.alert.id===active?.id?data:local?.alert.id===active?.id?local:null
 useEffect(()=>{
   const row=chosen.current
   if(!row)return
   const list=row.parentElement
   const top=row.getBoundingClientRect().top-list.getBoundingClientRect().top
   if(top<0||top+row.offsetHeight>list.clientHeight)list.scrollTop+=top-36
 },[active?.id,view])
 useEffect(()=>{if(active)window.history.replaceState({...window.history.state,active:active.id,filter,query,view,batch},'')},[active?.id,filter,query,view,batch])
 const reads=live?.alert?.id===busy?.id?live?.steps?.filter(s=>s.kind==='read')||[]:[]
 const lastRead=reads.at(-1)
 useEffect(()=>{
  let valid=true
  if(active&&active.id!==data?.alert.id)api('cases/'+active.id).then(d=>{if(valid)pick(d)}).catch(()=>{})
  return()=>{valid=false}
 },[active?.id,data?.alert.id])
 useEffect(()=>{if(series&&(!history.state?.view||busy)){setBatch(true);setFilter('all');search('');setView(series.total>1?'summary':'list')}},[series?.started])
 function choose(id){
  select(id);setView('list')
  requestAnimationFrame(()=>{const small=window.matchMedia('(max-width:770px)').matches
   const el=document.querySelector(small?'.hm-detail':'.hm-list [aria-pressed=true]')
   el?.scrollIntoView({block:small?'start':'nearest'})})
 }
 function clear(){search('');setFilter('all')}
 function start(){run(demo)}
 const isSeries=batch&&series
 const single=isSeries&&series.total===1&&series.activity&&current.length===1&&!busy&&!query&&filter==='all'&&matched
 return <div className="hm-page">
  <div className="hm-band">
   <div className="hm-wrap">
    <div className="hm-title">
     <h1>Центр мониторинга{isSeries&&<small>{busy?'Текущий запуск':'Последний запуск'} · {current.length} из {series.total}</small>}</h1>
     <div className="hm-launch">
      <button disabled={!!busy||!demo.length} onClick={()=>lab(1)}><SlidersHorizontal size={16}/>Свой сценарий</button>
      <button className="hm-button" disabled={!!busy||!demo.length} onClick={start}><Play size={15} fill="currentColor"/>{busy?'Идёт разбор…':'Запустить 6 сценариев'}</button>
     </div>
    </div>
    <div className="hm-demo">
     <p>Ариадна проверяет подозрительные события, отличает атаки от обычной работы и объясняет, что делать дальше.
       {hosted&&<strong>Учебный стенд · источник указан в деле</strong>}</p>
     <a href="/?demo=1" onClick={e=>{if(!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey){e.preventDefault();go('demo')}}}>Показ по шагам <ArrowRight size={16}/></a>
    </div>
    <div className="hm-ribbon">
     <div className="hm-counts">{Object.entries(labels).map(([key,name])=><button key={key} aria-pressed={filter===key} onClick={()=>{search('');setFilter(key)}} className={key}><span><i/>{name}</span><b>{key==='all'?current.length:current.filter(c=>c.verdict===key).length}</b></button>)}</div>
     <Speed cases={current} current={active?.id} onSelect={id=>{clear();choose(id)}}/>
    </div>
   </div>
  </div>
  <div className="hm-wrap hm-body">
   <div className="hm-sheet">
    {busy&&<div className="hm-progress" role="status"><span/>Сценарий {busy.index} из {busy.total} · {rules[busy.rule]}<b>{lastRead?'Проверено источников · '+reads.length+' · '+probes[lastRead.probe]:'Собираю данные узла…'}</b><progress value={busy.index-1} max={busy.total}/></div>}
    {single?<section className="one-run" aria-label="Результат своего сценария">
      <div className="one-head"><b>Новое срабатывание · {code(matched.number)}</b><span>До получения результата · {duration(series.visibleMs?.[0]??matched.elapsed_ms)}</span>
      <button onClick={()=>lab(series.activity)}><SlidersHorizontal size={15}/>Изменить условие</button>
      {series.saved&&<button onClick={restoreSeries}>К шести делам</button>}
      <button onClick={()=>{setBatch(false);clear()}}>Все дела</button></div>
      <div className="one-grid">
       <Reading data={matched} single open={()=>open(active.id)} ask={()=>ask(active.id)} inspect={f=>inspect(f,matched)}/>
       <Confidence key={matched.alert.id} data={matched} inspect={f=>inspect(f,matched)}/>
      </div></section>:(cases.length||busy)?<>
     <div className="hm-toolbar">
      <h2>{isSeries?(busy?'Текущий запуск':series.ids.length<series.total?'Готово '+series.ids.length+' из '+series.total:'Последний запуск'):'Срабатывания'}</h2>
      {series&&<button className="hm-batch" onClick={()=>{setBatch(!batch);clear()}}>{batch?'Все дела':'К запуску'}<ChevronRight size={14}/></button>}
      <div className="hm-modes">
       <button aria-pressed={view==='list'} onClick={()=>setView('list')}>Разбор</button>
       <button aria-pressed={view==='summary'} onClick={()=>setView('summary')}>Сводка</button>
      </div>
      <label className="hm-search"><Glyph name="search" size={16}/><input type="search" aria-label="Поиск по срабатываниям" placeholder="Номер, узел или сигнал…" value={query} autoComplete="off" onChange={e=>search(e.target.value)}/></label>
     </div>
     {filtered.length?view==='summary'?<Summary list={filtered} select={choose}/>:<div className="hm-grid">
       <div className="hm-list">
        <div className="hm-row hm-legend"><span>Время</span><span>Сигнал и узел</span><span>Вердикт</span><span>Разбор</span></div>
        {filtered.map(c=>{
         const Icon=icon[c.rule]
         return <button key={c.id} ref={active?.id===c.id?chosen:null} className="hm-row" aria-pressed={active?.id===c.id} onClick={()=>choose(c.id)}>
          <span><time dateTime={c.at}>{time(c.at)}</time><small>{code(c.number)}</small></span>
          <span className="hm-case-label"><Icon size={18}/><span><strong>{c.title}</strong><small>{c.node}{c.state!=='new'?' · '+stateTitle[c.state]:''}</small></span></span>
          <span><Outcome value={c.verdict} short/></span>
          <span>{duration(c.elapsed_ms)}</span><ChevronRight size={16}/>
         </button>
        })}
       </div>
       <div className="hm-detail" aria-live="polite"><Reading data={matched} open={()=>open(active.id)} ask={()=>ask(active.id)} inspect={f=>inspect(f,matched)}/></div>
      </div>:<div className="hm-loading">{busy?'Жду первый результат…':'Совпадений нет.'}{!busy&&<button onClick={clear}>Сбросить фильтры</button>}</div>}
    </>:loading?<div className="hm-loading" role="status">Загружаю дела…</div>:<div className="hm-intro">
     <div><h2>Какие тревоги требуют вмешательства?</h2><p>Запустите три пары учебных сигналов. Ариадна проверит программы, соединения, входы и файлы. В сводке вы увидите, почему одна выгрузка оказалась резервной копией, а другая — атакой.</p>
     <button className="hm-batch" onClick={help}>Показать, как проходит расследование <ArrowRight size={16}/></button></div>
     <div>{Object.entries(rules).map(([r,name],i)=>{const Icon=icon[r];return <button key={r} onClick={()=>lab(i*2+1)}><Icon size={20}/>Настроить · {name}<ChevronRight size={16}/></button>})}</div>
    </div>}
   </div>
   <div className="hm-footer"><button onClick={help}><HelpCircle size={15}/>Справочник по разделам</button><span>Учебные данные</span><a href="/?source=bank&view=live">Входы и переводы банка <ArrowUpRight size={15}/></a><button onClick={()=>go('overview')}>Статистика дел <Glyph name="analysis" size={16}/></button></div>
  </div>
 </div>
}
