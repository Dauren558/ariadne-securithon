import React,{useState,useEffect,useRef} from 'react'
import {ArrowLeft,ArrowRight,ArrowUpRight,Check,ChevronDown,CopyMinus,Play,ReceiptText,RotateCcw,SlidersHorizontal} from 'lucide-react'
import {api,code,duration,probes,severity} from './common'

const names={transfer:'Выгрузка данных',change:'Изменение настроек',access:'Вход после отказов'}
const verdicts={attack:'Атака',false_positive:'Ложная тревога',review:'Нужна проверка'}
const steps=['Шесть сигналов','Две выгрузки','Проверка на копии']
const receipt=report=>report.observations.find(o=>o.probe==='receipt'&&o.state!=='unknown'&&o.raw?.receipts?.length)

function Result({value}){
 return <strong className={'hm-verdict '+value}>{verdicts[value]}</strong>
}

// An illustration of the three possible decisions, separate from the live cases.
function Example(){
 return <figure className="dm-example">
  <figcaption>Какие ответы даёт Ариадна?</figcaption>
  <svg viewBox="0 0 440 253" role="img" aria-label="После проверки сигнала об отправке файла можно подтвердить атаку, снять тревогу или позвать специалиста.">
   <defs><pattern id="dm-dots" width="16" height="16" patternUnits="userSpaceOnUse"><circle cx="8" cy="8" r="1" fill="#a5d6ff" opacity=".23"/></pattern></defs>
   <rect x="0" y="0" width="154" height="253" fill="url(#dm-dots)"/>
   <g fill="none" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
    <path d="M69 126H176M94 126C130 126 124 43 162 43H176M94 126C130 126 124 209 162 209H176" stroke="#68ceff"/>
    <rect x="10" y="97" width="59" height="58" rx="13" stroke="#73dcff" fill="#112846"/>
    <path d="M29 111h14l8 8v22H29zM43 111v9h8M35 128h10m-10 6h7" stroke="#acecff"/>
    <circle cx="94" cy="126" r="5" fill="#fff" stroke="#5fdcff"/>
   </g>
   {[
    ['#ff9da6','Атака','Опасность подтверждена','M176 37v7m0 5v.2'],
    ['#66e9be','Ложная тревога','Действие разрешено','M170 126l4 4 8-9'],
    ['#ffce79','Нужна проверка','Доказательств мало','M172 206c0-6 9-6 8-1 0 3-4 3-4 6m0 4v.2']
   ].map(([color,title,sub,mark],i)=><g key={title}>
    <circle cx="176" cy={43+i*83} r="13" fill="#142d4e" stroke={color} strokeWidth="2"/>
    <path d={mark} fill="none" stroke={color} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"/>
    <text x="205" y={39+i*83} fontWeight="560" fontSize="21" fill={color}>{title}</text>
    <text x="205" y={63+i*83} fontSize="16.5" fill="#d3e4f8">{sub}</text>
   </g>)}
  </svg>
 </figure>
}

function Batch({demo,entries,open,active}){
 return <div className="dm-sheet">
  <h2>Новые дела <span>{entries.filter(Boolean).length} из {demo.length}</span></h2>
  {demo.map((item,i)=>{
   const c=entries[i]
   return c?<details className="dm-case" key={c.id}>
     <summary><span>{names[c.rule]}<small>{code(c.number)} · {c.node}</small></span>
      <Result value={c.verdict}/><span>{duration(c.elapsed_ms)}</span><ChevronDown size={16}/></summary>
     <div><p>{c.reason}</p>
      <p><b>Что делать?</b> {c.responded?'Тестовый сеанс завершён.':c.recommendation}</p>
      <div className="dm-links"><small>Критичность · {severity[c.severity]}</small><button onClick={()=>open(c.id)}>Открыть дело <ArrowUpRight size={14}/></button></div>
     </div>
    </details>:<div className="dm-pending" key={i}><span>{names[item.rule]}</span>
     <small>{active?.index===i+1?'Идёт разбор':active?'В очереди':'Нет результата'}</small>
    </div>
  })}
 </div>
}

