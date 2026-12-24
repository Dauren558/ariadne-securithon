import React,{useState} from 'react'
import {api,probes} from './common'
import './confidence.css'

const resultName={attack:'Атака',false_positive:'Ложная тревога',review:'Нужна проверка'}
const omit={receipt:'квитанции',mfa:'проверки второго фактора',release:'эталона сборки',permit:'заявки',logins:'журнала входов',process:'данных о программе',files:'сведений о файле',network:'сведений о соединении'}

export default function Confidence({data,inspect,compact=false}){
 const [checking,setChecking]=useState(false),[copy,setCopy]=useState(null),[error,fail]=useState('')
 const facts=data.observations||[]
 const find=ref=>facts.find(f=>f.ref===ref)
 const leading=data.hypotheses?.[0]
 const other=data.hypotheses?.[1]
 const focus=({network:'receipt',logins:'mfa',files:'release'})[data.focus]
 const changes=(data.sensitivity||[]).filter(r=>r.without!==data.verdict)
 const test=changes.find(r=>r.probe===focus)||changes[0]
 const shifts=data.trace.filter(s=>s.kind==='read'&&s.leading_after&&s.leading_before!==s.leading_after)
 const refs=(h,k)=>h?.[k]?.map(find).filter(Boolean)||[]
 async function recalculate(){
  if(!test||checking)return
  setChecking(true);fail('')
  try{setCopy(await api('cases/'+data.alert.id+'/replay',{hide:[test.ref]}))}
  catch(e){fail(e.message)}
  finally{setChecking(false)}
 }
 const group=(heading,items)=><div className="why-facts"><b>{heading}</b>{items.length?
  items.map(r=><button type="button" title={r.summary} key={r.ref} onClick={()=>inspect(r)}>{r.label}</button>):<span>Пока нет</span>}</div>
 const body=<>
  <p className="why-limit">{data.verdict==='attack'?'Подтверждено нарушение правил стенда. Из записей нельзя установить, кто сидел за компьютером и какова была цель.':
   data.verdict==='false_positive'?'Действие согласуется с проверенными записями. Если сама заявка ошибочна или журнал неполон, вывод может измениться.':
   'По имеющимся данным нельзя уверенно закрыть дело. До решения специалиста сеанс остаётся без изменений.'}</p>
  {leading&&<div className="why-version">
    <small>Какая версия лучше объясняет исходные записи?</small>
    <h4>{leading.title}</h4>
    {group('За',refs(leading,'support'))}
    {group('Против',refs(leading,'against'))}
    {other&&<details><summary>А если это «{other.title}»?</summary>
     {group('За',refs(other,'support'))}{group('Против',refs(other,'against'))}
     <p>Нажмите на источник, чтобы прочитать запись. Совпадение признаков помогает выбрать проверку. Для вердикта нужно независимое подтверждение.</p></details>}
  </div>}
  {test&&<div className="why-test">
    {!copy?<button type="button" disabled={checking} onClick={recalculate}>{checking?'Проверяю копию…':'Пересчитать без '+omit[test.probe]}</button>:
    <div role="status"><b>Копия без {omit[test.probe]} · {resultName[copy.verdict]}</b><p>{copy.reason}</p>
    <button type="button" onClick={()=>setCopy(null)}>Закрыть сравнение</button></div>}
    {!copy&&<small>Только на копии. Исходное дело сохранится.</small>}
    {error&&<p role="alert">{error}</p>}
  </div>}
  <a className="why-handoff" download href={'/api/cases/'+data.alert.id+'/handoff'}>Скачать сводку для коллеги · TXT</a>
  <details className="why-method" open={!compact}><summary>Как выбирали, что проверить?</summary>
   <p>На входе у агента только тип сигнала, узел, сеанс, номер и время. Условия эксперимента остаются на стенде.</p>
   <div className="hm-runtime">{data.trace.filter(s=>s.kind==='plan').map((s,i)=><span key={s.seq} title={s.why}>{i+1}. {s.title}</span>)}</div>
   {shifts.map(r=><p key={r.seq}><b>{probes[r.probe]}.</b> {r.title} До проверки лидировала версия «{r.leading_before}». После — «{r.leading_after}».</p>)}
   {!shifts.length&&<p>Каждый новый факт сравнивается с возможными причинами. Чем больше противоречий, тем ниже место версии.</p>}
   <p>Планировщик учитывает пользу и стоимость каждого запроса. {data.model?.state==='used'?'Модель '+data.model.name+' предложила проверить источник «'+probes[data.model.check]+'».':'В этом деле планировщик работал без подсказки модели.'} Вывод определили правила сверки.</p>
   <p>Проверено источников · {facts.filter(f=>f.state!=='unknown').length} из {Object.keys(probes).length} возможных на стенде. Вес версии не показывает вероятность взлома.</p>
  </details></>
 return compact?<details className="why-box why-compact"><summary>Почему такой вывод? Может ли быть ошибка?</summary>{body}</details>:
  <aside className="why-box"><h3>Может ли Ариадна ошибиться?</h3>{body}</aside>
}
