import React,{useEffect,useRef,useState} from 'react'
import {api,Modal} from './common'
import {download,field} from './atlas'
import Bank from './Bank'
import Activity from './Activity'
import './visual/revision.css'
import ChatResult from './visual/ChatResult'
import Glyph from './visual/Glyph'
import './workspace.css'

const RevisionDesk=React.lazy(()=>import('./visual/RevisionDesk'))
const roles={'bank':'Аналитик банка','bank:branch':'Отделение Алматы','bank:review':'Аудитор'}
const views={chat:'Диалог',live:'Входы и переводы',operations:'Операции',revision:'Пересмотр'}
const mark='/mark.svg?v=ocean'
const fmt=v=>v?.toLocaleString('ru-RU')??'…'
const clock=ms=>ms>=1000?(ms/1000).toLocaleString('ru-RU',{maximumFractionDigits:1})+' с':fmt(Math.round(ms))+' мс'
const query=()=>new URLSearchParams(location.search)
const profileQuery=profile=>'?profile='+encodeURIComponent(profile)
const names={id:'Номер',kind:'Событие',status:'Статус',description:'Описание',amount:'Сумма',target_branch:'Город получателя',denial:'Причина отказа',from_account:'Списание',to_account:'Зачисление',opening:'Начальный остаток',delta:'Изменение',reserved:'Резерв',available:'Доступно',person:'Имя',actor:'Сотрудник',event:'Операция',at:'Время',branch:'Отделение',decision:'Разрешение',day:'Дата',value:'Значение',grant_id:'Право',resource:'Тип',action:'Действие',currency:'Валюта',balance:'Остаток',role:'Должность',client:'Клиент',account:'Счёт'}
const labels={yes:'Подтверждено',no:'Не подтвердилось',unknown:'Недостаточно данных'}
const title=k=>names[k]||field(k)
const pathFor=(view,thread,profile)=>{
 const url=new URL(location.href)
 url.searchParams.set('source',profile)
 url.searchParams.set('view',view)
 if(thread)url.searchParams.set('thread',thread)
 else url.searchParams.delete('thread')
 window.history.replaceState({},'',url)
}

async function stream(payload,key,signal,progress){
 const headers={'Content-Type':'application/json','X-Episteme':'local'}
 if(key&&payload.provider==='claude')headers['X-Claude-Key']=key
 const response=await fetch('/api/dialog/stream',{method:'POST',headers,body:JSON.stringify(payload),signal})
 if(response.status===401)window.dispatchEvent(new Event('operator-expired'))
 if(!response.ok)throw Error('Не удалось отправить вопрос. Проверьте профиль и длину текста.')
 const reader=response.body.pipeThrough(new TextDecoderStream()).getReader()
 let buffer=''
 for(;;){
   const {done,value}=await reader.read()
   if(done)break
   const lines=(buffer+value).split('\n')
   buffer=lines.pop()
   for(const line of lines){
     if(!line.trim())continue
     const msg=JSON.parse(line)
     if(msg.type==='step')progress(msg.step)
     if(msg.type==='answer')return msg.turn
     if(msg.type==='error')throw Error(msg.message)
   }
 }
 throw Error('Соединение прервалось. Откройте диалог заново, чтобы проверить последний ответ.')
}

