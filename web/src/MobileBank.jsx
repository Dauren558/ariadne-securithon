import React, {useEffect, useId, useRef, useState} from 'react'
import {
  AlertCircle, ArrowDownLeft, ArrowLeft, ArrowRight, ArrowUpRight, Check, ChevronRight,
  CircleUserRound, Clock3, Delete, Eye, EyeOff, House, KeyRound, LogIn, LogOut,
  ReceiptText, RefreshCw, Search, Send, ShieldCheck, ShieldX, X
} from 'lucide-react'
import './mobile.css'

const amountFormat = new Intl.NumberFormat('ru-RU',{useGrouping:true,maximumFractionDigits:2})
const timeFormat = new Intl.DateTimeFormat('ru-RU',{timeZone:'Asia/Almaty',hour:'2-digit',minute:'2-digit'})
const dateFormat = new Intl.DateTimeFormat('ru-RU',{timeZone:'Asia/Almaty',day:'numeric',month:'long',year:'numeric'})
const cash = (amount,currency='KZT') => amount == null ? '—' :
  amountFormat.format(amount) + '\u00a0' + ({KZT:'₸',USD:'$'}[currency] || currency)
const alias = account => account ? '•••• ' + String(account).slice(-4) : '—'
const first = name => name?.trim().split(/\s+/)[0] || ''
const personId = p => p?.client || p?.account
const toDate = at => dateFormat.format(new Date(at))
const toTime = at => timeFormat.format(new Date(at))
const authTitle = {login:'Вход в банк',logout:'Выход из банка',denied:'Операция отклонена'}
const MAX_AMOUNT = 1_000_000

async function mobileRequest(path,body,keepalive=false) {
  let response
  try {
    response=await fetch('/api/mobile/'+path,{
      method:body ? 'POST':'GET',
      credentials:'same-origin', cache:'no-store', keepalive,
      headers:{'X-Episteme':'local',...(body ? {'Content-Type':'application/json'}:{})},
      ...(body ? {body:JSON.stringify(body)}:{})
    })
  } catch {
    throw new Error('Нет связи с учебным банком. Проверьте подключение и повторите запрос.')
  }
  const value=await response.json().catch(()=>null)
  if (!response.ok || !value) {
    throw Object.assign(new Error(typeof value?.detail==='string' ? value.detail :
      'Банк не смог выполнить запрос. Попробуйте ещё раз.'),{status:response.status})
  }
  return value
}

function Logo({compact=false}) {
  return <span className="nb-logo">
    <svg width="38" height="32" viewBox="0 0 38 32" fill="none" aria-hidden="true">
      <path d="M3 22V10C3 6.7 5.5 5 8 5c8.4 0 12.1 22 21 22 3.6 0 6-2.6 6-6V9"
        stroke="currentColor" strokeLinecap="round" strokeWidth="5.5"/>
      <path d="M3 15v7a5 5 0 0 0 5 5c8.4 0 13-22 22-22a5 5 0 0 1 5 5v6"
        stroke={compact?'#6be7ff':'#00bce9'} strokeLinecap="round" strokeWidth="5.5"/>
    </svg>
    <span>Нить <b>Банк</b></span>
  </span>
}

function Avatar({person}) {
  const name=person?.name || ''
  const hash=[...name].reduce((sum,s)=>sum+s.charCodeAt(0),0)
  const initials=name.trim().split(/\s+/).slice(0,2).map(p=>p[0]).join('')
  return <span className="nb-avatar" data-color={hash%5} aria-hidden="true">
    <svg viewBox="0 0 64 64" fill="none">
      <path d="M-3 27Q22 66 66 16V65H0Z" fill="currentColor" opacity=".09"/>
      <path d="M-4 44Q43 21 69 56V70H-4Z" fill="currentColor" opacity=".085"/>
    </svg>
    <span>{initials || <CircleUserRound size={18}/>}</span>
  </span>
}

