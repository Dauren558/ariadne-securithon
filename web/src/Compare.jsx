import React,{useEffect,useState} from 'react'
import {api,code,Modal} from './common'

export default function Compare({pairs,select,close,Outcome,scenario}){
 const [rule,setRule]=useState(Object.keys(pairs)[0]),[reports,set]=useState(null),[error,fail]=useState('')
 const key=pairs[rule]?rule:Object.keys(pairs)[0]
 const sources=pairs[key]
 const ids=sources?.map(c=>c.id).join(',')
 useEffect(()=>{
  let current=true
  set(null);fail('')
  if(ids)Promise.all(ids.split(',').map(id=>api('cases/'+id))).then(data=>{if(current)set(data)}).catch(e=>{if(current)fail(e.message)})
  return()=>{current=false}
 },[ids])
 const important={transfer:['network','receipt'],change:['files','release'],access:['logins','mfa']}
 const order=['process','permit',...(important[key]||[])]
 const questions={process:'Как запустили?',permit:'Работы согласованы?',network:'Куда отправили?',receipt:'Кто подтвердил приём?',files:'Что с файлом?',release:'Сверка со сборкой',logins:'Как вошли?',mfa:'Второй фактор'}
 return <Modal title="Почему решения разные?" close={close} wide>
  <div className="ag-pair">
   <nav>{Object.keys(pairs).map(k=><button key={k} aria-pressed={k===key} onClick={()=>setRule(k)}>{scenario[k]}</button>)}</nav>
   {!reports?<p role="status">{error||'Читаю материалы двух дел…'}</p>:<>
     <h3>{reports[0].title}</h3>
     <p>Один тип сигнала на {reports[0].alert.node}. Сравните подтверждения в двух делах.</p>
     <div className="ag-matrix">
      <div><span>Результат</span>{reports.map(r=><div key={r.number}><b>{code(r.number)}</b> <Outcome short value={r.verdict}/></div>)}</div>
      {order.map(k=><div key={k}><span>{questions[k]}</span>{reports.map(r=>{
       const f=r.observations.find(o=>o.probe===k)
       return <div key={r.number} data-state={f?.state}>{f?.summary||'Нет записи'}</div>
      })}</div>)}
      <div><span>Вывод</span>{reports.map(r=><div key={r.number}>{r.reason}</div>)}</div>
      <div><span/>{reports.map(r=><button key={r.number} onClick={()=>{close();select(r.alert.id)}}>Разбор {code(r.number)} →</button>)}</div>
     </div>
   </>}
  </div>
 </Modal>
}