function Settings({providers,engine,apply,close}){
 const [provider,set]=useState(engine.provider),[key,token]=useState(engine.key)
 return <Modal title="Как отвечает аналитик" close={close}>
  <div className="bw-settings">
   {[
     ['local','Qwen на этом компьютере',providers.local?'Используется для сложных вопросов и выбора следующих проверок. Данные остаются здесь.':'Модель не найдена в Ollama. Доступны прямые запросы к банку.'],
     ['rules','Только запросы к банку','Расчёты, выборки, связи и проверки прав без языковой модели.'],
     ['claude','Claude через API','В Anthropic уйдут вопрос, контекст диалога и часть прочитанных учебных записей. API оплачивается отдельно.']
   ].filter(([v])=>import.meta.env.VITE_HOSTED!=='1'||v==='rules'||(v==='claude'&&providers.cloud)).map(([v,t,d])=><label key={v}><input type="radio" name="ai-engine" value={v} checked={provider===v} disabled={v==='claude'&&!providers.enabled} onChange={()=>set(v)}/><span><b>{t}</b>{d}</span></label>)}
   {provider==='claude'&&<div className="bw-key"><b>{providers.cloud_name}</b>{providers.cloud?'Ключ задан на сервере.':<><input type="password" aria-label="Ключ API Anthropic" placeholder="Ключ API Anthropic" autoComplete="off" value={key} onChange={e=>token(e.target.value)}/>Ключ хранится только в памяти до смены модели или закрытия страницы.</>}</div>}
   <button className="bw-solid" disabled={provider==='claude'&&(!providers.enabled||(!providers.cloud&&!key.trim()))} onClick={()=>{apply({provider,key:provider==='claude'?key.trim():''});close()}}>{provider==='claude'?'Включить отправку в Claude':'Применить'}</button>
  </div>
 </Modal>
}

function Evidence({data,close,open}){
 if(data.trace)return <Modal title="Ход проверки" close={close} wide><div className="bw-proof">
  <div className="bw-metadata">{data.via} · {clock(data.elapsed_ms)}<button onClick={()=>download(data.trace,'ariadne-'+data.id+'.jsonl',true)}>Скачать журнал JSONL</button></div>
  {data.trace.map(s=><div key={s.seq} className="bw-line"><code>{clock(s.elapsed_ms)}</code><span>{s.step}<small>{s.detail||s.goal}</small></span></div>)}
  {data.checks.map(c=><button className="bw-link" key={c.id} onClick={()=>open(c)}><Glyph name="operations"/>{c.id}. {c.title}<Glyph name="arrow"/></button>)}
 </div></Modal>
 const columns=data.columns||Object.keys(data.rows[0]||{})
 return <Modal title={data.title} close={close} wide><div className="bw-proof">
  <p>{data.goal}</p>
  <div className="bw-metadata">{data.table} · {data.truncated?'Часть результата · ':''}{fmt(data.rows.length)} строк<button onClick={()=>download(data,'ariadne-query.json')}>Скачать JSON</button></div>
  <div className="bw-table"><table><thead><tr>{columns.map(k=><th key={k} title={k}>{title(k)}</th>)}</tr></thead><tbody>{data.rows.map((r,i)=><tr key={i}>{columns.map(k=><td key={k}>{r[k]===null?'—':typeof r[k]==='object'?JSON.stringify(r[k]):String(r[k])}</td>)}</tr>)}</tbody></table></div>
  {(data.script||data.sql||data.spec)&&<details><summary>Выполненный запрос</summary><pre>{[data.script,data.sql,data.params?.length?JSON.stringify(data.params):'',!data.sql&&data.spec?JSON.stringify(data.spec,null,2):''].filter(Boolean).join('\n\n')}</pre></details>}
 </div></Modal>
}

function Answer({turn:t,last,send,open,inspect,revisit,showTable}){
 const c=t.checks.find(v=>v.id===t.primary)
 return <article className="bw-turn">
   <div className="bw-user">{t.question}</div>
   <div className="bw-author"><img width="20" alt="" src={mark}/>Ариадна <small>{t.via} · {clock(t.elapsed_ms)}</small></div>
   <div className="bw-copy">{t.answer}</div>
   {t.warning&&<p className="bw-warning">{t.warning}</p>}
   {!t.graph&&c&&<ChatResult check={c} onAsk={send} onDetails={open}/>}
   {t.hypotheses.length>0&&<div className="bw-facts">{t.hypotheses.map((h,i)=><details key={i}>
     <summary><i className={h.status}/><span>{h.title}</span><small>{labels[h.status]}</small></summary>
     <p>{h.detail}</p>
     {h.refs.map(id=>t.checks.find(x=>x.id===id)).filter(Boolean).map(r=><button key={r.id} onClick={()=>open(r)}>{r.title} ↗</button>)}
   </details>)}</div>}
   {t.action&&<p className="bw-next"><b>Дальше</b> {t.action}</p>}
   <div className="bw-links">
    {t.graph?.event&&<button onClick={()=>inspect(t.graph.event)}><Glyph name="operations"/>Путь {t.graph.event}</button>}
    {!t.graph&&c?.table_script&&<button onClick={()=>showTable(c.table_script)}><Glyph name="operations"/>Открыть весь список</button>}
    {t.revision&&<button onClick={()=>revisit(t.revision.document)}><Glyph name="revision"/>Открыть пересмотр</button>}
    <button onClick={()=>open(t)}><Glyph name="steps"/>Ход проверки · {t.trace.length}</button>
    {c&&<button onClick={()=>open(c)}>Данные и запрос</button>}
   </div>
   {last&&<div className="bw-more">{t.followups.map(q=><button key={q} onClick={()=>send(q)}>{q}<Glyph name="arrow" size={14}/></button>)}</div>}
 </article>
}