// A line engraving in card coordinates, so the whole group stays crisp at
// phone and desktop pixel densities. No payment-network mark or invented PAN.
function Current({dollars=false}) {
  const key='nbw'+useId().replace(/[^A-Za-z0-9]/g,'')
  const ink=dollars ? '#81f7da':'#5ceaff'
  const grad=name=>'url(#'+key+name+')'
  return <svg className="nb-current" viewBox="0 0 580 354" preserveAspectRatio="none" aria-hidden="true">
    <defs>
      <linearGradient id={key+'mix'} x1=".23" y1="0" x2=".79" y2="1">
        <stop stopColor={dollars?'#0c3c48':'#142d4e'}/>
        <stop offset=".72" stopColor={dollars?'#082c3c':'#0b1937'}/>
        <stop offset="1" stopColor="#091227"/>
      </linearGradient>
      <linearGradient id={key+'blue'} x1="0" y1=".7" x2=".98" y2=".25">
        <stop stopColor={dollars?'#007591':'#1243a6'} stopOpacity="0"/>
        <stop offset=".69" stopColor={dollars?'#059b9a':'#2469ef'}/>
        <stop offset="1" stopColor={dollars?'#17e1ae':'#00c3ff'}/>
      </linearGradient>
      <linearGradient id={key+'edge'} x1=".21" y1=".55" x2="1" y2=".13">
        <stop stopColor="#3168cf" stopOpacity="0"/><stop offset=".55" stopColor={ink} stopOpacity=".86"/>
        <stop offset="1" stopColor="#d8fcff" stopOpacity=".7"/>
      </linearGradient>
      <radialGradient id={key+'shade'} cx=".78" cy=".13" r=".67">
        <stop stopColor={dollars?'#00afbc':'#236bfb'} stopOpacity=".65"/>
        <stop offset="1" stopColor="#142d4e" stopOpacity="0"/>
      </radialGradient>
    </defs>
    <path d="M0 0h580v354H0z" fill={grad('mix')}/>
    <path d="M0 0h580v354H0z" fill={grad('shade')}/>
    <path d="M-1 293C204 159 302 434 411 236S524 87 588 125V285C430 89 403 497 224 323Q124 237 0 352Z"
      fill={grad('blue')} opacity=".75"/>
    <g stroke={grad('edge')} fill="none" strokeWidth=".85">
      {Array.from({length:54},(_,i)=>
        <path key={i} d={'M-25 '+(277+i*1.95)+' C166 '+(163+i*.55)+' 300 '+
          (462-i*2.5)+' 407 '+(229+i*.83)+' S548 '+(56+i*2.4)+' 611 '+(126+i*2.2)}/>)}
    </g>
    <path d="M245 380C435 340 446 110 590 230V390Z" fill={grad('blue')} opacity=".68"/>
    <g stroke={grad('edge')} strokeWidth=".9" fill="none" opacity=".78">
      {Array.from({length:30},(_,i)=><path key={i} d={'M38 '+(388-i*1.6)+' C339 '+
        (92+i*4.1)+' 392 '+(490+i*.35)+' 611 '+(114+i*6.8)}/>)}
    </g>
  </svg>
}

function Plastic({person,account,hidden,toggleHidden}) {
  const preview = !account
  const foreign=account?.currency==='USD'
  const masked=alias(account?.account || person?.account)
  return <div className="nb-plastic" data-cover={preview}>
    <Current dollars={foreign}/>
    <div className="nb-plastic-top">
      <Logo compact/>
      <span>{account?.currency || 'KZT'}</span>
    </div>
    {preview ? <svg className="nb-chip" width="59" height="42" viewBox="0 0 59 42" aria-hidden="true">
      <rect x="1" y="1" width="57" height="40" rx="8" fill="#eaffff" fillOpacity=".8"/>
      <g stroke="#38587a" strokeWidth="1.4" fill="none" opacity=".74">
        <rect x="19" y="10" width="21" height="22" rx="5"/>
        <path d="M1 14h18M1 27h18M40 14h18M40 27h18M14 1l8 10m22-10-8 10m-22 30 8-10m22 10-8-10"/>
      </g>
    </svg> :
      <div className="nb-card-amount">
        <button type="button" onClick={toggleHidden} aria-label={hidden?'Показать баланс':'Скрыть баланс'}>
          Доступно {hidden?<EyeOff size={17}/>:<Eye size={17}/>}
        </button>
        <strong aria-live="polite">{hidden?'••• •••':cash(account.available,account.currency)}</strong>
      </div>}
    <div className="nb-plastic-bottom">
      <span>{person?.name || 'Учебный счёт'}</span>
      <span>{masked}</span>
    </div>
  </div>
}

function Notice({text}) {
  return text ? <div className="nb-notice" role="alert"><AlertCircle size={17}/><span>{text}</span></div> : null
}

