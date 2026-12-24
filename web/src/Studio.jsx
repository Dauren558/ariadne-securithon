import React,{useRef,useState,useEffect} from 'react'
import {Activity, ArrowRight, ArrowUpRight, Braces, Check, ChevronDown, ChevronRight, CircleHelp, ClipboardCopy, Clock3, Command, Cpu, Download, FileJson, FileSearch, FileText, GitFork, History, Layers, ListFilter, Maximize2, Menu, Network, PanelLeft, Play, Plus, RefreshCw, Route, Search, Send, Server, ShieldCheck, SquareTerminal, Table2, Timer, TriangleAlert, UploadCloud, X, Waypoints, Box, ZoomIn} from 'lucide-react'
import {api, Modal, time, code} from './common'
import {askStudio} from './request.mjs'
import {Grid,SchemaProfile,color,display,field,title,download,clock} from './atlas'
import JournalSpace from './visual/JournalSpace'
import './studio.css'
import Narrative from './Narrative'
import Glyph from './visual/Glyph'
import ThreadMap from './visual/ThreadMap'
import './narrative.css'
const fmt=ms=>ms<1?'<1 мс':ms<1000?Math.round(ms)+' мс':(ms/1000).toFixed(1)+' с'
const moment=t=>new Date(t).toLocaleString('ru-RU',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'})
const humanQuestion=q=>q==='INVESTIGATE'?'Исследовать данные':q==='AUDIT LINKS'?'Сверить таблицы':q==='REVIEW CASE'?'Объяснить дело':q
const sourceCase=s=>s==="archive"||s.startsWith("case:")
const hasMap=r=>!r?.proof&&r?.table==='journal'&&r.columns.includes('finding')&&['refs','tx','filename','recipient','actor','valid_until','explanation','attribution'].every(k=>r.columns.includes(k))&&r.columns.includes('sent_at')&&r.columns.includes('document')&&r.rows.length>0
function DrillDown({data,table,catalog,run}){
 const [col,setCol]=useState('')
 const fields=Object.keys(data).filter(key=>catalog?.tables?.[table]?.includes(key)&&data[key]!=null&&String(data[key]).length<=200&&!/[\r\n]/.test(String(data[key])))
 const key=col||['actor','document','node','recipient','pid','tx'].find(k=>fields.includes(k))||fields[0]
 if(!key)return null
 const value=data[key]
 return <div className="st-drill">
 <h3><ListFilter size={15}/>Найти похожие записи</h3>
 <select aria-label="Признак для сравнения" value={key} onChange={e=>setCol(e.target.value)}>{fields.map(k=><option key={k} value={k}>{field(k)} · {display(k,data[k])}</option>)}</select>
 <div><button onClick={()=>run('FROM '+table+' | WHERE '+key+' = '+quote(value)+' | LIMIT 200','query')}>С тем же значением</button>
 <button onClick={()=>run('FROM '+table+' | GROUP BY '+key+' | ORDER BY count DESC','query')}>Сгруппировать</button></div>
 </div>
}
const quote=v=>typeof v==='number'?v:"'"+String(v).replaceAll("'","''")+"'"
function byRow(r,f){
 if(!f)return r.script
 const k=['tx','receipt','ticket','run_id','actor','document','thread_id','path','pid','scope_id'].find(c=>f[c]!=null&&!(c==='scope_id'&&f[c]==='office'))||Object.keys(f).find(k=>k!=='scope_id'&&f[k]!=null&&!k.includes('.'))
 if(!k||r.script.toLowerCase().includes('left join')||r.table==='integrity_report')return r.script
 const bound=f.scope_id&&k!=='scope_id'&&/^[0-9a-f]{12}$/.test(f.scope_id)?' AND scope_id = '+quote(f.scope_id):''
 return 'FROM '+r.table+' | WHERE '+k+' = '+quote(f[k])+bound
}
const keyFor=r=>r?.visit_id||r?.tx||r?.run_id||r?.receipt||r?.ticket||r?.document||r?.actor||r?.pid||r?.node
const priority={late_delivery:0,review:1,unconfirmed:2,allowed:3}
const suggestions=home=>home==='journal'?['Кто получил файл после окончания разрешения?','Какие передачи без квитанции?','Сколько отправок по получателям?']:home==='processes'?['Сколько памяти использует сервис?','Покажи 5 самых больших файлов','Какие соединения открыты?']:home==='activity'?['Объясни простыми словами, что произошло','Кто запустил программу?','Что делать дальше?']:home==='alerts'?['Покажи связанные действия','Каких данных не хватает?','Кто получил файл?']:['Что здесь происходит?', 'Найди аномалии и объясни их', 'Проверь связи']
function CommandBar({run,waiting,home,source,ask,setAsk,mode,setMode,cancel,openHistory,openSide,previous}){
 const input=useRef(),[open,expand]=useState(false)
 const edit=mode==='query'
 useEffect(()=>{function keys(e){if(e.key==='Escape')expand(false);if(!input.current?.getClientRects().length)return;if(e.key==='k'&&(e.ctrlKey||e.metaKey)){e.preventDefault();input.current?.focus()}}window.addEventListener('keydown',keys);return()=>window.removeEventListener('keydown',keys)},[])
 const submit=(text=ask,how=mode)=>{if(text.trim()&&!waiting){expand(false);input.current?.blur();run(text,how)}}
 const samples=edit?['FROM '+home+' | LIMIT 20',...(home==='journal'?["FROM journal | WHERE receipt IS NULL","FROM journal\nFOLLOW tx -> receipts.tx IF permission = 'expired'\nFOLLOW actor -> users.actor IF receipt IS NULL","FROM journal | GROUP BY recipient | ORDER BY count DESC","FROM transfers | LEFT JOIN receipts ON transfers.tx = receipts.tx","VERIFY NO FROM journal | WHERE permission = 'expired'"]:[])]:suggestions(home)
 return <div className={'st-command '+(edit?'editing':'')} onBlur={e=>{if(!e.currentTarget.contains(e.relatedTarget))expand(false)}}>
 <button title="Таблицы и источники" aria-label="Таблицы и источники" className="st-leftToggle" onClick={openSide}><PanelLeft size={17}/></button>
 <div className="st-composer">
  <div className="st-modes"><select aria-label="Режим вопроса" value={mode} onChange={e=>{let m=e.target.value;if(m==='query')setAsk('FROM '+home+' | LIMIT 50');else if(edit)setAsk('');setMode(m);input.current.focus()}}><option value="investigate">Расследовать</option><option value="ask">Спросить</option><option value="query">CaseScript</option></select><ChevronDown size={14}/></div>
  <textarea key={edit?'q':'n'} spellCheck="false" aria-label="Вопрос аналитику" ref={input} value={ask} onChange={e=>{setAsk(e.target.value);expand(false)}} onFocus={()=>expand(true)}
   rows={edit?3:1} placeholder={edit?'FROM … | WHERE …':previous?'Уточните ответ или задайте новый вопрос…':'Задайте вопрос по данным…'} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();submit()}}}/>
  {waiting?<button className="st-send" aria-label="Прекратить ожидание" onClick={cancel}><X size={16}/></button>:<button className="st-send" aria-label="Выполнить запрос" onClick={()=>ask.trim()?submit():input.current.focus()}>{edit?<Play size={16}/>:<ArrowRight size={19}/>}</button>}
  {open&&samples.length>0&&<div className="st-examples"><small>{edit?'Образцы запросов':'Вопросы к этому источнику'}</small>{samples.map(v=><button key={v} onClick={()=>{setAsk(v);submit(v)}}><ArrowUpRight size={15}/>{v}</button>)}</div>}
 </div><button title="История запросов" aria-label="История запросов" className="st-history" onClick={openHistory}><History size={19}/></button></div>
}

