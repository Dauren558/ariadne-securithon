import React,{useRef,useEffect,useState} from 'react'
import {ArrowRight,ArrowUpRight,ChevronDown,ChevronLeft,ChevronRight,Check,Database,Download,FileSearch,FileText,Filter,Gauge,History,KeyRound,ListFilter,Maximize2,MessageCircle,Minimize2,Network,PanelLeft,RefreshCw,Route,ShieldCheck,ShieldQuestion,SquareTerminal,Table2,UserRound,X} from 'lucide-react'
import {api,Modal} from './common'
import {download,field} from './atlas'
import BankPath from './visual/BankPath'
import Glyph from './visual/Glyph'
import './bank.css'

const labels={id:'Номер',kind:'Событие',status:'Статус',description:'Описание',amount:'Сумма',from_account:'Списание',to_account:'Зачисление',opening:'Начальный остаток',delta:'Изменение',reserved:'Резерв',available:'Доступно',event:'Операция',at:'Время',actor:'Сотрудник',person:'Имя',role:'Должность',branch:'Отделение',node:'Станция',mfa:'Второй фактор',managed:'Под управлением',resource:'Тип документа',client:'Клиент',account:'Счёт',action:'Действие',grant_id:'Разрешение',revoked_at:'Отозвано',decision:'Право на момент операции',balance:'Остаток',currency:'Валюта',alias:'Имя клиента',region:'Филиал',segment:'Сегмент',platform:'Система',accepted_at:'Получено'}
const profiles={'bank':'Аналитик банка','bank:branch':'Отделение Алматы','bank:review':'Аудитор'}
const keys={employees:'actor',devices:'node',sessions:'session',processes:'run_id',entitlements:'grant_id',documents:'document',access_log:'event',receipts:'event',accounts:'account',customers:'client',branches:'branch'}
const status={allowed:'Действовало',expired:'Срок истёк',revoked:'Отозвано',outside:'Вне условий',no_grant:'Нет ссылки'}
const filters=[['Все',''],['Срок истёк',"decision = 'expired'"],['Отозвано',"decision = 'revoked'"],['Нет ссылки',"decision = 'no_grant'"],['Вне условий',"decision = 'outside'"],['Нет квитанции','receipt IS NULL']]
const num=v=>Number(v).toLocaleString('ru-RU',{maximumFractionDigits:3})
const pathQuery=clause=>'FROM access_path'+(clause?' | WHERE '+clause:'')+' | ORDER BY event DESC | LIMIT 30'
const sortRequest=/(?:сортир|сортан|отсосртир|упорядоч|алфавит|возрастан|убыван|наоборот|обратн\w*|разверни (?:список|порядок)|от [ая] до [ая]|[ая]\s*[-–—→]\s*[ая]|сначала (?:нов|стар|ран|позд)|\bsort by\b)/i
const ordering=script=>script?.match(/\|\s*ORDER BY\s+([\w.]+)(?:\s+(ASC|DESC))?\s*(?=\||$)/i)
const withoutOrder=script=>script?.replace(/\s*\|\s*(?:ORDER BY\s+[\w.]+(?:\s+(?:ASC|DESC))?\s*\|\s*)?LIMIT\s+\d+(?:\s+OFFSET\s+\d+)?\s*$/i,'')
const title=k=>labels[k]||field(k)
const quote=v=>"'"+String(v).replaceAll("'","''")+"'"
const show=(k,v)=>v==null?'—':k==='kind'?({login:'Вход',logout:'Выход',denied:'Отказ',transfer:'Перевод'}[v]||v):k==='status'?({ok:'Успешно',denied:'Отказ'}[v]||v):k==='managed'?v?'Да':'Нет':k==='decision'?status[v]||v:typeof v==='string'&&/^\d{4}-\d\d-\d\dT/.test(v)?v.slice(8,10)+'.'+v.slice(5,7)+' '+v.slice(11,19):String(v)
const objectLinks=['event','actor','document','node','session','grant_id','run_id','receipt','account','client','branch']
function Fields({row,follow}){
 return <div className="bk-fields">{Object.entries(row).filter(([k])=>k!=='scope_id').map(([k,v])=><div key={k}><span>{title(k)}<code>{k}</code></span>{follow&&objectLinks.includes(k)&&v!=null?<button onClick={()=>follow(k,v)} title="Показать операции с этим значением">{show(k,v)}<ArrowUpRight size={13}/></button>:<b>{show(k,v)}</b>}</div>)}</div>
}