function Sheet({title,close,children,busy,onKeyDown}) {
  const dialog=useRef(null)
  useEffect(()=>{
    const el=dialog.current
    el.showModal()
    return ()=>el.close()
  },[])
  return <dialog ref={dialog} className="nb-sheet" aria-label={title} onKeyDown={onKeyDown}
    onCancel={e=>{e.preventDefault();if (!busy)close()}}
    onClick={e=>{if(!busy && e.target===dialog.current)close()}}>
    <div className="nb-sheet-body">
      <div className="nb-sheet-head"><h2>{title}</h2>
        <button type="button" className="nb-icon" onClick={close} disabled={busy} aria-label="Закрыть"><X size={20}/></button>
      </div>
      {children}
    </div>
  </dialog>
}

function SignIn({profiles,busy,error,resetError,login}) {
  const [choice,pick]=useState(0)
  const [manual,pad]=useState(false)
  const [code,enter]=useState('')
  const user=profiles[choice] || profiles[0]
  function key(value) {
    if(busy) return
    resetError()
    if (value==='delete') enter(old=>old.slice(0,-1))
    else if (/^\d$/.test(value)) enter(old=>old.length<4 ? old+value : old)
  }
  function attempt(pin) {
    if(busy || !user)return
    enter('')
    login(user.login,pin)
  }
  function cancel(){
    pad(false);enter('');resetError()
  }
  return <div className="nb-welcome">
    <div className="nb-cover">
      <svg viewBox="0 0 850 560" className="nb-swell" preserveAspectRatio="none" aria-hidden="true">
        {Array.from({length:26},(_,i)=><path key={i} d={'M-20 '+(161+i*5.4)+' C108 '+
          (186-i*2.5)+' 380 '+(670-i*6.5)+' 642 '+(438-i*4)+' T891 '+(321+i*1.9)}
          stroke="#82bded" fill="none" strokeWidth=".9"/>)}
      </svg>
      <Plastic person={user}/>
    </div>
    <div className="nb-entry">
      <h1>Вход в банк</h1>
      <p>Выберите учебный профиль. Личные данные не нужны.</p>
      <div className="nb-choices" role="group" aria-label="Учебные профили">
        {profiles.map((p,i)=>
          <button type="button" key={p.client} aria-pressed={i===choice} disabled={Boolean(busy)}
            onClick={()=>{pick(i);resetError()}}>
            <Avatar person={p}/>
            <span><strong>{p.name}</strong><small>{p.branch}</small></span>
            <i>{choice===i && <Check size={14} strokeWidth={3}/>}</i>
          </button>)}
      </div>
      {!manual && <Notice text={error}/>}
      <button type="button" className="nb-primary" disabled={!user || Boolean(busy)}
        onClick={()=>attempt(user.pin)}>
        {busy ? 'Входим…' : 'Войти как '+first(user?.name)}<ArrowRight size={18}/>
      </button>
      <button type="button" className="nb-text nb-pin-launch" onClick={()=>{resetError();pad(true)}}
        disabled={!user || Boolean(busy)}><KeyRound size={16}/>Ввести учебный ПИН вручную</button>
    </div>
    {manual && <Sheet title="Учебный ПИН" close={cancel} busy={Boolean(busy)} onKeyDown={e=>{
      if (e.key==='Backspace' || /^\d$/.test(e.key)) {
        e.preventDefault();key(e.key==='Backspace'?'delete':e.key)
      }
    }}>
      <div className="nb-pin">
        <p>{user.name} · {user.login}</p>
        <p>Код для этого профиля <b>{user.pin}</b></p>
        <div className="nb-digits" aria-live="polite" aria-label={'Введено цифр '+code.length+' из 4'}>
          {[0,1,2,3].map(i=><i key={i} data-entered={code.length>i}/>)}
        </div>
        <Notice text={error}/>
        <div className="nb-keypad">{[1,2,3,4,5,6,7,8,9,'delete',0,'ok'].map(n=>
          <button type="button" key={n} disabled={Boolean(busy) || (n==='ok' && code.length!==4)}
            autoFocus={n===1} aria-label={n==='delete'?'Удалить цифру':n==='ok'?'Подтвердить ПИН':String(n)}
            onClick={()=>n==='ok'?attempt(code):key(String(n))}>
            {n==='delete'?<Delete/>:n==='ok'?<ArrowRight/>:n}</button>)}</div>
      </div>
    </Sheet>}
  </div>
}