function Pair({reports,inspect}){
 return <div className="dm-sheet">
  {reports.map(report=>{
   const fact=receipt(report)
   const permit=report.observations.find(o=>o.probe==='permit')
   const process=report.observations.find(o=>o.probe==='process')
   return <article className="dm-delivery" key={report.alert.id}>
    <h2>Дело {code(report.number)} <Result value={report.verdict}/></h2>
    <dl>
     <dt>Запуск</dt><dd>{({console:'Вручную',scheduler:'По расписанию'})[process?.raw?.origin]||'Неизвестно'}</dd>
     <dt>Заявка</dt><dd>{({approved:'Согласована',denied:'Отклонена'})[permit?.raw?.decision]||'Нет подтверждения'}</dd>
     <dt>Кто получил</dt><dd>{fact?fact.raw.receipts.map(r=><div key={r.receipt}>
      {({vault:'Разрешённое хранилище',stage:'Запрещённый получатель'})[r.service]||'Получатель'} <small>{r.service}</small>
     </div>):'Нет подтверждения'}</dd>
     {fact&&<><dt>Номер отправки</dt><dd>{report.observations.find(o=>o.probe==='network')?.raw?.links?.[0]?.tx||'Нет номера'}</dd>
     <dt>В квитанции</dt><dd>{fact.raw.receipts[0]?.tx||'Нет номера'}</dd></>}
    </dl>
    <p>{report.reason}</p>
    {fact&&<button onClick={()=>inspect(fact,report)}><ReceiptText size={16}/>Посмотреть квитанцию <ArrowUpRight size={14}/></button>}
   </article>
  })}
 </div>
}

function Replay({report,result,inspect}){
 const fact=receipt(report)
 return <div className="dm-sheet dm-replay">
  <article>
   <h2>Дело {code(report.number)} <Result value={result.original}/></h2>
   <p>{report.reason}</p>
   <button onClick={()=>inspect(fact,report)}><ReceiptText size={16}/>Исходная квитанция <ArrowUpRight size={14}/></button>
  </article>
  <div><CopyMinus size={18}/>Исключили квитанцию только из копии</div>
  <article>
   <h2>Копия <Result value={result.verdict}/></h2>
   <p>{result.reason}</p>
   {result.actions?.length>0&&<p><b>Следующий шаг</b> · {result.actions[0]}</p>}
  </article>
 </div>
}