function SourcePanel({active,sources,change,catalog,current,show,upload,model,history,reopen,close,edit}){
 const [fold,expand]=useState('')
 return <div className="st-sources">
 <div className="st-sideTop"><b>Данные</b>{<button aria-label="Добавить источник" title="Добавить источник" onClick={upload}><Plus size={17}/></button>}<button className="st-close-side" aria-label="Скрыть источники" onClick={close}><X size={17}/></button></div>
 <div className="st-sel"><Glyph name="bank" size={15}/><select value={active} aria-label="Источник данных" onChange={e=>change(e.target.value)}>{sources.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select><ChevronDown size={14}/></div>
 <div className="st-sourceHint">{active==='service'?'Только процесс сервиса':active==='transit'?'Незнакомая схема':active==='office'?'Учебный снимок · 24 дек.':active==='archive'?catalog?.scopes+' дел · архив':active.startsWith('case:')?'Снимок дела':'Загруженный снимок'}</div>
 <div className="st-navigation">
 {(active==='transit'||active.startsWith('bundle:'))&&<button className="st-audit" onClick={()=>show('INVESTIGATE')}><Route size={15}/>Исследовать данные</button>}
 {(active==='office'||active.startsWith('bundle:'))&&<button className="st-audit" onClick={()=>show('AUDIT LINKS')}><Glyph name="analysis" size={15}/>Сверить все таблицы</button>}
 <div className="st-sub">Таблицы <span>{Object.keys(catalog?.tables||{}).length}</span></div>
 {Object.entries(catalog?.tables||{}).sort(([a],[b])=>a===catalog.home?-1:b===catalog.home?1:0).map(([k,cols])=><React.Fragment key={k}>
   <div className={'st-object '+(current===k?'active':'')}>
    <button aria-label={'Поля '+title(k)} aria-expanded={fold===k} onClick={()=>expand(fold===k?'':k)}>{fold===k?<ChevronDown size={13}/>:<ChevronRight size={13}/>}</button>
    <button onClick={()=>show(k)} title={k}>{k==='journal'?<GitFork size={15}/>:<Table2 size={14}/>}<span>{title(k)}</span><small>{catalog.counts[k]??''}</small></button>
   </div>
   {fold===k&&<div className="st-fieldlist"><code>{k}</code>{cols.map(c=><button title={c} key={c} onClick={()=>edit('FROM '+k+' | SELECT '+c)}>{field(c)}</button>)}</div>}
 </React.Fragment>)}
 <div className="st-sub st-last">Последние запросы</div>
 {history.slice(0,6).map(h=><button className="st-hitem" key={h.id} title={h.question} onClick={()=>reopen(h)}><Clock3 size={14}/><span>{humanQuestion(h.question)}</span></button>)}
 {!history.length&&<p>Здесь сохранятся ваши вопросы</p>}
 </div>
 <div className="st-engine"><Cpu size={17}/><div><b>{model?.cloud?model.name:model?.enabled?'Qwen3 · 4B':'Локальные правила'}</b><span>{model?.cloud?'Anthropic · вопросы в облако':model?.enabled?'На этом устройстве':'Без языковой модели'}</span></div><i/></div>
 </div>
}

function Inspector({result:r,focus:f,view,inspect,edit,run,plan,openCase,model,catalog,mode}){
 const journal=catalog?.reconciled&&hasMap(r)
 const row=journal?f:null
 const [tab,setTab]=useState('answer')
 useEffect(()=>setTab(view==='story'&&!sourceCase(r.source)?'trace':'answer'),[r.id,f,view])
 const route=journal&&row?.refs?.split(', ').filter(Boolean)||[]
 const idx=r.rows.indexOf(f)
 const leads=r.pivots?.[idx]||r.leads
 const anchor=journal?[...r.rows].sort((a,b)=>priority[a.finding]-priority[b.finding])[0]:r.rows[0]
 const active=anchor===f
 const paths=r.chain||[]
 const checkList=paths.length?r.checks.filter(c=>paths.some(p=>p.row===idx+1&&p.check===c.id)):active?r.checks:[]
 const deep=()=>run(byRow(r,f),'investigate')
 const [trials,review]=useState(null),[testError,problem]=useState('')
 useEffect(()=>{review(null);problem('')},[r.id,f])
 async function test(){
    try {review(await api('studio/test/'+r.source+'?tx='+encodeURIComponent(row.tx)))}catch(e){problem(e.message)}
 }
 const via=r.via?.startsWith('qwen')?'Qwen3 · 4B':r.via
 return <div className="st-inside">
 <div className="st-ib"><div><Glyph name="analysis" size={17}/>Аналитик</div><div><button onClick={()=>setTab('answer')} className={tab==='answer'?'on':''}>Вывод</button><button onClick={()=>setTab('trace')} className={tab==='trace'?'on':''}>Шаги · {r.trace.length}</button></div></div>
 <div className="st-insb">
 {tab==='answer'?<>
 {r.saved&&(r.question.length>110?<details className="st-bubble"><summary>Выполненный запрос</summary><code>{r.question}</code></details>:<div className="st-bubble">{humanQuestion(r.question)}</div>)}
 {row&&<div className={'st-outcome '+color(row.finding)}>{row.finding==='allowed'?<ShieldCheck size={14}/>:<TriangleAlert size={14}/>}{display('finding',row.finding)}<code>{row.tx}</code></div>}
 <h2>{row?({late_delivery:'Файл отправили после окончания доступа',review:'Нужно сверить источники',allowed:'Отправка согласована',unconfirmed:'Получение не подтверждено'}[row.finding]):r.title}</h2>
 <p>{row&&row.finding==='late_delivery'&&row.sent_at&&row.valid_until?<><b>{row.actor}</b> отправил документ в <b>{row.recipient}</b> через <strong>{Math.floor((Date.parse(row.sent_at)-Date.parse(row.valid_until))/60000)} мин {Math.floor((Date.parse(row.sent_at)-Date.parse(row.valid_until))/1000)%60} с</strong> после окончания действия заявки {row.ticket}.</>:row?row.explanation:r.summary}</p>
 {row&&<div className="st-points">
 {[...(row.ticket?[[row.valid_until,'Срок заявки '+row.ticket,'approvals']]:[]),[row.sent_at,'Отправка · '+(row.program||'источник неизвестен'),'transfers'],[row.accepted_at,row.receipt?'Квитанция '+row.receipt:'Нет квитанции','receipts']].sort((a,b)=>(Date.parse(a[0])||Infinity)-(Date.parse(b[0])||Infinity)).map(([at,label,t])=><button key={t} onClick={()=>inspect(row,t)}><i/><time>{clock(at)}</time><span>{label}</span><ChevronRight size={13}/></button>)}
 </div>}
 {r.broken?.length>0&&<div className="st-warning">{r.broken.slice(0,4).map((line,i)=><div key={i}>{line}</div>)}</div>}
 {r.missing?.length>0&&<div className="st-warning">Есть пробелы · {[...new Set(r.missing.map(m=>title(m.source)))].join(', ')}</div>}
 {r.actions?.length>0&&<><div className="st-sub">Что делать</div>{r.actions.map((v,i)=><p key={i}>{i+1}. {v}</p>)}</>}
 {!r.actions&&r.source.startsWith('case:')&&<button className="st-deep" onClick={()=>run('REVIEW CASE','investigate')}><ShieldCheck size={15}/>Перепроверить решение</button>}
 {row&&<><div className="st-sub">Доказательства <span>{route.length}</span></div><div className="st-proof">{route.map(ref=><button key={ref} onClick={()=>inspect(row,ref.split(':')[0])}><FileText size={13}/>{title(ref.split(':')[0])} · {ref.split(':')[1]}</button>)}</div></>}
 {r.table==='integrity_report'&&f&&<button className="st-deep" onClick={()=>run(r.checks[idx].script,'query')}>Открыть строки без пары <ArrowRight size={14}/></button>}
 {!row&&f&&<button className="st-see" onClick={()=>inspect(f)}><FileSearch size={16}/>Открыть запись · {keyFor(f)||'1'}<ChevronRight size={14}/></button>}
 {f&&/^([a-f0-9]{12})$/.test(f.scope_id)&&(sourceCase(r.source))&&<button className="st-see" onClick={()=>openCase(f.scope_id)}><Glyph name="lab" size={16}/>Перейти к делу<ArrowRight size={14}/></button>}
 {checkList.length>0&&<><div className="st-sub">Проверки аналитика</div>{checkList.map((item,i)=><details key={i}><summary>{item.title} · {item.total??item.rows.length}</summary><p>{item.goal}</p><p><b>{item.outcome}</b></p><button onClick={()=>run(item.script,'query')}>Открыть результат <ArrowUpRight size={14}/></button></details>)}</>}
 {row?.tx&&<><button className="st-recheck" onClick={()=>trials?review(null):test()}><ShieldCheck size={15}/>{trials?'Скрыть результаты':'Что изменит вывод?'}<ChevronDown size={13}/></button>
 {testError&&<p>{testError}</p>}{trials&&trials.tx===String(row.tx)&&<div className="st-trials"><p>Пересчёт на копии. Изменили вывод {trials.trials.filter(t=>t.changed).length} из {trials.trials.length} проверок.</p>
 {trials.trials.map((t,i)=><details key={i}><summary>{field(t.field)} · {t.changed?'меняет вывод':'без изменений'}</summary><p>{t.explanation}</p></details>)}</div>}</>}
 {r.alternatives.length>0&&(!row||row.finding===r.rows.slice().sort((a,b)=>priority[a.finding]-priority[b.finding])[0]?.finding)&&<><div className="st-sub">Версии</div>{r.alternatives.map(v=><details key={v.title}><summary>{v.title}</summary><p><b>{v.result}.</b> {v.reason}</p></details>)}</>}
 {(!active||!r.checks.length)&&leads.length>0&&!['adaptive_report','integrity_report'].includes(r.table)&&<button className="st-deep" onClick={deep}><Route size={16}/>Проверить связанные записи<ArrowRight size={15}/></button>}
 {leads.length>0&&<><div className="st-sub">Продолжить поиск</div>{leads.slice(0,3).map(l=><button className="st-next" key={l.id} title={l.script} onClick={()=>run(l.script,'query')}><ArrowUpRight size={14}/>{l.title}</button>)}</>}
 </>:<>
 <div className="st-exec"><b>{via}</b><span>{fmt(r.elapsed_ms)}</span></div>
 {r.trace.map(t=><div key={t.seq} className="st-trace"><small>{t.seq} · {fmt(t.elapsed_ms)}</small><b>{t.step}</b>{t.script&&<code>{t.script}</code>}{t.goal&&<p>{t.goal}</p>}{t.via&&<p>{t.via}</p>}{t.rows!=null&&<p>Строк · {t.rows}</p>}</div>)}
 <button className="st-next" onClick={()=>download(r.trace,'analysis-'+r.id+'.jsonl',true)}><Download size={14}/>Журнал JSONL</button>
 </>}
 </div>
 <div className="st-ibot"><button title={r.script} onClick={()=>edit((r.proof?'VERIFY NO ':'')+r.script)}><SquareTerminal size={14}/>CaseScript</button><button onClick={plan}>SQL</button><small>{fmt(r.elapsed_ms)}</small><button title="Скачать отчёт" aria-label="Скачать отчёт" onClick={()=>download(r,'report-'+r.id+'.json')}><Download size={14}/></button></div>
 </div>
}
export default function Studio({cases,openCase,request}){
 const startSource=new URLSearchParams(location.search).get('source')||'office'
 const [source,setSource]=useState(()=>startSource.startsWith('bank')?'office':startSource),[bundles,setBundles]=useState([]),[catalog,setCat]=useState(),[r,result]=useState(),[f,focus]=useState(),[view,setView]=useState('map')
 const [waiting,setWaiting]=useState(false),[error,setError]=useState(''),[ask,setAsk]=useState(''),[mode,setMode]=useState(()=>source.startsWith('case:')?'ask':'investigate')
 const [model,ai]=useState(null),[dialog,modal]=useState(''),[detail,showDetail]=useState(null),[history,setHistory]=useState([]),[profile,links]=useState(),[panel,side]=useState(false),[info,expand]=useState(false)
 const [raw,origin]=useState(null),[elapsed,setElapsed]=useState(0)
 const seq=useRef(0),uploadRef=useRef()
 const [linkError,setLinkError]=useState(''),[linkAttempt,reloadLinks]=useState(0)
 const [sourceAttempt,reloadSource]=useState(0),[retry,setRetry]=useState(null)
 const [historyError,setHistoryError]=useState('')
 function retryLinks(){links(null);setLinkError('');reloadLinks(n=>n+1)}
 const sources=[{id:'office',name:'Офис «Маяк»'},{id:'transit',name:'Пропуска · пример'},{id:'service',name:'Сервис · онлайн'},{id:'archive',name:'Архив дел'},...bundles.map(b=>({id:'bundle:'+b.id,name:b.name})),...cases.map(c=>({id:'case:'+c.id,name:code(c.number)+' · '+c.node}))]
 const name=sources.find(s=>s.id===source)?.name
 function fail(e,again=null){setError(e.message);setRetry(()=>again)}
 function cancel(){seq.current++;setWaiting(false)}
 function accept(res,saved=false){
   const row=(res.reconciled??catalog?.reconciled)&&hasMap(res)?[...res.rows].sort((a,b)=>priority[a.finding]-priority[b.finding])[0]:res.rows[0]
   if(saved&&res.reconciled&&hasMap(res)&&res.via!=='CaseScript'&&res.summary&&(res.checks.length||res.alternatives?.length))res={...res,story:res.checks.map(c=>({title:c.title,text:c.outcome||c.goal,refs:[c.id]})),checks:res.checks.map(c=>({...c,ref:c.id}))}
   if(res.script==='INVESTIGATE')res={...res,story:res.checks.map((c,i)=>({title:c.title,result:res.alternatives[i]?.result,text:c.outcome||c.goal,refs:[i]})),checks:res.checks.map((c,i)=>({...c,ref:i}))}
   result({...res,saved});focus(row);setView(res.story?'story':hasMap(res)&&(res.reconciled??catalog?.reconciled)?'map':'table');setWaiting(false);setError('');setAsk('');setMode(m=>m==='query'?(source.startsWith('case:')?'ask':'investigate'):m);side(false);expand(false)
 }
 function getHistory(){
   const n=seq.current
   api('studio/history?source='+encodeURIComponent(source)).then(x=>{
     if(n===seq.current){setHistory(x);setHistoryError('')}
   }).catch(e=>{if(n===seq.current)setHistoryError(e.message)})
 }
 async function run(text,how='query',preview=false,offset=null){
   const n=++seq.current;setWaiting(true);setError('');modal('');setElapsed(0);expand(false);side(false)
   try{
     const payload={source,text,mode:how,preview,offset,parent:r?.saved&&r.source===source?r.id:null}
     const res=await askStudio(payload,()=>n===seq.current)
     if(n!==seq.current)return
     accept(res,!preview&&!res.recovered)
     if(!preview)getHistory()
   }catch(e){
     if(n===seq.current){
       setWaiting(false)
       fail(e,e.transient?()=>run(text,how,preview,offset):null)
     }
   }
 }
 function change(v){if(v!==source)cancel();const url=new URL(location.href);url.searchParams.set('source',v);window.history.replaceState({},'',url);setSource(v);setAsk('');setMode(v.startsWith('case:')?'ask':'investigate');side(false)}
 function show(k){if(k==='INVESTIGATE'||k==='AUDIT LINKS'){run(k,'investigate');return}run('FROM '+k+(k==='journal'&&catalog?.reconciled?' | ORDER BY sent_at':'')+' | LIMIT 200','query',true)}
 function edit(q){setMode('query');setAsk(q);side(false);modal('');setTimeout(()=>document.querySelector('.st-composer textarea')?.focus(),50)}
 function reopen(h){api('studio/history/'+h.id).then(data=>{cancel();accept(data,true);modal('')}).catch(fail)}
 function inspect(row,table){
   if(!row)return
   showDetail({row,table});origin(null);modal('detail')
   const ref=typeof row.refs==='string'&&row.refs.split(', ').find(x=>x.split(':')[0]===table)
   if(table&&ref&&catalog.reconciled){
     const idx=Number(ref.split(':')[1])-1
     api('studio/ask',{text:'FROM '+table+' | LIMIT 200',source,mode:'query',preview:true}).then(x=>origin({row:x.rows[idx],ref})).catch(fail)
   }
 }
 function refreshSources(){return api('studio/sources').then(setBundles)}
 async function upload(e){
   const files=Array.from(e.target.files||[]),file=files[0];if(!file)return
   try{if(import.meta.env.VITE_HOSTED==='1'&&files.reduce((a,f)=>a+f.size,0)>2097152)throw Error('Для загрузки на сайт выберите учебные файлы общим размером до 2 МиБ.')
     if(files.reduce((a,f)=>a+f.size,0)>8388608)throw Error('Размер снимка превышает 8 МиБ')
     const csv=files.every(f=>/\.csv$/i.test(f.name))
     if(!csv&&files.length!==1)throw Error('Выберите один JSON или несколько CSV.')
     const data=csv?{csv:await Promise.all(files.map(async f=>({name:f.name.toLowerCase(),text:await f.text()})))}:JSON.parse((await file.text()).replace(/^\uFEFF/,''))
     const saved=await api('studio/sources',data)
     await refreshSources();change('bundle:'+saved.id);modal('')
   }catch(err){modal('');fail(err instanceof SyntaxError?Error('Не удалось прочитать JSON. Скачайте образец для сравнения.'):err)}
 }
 useEffect(()=>{if(request?.id){if(source==='case:'+request.id)run('REVIEW CASE','query',true);change('case:'+request.id);modal('');expand(false)}},[request])
 useEffect(()=>{refreshSources().catch(fail);api('studio/model').then(ai).catch(()=>{})},[])
 useEffect(()=>{
   const n=++seq.current;result(null);setCat(null);links(null);setLinkError('');setHistory([]);setHistoryError('');setWaiting(true);setError('');setView('table')
   let active=true
   api('studio/catalog/'+source).then(c=>{
    if(seq.current!==n)return
    setCat(c);links(c.relations||null);run(source.startsWith('case:')?'REVIEW CASE':'FROM '+c.home+(c.reconciled?' | ORDER BY sent_at':'')+' | LIMIT 200','query',true)
    getHistory()
   }).catch(e=>{
     if(active&&seq.current===n){setWaiting(false);fail(e,()=>reloadSource(v=>v+1))}
   })
   return()=>{active=false;seq.current++}
 },[source,sourceAttempt])
 useEffect(()=>{
   if(view!=='links'||profile||!catalog||!r||r.source!==source)return
   let active=true
   setLinkError('')
   api('studio/relations/'+source).then(data=>{if(active)links(data)})
     .catch(e=>{if(active)setLinkError(e.message)})
   return()=>{active=false}
 },[view,source,profile,linkAttempt,catalog,r])
 useEffect(()=>{if(!waiting)return;const t=setInterval(()=>setElapsed(v=>v+1),1000);return()=>clearInterval(t)},[waiting])
 const map=catalog?.reconciled&&hasMap(r)
 const chosen=map&&f
 const tabs=[...(r?.story?[['story','Разбор',FileSearch]]:[]),...(map?[['map','Карта',Waypoints],['space','3D',Box]]:[]),['table','Строки',Table2],...((source==='office'||source==='transit'||source.startsWith('bundle:'))?[['links','Связи',Network]]:[])]
 const current=view==='story'?(source.startsWith('case:')?'Разбор дела':'Расследование'):view==='links'?'Связи таблиц':title(r?.table)
 return <div className={'studio '+(panel?'panel-open ':'')+(info?'info-open':'')}>
 <div className="st-body">
 {(panel||info)&&<button className="st-mask" aria-label="Свернуть панель" onClick={()=>{side(false);expand(false)}}/>}
 <SourcePanel active={source} sources={sources} change={change} catalog={catalog} current={r?.table} show={show} upload={()=>modal('upload')} model={model} history={history} reopen={reopen} close={()=>side(false)} edit={edit}/>
 <div className="st-work">
 <CommandBar {...{run,waiting,home:catalog?.home||'',source,ask,setAsk,mode,setMode,cancel}} previous={r?.saved} openHistory={()=>modal('history')} openSide={()=>side(true)}/>
 {error&&<div role="alert" className="st-err"><TriangleAlert size={15}/>{error}{retry&&<button className="st-retry" onClick={retry}>Повторить</button>}<button aria-label="Закрыть сообщение" onClick={()=>setError('')}><X size={16}/></button></div>}
 {r?.recovered&&<div role="status" className="st-recovery">Связь прервалась. Показана повторная сверка без модели. Сохранение в истории не подтверждено.</div>}
 {r&&<>
 <div className="st-strip"><div>{source.startsWith('case:')?<button className="ar-return" onClick={()=>openCase(source.slice(5))}>← К делу {name}</button>:<span>{name}</span>}<ChevronRight size={13}/><b>{current}</b></div>
 <div>{tabs.map(([id,label,Icon])=><button key={id} className={id===view?'active':''} onClick={()=>setView(id)}><Icon size={15}/>{label}</button>)}<button title="Прочитать заново" aria-label="Прочитать заново" onClick={()=>view==='links'?retryLinks():r.script==='REVIEW CASE'&&r.saved?run(r.question,'ask'):run((r.proof?'VERIFY NO ':'')+r.script,'query',!r.saved,r.offset??null)}><RefreshCw size={15}/></button></div></div>
  {view==='table'&&!r.proof&&(r.next_offset!=null||r.prev_offset!=null)&&<div className="page-index"><button disabled={r.prev_offset==null} onClick={()=>run(r.script,'query',true,r.prev_offset)}>← Назад</button><span>Строки {r.offset+1}–{r.offset+r.rows.length}</span><button disabled={r.next_offset==null} onClick={()=>run(r.script,'query',true,r.next_offset)}>Далее →</button></div>}
 {(source==='transit'||source.startsWith('bundle:'))&&!catalog?.reconciled&&!r.saved&&view==='table'&&<div className="discovery-intro"><button onClick={()=>run("INVESTIGATE","investigate")}><Glyph name="analysis" size={16}/>Исследовать данные<ArrowRight size={15}/></button>Сравнить таблицы по значениям и проверить гипотезы</div>}
 {(r.saved||r.recovered)&&(view==='table'||(view==='map'&&r.via!=='CaseScript'&&!r.story))&&<div className="st-inlineAnswer" role="status"><b>{r.title}</b>{r.summary}</div>}
 {view==='story'?<Narrative key={r.id} r={r} run={run} change={setView} openCase={openCase}/>:view==='links'?(linkError?<div role="alert" className="st-link-error"><b>Не удалось загрузить связи</b><p>{linkError}</p><button className="st-retry" onClick={retryLinks}><RefreshCw size={15}/>Повторить сверку</button><button onClick={()=>setView('table')}>Показать строки</button></div>:<SchemaProfile profile={profile} run={run} show={show}/>):view==='space'&&map?<div className="st-space"><JournalSpace rows={r.rows} inspect={row=>{focus(row);inspect(row)}}/></div>:<>
 {view==='map'&&chosen&&<ThreadMap rows={r.rows} focus={f} choose={focus} inspect={inspect}/>}
 <Grid key={r.id+view} compact={view==='map'&&!!chosen} result={r} focus={f} choose={focus} inspect={inspect}/>
 </>}
 {view==='links'?<button className="st-short-answer" onClick={()=>run(catalog.reconciled?"AUDIT LINKS":"INVESTIGATE","investigate")}><Glyph name="analysis" size={16}/>{catalog.reconciled?"Сверить все таблицы":"Проверить гипотезы"}<ArrowRight size={16}/></button>:<button className="st-short-answer" onClick={()=>expand(true)}><Glyph name="analysis" size={16}/><span>{view==='story'?'Ход проверки · '+r.trace.length+' шагов':chosen?(f.tx+' · '+f.explanation):r.title}</span><ChevronRight size={16}/></button>}
 </>}
 {waiting&&<div className="st-thinking"><i/><Glyph name="analysis" size={16}/>{elapsed<2?'Читаю данные…':elapsed<5?'Составляю план проверки…':'Сверяю связанные записи…'} <time>{elapsed} с</time><button onClick={cancel}>Скрыть</button></div>}
 </div>
 {r&&view!=='links'&&<Inspector view={view} result={r} focus={f} {...{inspect,edit,run,openCase,model,catalog,mode}} plan={()=>modal('plan')}/>}
 </div>
 {dialog==='detail'&&detail&&<Modal title={raw?title(detail.table)+' · '+raw.ref:'Запись '+(keyFor(detail.row)||'')} close={()=>modal('')}>
 <div className="st-fields">{Object.entries(raw?.row||detail.row).filter(([k,v])=>v!=null).map(([k,v])=><div key={k}><span title={k}>{field(k)}</span><b>{String(v)}</b></div>)}</div>
 <DrillDown key={raw?.ref||'main'} data={raw?.row||detail.row} table={raw?detail.table:r.table} catalog={catalog} run={run}/>
 {detail.table&&raw&&<button className="primary" onClick={()=>show(detail.table)}>Открыть таблицу <ArrowRight/></button>}
 {!raw&&!['adaptive_report','integrity_report'].includes(r.table)&&<button className="primary" onClick={()=>{const k=['tx','run_id','document','actor','ticket','pid','node','scope_id'].find(k=>detail.row[k]!=null)||Object.keys(detail.row)[0];const val=detail.row[k];edit('FROM '+r.table+' | WHERE '+k+(val==null?' IS NULL':' = '+(typeof val==='number'?val:"'"+String(val).replaceAll("'","''")+"'")))}}>Фильтр по записи <ArrowRight/></button>}
 </Modal>}
 {dialog==='history'&&<Modal title="История запросов" close={()=>modal('')}>
 <p>{name} · ответы сохранены на этом устройстве</p>
 {historyError&&<div role="alert">Не удалось обновить историю. <button className="st-retry" onClick={getHistory}>Повторить</button></div>}
 {!historyError&&!history.length&&<p>Задайте вопрос аналитику. Ответ, исходные данные и шаги появятся здесь.</p>}
 {history.map(h=><button key={h.id} className="st-note" onClick={()=>reopen(h)}><b>{humanQuestion(h.question)}</b><span>{moment(h.at)} · {h.title}</span></button>)}</Modal>}
 {dialog==='upload'&&<Modal title="Добавить источник" close={()=>modal('')}>
 <p>Выберите один JSON или несколько CSV в UTF-8 общим размером до {import.meta.env.VITE_HOSTED==='1'?2:8} МиБ. Только учебные данные. Имя CSV станет именем таблицы. Поддерживаются запятая, точка с запятой и табуляция.</p>
 <p>До 10 000 строк на таблицу. Имена таблиц и полей — строчными латинскими буквами, с цифрами и подчёркиванием. Снимки и история хранятся в каталоге проекта. Используйте обезличенные данные.</p>
 <pre>{JSON.stringify({name:'Мой отдел',tables:{users:[{actor:'user.01'}]}},null,2)}</pre>
 <a className="st-next" href="/api/studio/sample" download><Download size={15}/>Скачать пример с шестью таблицами</a>
 <input ref={uploadRef} type="file" multiple accept=".json,.csv,application/json,text/csv" hidden onChange={upload}/><button className="primary" onClick={()=>uploadRef.current.click()}><UploadCloud/>Выбрать JSON или CSV</button></Modal>}
 {dialog==='plan'&&r&&<Modal title="Как получен ответ" wide close={()=>modal('')}>
 <p>{r.via} · {fmt(r.elapsed_ms)} · {moment(r.at)}</p><h3>CaseScript</h3><pre>{r.script}</pre>
 <h3>Запрос к виртуальным таблицам</h3><pre>{r.sql}</pre><h3>Значения параметров</h3><pre>{JSON.stringify(r.params,null,2)}</pre>
 <button className="primary" onClick={()=>edit((r.proof?'VERIFY NO ':'')+r.script)}>Изменить запрос</button></Modal>}
 {dialog==='help'&&<Modal title="Рабочее место аналитика" close={()=>modal('')}>
 <h3>Учебный банк</h3><p>Выберите операцию внизу, чтобы проследить её на карте. Нажмите на участника для просмотра исходной записи. Спросите «Почему это произошло?» или «Сколько операций этого сотрудника?». В меню профиля доступны учебные ограничения видимости.</p>
 <p>Выберите источник слева. «Сервис» показывает работающий процесс этого приложения. «Офис» — пример табличного снимка. Кнопка «+» добавляет ваши таблицы.</p>
 <h3>Вопросы по данным</h3><p>Ctrl + K переводит курсор в поле вопроса. «Спросить» выполняет один запрос. «Расследовать» ищет связанные записи и проверяет версии. Следующий вопрос можно начать со слов «А только…».</p>
 <h3>CaseScript</h3><p>В режиме CaseScript можно менять фильтры, группировать записи и соединять таблицы. Нажмите на стрелку у таблицы для списка полей.</p>
 <pre>{"FROM journal | WHERE receipt IS NULL\nFROM journal | GROUP BY recipient\nFROM processes | SELECT pid, program\nVERIFY NO FROM journal | WHERE permission = 'expired'"}</pre>
 <p>FOLLOW переходит из каждой подходящей строки к соседней таблице. В режиме CaseScript используйте Shift + Enter для новой строки. Пример ищет квитанции по просроченным отправкам.</p><pre>{"FROM journal\nFOLLOW tx -> receipts.tx IF permission = 'expired'"}</pre>
 <p>Время на карте соответствует журналу источника. Деления шкалы показывают порядок событий. Цветные линии связывают данные об одной передаче. Пропуски помечены пунктиром.</p></Modal>}
 </div>
}