function Destinations({people,recipient,onPick,disabled}) {
  return <div className="nb-destinations" role="group" aria-label="Получатели">
    {people.map(p=>
      <button type="button" key={personId(p)} aria-pressed={recipient?.account===p.account}
        aria-label={p.name+', '+p.branch} disabled={disabled} onClick={()=>onPick(p)}>
        <Avatar person={p}/>
        <span><strong>{first(p.name)}</strong><small>{alias(p.account)}</small></span>
      </button>)}
  </div>
}

function Accounts({person,account,change,hidden,toggleHidden}) {
  return <div className="nb-accounts">
    <Plastic {...{person,account,hidden,toggleHidden}}/>
    <div className="nb-switcher" role="group" aria-label="Мои счета">
      {person.accounts.map(a=>
        <button type="button" key={a.account} aria-pressed={a.account===account.account}
          onClick={()=>change(a)}>
          <i>{a.currency==='KZT'?'₸':'$'}</i>
          <span><strong>{a.currency==='KZT'?'Тенге':'Доллары США'}</strong><small>{alias(a.account)}</small></span>
          {a.account===account.account && <Check size={16} strokeWidth={2.4}/>}
        </button>)}
    </div>
    {account.reserved>0 && <div className="nb-hold"><Clock3 size={15}/>
      В резерве {hidden?'••• •••':cash(account.reserved,account.currency)}
    </div>}
  </div>
}

function Transfer({people,recipient,select,account,kt,openTenge,raw,edit,preview,hidden,busy,standalone}) {
  const amount=Number(raw)
  const hasAmount=raw!==''
  const valid=/^\d+$/.test(raw) && Number.isSafeInteger(amount) && amount>=1 && amount<=MAX_AMOUNT
  const problem=!hasAmount ? '' : !valid ? 'Введите целое число от 1 до 1 000 000 тенге.' :
    amount>kt.available ? 'На счёте недостаточно доступных средств.' : ''
  const canSubmit=Boolean(recipient && valid && !problem && !busy)
  const input=useRef(null)
  const choose=p=>{
    select(p)
    input.current?.focus({preventScroll:true})
  }
  if(account.currency!=='KZT') return <div className="nb-foreign nb-block">
    <span className="nb-foreign-mark">$</span>
    <h2>Счёт в долларах</h2>
    <p>Баланс можно посмотреть здесь. Переводы доступны со счёта в тенге.</p>
    <button type="button" className="nb-primary" onClick={openTenge}>Перейти на счёт в тенге<ArrowRight size={18}/></button>
  </div>
  return <form className="nb-transfer nb-block" onSubmit={e=>{
    e.preventDefault()
    if(canSubmit)preview({from_account:kt.account,to_account:recipient.account,amount})
  }}>
    <div className="nb-row nb-between">
      <h2>{standalone?'Кому':'Быстрый перевод'}</h2>
      <span className="nb-free">Без комиссии</span>
    </div>
    <Destinations people={people} recipient={recipient} onPick={choose} disabled={Boolean(busy)}/>
    <div className="nb-amount-field">
      <label htmlFor="nb-sum">Сумма перевода</label>
      <div className="nb-cash-box" data-error={Boolean(problem)}>
        <input id="nb-sum" ref={input} type="text" inputMode="numeric" autoComplete="off" value={raw}
          placeholder="0" disabled={Boolean(busy)} maxLength={10} aria-invalid={Boolean(problem)}
          aria-describedby={problem?'nb-amount-error':undefined}
          onChange={e=>edit(e.target.value.replace(/\s/g,''))}/>
        <span>₸</span>
      </div>
      {problem ? <p role="alert" id="nb-amount-error">{problem}</p> :
        <div className="nb-presets">{[1000,5000,10000,25000].map(value=>
          <button key={value} type="button" disabled={Boolean(busy) || value>kt.available}
            aria-pressed={amount===value} onClick={()=>edit(String(value))}>{amountFormat.format(value)}</button>)}</div>}
    </div>
    {standalone && <div className="nb-source">
      <span>Со счёта {alias(kt.account)}</span><strong>{hidden?'••• •••':cash(kt.available)}</strong>
    </div>}
    <button type="submit" className="nb-primary" disabled={!canSubmit}>
      {busy==='preview' ? 'Проверяем…':'Проверить перевод'}<ArrowRight size={18}/>
    </button>
  </form>
}