function Welcome({brief,send,children}){
 const days=brief?.days||[],max=Math.max(1,...days.map(r=>r.value))
 return <div className="bw-welcome">
  <div className="bw-kicker"><span/> Учебный банк <em>/</em> 18–24 декабря</div>
  <h1>Что проверить в банке?</h1>
  {children}
  <div className="bw-examples">
   {[
    ['Какие операции стоит проверить в первую очередь?',fmt(brief?.counts.access_path)+' операций','overview'],
    ['Где больше всего операций без квитанции?',fmt(brief?.missing)+' без квитанции','analysis'],
    ['Последняя квитанция','По времени','steps'],
    ['Кто сегодня входил в клиентский банк?','Входы за день','bank']
   ].map(([q,n,icon],i)=><button onClick={()=>send(q)} key={q}><Glyph name={icon} size={19}/><span>{q}</span>
    {!i&&<svg width="42" height="24" viewBox="0 0 42 24" aria-label="Число операций по дням">{days.map((r,j)=><rect key={j} x={j*6} width="4" y={23-21*r.value/max} height={21*r.value/max} rx="1" fill="currentColor"><title>{r.day} · {fmt(r.value)}</title></rect>)}</svg>}
    <small>{n}</small><Glyph name="arrow" size={15}/></button>)}
  </div>
 </div>
}