function Speed({profile,actor}){
 const [data,setData]=useState(null),[error,fail]=useState('')
 const measure=()=>{setData(null);fail('');api('bank/'+profile+'/benchmark?actor='+encodeURIComponent(actor)).then(setData).catch(e=>fail(e.message))}
 useEffect(measure,[profile,actor])
 return <div className="bk-speed">
 <p>Поиск операций сотрудника {actor} в одной локальной базе. После прогрева два способа поиска чередуются. Время включает чтение всех совпадений.</p>
 {error?<p>{error}</p>:!data?<p role="status">Сравниваю результаты…</p>:<>
 <div className="bk-factor"><b>{data.factor?num(data.factor)+'×':'—'}</b> отношение медиан за {data.repeats} пар запусков</div>
 {['Перебор строк','По индексу'].map((label,i)=>{let ms=i?data.indexed:data.scan;return <div key={label} className="bk-bar"><div>{label}<b>{num(ms)} мс</b></div><i style={{width:(100*ms/Math.max(data.scan,data.indexed)||0)+'%'}}/><small>{data.runs[i].map(num).join('   ·   ')}</small></div>})}
 <p className="bk-equal"><Check size={16}/>Все {num(data.matches)} строк совпали во всех парах. В профиле {num(data.total)} операций.</p>
 <details><summary>Запросы и планы SQLite</summary>{data.plans.map((plan,i)=><pre key={i}>{data.sql[i]}{'\n\n'}{plan.join('\n')}</pre>)}</details>
 <button className="bk-primary" onClick={measure}><RefreshCw size={15}/>Повторить замер</button></>}
 </div>
}