function Review({preview,person,hidden,busy,error,confirm,cancel,expired}) {
  const expiry=Date.parse(preview.expires_at)
  const [now,setNow]=useState(()=>Date.now())
  const left=Math.max(0,Math.ceil((expiry-now)/1000))
  const ended=useRef(false)
  useEffect(()=>{
    const id=setInterval(()=>setNow(Date.now()),500)
    return ()=>clearInterval(id)
  },[])
  useEffect(()=>{
    if(!busy && left===0 && !ended.current){
      ended.current=true
      expired()
    }
  },[busy,left,expired])
  const timer=Math.floor(left/60)+':'+String(left%60).padStart(2,'0')
  return <Sheet title="Проверьте перевод" close={cancel} busy={Boolean(busy)}>
    <div className="nb-confirm">
      <div className="nb-route"><Avatar person={person}/><i/><ArrowRight size={20}/><i/><Avatar person={preview.recipient}/></div>
      <strong className="nb-total">{cash(preview.amount,preview.currency)}</strong>
      <p>Получатель <b>{preview.recipient.name}</b></p>
      <dl className="nb-details">
        <div><dt>Со счёта</dt><dd>{preview.from_account}</dd></div>
        <div><dt>На счёт</dt><dd>{preview.to_account}</dd></div>
        <div><dt>Комиссия</dt><dd>{cash(preview.fee,preview.currency)}</dd></div>
        <div><dt>Остаток после перевода</dt><dd>{hidden?'••• •••':cash(preview.balance_after,preview.currency)}</dd></div>
      </dl>
      <p className="nb-timer"><Clock3 size={15}/>Резерв действует ещё {timer}</p>
      <Notice text={error}/>
      <button type="button" className="nb-primary" disabled={Boolean(busy)||left===0} onClick={confirm}>
        {busy==='confirm'?'Переводим…':'Подтвердить перевод'}<ArrowRight size={18}/>
      </button>
      <button type="button" className="nb-text" disabled={Boolean(busy)} onClick={cancel}>
        {busy==='cancel'?'Возвращаемся…':'Изменить перевод'}
      </button>
    </div>
  </Sheet>
}

function EventIcon({row}) {
  const Icon=row.status==='denied'?ShieldX:row.kind==='login'?LogIn:row.kind==='logout'?LogOut:
    row.direction==='in'?ArrowDownLeft:ArrowUpRight
  return <span className="nb-event-icon" data-state={row.direction || row.status}><Icon size={20} strokeWidth={1.8}/></span>
}

function EventRow({row,hidden,open}) {
  const title=row.counterparty || authTitle[row.kind] || 'Событие'
  const subtitle=row.kind==='transfer'?(row.direction==='in'?'Поступление':'Перевод'):row.description
  return <button type="button" className="nb-event-row" onClick={()=>open(row)}>
    <EventIcon row={row}/>
    <span className="nb-event-name"><strong>{title}</strong><small>{subtitle}</small></span>
    <span className="nb-event-value" data-state={row.direction || row.status}>
      {row.amount!=null && <strong>{hidden?'••• •••':(row.direction==='in'?'+':'−')+cash(row.amount,row.currency)}</strong>}
      <small>{toTime(row.at)}</small>
    </span>
    <ChevronRight size={16}/>
  </button>
}