export default function Demo({cases,series,run,demo,loading,busy,live,go,hosted,lab,open,inspect}){
 const [started,setStarted]=useState(()=>history.state?.tour)
 const [pair,setPair]=useState(null),[copy,setCopy]=useState(null)
 const [waiting,wait]=useState(false),[error,fail]=useState('')
 const heading=useRef(null)
 const current=!loading&&started&&series?.started===started
 const byIndex=current?series.ids.map(id=>cases.find(c=>c.id===id)):[]
 const entries=byIndex.filter(Boolean)
 const active=current&&busy
 const complete=current&&!busy&&entries.length===6
 const attack=entries.find(c=>c.rule==='transfer'&&c.verdict==='attack')
 const normal=attack&&entries.find(c=>c.rule==='transfer'&&c.verdict==='false_positive'&&c.node===attack.node)
 const step=copy?2:pair?1:0
 const ready=!busy&&!loading&&demo.length===6
 const reads=active?.id&&live?.alert.id===active.id?live.steps.filter(s=>s.kind==='read'):[]
 const fact=pair&&receipt(pair[0])
 const count=value=>entries.filter(c=>c.verdict===value).length
 useEffect(()=>{
  heading.current?.focus({preventScroll:true})
  window.scrollTo(0,0)
 },[step,started])
 function start(){
  if(!ready)return
  const timestamp=Date.now()
  history.replaceState({...history.state,tour:timestamp},'')
  setStarted(timestamp);setCopy(null);setPair(null);fail('')
  run(demo,timestamp)
 }
 async function next(){
  if(waiting)return
  wait(true);fail('')
  try{
   if(!pair){
    const reports=await Promise.all([attack,normal].map(c=>api('cases/'+c.id)))
    setPair(reports)
   }else{
    const result=await api('cases/'+pair[0].alert.id+'/replay',{hide:[fact.ref]})
    setCopy(result)
   }
  }catch(e){fail(e.message)}finally{wait(false)}
 }
 function back(){
  fail('')
  if(copy)setCopy(null)
  else if(pair)setPair(null)
  else go('home')
 }
 const title=copy?(copy.same_verdict?'Вывод сохранился':copy.verdict==='review'?'Теперь нужен человек':'Вывод изменился'):
   pair?'Почему решения разные?':complete?'Шесть дел разобраны':active?'Ариадна проверяет сигналы':current?'Запуск не завершён':'Как отличить атаку от обычной работы?'
 return <div className="dm-page" role="main" aria-labelledby="dm-title">
  <div className="dm-wrap">
   <div className="dm-top">
    <button onClick={back} disabled={waiting}><ArrowLeft size={16}/>{step?'Назад':'На главную'}</button>
    <span>Показ по шагам</span><small>Шаг {step+1} из {steps.length}</small>
   </div>
   <ol className="dm-path" aria-label="Этапы показа">{steps.map((name,i)=>
    <li key={name} aria-current={step===i?'step':undefined} data-done={i<step}>
      {i<step?<Check size={16}/>:<span>{i+1}</span>}{name}
    </li>)}</ol>
   {hosted&&<p className="dm-online">Учебный стенд · откройте дело, чтобы проверить источники</p>}
   <div className={'dm-stage'+(current?'':' dm-intro')}>
    <div className="dm-copy">
     <h1 id="dm-title" ref={heading} tabIndex="-1">{title}</h1>
     {copy?<>{!copy.same_verdict&&copy.verdict==='review'&&<p>Видно соединение с получателем. А вот подтвердить, что он получил файл, без квитанции уже нельзя.</p>}
       <p>В исходном деле всё осталось как было. Теперь предложите жюри выбрать новые условия и нажать «Создать срабатывание».</p></>:
      pair?<><p>На одном компьютере дважды заметили выгрузку данных. Посмотрите, кому пришёл файл и было ли разрешение.</p>
       {fact&&<p>Ариадна сверяет номер передачи в двух таблицах. Что изменится без квитанции в копии дела {code(pair[0].number)}.</p>}</>:
      complete?<><p role="status">Атак — {count('attack')}, ложных тревог — {count('false_positive')}, на проверку — {count('review')}. Самый долгий разбор занял {duration(Math.max(...entries.map(c=>c.elapsed_ms)))}.</p>
       {series.visibleMs?.length===6&&<p>Самое долгое ожидание ответа с учётом запуска стенда и сети · {duration(Math.max(...series.visibleMs))}.</p>}
       <p>{normal?'Обе выгрузки выглядели подозрительно. Разберём, почему тревога подтвердилась только в одном случае.':'В этом запуске нет двух выгрузок с противоположными решениями. Откройте строки с результатами и проверьте, каких данных не хватило.'}</p></>:
      active?<><p role="status">Сценарий {active.index} из {active.total} · {names[active.rule]}. {reads.length?'Последняя проверка · '+probes[reads.at(-1).probe]+'.':'Собираю данные.'}</p>
       <p>Как только появится ответ, нажмите на строку. Внутри будут причины и рекомендации.</p></>:
      current?<p>Получено результатов · {entries.length} из 6. Можно запустить новую серию. Прежние результаты не попадут в сравнение.</p>:
      <><p>Например, компьютер отправил большой файл. Это резервная копия или кража данных?</p>
       <p>Ариадна читает сведения о программах, сети, входах и файлах как связанные таблицы. Она сравнит версии, найдёт доказательства и предложит следующий шаг.</p></>}
    </div>
    <div className="dm-visual">
     {copy?<Replay report={pair[0]} result={copy} inspect={inspect}/>:pair?<Pair reports={pair} inspect={inspect}/>:
       current?<Batch entries={byIndex} {...{demo,open,active}}/>:<Example/>}
    </div>
    <div className="dm-actions">
     {error&&<p role="alert">{error}</p>}
     {copy?<><button className="dm-primary" onClick={lab} disabled={!ready}><SlidersHorizontal size={17}/>Свой сценарий</button>
       <button className="dm-secondary" onClick={()=>go('bank')}>Открыть банк <ArrowRight size={17}/></button>
       <p>В учебном банке можно задать вопрос по операциям и проверить ответ по записям.</p></>:
      pair&&fact?<><button className="dm-primary" disabled={waiting} onClick={next}>{waiting?'Пересчитываю…':'Убрать квитанцию и пересчитать'}<ArrowRight size={17}/></button>
       <p>Исходное дело и сам файл останутся без изменений.</p></>:
      complete&&normal&&!pair?<><button className="dm-primary" disabled={waiting} onClick={next}>{waiting?'Читаю материалы…':'Сравнить две выгрузки'}<ArrowRight size={17}/></button>
       <p>Нажмите на строку дела, чтобы увидеть причины и рекомендации.</p></>:
      active?<progress aria-label="Разобрано дел" max={active.total} value={entries.length}/>:
      <>{pair&&!fact&&<p role="alert">В деле нет квитанции для эксперимента. Нужна новая серия.</p>}
       <button className="dm-primary" onClick={start} disabled={!ready}><Play size={15} fill="currentColor"/>{busy?'Идёт другой запуск…':loading?'Загружаю сценарии…':'Запустить 6 сценариев'}</button>
       {!busy&&!loading&&demo.length!==6?<button className="dm-secondary" onClick={()=>location.reload()}>Обновить страницу</button>:
        <p>Три пары учебных событий. Ариадна предложит действия, а решение останется за вами.</p>}</>}
    </div>
   </div>
   {current&&!busy&&<div className="dm-foot"><button onClick={()=>go('home')}>Все результаты <ArrowUpRight size={15}/></button>
     {normal&&(!pair||fact)&&<button disabled={!ready||waiting} onClick={start}><RotateCcw size={15}/>Запустить заново</button>}</div>}
  </div>
 </div>
}
