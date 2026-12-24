import React,{useEffect,useState} from 'react'
import {
  ArrowRight, CheckCircle2, ChevronRight, CircleAlert, CircleHelp, Database, FileText,
  Filter, FlaskConical, Layers, Loader, LockKeyhole, Play, ReceiptText, Search,
  Server, ShieldAlert, Table2, X
} from 'lucide-react'
import {api,code,Modal,rules} from './common'

const names={
  processes:'Процессы', connections:'Сетевые соединения', logins:'Входы в систему',
  file_changes:'Изменения файлов', permissions:'Заявки на работы', receipts:'Квитанции',
  releases:'Проверка сборки', mfa:'Второй фактор', alerts:'Срабатывания',
  deliveries:'Доставки и отправители', coverage:'Доступность данных', activity:'Связи событий'
}

const fields={
  node:'Узел', actor:'Учётная запись', session:'Сеанс', scope_id:'Номер дела', source:'Источник',
  ref:'Номер факта', state:'Результат проверки', collected_at:'Время сбора', name:'Исполняемый файл',
  program:'Программа', pid:'Процесс (PID)', ppid:'Родительский процесс', created:'Время запуска',
  origin:'Способ запуска', service:'Приёмник', remote:'Адрес приёмника', status:'Соединение',
  local_port:'Исходящий порт', read_at:'Файл прочитан', sent_at:'Время отправки',
  tx:'Номер передачи', at:'Время события', success:'Вход выполнен', failed_before:'Отказов до входа',
  second_factor:'Второй фактор', issued:'Второй фактор выдан', file:'Файл', before:'Хеш до изменения',
  after:'Хеш после изменения', modified_ns:'Время изменения', ticket:'Заявка', decision:'Решение по заявке',
  rule:'Повод для проверки', receipt:'Номер квитанции', content_sha256:'Хеш принятого файла',
  bytes:'Объём', peer_port:'Порт отправителя', accepted_at:'Время приёма', recipient:'Получатель',
  expected_sha256:'Эталонный хеш', observed_sha256:'Фактический хеш', occurred_at:'Время события',
  verdict:'Вердикт', attribution:'Связь с отправителем', permission:'Право на доставку',
  receipt_ref:'Факт приёма', network_ref:'Факт соединения', table_name:'Таблица', error:'Проблема'
}
const values={
  risk:'Отклонение', ok:'Без отклонений', not_collected:'Не запрашивали', unknown:'Нет данных',
  attack:'Атака', false_positive:'Ложное срабатывание', review:'Нужен специалист',
  console:'Вручную из консоли', scheduler:'По расписанию', approved:'Согласовано', denied:'Запрещено',
  allowed:'Разрешено', linked:'Подтверждена', time_conflict:'Время не совпадает',
  conflict:'Противоречие', verified:'Подтверждён', bypassed:'Вход без проверки',
  ESTABLISHED:'Установлено', FileNotFoundError:'Нет записи', ConnectionError:'Источник недоступен',
  TimeoutError:'Источник не ответил вовремя', LookupError:'Связь не найдена', ValueError:'Запись не прошла проверку'
}
const presets={
  processes:['program','pid','origin','node'], connections:['service','remote','pid','sent_at'],
  logins:['actor','success','failed_before','second_factor'], file_changes:['file','modified_ns','state','node'],
  permissions:['ticket','actor','decision','at'], receipts:['service','bytes','tx','accepted_at'],
  releases:['node','state','at'], mfa:['actor','issued','at'], alerts:['rule','node','verdict','occurred_at'],
  coverage:['table_name','state','error','collected_at'], activity:['actor','program','file','service']
}
const tips=[
  ['Кто получил файл?','TRACE deliveries'],
  ['Какие процессы запущены?','SHOW processes'],
  ['Чего не хватает в расследовании?','VERIFY coverage']
]
const classFor=value=>{
  if(['risk','denied','attack','bypassed','conflict','time_conflict'].includes(value))return 'risk'
  if(['review','unknown','not_collected'].includes(value))return 'unknown'
  if(['linked','ok','verified','allowed','approved','false_positive'].includes(value))return 'ok'
  return ''
}
const dateFmt=new Intl.DateTimeFormat('ru-RU',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'})
const numberFmt=new Intl.NumberFormat('ru-RU')
function display(k,value,numbers){
  if(value==null)return ({error:'—',verdict:'Без вердикта',tx:'Нет номера',program:'Не установлена'})[k]||'Нет данных'
  if(k==='scope_id')return numbers[value]||value
  if(k==='rule')return rules[value]||value
  if(k==='table_name')return names[value]||value
  if(k==='bytes')return numberFmt.format(value)+' байт'
  if(k==='issued'||k==='success')return value?'Да':'Нет'
  if(k==='created'||k==='modified_ns'||k==='at'||k.endsWith('_at')){
    const date=new Date(k==='created'?value*1000:k==='modified_ns'?value/1e6:value)
    if(Number.isFinite(+date))return dateFmt.format(date)
  }
  return values[value]||String(value)
}
const unique=(list,k)=>[...new Set(list.map(row=>row[k]).filter(Boolean))]
const count=(rows,test)=>rows.filter(test).length
function needsAttention(row){
  if(row.attribution && row.attribution!=='linked')return true
  if(row.permission==='denied'||row.permission==='unknown')return true
  if(row.service && ['psutil.tcp','demo.tcp','osquery.tcp','lab.receiver'].includes(row.source)){
    return row.service==='stage'||!row.tx
  }
  return ['risk','unknown','not_collected'].includes(row.state) ||
    ['attack','review'].includes(row.verdict)||row.service==='stage'||!!row.error
}

function summary(table,rows,live){
  const first=rows[0]
  const review=count(rows,needsAttention)
  if(!first)return 'Запрос не вернул записей. Проверьте, доступны ли нужные источники.'
  switch(table){
    case 'deliveries':{
      const denied=unique(rows.filter(r=>r.permission==='denied'),'recipient')
      const allowed=unique(rows.filter(r=>r.permission==='allowed'),'recipient')
      const unknown=unique(rows.filter(r=>r.permission==='unknown'),'recipient')
      const unlinked=count(rows,r=>r.attribution!=='linked')
      return [
        denied.length?'Получили файл без разрешения — '+denied.join(', ')+'.':'',
        allowed.length?'Разрешённая доставка — '+allowed.join(', ')+'.':'',
        unknown.length?'Нужно проверить права для '+unknown.join(', ')+'.':'',
        unlinked?'Не удалось связать с отправителем квитанций — '+unlinked+'.':
          'Для каждой показанной квитанции удалось установить программу.'
      ].filter(Boolean).join(' ')
    }
    case 'activity':
      if(rows.length===1){
        if(!first.program)return 'В журнале нет программы, которую можно связать с этим событием.'
        if(!first.service)return 'Программа '+first.program+' зафиксирована, данных о соединении нет.'
        return first.program+' на узле '+first.node+' установила соединение с '+first.service+
          '. Факт получения файла проверяется по квитанции.'
      }
      return 'Учётных записей — '+unique(rows,'actor').length+'. Узлов — '+unique(rows,'node').length+
        '. Приёмники в сетевых соединениях — '+(unique(rows,'service').join(', ')||'нет данных')+'.'
    case 'coverage':
      if(live)return 'На новом стенде ещё нет истории сборов. Выберите таблицу, чтобы запросить данные.'
      return 'Получено ответов — '+count(rows,r=>['ok','risk'].includes(r.state))+
        '. Не удалось получить данные — '+count(rows,r=>r.state==='unknown')+
        '. Не запрашивали — '+count(rows,r=>r.state==='not_collected')+'.'
    case 'alerts':
      if(live)return 'Стенд создал тестовое событие. Для разбора с вердиктом запустите сценарий в лаборатории.'
      return 'Атак — '+count(rows,r=>r.verdict==='attack')+'. Ложных тревог — '+
        count(rows,r=>r.verdict==='false_positive')+'. Нужен специалист — '+count(rows,r=>r.verdict==='review')+'.'
    case 'processes':return 'Запусков вручную — '+count(rows,r=>r.origin==='console')+
      '. По расписанию — '+count(rows,r=>r.origin==='scheduler')+'.'
    case 'connections':return 'Приёмники — '+unique(rows,'service').join(', ')+
      '. Соединение само по себе не доказывает получение файла.'
    case 'logins':return 'Успешных входов — '+count(rows,r=>r.success)+
      '. Без второго фактора — '+count(rows,r=>r.second_factor==='bypassed')+'.'
    case 'permissions':return 'Согласовано заявок — '+count(rows,r=>r.decision==='approved')+
      '. Отклонено — '+count(rows,r=>r.decision==='denied')+'. Проверьте права каждого получателя отдельно.'
    case 'receipts':return 'Приём подтвердили '+unique(rows,'service').join(', ')+
      '. Квитанций без номера передачи — '+count(rows,r=>!r.tx)+'.'
    case 'file_changes':return 'Изменения зафиксированы на '+unique(rows,'node').join(', ')+
      '. Файлов с отклонениями от эталона — '+review+'.'
    case 'releases':return 'Несовпадений с эталоном — '+count(rows,r=>r.expected_sha256!==r.observed_sha256)+'.'
    case 'mfa':return 'Провайдер подтвердил выдачу второго фактора в '+count(rows,r=>r.issued)+' из '+rows.length+' записей.'
    default:return 'Получено записей — '+rows.length+'.'
  }
}

function RowDetails({row,numbers,close}){
  return <Modal title="Подробности записи" close={close}>
    <dl className="q-fields">
      {Object.entries(row).map(([k,v])=><div key={k}>
        <dt>{fields[k]||k}</dt>
        <dd className={classFor(v)}>{display(k,v,numbers)}</dd>
      </div>)}
    </dl>
    <details className="q-source"><summary>Исходная запись JSON</summary><pre>{JSON.stringify(row,null,2)}</pre></details>
  </Modal>
}

function Delivery({row,numbers,inspect}){
  const linked=row.attribution==='linked'
  const source=linked?row.program:'Отправитель не установлен'
  const attribution=linked?'Номер передачи связывает процесс с квитанцией. Адресат и хеш файла совпадают.':
    row.attribution==='time_conflict'?'Время чтения, отправки и приёма противоречит порядку передачи.':
    row.attribution==='conflict'?'Содержимое или адреса в источниках расходятся.':
    !row.tx?'В квитанции нет номера передачи. Известен получатель, но установить программу нельзя.':
    'По номеру передачи не удалось подтвердить программу и файл.'
  const permission=row.permission==='denied'?
    (row.decision==='denied'?'Заявка отклонена.':'Получатель вне разрешённого маршрута.'):
    row.permission==='allowed'?'Доставка разрешена по заявке '+row.ticket+'.':'Права получателя на момент передачи не подтверждены.'
  return <button className="q-route" onClick={()=>inspect(row)}>
    <span className="q-route-meta">
      <span className="mono">{numbers[row.scope_id]||row.node} · {display('accepted_at',row.accepted_at,numbers)}</span>
      <span className={classFor(row.permission)}><i className="dot"/>{row.permission==='unknown'?'Права неизвестны':display('permission',row.permission,numbers)}</span>
      <ChevronRight size={15}/>
    </span>
    <span className="q-journey">
      <span><Server size={17}/><span><strong>{source}</strong><small>{linked?row.node+' · PID '+row.pid:'Нужна проверка'}</small></span></span>
      <span className={linked?'q-link':'q-link q-link-unknown'}>{linked?<ArrowRight size={16}/>:<CircleHelp size={17}/>}</span>
      <span><ReceiptText size={17}/><span><strong>{row.recipient}</strong><small>Принято · {display('bytes',row.bytes,numbers)}</small></span></span>
    </span>
    <span className="q-explain">{permission} <span className={linked?'':'unknown'}>{attribution}</span></span>
  </button>
}

function DataRows({rows,table,numbers,all,inspect}){
  if(table==='deliveries')return <div className="q-routes">{rows.map((r,i)=>
    <Delivery key={i} row={r} numbers={numbers} inspect={inspect}/>)}</div>
  const columns=presets[table]||Object.keys(rows[0]).slice(0,4)
  const columnsForView=all?['scope_id',...columns]:columns
  return <div className="q-list">
    <div className="q-row q-head" style={{'--columns':columnsForView.length}}>
      {columnsForView.map(k=><span key={k}>{fields[k]||k}</span>)}<span/>
    </div>
    {rows.map((row,i)=><button className="q-row" key={i}
      style={{'--columns':columnsForView.length}} onClick={()=>inspect(row)}>
      {columnsForView.map(k=><span key={k} className={classFor(row[k])}>
        <small>{fields[k]||k}</small>{display(k,row[k],numbers)}
      </span>)}<ChevronRight size={15}/>
    </button>)}
  </div>
}

function Output({result,numbers,scope,onQuery}){
  const [view,setView]=useState('rows')
  const [filter,setFilter]=useState('')
  const [attention,setAttention]=useState(false)
  const [detail,setDetail]=useState(null)
  const {rows,plan,missing}=result
  const table=plan.table
  const needle=filter.trim().toLocaleLowerCase('ru')
  const filtered=rows.filter(row=>(!attention||needsAttention(row)) && (!needle||
    Object.entries(row).some(([key,value])=>
      (String(value??'')+' '+display(key,value,numbers)).toLocaleLowerCase('ru').includes(needle))))
  const review=count(rows,needsAttention)
  const risk=rows.some(r=>r.permission==='denied'||r.verdict==='attack')
  const tone=risk?'risk':review||missing.length||!rows.length?'unknown':'mint'
  const Icon=risk?ShieldAlert:tone==='unknown'?CircleAlert:CheckCircle2
  const command=plan.command+' '+plan.table
  const toReceipts=['activity','connections','receipts','permissions'].includes(table)
  return <>
    <div className="q-heading"><h3>{names[table]||table}<span className="count">{rows.length}</span></h3>
      <span className="mono">{command}</span></div>
    <div className="q-overview" aria-live="polite">
      <Icon size={19} className={tone}/>
      <div><p>{summary(table,rows,scope==='live')}</p>
      {toReceipts&&scope!=='live'&&<button onClick={()=>onQuery('TRACE deliveries')}>Проверить доставки <ArrowRight size={14}/></button>}
      {!!missing.length&&<details className="q-missing"><summary>Есть пробелы в данных · {missing.length}</summary>
        <p>Пропуск записи не исключает событие.</p>
        {missing.map((m,i)=><div key={i}>{numbers[m.case_id]||m.case_id} · {names[m.source]||m.source} · {m.state==='unknown'?'Не удалось получить':'Не запрашивали'}</div>)}
      </details>}
      </div>
    </div>
    <div className="q-tabs">
      {Object.entries({rows:'Результат',raw:'Данные JSON',plan:'CaseScript',sql:'SQL'}).map(([k,label])=>
        <button key={k} aria-pressed={view===k} onClick={()=>setView(k)}>{label}</button>)}
    </div>
    {view==='rows'||view==='raw'?<>
      {!!rows.length&&<div className="q-tools">
        <label className="q-find"><Search size={14}/><input value={filter} placeholder="Поиск по записям" aria-label="Поиск по записям"
          onChange={e=>setFilter(e.target.value)} onKeyDown={e=>{if(e.key==='Escape')setFilter('')}}/>
          {filter&&<button aria-label="Очистить поиск" onClick={()=>setFilter('')}><X size={14}/></button>}</label>
        {!!review&&<button className="q-filter" aria-pressed={attention} onClick={()=>setAttention(!attention)}>
          <Filter size={13}/>Требуют внимания · {review}</button>}
        <span className="mono">{filtered.length} из {rows.length}</span>
      </div>}
      {view==='raw'?<pre>{JSON.stringify(filtered,null,2)}</pre>:
        filtered.length?<DataRows rows={filtered} table={table} numbers={numbers} all={scope==='all'} inspect={setDetail}/>:
        rows.length?<div className="q-note">Совпадений нет. <button onClick={()=>{setFilter('');setAttention(false)}}>Сбросить фильтры</button></div>:null}
    </>:<>
      <div className="q-note">{view==='sql'?'Так система получила данные для ответа.':
        'Способ выбора команды — '+result.via+'. Запрос ограничен чтением. Пропуски в данных отмечены отдельно.'}</div>
      <pre>{view==='sql'?result.sql+'\n\n:limit = '+plan.limit:JSON.stringify(plan,null,2)}</pre>
    </>}
    <div className="q-foot">
      {result.snapshot?'Новый снимок · '+display('at',result.snapshot,numbers):'Проверено дел · '+result.cases}
      {rows.length===plan.limit?' · Достигнут лимит в '+plan.limit+' строк. Сводка относится к ним.':''}
      {view==='rows'&&!!filtered.length&&<span>Откройте запись, чтобы увидеть все поля.</span>}
      {result.snapshot&&!!result.reads.length&&<details><summary>Источники · {result.reads.length}</summary>{result.reads.join(', ')}</details>}
    </div>
    {detail&&<RowDetails row={detail} numbers={numbers} close={()=>setDetail(null)}/>}
  </>
}

export default function Console({data,cases=[]}){
  const [commands,setCommands]=useState([])
  const [scope,setScope]=useState(data?'case':'live')
  const [text,setText]=useState('')
  const [result,setResult]=useState(null)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const numbers=Object.fromEntries(cases.map(c=>[c.id,code(c.number)]))
  if(data)numbers[data.alert.id]=code(data.number)
  const transfer=data?.alert.rule==='transfer'
  const initial=transfer?'TRACE deliveries':'TRACE activity'
  async function run(question,shown=question,area=scope){
    if(!question.trim()||busy)return
    setResult(null);setBusy(true);setError('');setText(shown)
    try{
      const response=area==='live'?await api('lab/query',{text:question}):
        await api('cases/'+data.alert.id+'/query',{text:question,scope:area})
      setResult(response)
    }catch(e){setError(e.message)}
    finally{setBusy(false)}
  }
  useEffect(()=>{
    api('catalog').then(setCommands).catch(e=>setError(e.message))
    if(data)run(initial,'')
  },[])
  const op=result&&result.plan.command+' '+result.plan.table
  const scopeOptions=[
    ...(data?[['case','Дело '+code(data.number),FileText],['all','До 100 дел',Layers]]:[]),
    ['live','Живой стенд',FlaskConical]
  ]
  function changeScope(next){
    if(next===scope)return
    setScope(next);setError('');setResult(null)
    if(next!=='live')run(op||initial,op||'',next)
  }
  const groups=[['Проверки',commands.filter(c=>!c.startsWith('SHOW '))],
    ['Источники',commands.filter(c=>c.startsWith('SHOW '))]]
  return <div className="console">
    <div className="case-top"><h1>Таблицы системы</h1>
      <span className="q-safe"><LockKeyhole size={14}/>Только чтение</span></div>
    <section className="card q-ask">
      <div className="q-context">
        <div className="seg" role="group" aria-label="Область запроса">
          {scopeOptions.map(([key,label,Icon])=><button key={key} className={scope===key?'selected':''}
            aria-pressed={scope===key} disabled={busy} onClick={()=>changeScope(key)}><Icon size={14}/>{label}</button>)}
        </div>
        <p>{scope==='live'?'Каждый запрос запускает новое задание на data-01.':
          scope==='all'?'Сохранённые данные последних расследований.':data.alert.node+' · '+data.title}</p>
      </div>
      <form onSubmit={e=>{e.preventDefault();run(text)}}>
        <input value={text} maxLength={350} placeholder="Задайте вопрос по-русски или введите команду CaseScript" aria-label="Вопрос на русском или CaseScript"
          onChange={e=>setText(e.target.value)} disabled={busy}/>
        <button className="primary" disabled={busy||!text.trim()}>{busy?<Loader className="spin" size={16}/>:<Play size={16}/>}Выполнить</button>
      </form>
      <div className="refs">
        {tips.map(([q,command])=><button key={q} disabled={busy} onClick={()=>run(command,q)}>{q}</button>)}
      </div>
    </section>
    <div className="q-grid">
      <section className="card q-catalog" aria-label="Каталог таблиц">
        {groups.map(([title,items])=><React.Fragment key={title}>
          <h3><Database size={15}/>{title}</h3>
          {items.map(c=>{
            const name=c.split(' ')[1]
            return <button key={c} aria-pressed={op===c} title={c} disabled={busy} onClick={()=>run(c)}>
              {names[name]||name}{op===c&&<ChevronRight size={14}/>}</button>
          })}
        </React.Fragment>)}
      </section>
      <section className="card q-output" aria-busy={busy}>
        {error&&<p className="q-note risk" role="alert">{error}</p>}
        {busy&&<div className="q-wait" role="status"><Loader className="spin" size={20}/>Проверяю данные…</div>}
        {!result&&!busy&&!error&&<div className="q-wait"><Table2 size={21}/>Задайте вопрос или выберите таблицу.</div>}
        {result&&!busy&&<Output result={result} numbers={numbers} scope={scope} onQuery={run}/>}
      </section>
    </div>
  </div>
}