const filters=[['all','Все'],['out','Переводы'],['in','Поступления'],['access','Входы и выходы'],['denied','Отказы']]
function Activity({history,hidden,open,showAll,refresh,busy}) {
  const [filter,setFilter]=useState('all')
  const [search,setSearch]=useState('')
  const compact=Boolean(showAll)
  const key=search.trim().toLocaleLowerCase('ru-RU')
  const events=compact?history.slice(0,4):history.filter(row=>{
    const matches=filter==='all'||row.direction===filter||
      (filter==='access' && ['login','logout'].includes(row.kind))||
      (filter==='denied' && row.status==='denied')
    return matches && (!key || [row.counterparty,row.description,row.id,row.from_account,row.to_account,toDate(row.at)]
      .join(' ').toLocaleLowerCase('ru-RU').includes(key))
  })
  return <div className={'nb-activity nb-block'+(compact?' nb-short':'')}>
    <div className="nb-row nb-between">
      <h2>{compact?'Последние операции':'История операций'}</h2>
      {compact?<button type="button" className="nb-text" onClick={showAll}>Все <ChevronRight size={16}/></button>:
        <button type="button" className="nb-icon" title="Обновить" aria-label="Обновить операции"
          disabled={Boolean(busy)} onClick={refresh}><RefreshCw size={17} className={busy==='refresh'?'nb-spin':''}/></button>}
    </div>
    {!compact && <>
      <label className="nb-search"><Search size={17}/><input type="search" value={search}
        aria-label="Поиск по операциям" onChange={e=>setSearch(e.target.value)} placeholder="Имя, счёт или номер операции"/></label>
      <div className="nb-filters">{filters.map(([id,label])=>
        <button key={id} type="button" aria-pressed={filter===id} onClick={()=>setFilter(id)}>{label}</button>)}</div>
    </>}
    {events.length===0 && <div className="nb-empty"><ReceiptText size={26}/>{history.length?'По этим условиям операций нет':'Здесь появятся ваши операции'}</div>}
    {events.map((row,i)=><React.Fragment key={row.id}>
      {(!i || toDate(row.at)!==toDate(events[i-1].at)) && <h3>{toDate(row.at)}</h3>}
      <EventRow {...{row,hidden,open}}/>
    </React.Fragment>)}
  </div>
}

function Receipt({row,done,inspect}) {
  const transfer=row.kind==='transfer', denied=row.status==='denied'
  const message=denied?'Операция отклонена':transfer?
    row.direction==='in'?'Перевод получен':'Перевод выполнен':authTitle[row.kind] || 'Событие'
  const Icon=denied?ShieldX:Check
  return <Sheet title={transfer?'Чек перевода':'Сведения об операции'} close={done}>
    <div className="nb-confirm nb-receipt" data-denied={denied}>
      <span className="nb-success"><Icon size={26} strokeWidth={2.4}/></span>
      <h3>{message}</h3>
      {transfer && <strong className="nb-total">{cash(row.amount,row.currency)}</strong>}
      {denied && <p>{row.description}</p>}
      <dl className="nb-details">
        {transfer && <div><dt>{row.direction==='in'?'Отправитель':'Получатель'}</dt><dd>{row.counterparty}</dd></div>}
        {row.from_account && <div><dt>Со счёта</dt><dd>{row.from_account}</dd></div>}
        {row.to_account && <div><dt>На счёт</dt><dd>{row.to_account}</dd></div>}
        <div><dt>Дата</dt><dd>{toDate(row.at)}</dd></div>
        <div><dt>Время в Алматы</dt><dd>{toTime(row.at)}</dd></div>
        <div><dt>Номер операции</dt><dd>{row.id}</dd></div>
      </dl>
      <button type="button" className="nb-primary" onClick={done}>Готово</button>
      <button type="button" className="nb-text" onClick={()=>inspect(row.id)}>
        Открыть у аналитика <ArrowUpRight size={17}/>
      </button>
    </div>
  </Sheet>
}

function Profile({person,logout,busy,onExit}) {
  return <div className="nb-profile nb-block">
    <Avatar person={person}/>
    <h2>{person.name}</h2><p>Учебный профиль</p>
    <dl className="nb-details">
      <div><dt>Логин</dt><dd>{person.login}</dd></div>
      <div><dt>Отделение</dt><dd>{person.branch}</dd></div>
      {person.accounts.map(a=><div key={a.account}><dt>Счёт {a.currency}</dt><dd>{a.account}</dd></div>)}
    </dl>
    <button type="button" className="nb-primary" onClick={onExit}>К аналитику<ArrowUpRight size={17}/></button>
    <button type="button" className="nb-text" disabled={Boolean(busy)} onClick={logout}>
      <LogOut size={17}/>{busy==='logout'?'Выходим…':'Выйти из профиля'}
    </button>
  </div>
}

const tabs=[['home','Главная',House],['transfer','Переводы',Send],['history','История',ReceiptText],['profile','Профиль',CircleUserRound]]
function Navigation({screen,change,busy}) {
  return <nav className="nb-tabs" aria-label="Разделы учебного банка">
    {tabs.map(([id,title,Icon])=>
      <button type="button" key={id} aria-current={id===screen?'page':undefined}
        disabled={busy==='preview'||busy==='logout'} onClick={()=>change(id)}>
        <Icon size={21} strokeWidth={1.85}/>{title}
      </button>)}
  </nav>
}

