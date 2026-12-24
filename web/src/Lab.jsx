import React,{useState} from 'react'
import {FlaskConical, ArrowRight, Layers} from 'lucide-react'
import {Modal,probes,icon,rules} from './common'

const fields=[
  ['origin','Запуск',{scheduler:'По расписанию', console:'Из консоли'}],
  ['permit','Заявка',{approved:'Согласована',denied:'Отклонена',missing:'Нет записи'}],
  ['destination','Куда отправить файл',{vault:'vault · разрешено',stage:'stage · запрещено',both:'vault и stage · две копии'}],
  ['transfer_id','Номер передачи',{present:'Сохранён',lost:'Потерян в квитанции'}],
  ['build','Конфигурация',{release:'Эталонная сборка',local:'Локальная правка'}],
  ['mfa','Второй этап входа',{verified:'Подтверждён',bypassed:'Без подтверждения'}],
  ['offline','Недоступный источник',{'':'Все доступны', ...probes}],
]
const options=[['Выгрузка на stage','Резервная копия'],['Локальная правка','Плановое обновление'],['Без подтверждения','Штатный вход']]

export function describeActivity(f){
  const choices={
    transfer:{vault:'Файл отправится только в разрешённое хранилище.',stage:'Файл отправится на запрещённый адрес.',both:'Файл уйдёт в хранилище и на второй, запрещённый адрес.'}[f.destination],
    change:f.build==='release'?'Настройки обновятся до утверждённой версии.':'Настройки изменятся вручную и разойдутся с эталоном.',
    access:'После пяти ошибок входа '+(f.mfa==='verified'?'пользователь подтвердит вход вторым способом.':'вход пройдёт без второго подтверждения.')
  }
  return choices[f.rule]+(f.transfer_id==='lost'?' В последней квитанции не будет номера передачи.':'')+(f.offline?' Недоступен источник «'+probes[f.offline]+'».':'')
}

export function Lab({demo,close,run,initial=null,previous,hosted}) {
  const [form,setForm]=useState(previous??demo[initial]??demo[1])
  const [custom,setCustom]=useState(initial!==null)
  const relevant={transfer:['destination','transfer_id'],access:['mfa'],change:['build']}
  const main=['origin','permit',...relevant[form.rule]]
  const extra=fields.filter(([k])=>!main.includes(k))
  const changed=extra.filter(([k])=>form[k]!==demo[Object.keys(rules).indexOf(form.rule)*2+1][k])
  const render=([field,label,choices])=>
        <label key={field}>{label}
          <select value={form[field]??''} onChange={e=>setForm({...form,[field]:e.target.value||null})}>
            {Object.entries(choices).map(([v,l])=><option key={v} value={v}>{l}</option>)}
          </select>
        </label>
  return <Modal close={close} title={custom?"Какое событие проверить?":"Лаборатория"}>
    <p>{custom?'Выберите, что произойдёт. Агент получит только сигнал и сам соберёт доказательства.':'Попробуйте два похожих действия и сравните выводы.'}</p>
    <div className="seg">
      <button className={!custom?'selected':''} onClick={()=>setCustom(false)}>Готовые сценарии</button>
      <button className={custom?'selected':''} onClick={()=>setCustom(true)}>Свой сценарий</button>
    </div>
    {custom?<div className="form lab-fields">
      <label>Срабатывание
        <select value={form.rule} onChange={e=>setForm(demo[Object.keys(rules).indexOf(e.target.value)*2+1])}>
          {Object.entries(rules).map(([v,l])=><option key={v} value={v}>{l}</option>)}
        </select>
      </label>
      <div className="lab-start"><b>Начальные условия</b>
      <div>{options[Object.keys(rules).indexOf(form.rule)].map((name,j)=>{
        const preset=demo[Object.keys(rules).indexOf(form.rule)*2+j]
        return <button key={name} aria-pressed={fields.every(([k])=>form[k]===preset[k])} onClick={()=>setForm(preset)}>{name}</button>
      })}</div>
      <small aria-live="polite">{describeActivity(form)}</small></div>
      {fields.filter(([k])=>main.includes(k)).map(render)}
      <details key={form.rule} className="lab-more">
        <summary>Дополнительные условия{changed.length>0?' · изменено '+changed.length:''}</summary>
        {extra.map(render)}
      </details>
      <div className="lab-submit"><small>{hosted?'Онлайн · показания датчиков смоделированы':'Учебный стенд · только локальные действия'}</small><button className="primary full" onClick={()=>run([form])}><FlaskConical/>Создать срабатывание</button></div>
    </div>:<>
      {Object.entries(rules).map(([k,label],i)=>{
        const Icon=icon[k]
        return <div className="pair" key={k}>
          <h3><Icon size={16}/>{label}</h3>
          <div>{options[i].map((s,j)=>
            <button key={s} onClick={()=>run([demo[2*i+j]])}>{s} <ArrowRight size={14}/></button>)}</div>
        </div>
      })}
      <button className="primary full" onClick={()=>run(demo)}><Layers/>Запустить все 6 сценариев</button>
      <div className="pair">
        <h3><FlaskConical size={16}/>Эксперимент с двумя копиями</h3>
        <p>Одна копия уходит в хранилище, другая — за пределы разрешённого маршрута. Меняется только наличие номера в последней квитанции.</p>
        <div>{['present','lost'].map((id,i)=><button key={id} onClick={()=>run([{...demo[1],destination:'both',origin:'console',transfer_id:id}])}>
          {i?'Номер потерян':'Номер сохранён'}<ArrowRight size={14}/></button>)}</div>
      </div>
    </>}
  </Modal>
}

