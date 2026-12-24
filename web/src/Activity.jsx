import React,{useEffect,useState} from 'react'
import {ArrowUpRight,LogIn,LogOut,ArrowRightLeft,Ban,ArrowRight,RefreshCw} from 'lucide-react'
import {api} from './common'
import Glyph from './visual/Glyph'
import './activity.css'

const types={transfer:'Перевод',login:'Вход',logout:'Выход',denied:'Отказ'}
const icons={transfer:ArrowRightLeft,login:LogIn,logout:LogOut,denied:Ban}
function destination(event){
 const url=new URL(location.href)
 if(event)url.searchParams.set('event',event)
 else url.searchParams.delete('event')
 window.history.replaceState({},'',url)
}

export default function Activity({profile,ask,showTable}){
 const [rows,update]=useState(null),[refresh,bump]=useState(0)
 const [id,pick]=useState(()=>new URLSearchParams(location.search).get('event'))
 const [filter,choose]=useState('all'),[error,fail]=useState(''),[extra,extend]=useState(null)
 const visible=(rows||[]).filter(r=>filter==='all'||filter===r.kind)
 const selected=id?(visible.find(r=>r.id===id)||extra):visible[0]
 useEffect(()=>{
   let active=true,fetching=false
   async function request(){
    if(document.hidden||fetching)return
    fetching=true
    try{
     const list=await api('bank/'+profile+'/activity')
     if(!active)return
     update(list);fail('')
     if(id&&!list.find(r=>r.id===id)){
       const other=await api('bank/'+profile+'/activity/'+encodeURIComponent(id))
       if(active)extend(other)
     }
    }catch(e){if(active)fail(e.message)}finally{fetching=false}
   }
   request()
   const timer=setInterval(request,4000)
   document.addEventListener('visibilitychange',request)
   return()=>{active=false;clearInterval(timer);document.removeEventListener('visibilitychange',request)}
 },[profile,refresh,id])
 function select(event){extend(null);pick(event);destination(event)}
 const pass=selected?.kind==='transfer'
 const account=selected?.from_account
 const show=script=>showTable(script+' | LIMIT 30')
 return <div className="act">
  <div className="act-top">
    <div><h1>Входы и переводы</h1><p>До 80 последних событий · Время Астаны (UTC+5) · Обновление каждые 4 с</p></div>
    <button aria-label="Обновить события" title="Обновить события" onClick={()=>bump(refresh+1)}><RefreshCw size={16}/></button>
    <a href="/?mobile=1">Открыть Нить Банк <ArrowUpRight size={16}/></a>
  </div>
  {error&&<p className="act-err" role="alert">{error} <button onClick={()=>select(null)}>Показать последние события</button></p>}
  {!rows&&!error?<p role="status">Подключаю журнал…</p>:!rows?.length?<div className="act-empty"><Glyph name="bank" size={35}/><h2>Пока нет событий</h2><p>Войдите в Нить Банк под учебным профилем. Вход появится здесь. После перевода из чека можно открыть его проверку.</p><a href="/?mobile=1">Перейти к учебному входу <ArrowRight size={16}/></a></div>:
  <div className="act-grid">
    <div>
     <div className="act-filters">{Object.entries({all:'Все',transfer:'Переводы',login:'Входы',denied:'Отказы',logout:'Выходы'}).map(([k,name])=><button key={k} aria-pressed={filter===k} onClick={()=>{choose(k);select(null)}}>{name}</button>)}</div>
     <div className="act-list">{visible.map(r=>{
       const Icon=icons[r.kind]
       return <button className="act-row" key={r.id} aria-pressed={selected?.id===r.id} onClick={()=>select(r.id)}>
        <i className={r.kind}><Icon size={17}/></i>
        <span><b>{types[r.kind]}</b><small>{r.id}</small></span>
        <span>{r.client||'Без профиля'}<small>{r.branch}</small></span>
        <span>{r.amount!=null?r.amount.toLocaleString('ru-RU')+' ₸':''}</span>
        <time>{new Date(r.at).toLocaleTimeString('ru-RU',{timeZone:'Asia/Almaty'})}</time>
       </button>
     })}
     {!visible.length&&<p>По этому фильтру событий нет.</p>}</div>
    </div>
    {selected&&<section className="act-detail" aria-live="polite">
     <div className="act-head"><strong>{selected.id}</strong><span>{new Date(selected.at).toLocaleString('ru-RU',{timeZone:'Asia/Almaty'})}</span></div>
     <h2>{pass?'Перевод проведён':types[selected.kind]}</h2>
     <p>{selected.description}</p>
     <dl>
      <dt>Клиент</dt><dd>{selected.client||'Не определён'}</dd>
      <dt>Отделение</dt><dd>{selected.branch||'Неизвестно'}</dd>
      {pass&&<><dt>Списание</dt><dd>{account}</dd>
       <dt>Зачисление</dt><dd>{selected.to_account||'В другом отделении'}</dd>
       <dt>Сумма</dt><dd>{selected.amount!=null?selected.amount.toLocaleString('ru-RU')+' ₸':'Только для аудитора'}</dd></>}
     </dl>
     <button className="act-main" onClick={()=>ask('Проверь событие '+selected.id)}><Glyph name="chat"/>Проверить с аналитиком<ArrowRight size={16}/></button>
     <button onClick={()=>show("FROM mobile_events | WHERE id = '"+selected.id+"'")}><Glyph name="steps"/>Исходная запись</button>
     {account&&<button onClick={()=>show("FROM mobile_accounts | WHERE account = '"+account+"'")}><Glyph name="operations"/>Текущий счёт отправителя</button>}
     {account&&<button onClick={()=>show("FROM documents | WHERE account = '"+account+"'")}><Glyph name="paper"/>Документы по счёту</button>}
     <small>Данные входа и ключи подтверждения скрыты. Журнал фиксирует действия учётной записи.</small>
    </section>}
  </div>}
 </div>
}