export default function MobileBank({onExit,onInspect}) {
  const [user,setUser]=useState(null)
  const [profiles,setProfiles]=useState(null)
  const [screen,setScreen]=useState('home')
  const [currency,changeCurrency]=useState('KZT')
  const [hidden,hide]=useState(false)
  const [recipient,choose]=useState(null)
  const [raw,setRaw]=useState('')
  const [preview,setPreview]=useState(null)
  const [receipt,setReceipt]=useState(null)
  const [busy,loading]=useState('')
  const [error,fail]=useState('')
  const lock=useRef('')
  const reservation=useRef(null)
  const alive=useRef(true)

  function forgetHold(){
    reservation.current=null
    setPreview(null)
  }
  function reset(){
    setScreen('home');changeCurrency('KZT');setRaw('');choose(null);setReceipt(null);forgetHold()
  }
  async function loggedOut(){
    reset();setUser(null)
    const result=await mobileRequest('profiles')
    setProfiles(result.profiles)
  }
  async function reload(){
    const state=await mobileRequest('me')
    if(!state.authenticated){
      if(user) fail('Сеанс завершён. Выберите учебный профиль ещё раз.')
      await loggedOut()
    } else {
      if(state.client!==user?.client) reset()
      setUser(state)
    }
  }

  // One interactive request at a time. A retry of /confirm always carries
  // exactly the same reservation token, never a freshly constructed payment.
  async function run(kind,task) {
    if(lock.current) return
    lock.current=kind;loading(kind);fail('')
    try {
      await task()
    } catch(e) {
      if(e.status===401 && kind!=='login'){
        fail('Сеанс завершён. Выберите учебный профиль ещё раз.')
        await loggedOut().catch(problem=>fail(problem.message))
      } else if(kind==='confirm' && !e.status){
        fail('Не удалось получить чек. Повторите подтверждение этой же операции, чтобы узнать результат.')
      } else {
        fail(e.message)
        if((kind==='cancel'||kind==='preview') && e.status>=400 && e.status<500) {
          if(kind==='cancel') forgetHold()
          await reload().catch(()=>{})
        }
      }
    } finally {
      lock.current='';loading('')
    }
  }

  function refresh(){run('refresh',reload)}
  useEffect(()=>{
    alive.current=true
    const oldTitle=document.title
    const theme=document.querySelector('meta[name="theme-color"]')
    const oldColor=theme?.content
    document.title='Нить Банк · Учебный банк'
    if(theme)theme.content='#f8fafc'
    function release() {
      const token=reservation.current
      if(!token || lock.current==='confirm'||lock.current==='cancel')return
      reservation.current=null
      mobileRequest('cancel',{token},true).catch(()=>{})
    }
    function restore(e){
      if(e.persisted){forgetHold();setReceipt(null);run('refresh',reload)}
    }
    window.addEventListener('pagehide',release)
    window.addEventListener('pageshow',restore)
    run('boot',reload)
    return ()=>{
      alive.current=false;release()
      window.removeEventListener('pagehide',release)
      window.removeEventListener('pageshow',restore)
      document.title=oldTitle
      if(theme)theme.content=oldColor
    }
  },[])

  useEffect(()=>{
    if(!user)return
    const expiry=Date.parse(user.expires_at)
    const id=Number.isFinite(expiry) ? setTimeout(refresh,Math.max(1500,expiry-Date.now()+600)) : null
    const onVisible=()=>{
      if(!document.hidden && !reservation.current) refresh()
    }
    document.addEventListener('visibilitychange',onVisible)
    return ()=>{clearTimeout(id);document.removeEventListener('visibilitychange',onVisible)}
  },[user])
  useEffect(()=>{window.scrollTo(0,0)},[screen,user?.client])

  const login=(login,pin)=>run('login',async()=>{
    const state=await mobileRequest('login',{login,pin})
    reset();setUser(state)
  })
  const logout=()=>run('logout',async()=>{
    await mobileRequest('logout',{})
    await loggedOut()
  })
  const requestPreview=body=>run('preview',async()=>{
    const hold=await mobileRequest('preview',body)
    if(!alive.current){
      await mobileRequest('cancel',{token:hold.token},true).catch(()=>{})
      return
    }
    reservation.current=hold.token;setPreview(hold)
  })
  const confirm=()=>run('confirm',async()=>{
    const result=await mobileRequest('confirm',{token:preview.token})
    reset();setUser(result.state);setReceipt(result.receipt)
  })
  const expired=()=>run('refresh',async()=>{
    forgetHold()
    fail('Время подтверждения истекло. Проверьте перевод ещё раз.')
    await reload()
  })
  const cancel=()=>{
    if(Date.now()>=Date.parse(preview.expires_at))return expired()
    run('cancel',async()=>{
      const state=await mobileRequest('cancel',{token:preview.token})
      forgetHold();setUser(state)
    })
  }
  function navigate(next){
    if(reservation.current || lock.current==='preview')return
    if(next==='transfer')changeCurrency('KZT')
    fail('');setScreen(next)
  }
  function select(p){fail('');choose(p)}
  function change(a){fail('');changeCurrency(a.currency)}
  const kt=user?.accounts.find(a=>a.currency==='KZT')
  const account=user?.accounts.find(a=>a.currency===currency) || kt
  const form=user && <Transfer people={user.recipients} {...{recipient,select,account,kt,hidden,busy,raw}}
    edit={value=>{setRaw(value);fail('')}} openTenge={()=>changeCurrency('KZT')}
    preview={requestPreview} standalone={screen==='transfer'}/>
  const overview=user && screen==='home'

  return <div className="nb-app" data-auth={Boolean(user)}>
    <div className="nb-bar">
      <div className="nb-width nb-bar-content">
        <div className="nb-row"><Logo/><span className="nb-demo">Демо</span></div>
        {user && <Navigation screen={screen} change={navigate} busy={busy}/>}
        <button type="button" className="nb-soc" disabled={['login','logout','preview','confirm','cancel'].includes(busy)} onClick={onExit}>
          К аналитику<ArrowUpRight size={16}/>
        </button>
      </div>
    </div>
    {!user && (profiles ?
      <SignIn {...{profiles,busy,error,login}} resetError={()=>fail('')}/> :
      <div className="nb-start" role="status">
        {error ? <><Notice text={error}/><button className="nb-primary" onClick={refresh} disabled={Boolean(busy)}>Попробовать снова</button></> :
          <><RefreshCw size={21} className="nb-spin"/>Открываем банк… При первом входе готовим учебные счета.</>}
      </div>)}
    {user && <div className="nb-width nb-content" role="main">
      {!preview && <Notice text={error}/>}
      {overview && <>
        <div className="nb-greeting">
          <button className="nb-person" type="button" onClick={()=>navigate('profile')} aria-label={'Мой профиль · '+user.name}>
            <Avatar person={user}/><span>{user.name}<small>{user.branch}</small></span>
          </button>
          <button className="nb-icon" type="button" aria-label="Обновить баланс" title="Обновить баланс"
            onClick={refresh} disabled={Boolean(busy)}><RefreshCw className={busy==='refresh'?'nb-spin':''} size={18}/></button>
        </div>
        <div className="nb-hero">
          <Accounts person={user} {...{account,change,hidden}} toggleHidden={()=>hide(v=>!v)}/>
          <div className="nb-desktop-transfer">{form}</div>
          <div className="nb-mobile-transfer nb-block">
            <div className="nb-row nb-between"><h2>Перевести</h2>
              <button type="button" className="nb-text" onClick={()=>navigate('transfer')}>К переводу<ChevronRight size={16}/></button>
            </div>
            <Destinations people={user.recipients} recipient={recipient}
              onPick={p=>{select(p);navigate('transfer')}} disabled={Boolean(busy)}/>
          </div>
        </div>
        <Activity history={user.history} hidden={hidden} open={setReceipt} showAll={()=>navigate('history')}/>
      </>}
      {!overview && <div className={'nb-inside nb-'+screen+'-view'}>
        <button className="nb-return" type="button" onClick={()=>navigate('home')}><ArrowLeft size={17}/>Главная</button>
        {screen==='transfer' && form}
        {screen==='history' && <Activity history={user.history} hidden={hidden} open={setReceipt} refresh={refresh} busy={busy}/>}
        {screen==='profile' && <Profile person={user} {...{logout,busy,onExit}}/>}
      </div>}
    </div>}
    {preview && <Review person={user} {...{preview,hidden,busy,error,confirm,cancel,expired}}/>}
    {receipt && <Receipt row={receipt} done={()=>setReceipt(null)} inspect={onInspect}/>}
  </div>
}