function Access({catalog,switchProfile}){
 return <div className="bk-perms">
 <p>Учебные профили меняют видимость данных при чтении. Их можно переключать без входа. Права сотрудников на карте рассчитываются отдельно на момент операции.</p>
 {Object.entries(profiles).map(([key,name])=><button key={key} onClick={()=>switchProfile(key)} className={catalog.profile===key?'selected':''}><KeyRound size={18}/><span><b>{name}</b>{key==='bank'?'Все отделения. Скрыты имя клиента и остаток на счёте.':key==='bank:branch'?'Только Алматы. Дополнительно скрыто имя сотрудника.':'Все синтетические данные, включая остатки и имена клиентов.'}</span>{catalog.profile===key?<Check size={16}/>:<ChevronRight size={16}/>}</button>)}
 <h3>Доступно записей · {num(catalog.total)}</h3><p>Закрытые поля исключены из схемы и недоступны в фильтрах, группировках и соединениях. Переключение профиля очистит текущую выборку.</p>
 </div>
}
function Catalog({catalog,active,open,edit,close}){
 return <div className="bk-catalog">
 <div className="bk-cap"><Database size={16}/><b>Банк</b><small>ДЕМО</small>{close&&<button aria-label="Закрыть таблицы" onClick={close}><X size={16}/></button>}</div>
 <div className="bk-total">{num(catalog.total)}<span>исходных записей</span></div>
 <div className="bk-list">{Object.entries(catalog.titles).map(([name,t],i)=><React.Fragment key={name}>
 {i===1&&<div className="bk-separator">Таблицы</div>}
 <div className={'bk-source '+(name===active?'on':'')}><button title={name} onClick={()=>open(name)}>{i===0?<Route size={16}/>:<Table2 size={14}/>}<span>{t}</span><small>{num(catalog.counts[name])}</small></button>
 <details><summary title={'Поля таблицы '+t} aria-label={'Поля таблицы '+t}><ChevronRight size={13}/></summary>
 <div><code>{name}</code>{catalog.tables[name].filter(k=>k!=='scope_id').map(k=><button key={k} title={k} onClick={()=>edit('FROM '+name+' | SELECT '+k+' | LIMIT 30')}>{title(k)}<small>{k}</small></button>)}</div></details></div></React.Fragment>)}</div>
 <div className="bk-local"><span/>{active?.startsWith('mobile_')?'Журнал мобильного банка':'Локальный снимок · 24 дек.'}</div>
 </div>
}
function Rows({r,current,select,go,graph,sort,busy}){
 const columns=graph?['at',r.rows[0]?.person?'person':'actor','branch','action','document','decision','receipt']:r.columns.filter(k=>k!=='scope_id'||r.columns.length===1)
 const body=useRef()
 useEffect(()=>{if(body.current)body.current.scrollTop=0},[r.id])
 return <div className="bk-rows" ref={body}>
  {r.rows.length?<table><thead><tr>{columns.map(k=>{
    const order=ordering(r.script),active=order?.[1].toLowerCase()===k,desc=order?.[2]?.toLowerCase()==='desc'
    const label=k==='decision'?'Разрешение':title(k)
    return <th key={k} aria-sort={active?(desc?'descending':'ascending'):'none'}>
     <button disabled={busy} title={'Сортировать весь список · '+label+' · '+(active&&!desc?'по убыванию':'по возрастанию')} onClick={()=>sort(k,active&&!desc)}>
      {label}<span aria-hidden="true">{active?(desc?'↓':'↑'):'↕'}</span>
     </button>
    </th>
   })}<th/></tr></thead>
   <tbody>{r.rows.map((row,i)=><tr key={i} className={graph&&row.event===current?.event?'selected':''} tabIndex={0} onClick={()=>select(row)}
    onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select(row)}if(['ArrowDown','ArrowUp'].includes(e.key)){e.preventDefault();const next=e.key==='ArrowDown'?1:-1;const target=r.rows[i+next];if(target){(next===1?e.currentTarget.nextElementSibling:e.currentTarget.previousElementSibling)?.focus();if(graph)select(target)}}}}>
    {columns.map(k=><td key={k} title={show(k,row[k])} className={['at','document','receipt','event','node'].includes(k)?'mono':''}>{k==='decision'?<span className={'bk-status '+row[k]}>{show(k,row[k])}</span>:k==='receipt'&&!row[k]?<span className="bk-warn">Нет записи</span>:show(k,row[k])}{k==='person'&&graph&&r.names&&<code className="bk-actor">{row.actor}</code>}</td>)}
    <td><button aria-label={'Подробности '+(row.event||i+1)} onClick={e=>{e.stopPropagation();go(row)}}><ChevronRight size={14}/></button></td>
   </tr>)}</tbody></table>:<div className="bk-empty">Нет строк по этим условиям</div>}
 </div>
}
export default function Bank({fixed,initialProfile,onProfile,onAsk,initialEvent,initialScript}){
 const [profile,setProfile]=useState(()=>{const source=initialProfile||new URLSearchParams(location.search).get('source');return Object.hasOwn(profiles,source)?source:'bank'})
 const [catalog,setCat]=useState(null),[r,result]=useState(null),[row,pick]=useState(null),[question,ask]=useState('')
 const [error,fail]=useState(''),[busy,wait]=useState(false),[dialog,modal]=useState(''),[history,records]=useState([]),[detail,details]=useState()
 const [hidden,hide]=useState(false),[expanded,grow]=useState(false),[answer,response]=useState(null),[tips,suggest]=useState(false)
 const seq=useRef(0),input=useRef(null)
 const [compact,fold]=useState(!!initialScript)
 const graph=Boolean(r?.table==='access_path'&&row?.event&&catalog?.tables?.access_path?.every(k=>k==='scope_id'||Object.hasOwn(row,k)))
 const selectedFilter=filters.find(x=>withoutOrder(r?.script)===withoutOrder(pathQuery(x[1])))
 const sort=(k,desc)=>run('Сортируй по '+k+(desc?' DESC':' ASC'),{user:true})
 const filter=where=>{
   const order=ordering(r.script)
   run(order&&catalog.tables.access_path.includes(order[1])?pathQuery(where).replace('event DESC',order[1]+' '+(order[2]||'ASC')):pathQuery(where))
 }
 function present(res,user){
   result(res);pick(res.rows[0]);response(user?res:null);grow(false)
   if(res.sort)fold(true)
   const url=new URL(location.href)
   url.searchParams.delete('sort');url.searchParams.delete('dir')
   if(/^FROM access_path \| ORDER BY person (ASC|DESC) \| LIMIT 30$/i.test(res.script)){
     url.searchParams.set('sort','person')
     if(ordering(res.script)[2].toLowerCase()==='desc')url.searchParams.set('dir','desc')
   }
   window.history.replaceState({},'',url)
 }
 async function run(text,options={}){
   if(!text.trim())return
   const sorting=options.user&&!/^\s*FROM\b/i.test(text)&&sortRequest.test(text)
   if(options.user&&onAsk&&!sorting&&!/^\s*FROM\b/i.test(text)){
     suggest(false);ask('');onAsk(text,graph?row.event:null);return
   }
   const id=++seq.current, user=!!options.user
   modal('');fail('');wait(true);suggest(false)
   try{
     const res=await api('studio/ask',{source:profile,mode:user?'investigate':'query',text,preview:!user,
       focus:user&&graph&&!sorting?row.event:null,base_script:sorting?r?.script:null,offset:options.offset??null,parent:user&&answer?.id?answer.id:null})
     if(seq.current!==id)return
     if(user){ask('');input.current?.blur()}
     input.current?.closest('.bk-work')?.scrollTo({top:0})
     if(user&&graph&&res.selected===row.event&&res.rows.length===1&&r.rows.length>1&&!/^FROM\b/i.test(text)&&!options.replace)response(res)
     else present(res,user)
   }catch(e){if(seq.current===id)fail(e.message)}finally{if(seq.current===id)wait(false)}
 }
 function switchProfile(v){
   modal('')
   if(profile===v)return
   if(onProfile)return onProfile(v)
   seq.current++;setCat(null);result(null);pick(null);response(null);details(null);records([]);ask('');setProfile(v)
   const url=new URL(location.href);url.searchParams.set('source',v);window.history.replaceState({},'',url)
 }
 useEffect(()=>{
   const id=++seq.current
   fail('')
   api('studio/catalog/'+profile).then(c=>{if(id===seq.current){setCat(c);run(initialScript||pathQuery(initialEvent?'event = '+quote(initialEvent):''))}}).catch(e=>{if(id===seq.current)fail(e.message)})
   return ()=>{seq.current++}
 },[profile])
 useEffect(()=>{function keys(e){if(e.key==='Escape'){suggest(false);if(!dialog)grow(false)}if((e.ctrlKey||e.metaKey)&&e.key==='k'&&!dialog&&input.current?.getClientRects().length){e.preventDefault();input.current.focus()}}window.addEventListener('keydown',keys);return()=>window.removeEventListener('keydown',keys)},[dialog])
 const edit=text=>{modal('');ask(text);setTimeout(()=>{input.current?.focus();suggest(false)},0)}
 const open=name=>run(name==='access_path'?pathQuery(''):'FROM '+name+(name==='access_log'?' | ORDER BY event DESC':name==='mobile_events'?' | ORDER BY id DESC':'')+' | LIMIT 30')
 const follow=(k,v)=>run(pathQuery(k+' = '+quote(v)))
 const inspect=value=>{details({row:value,table:r.table});modal('detail')}
 function select(value){if(graph){pick(value);response(null)}else inspect(value)}
 async function evidence(table){
   const k=keys[table],v=row[k]
   const state={table,row:null,loading:v!=null}
   details(state);modal('detail')
   if(v==null)return
   const id=seq.current
   const script='FROM '+table+' | WHERE '+k+' = '+quote(v)+' | LIMIT 1'
   try{const data=await api('studio/ask',{source:profile,text:script,mode:'query',preview:true})
    if(seq.current===id)details(old=>old===state?{table,row:data.rows[0],script}:old)
   }catch(e){if(seq.current===id)details(old=>old===state?{table,error:e.message}:old)}
 }
 function notebook(){
   const id=seq.current
   api('studio/history?source='+encodeURIComponent(profile)).then(data=>{if(seq.current===id){records(data);modal('history')}}).catch(e=>fail(e.message))
 }
 async function reopen(id){
   const n=++seq.current
   try{const data=await api('studio/history/'+id);if(n===seq.current&&data.source===profile){present(data,true);modal('');wait(false)}}catch(e){fail(e.message);modal('')}
 }
 if(!catalog)return <div className="bk-arrival" role="status"><img src="/mark.svg?v=ocean" width="45" alt=""/>{error||'Подготавливаю учебный банк и индексы…'}{error&&<button onClick={()=>location.reload()}>Попробовать снова</button>}</div>
 const sourceProps={catalog,active:r?.table,open,edit}
 const record=answer||r
 const samples=graph?['Объясни, что здесь произошло',row.person?'Отсортируй весь список по имени от А до Я':'Сортируй по времени по возрастанию','Сколько операций этого сотрудника?','Покажи операции без квитанции','Сколько операций по отделениям?']:['Покажи операции без квитанции','Сколько операций по отделениям?',pathQuery('')]
 const queryMode=/^\s*FROM\b/i.test(question)
 return <div className={'bk-room '+(hidden?'fold ':'')+(expanded?'full':'')}>
 <aside><Catalog {...sourceProps}/></aside>
 <div className="bk-work">
  <div className="bk-command">
   <button className="bk-toggle" title="Показать или скрыть таблицы" aria-label="Таблицы банка" onClick={()=>matchMedia('(max-width:1080px)').matches?modal('catalog'):hide(!hidden)}><PanelLeft size={17}/></button>
   <form onSubmit={e=>{e.preventDefault();if(!busy&&question.trim())run(question,{user:true});else input.current.focus()}} onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))suggest(false)}}>
    {queryMode?<SquareTerminal size={17}/>:<Glyph name="chat" size={16}/>}
    <input ref={input} value={question} className={queryMode?'mono':''} onChange={e=>{ask(e.target.value);suggest(false)}} onFocus={()=>suggest(true)} spellCheck={false} aria-label="Вопрос по банку" placeholder={graph?'Сортировка, CaseScript или вопрос об '+row.event+'…':'Вопрос по банку или запрос CaseScript…'}/>
    {!question&&<kbd>Ctrl K</kbd>}
    <button type="submit" disabled={busy} aria-label="Задать вопрос"><ArrowRight size={18}/></button>
    {tips&&!question&&<div className="bk-tips"><small>{graph?'Вопросы по выбранной операции и банку':'Что можно спросить'}</small>{samples.map(s=><button type="button" key={s} onClick={()=>run(s,{user:true})}><ArrowUpRight size={15}/>{s}</button>)}</div>}
   </form>
   <button title="История вопросов" aria-label="История вопросов" onClick={notebook}><History size={17}/></button>
   <button className="bk-profile" disabled={!!fixed} onClick={()=>modal('rights')} title="Профили доступа"><KeyRound size={15}/>{profiles[profile]}<ChevronDown size={13}/></button>
  </div>
  {busy&&<div className="bk-loading" role="status" aria-label="Читаю данные"/>}
  {error&&<div role="alert" className="st-err">{error}<button onClick={()=>fail('')}><X size={16}/></button></div>}
  <div className="bk-head">
   <div><span className="bk-crumb">Банк <ChevronRight size={13}/></span><b>{catalog.titles[r?.table||'access_path']}</b>{graph&&<code>{row.event}</code>}</div>
   <button onClick={()=>modal('speed')} title="Сравнить скорость поиска"><Gauge size={16}/>Скорость</button>
   <button aria-label="Просмотреть и изменить запрос" onClick={()=>modal('plan')} disabled={!record}><SquareTerminal size={16}/>Запрос</button>
   {graph&&!expanded&&<button onClick={()=>fold(!compact)}><Glyph name="operations" size={15}/>{compact?'Показать путь':'Скрыть путь'}</button>}
   {graph&&!compact&&<button title={expanded?'Вернуть журнал':'Развернуть карту'} aria-label={expanded?'Вернуть журнал':'Развернуть карту'} onClick={()=>grow(!expanded)}>{expanded?<Minimize2 size={16}/>:<Maximize2 size={16}/>}</button>}
  </div>
  {answer?.sort?<div className="bk-sorted" role="status"><Check size={15}/>{answer.sort.label}<span>Сортировка всей выборки</span><button onClick={()=>response(null)} aria-label="Скрыть ответ"><Glyph name="close" size={15}/></button></div>:answer&&<div className="bk-answer" role="status" key={answer.id}><div><b>{answer.title}</b><span>{num(answer.elapsed_ms)} мс</span><button aria-label="Скрыть ответ" onClick={()=>response(null)}><X size={15}/></button></div>
  {!/^FROM\b/i.test(answer.question)&&<div className="bk-asked">{answer.question}</div>}
  <p>{answer.summary}</p>{answer.actions?.[0]&&<p><strong>Дальше</strong> {answer.actions[0]}</p>}
  <div className="bk-links">{answer.checks?.map(c=><button key={c.id} onClick={()=>run(c.script)}>{c.title}<ArrowUpRight size={12}/></button>)}<button onClick={()=>modal('plan')}>Ход проверки<ChevronRight size={13}/></button></div></div>}
  {graph&&!compact&&<><BankPath item={row} onPick={evidence}/>
   <div className="bk-context">
    <span>{row.decision!=='allowed'||!row.receipt?<ShieldQuestion size={17}/>:<ShieldCheck size={17}/>}
    {row.decision==='expired'?row.action+' после окончания разрешения':row.decision==='revoked'?'Операция после отзыва разрешения':row.decision==='no_grant'?'Нет ссылки на разрешение':row.decision==='outside'?'Действие вне условий разрешения':'Указанное разрешение действовало'}<i>·</i>{row.receipt?'получение подтверждено':'нет подтверждения получения'}</span>
    <button onClick={()=>answer&&!answer.sort?response(null):run('Объясни, что здесь произошло',{user:true})}><FileSearch size={15}/>{answer&&!answer.sort?'Свернуть':'Разобрать'}<ArrowRight size={13}/></button>
   </div></>}
  {r&&!expanded&&<div className="bk-journal">
   <div className="bk-toolbar">
   {r.table==='access_path'?<div className="bk-filters">{filters.map(([name,where])=><button key={name} aria-pressed={name===selectedFilter?.[0]} onClick={()=>filter(where)}>{name}</button>)}</div>:<button onClick={()=>open('access_path')}><Route size={15}/>Карта операций</button>}
   <div className="bk-spacer"/><button title="Редактировать фильтр" aria-label="Редактировать фильтр" onClick={()=>edit(r.script)}><ListFilter size={16}/></button><button aria-label="Скачать записи" title="Скачать текущую страницу" onClick={()=>download(r.rows,'bank-'+r.table+'.json')}><Download size={15}/></button>
   </div>
   <Rows {...{r,graph,select,sort,busy}} current={row} go={inspect}/>
   <div className="bk-footer">
   {r.names?.items.length>0?<select aria-label="Перейти к имени" className="bk-jump" value="" disabled={busy} onChange={e=>run(r.script,{offset:Number(e.target.value)})}>
    <option value="" disabled>Перейти к имени · {num(r.names.items.length)}</option>
    {r.names.items.map(g=><option key={g.person} value={g.offset}>{g.person} · {num(g.count)}</option>)}
   </select>:<code>{r.table}</code>}
   <span>{num(r.elapsed_ms)} мс</span>{!selectedFilter&&<button onClick={()=>open('access_path')}>Сбросить</button>}<div className="bk-spacer"/>
   {r.rows.length>0&&<span>{num(r.offset+1)}–{num(r.offset+r.rows.length)}{r.names?' из '+num(r.names.total):(selectedFilter?.[0]==='Все'||r.script==='FROM '+r.table+' | LIMIT 30')?' из '+num(catalog.counts[r.table]):''}</span>}
   <button aria-label="Назад на страницу" disabled={r.prev_offset==null||busy} onClick={()=>run(r.script,{offset:r.prev_offset})}><ChevronLeft size={16}/></button>
   <button aria-label="Следующая страница" disabled={r.next_offset==null||busy} onClick={()=>run(r.script,{offset:r.next_offset})}><ChevronRight size={16}/></button></div>
  </div>}
 </div>
 {dialog==='catalog'&&<Modal title="Таблицы банка" close={()=>modal('')}><Catalog {...sourceProps}/></Modal>}
 {dialog==='speed'&&<Modal title="Скорость поиска" close={()=>modal('')}><Speed profile={profile} actor={row?.actor||'U-0001'}/></Modal>}
 {dialog==='rights'&&<Modal title="Профили доступа" close={()=>modal('')}><Access {...{catalog,switchProfile}}/></Modal>}
 {dialog==='detail'&&detail&&<Modal title={catalog.titles[detail.table]} close={()=>modal('')}>
 {detail.row?<><p>Нажмите на идентификатор, чтобы найти связанные операции.</p><Fields row={detail.row} follow={follow}/>{detail.script&&<pre>{detail.script}</pre>}
 <div className="bk-links">{detail.table==='sessions'&&graph&&<button onClick={()=>evidence('processes')}>Запуск программы <ArrowUpRight size={14}/></button>}{detail.table==='documents'&&graph&&<><button onClick={()=>evidence('accounts')}>Счёт <ArrowUpRight size={14}/></button><button onClick={()=>evidence('customers')}>Клиент <ArrowUpRight size={14}/></button></>}
 <button onClick={()=>open(detail.table)}>Вся таблица <ArrowRight size={14}/></button></div></>:<p>{detail.error|| (detail.loading?'Читаю запись…':'В источнике нет связанной записи. Это ограничивает вывод по операции.')}</p>}</Modal>}
 {dialog==='plan'&&record&&<Modal title="Как получен результат" wide close={()=>modal('')}>
 <p>{record.via} · {num(record.elapsed_ms)} мс · {profiles[profile]}</p><pre>{record.script}</pre>
 <div className="bk-links"><button onClick={()=>edit(record.script)}>Изменить CaseScript <ArrowUpRight size={14}/></button><button onClick={()=>download(record.trace,'steps-'+record.id+'.jsonl',true)}><Download size={14}/>Шаги JSONL</button><button onClick={()=>download(record,'result-'+record.id+'.json')}><Download size={14}/>Отчёт</button></div>
 {record.trace.map(t=><div className="bk-trace" key={t.seq}><b>{t.seq} · {t.step}</b>{t.goal&&<p>{t.goal}</p>}{t.script&&<pre>{t.script}</pre>}{t.rows!=null&&<small>Строк · {t.rows}</small>}</div>)}
 <details><summary>SQL и план выполнения</summary><pre>{record.sql}{'\n'}{JSON.stringify(record.params,null,2)}</pre>{record.stats.map((s,i)=><pre key={i}>{s.plan.join('\n')}{'\n'}{num(s.ms)} мс</pre>)}</details></Modal>}
 {dialog==='history'&&<Modal title="История вопросов" close={()=>modal('')}><p>{profiles[profile]} · {history.length?'Сохранённые ответы':'Задайте первый вопрос в этом профиле'}</p>{history.map(h=><button key={h.id} className="st-note" onClick={()=>reopen(h.id)}><b>{h.question}</b><span>{h.title}</span></button>)}</Modal>}
 </div>
}
