import {verdict,code} from './common'
import React from 'react'
import {ArrowUpRight,ArrowRight,ShieldCheck, ShieldQuestion,ShieldAlert,FileText, Check, MessageCircle} from 'lucide-react'
export default function Narrative({r,run,change,openCase}){
 const Icon=({attack:ShieldAlert,review:ShieldQuestion,false_positive:ShieldCheck})[r.tone]||FileText
 return <div className="na-page" key={r.id}>
  <div className="na-reading" aria-live="polite">
   {r.saved&&!['REVIEW CASE','INVESTIGATE'].includes(r.question)&&<p className="na-question"><MessageCircle size={16}/>{r.question}</p>}
   <h1 className={'na-title '+r.tone}><Icon size={25}/>{r.title}</h1>
   <p className="na-answer">{r.summary}</p>
   {r.related?.map(c=><button key={c.id} className="na-previous" onClick={()=>openCase(c.id)}>{code(c.number)} · {new Date(c.at).toLocaleString('ru-RU')} · {verdict[c.verdict]} <ArrowUpRight size={14}/></button>)}
   {r.actions?.[0]&&r.topic!=='next'&&<div className="na-advice"><b>Что делать</b> {r.actions[0]}</div>}
   <div className="na-follow">{r.followups?.map(t=><button key={t} onClick={()=>run(t,'ask')}>{t}<ArrowUpRight size={13}/></button>)}</div>
   <div className="na-sub"><h2>{r.script==='INVESTIGATE'?'Проверенные гипотезы':'На чём основан вывод'}</h2><button onClick={()=>change('table')}>Все строки <ArrowRight size={14}/></button></div>
   {r.script==='INVESTIGATE'&&!r.story?.length&&<p>Добавьте таблицу с повторяющимися идентификаторами или отметками времени и повторите проверку.</p>}
   {r.story?.map((item,i)=><div className="na-step" key={i}>
     <div className={'na-node '+item.state}>{i+1}</div><div><b>{item.title}{item.result?' · '+item.result:''}</b><p>{item.text}</p>
     <div className="na-links">{r.checks.filter(c=>item.refs?.includes(c.ref)).map(c=><button key={c.id} onClick={()=>run(c.script,'query')}><FileText size={13}/>{r.script==='INVESTIGATE'?'Открыть строки проверки':c.title}</button>)}</div></div>
    </div>)}
   {r.script!=='INVESTIGATE'&&r.alternatives?.map((v,i)=><div key={i} className="na-hyp"><b>{v.title} · {v.result}</b><p>{v.reason}</p></div>)}
   {r.source.startsWith('case:')&&<button className="na-more"  onClick={()=>openCase(r.source.slice(5))}>Карточка дела и журнал шагов <ArrowRight size={15}/></button>}
  </div>
 </div>
}