export default function BankWorkspace({fixed}){
 const [profile,change]=useState(()=>fixed||(Object.hasOwn(roles,query().get('source'))?query().get('source'):'bank'))
 const [view,select]=useState(()=>Object.hasOwn(views,query().get('view'))?query().get('view'):'chat')
 const [target,inspect]=useState(()=>{
   if(view!=='operations')return null
   if(profile==='bank:branch'||query().get('sort')!=='person')return {}
   return {script:'FROM access_path | ORDER BY person '+(query().get('dir')==='desc'?'DESC':'ASC')+' | LIMIT 30'}
 }),[doc,revisit]=useState(null)
 const [thread,setThread]=useState(()=>query().get('thread')),[items,setItems]=useState([]),[list,threads]=useState([])
 const [brief,summary]=useState(null),[error,fail]=useState(''),[text,edit]=useState('')
 const [pending,wait]=useState(null),[step,progress]=useState(null),[loading,busy]=useState(!!thread)
 const [history,toggle]=useState(false),[dialog,modal]=useState(null)
 const [providers,available]=useState({}),[engine,apply]=useState({provider:'local',key:''})
 const input=useRef(),bottom=useRef(),current=useRef(),seq=useRef(0)
 const last=items.at(-1),started=items.length>0||!!pending
 const mode=engine.provider==='claude'?'Claude · Anthropic':engine.provider==='local'&&providers.local?'Qwen · локально':'Прямые запросы'
 function refresh(p=profile){
  const id=seq.current
  api('dialog/list'+profileQuery(p)).then(r=>{if(seq.current===id)threads(r)}).catch(e=>{if(seq.current===id)fail(e.message)})
 }
 function reset(){
  seq.current++;current.current?.abort();current.current=null
  fail('');wait(null);progress(null);setThread(null);setItems([]);edit('');toggle(false);busy(false);modal(null)
 }
 function switchProfile(p){
  if(fixed||p===profile)return
  reset();threads([]);summary(null);inspect(null);change(p);apply({provider:'local',key:''})
 }
 function fresh(){reset();select('chat');requestAnimationFrame(()=>input.current?.focus())}
 function restore(id){
  reset();setThread(id);busy(true)
  const n=seq.current
  api('dialog/get/'+encodeURIComponent(id)+profileQuery(profile)).then(res=>{if(seq.current===n)setItems(res.items)})
    .catch(e=>{if(seq.current===n){fail(e.message);setThread(null)}}).finally(()=>{if(seq.current===n)busy(false)})
 }
 useEffect(()=>{
  let live=true
  if(thread)restore(thread)
  refresh()
  api('dialog/brief'+profileQuery(profile)).then(r=>live&&summary(r)).catch(e=>live&&fail(e.message))
  api('dialog/providers').then(r=>{if(live){available(r);if(r.default_cloud)apply({provider:'claude',key:''});else if(!r.enabled||import.meta.env.VITE_HOSTED==='1')apply({provider:'rules',key:''})}}).catch(()=>{})
  return ()=>{live=false;seq.current++;current.current?.abort()}
 },[profile])
 useEffect(()=>{pathFor(view,thread,profile)},[view,thread,profile])
 useEffect(()=>{
  if(view!=='chat')return
  requestAnimationFrame(()=>{bottom.current?.scrollIntoView({block:'end'});if(matchMedia('(pointer:fine)').matches)input.current?.focus({preventScroll:true})})
 },[items,pending,view,loading])
 useEffect(()=>{
  const el=input.current
  if(el){el.style.height='auto';el.style.height=Math.min(el.scrollHeight+2,136)+'px'}
 },[text,view])
 useEffect(()=>{
  function key(e){
    if(view!=='chat'||dialog)return
    if(e.key==='Escape')toggle(false)
    if((e.ctrlKey||e.metaKey)&&e.key==='k'&&input.current?.getClientRects().length){e.preventDefault();input.current.focus()}
  }
  window.addEventListener('keydown',key);return()=>window.removeEventListener('keydown',key)
 },[view,dialog])
 async function send(value,focus=null,start=false){
  const q=value.trim()
  if(!q||(!start&&(current.current||loading)))return
  if(start)fresh()
  const id=seq.current,controller=new AbortController()
  current.current=controller
  fail('');progress(null);wait(q);edit('');toggle(false)
  try{
   const data=await stream({text:q,profile,thread:start?null:thread,after:start?0:items.length,focus,provider:engine.provider},engine.key,controller.signal,s=>{if(id===seq.current)progress(s)})
   if(seq.current!==id)return
   setThread(data.thread);setItems(old=>[...old,data]);refresh()
  }catch(e){
    if(seq.current===id){edit(q);if(e.name!=='AbortError')fail(e.message);refresh()}
  }finally{if(seq.current===id){wait(null);current.current=null}}
 }
 const close=()=>modal(null)
 const compose=<form className="bw-compose" onSubmit={e=>{e.preventDefault();send(text)}}>
   {last?.context?.length>0&&<div className="bw-context" title="Уточнения учитывают эту выборку">В контексте <span>{last.context.join(' · ')}</span></div>}
   <textarea rows="1" ref={input} aria-label="Вопрос по банку" maxLength={2000} placeholder={started?'Задайте уточняющий вопрос…':'Спросите о сотруднике, операции или правах доступа…'} value={text} onChange={e=>edit(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();send(text)}}}/>
   <div><button type="button" title="Настроить модель" onClick={()=>modal('model')}><Glyph name="settings" size={16}/>{mode}</button>
    {!text&&!pending&&<kbd>Ctrl K</kbd>}
    {pending?<button type="button" aria-label="Остановить" className="bw-send" onClick={()=>current.current?.abort()}>■</button>:<button type="submit" aria-label="Задать вопрос" className="bw-send" disabled={!text.trim()||loading}><Glyph name="send" size={20}/></button>}
   </div>
 </form>
 const navigateEvent=event=>{inspect({event,key:Date.now()});select('operations')}
 const showTable=script=>{inspect({script,key:Date.now()});select('operations')}
 return <div className="bw">
  <div className="bw-nav">
   {view==='chat'&&<button aria-label="История диалогов" className="bw-toggle" onClick={()=>toggle(!history)}><Glyph name="menu"/></button>}
   {Object.entries(views).map(([v,n])=><button className={view===v?'selected':''} key={v} aria-pressed={view===v} onClick={()=>{if(v==='operations'&&!target)inspect({});select(v)}}><Glyph name={v==='live'?'history':v}/>{n}</button>)}
   {(view==='chat'||view==='live')&&<label title="Доступ к данным"><select disabled={!!fixed} title={fixed?"Профиль назначен на сервере":undefined} aria-label="Профиль банка" value={profile} onChange={e=>switchProfile(e.target.value)}>{Object.entries(roles).map(([p,n])=><option key={p} value={p}>{n}</option>)}</select></label>}
  </div>
  <div className="bw-main">
    {(view==='operations'||target)&&<div hidden={view!=='operations'} className="bw-ops"><Bank fixed={fixed} key={profile+(target?.key||'')} initialProfile={profile} onProfile={switchProfile} initialEvent={target?.event} initialScript={target?.script} onAsk={(q,e)=>send(q,e,true)}/></div>}
    {view==='live'&&<Activity key={profile} profile={profile} ask={q=>send(q,null,true)} showTable={showTable}/>}
    {view==='revision'&&<React.Suspense fallback={<div role="status" className="hm-loading">Открываю реестр…</div>}>
     <RevisionDesk initialDocument={doc} onAsk={q=>send(q,null,true)}/>
    </React.Suspense>}
    {view==='chat'&&<div className="bw-chat">
      {history&&<button className="bw-shade" aria-label="Скрыть историю" onClick={()=>toggle(false)}/>}
      <aside className={history?'visible':''}>
       <button className="bw-new" onClick={fresh}><Glyph name="plus"/>Новый диалог</button>
       <div className="bw-label">История</div>
       <div className="bw-history">
        {list.map(r=><button key={r.id} title={r.title} onClick={()=>restore(r.id)} className={r.id===thread?'selected':''}><span>{r.title}</span><small>{r.turns}</small></button>)}
        {!list.length&&<p>Здесь сохранятся ваши диалоги в этом профиле.</p>}
       </div>
       <div className="bw-aside-foot"><Glyph name="bank"/><div>Учебный банк<small>{fmt(brief?.counts.branches)} отделений · {fmt(brief?.counts.employees)} сотрудников</small></div></div>
      </aside>
      <div className="bw-room">
       <div className="bw-scroll">
        {loading?<div className="bw-loading">Открываю диалог…</div>:!started?<Welcome brief={brief} send={send}>{compose}</Welcome>:
         <div className="bw-feed">{items.map(t=><Answer key={t.id} turn={t} last={t===last&&!pending} send={send} open={modal} inspect={navigateEvent} showTable={showTable} revisit={d=>{revisit(d);select('revision')}}/>)}
          {pending&&<div className="bw-pending"><div className="bw-user">{pending}</div><div className="bw-author" role="status"><img width="20" alt="" src={mark}/>{step?.step||'Читаю вопрос…'}</div></div>}
          <div ref={bottom}/>
         </div>}
       </div>
       {error&&<div className="st-err" role="alert">{error}<button onClick={()=>fail('')} aria-label="Закрыть ошибку"><Glyph name="close"/></button></div>}
       {started&&<div className="bw-dock">{compose}</div>}
      </div>
    </div>}
  </div>
  {dialog==='model'?<Settings {...{providers,engine,apply,close}}/>:dialog&&<Evidence data={dialog} open={modal} close={close}/>}
 </div>
}
