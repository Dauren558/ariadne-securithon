import React,{useState,useMemo,useEffect} from 'react'
import {useSize} from './visual/Frame'
import Relations from './visual/Relations'
import {FileText, UserRound, Cpu, Server, Scan, Plus, Minus, Send, FileCheck2, ArrowRight, Check, TriangleAlert, Search, X, Download, Database, Play, Pause, CircleHelp, ChevronRight} from 'lucide-react'

export const titles={directory:"Справочник",turnstile:"Проходы",adaptive_report:'Проверенные гипотезы',integrity_report:'Сверка таблиц',journal:'Выдача документов',users:'Сотрудники',documents:'Документы',approvals:'Разрешения',transfers:'Отправки',processes:'Процессы',receipts:'Квитанции',connections:'Соединения',files:'Файлы проекта',threads:'Потоки',metrics:'Ресурсы',alerts:'Срабатывания',coverage:'Полнота данных',mfa:'Второй фактор',activity:'Активность',deliveries:'Доставки',logins:'Входы',releases:'Версии',permissions:'Заявки',file_changes:'Изменения файлов'}
const captions={staff_token:"Пропуск",badge:"Код на входе",unit:"Подразделение",visit_id:"Посещение",gate:"Турникет",opened_at:"Начало",closed_at:"Конец",file:'Файл',before:'До изменения',after:'После изменения',origin:'Способ запуска',ref:'Улика',decision:'Решение',remote:'Адрес назначения',right_key:'Связанное поле',hypothesis:'Гипотеза',outcome:'Наблюдение',reason:'Основание',expected_sha256:'Эталон',observed_sha256:'Результат сверки',left_table:'Источник',right_table:'Связь',join_key:'Поле',matched:'Совпало',without_pair:'Без пары',empty_keys:'Пустые ключи',quality:'Проверка',node:'Узел',scope_id:'Источник',source:'Коллектор',receipt:'Квитанция',tx:'Передача',document:'Документ',ticket:'Заявка',valid_from:'Начало',valid_until:'Окончание',accepted_at:'Принято',actor:'Учётная запись',recipient:'Получатель',service:'Сервис',sent_at:'Отправлено',permission:'Доступ',attribution:'Связь',explanation:'Основание',refs:'Ссылки',filename:'Имя файла',program:'Программа',pid:'PID',ppid:'Родитель',run_id:'Запуск',count:'Количество',finding:'Оценка',display_name:'Имя',department:'Отдел',thread_count:'Потоки',thread_id:'Поток',memory_mb:'Память, МБ',bytes:'Байты',size_bytes:'Размер, Б',cpu_seconds:'ЦП, с',system_seconds:'Система, с',user_seconds:'Пользователь, с',started_at:'Запущено',uptime_seconds:'В работе, с',local_port:'Порт',remote_port:'Удалённый порт',local_address:'Адрес',name:'Имя',path:'Путь',status:'Статус',modified_at:'Изменено',collected_at:'Собрано',protocol:'Протокол',access:'Права',kind:'Тип',occurred_at:'Время',rule:'Событие',verdict:'Решение',session:'Сеанс',state:'Состояние',table_name:'Таблица',error:'Ошибка'}
const label={allowed:'В срок',expired:'Истекло',early:'Раньше срока',late_delivery:'После срока',review:'Проверить',unconfirmed:'Нет квитанции',missing:'Нет записи',unknown:'Неизвестно',linked:'Подтверждено',conflict:'Расхождение',denied:'Запрещено',attack:'Атака',false_positive:'Ложное',access:'Вход',transfer:'Передача',change:'Изменение',ok:'Норма',risk:'Риск',not_collected:'Нет данных'}
export const color=v=>({late_delivery:'bad',attack:'bad',denied:'bad',expired:'bad',conflict:'bad',allowed:'ok',linked:'ok',false_positive:'ok',review:'wait',unconfirmed:'wait',unknown:'wait',missing:'wait'}[v]||'')
export const field=k=>Object.hasOwn(captions,k)?captions[k]:k
export const title=k=>Object.hasOwn(titles,k)?titles[k]:k
export const clock=v=>v?.match?.(/T(\d\d:\d\d:\d\d)/)?.[1]||'—'
export const display=(k,v)=>v==null?'—':(['finding','attribution','permission','verdict','state','rule'].includes(k)&&Object.hasOwn(label,v))?label[v]:typeof v==='string'&&/^\d{4}-\d{2}-\d{2}T/.test(v)?v.slice(8,10)+'.'+v.slice(5,7)+' '+clock(v):String(v)
export const download=(data,name,ndjson=false)=>{
 const url=URL.createObjectURL(new Blob([ndjson?data.map(x=>JSON.stringify(x)).join('\n')+'\n':JSON.stringify(data,null,2)],{type:'application/json'}))
 const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
}
const tones={sky:'#76bfff',violet:'#aa9aff',ok:'#43dcc0',bad:'#ff805d',wait:'#f8c467'}
const cut=(s,l=18)=>String(s??'—').length>l?String(s).slice(0,l-1)+'…':String(s??'—')
function Point({x,y,Icon,tag,label,sub,kind='sky',selected,onClick,large=false}) {
 const r=large?33:25,c=tones[kind]||tones.sky
 return <g transform={'translate('+x+' '+y+')'} tabIndex="0" role="button" aria-label={label+' · '+sub} onClick={onClick} onKeyDown={e=>e.key==='Enter'&&onClick()} className="at-point" style={{color:c}}>
   <title>{label} · {sub}</title>
   <circle r={r+19} fill={c} opacity={selected?.06:0}/>
   <circle className="at-ring" r={r+7} fill="none" stroke={c} strokeDasharray={selected?'60 5 3 6':'3 5'} strokeWidth={selected?1.6:1} opacity={selected?.88:.25}/>
   <circle r={r} fill="#0e1c2c" stroke={c} strokeOpacity=".84" strokeWidth="1.4"/>
   <circle r={r-1} fill={c} fillOpacity=".13"/>
   <Icon size={large?30:23} x={large?-15:-11.5} y={large?-15:-11.5} strokeWidth={1.75}/>
   {tag&&<g transform={'translate('+r*.8+' '+(-r*.8)+')'}><circle fill={c} r="9"/>{kind==='ok'?<Check x="-6" y="-6" size="12" stroke="#0d2026" strokeWidth="3"/>:<text fill="#170d0b" y="5" fontSize="14" fontWeight="800">!</text>}</g>}
   <text y={r+24} fill="#eef3fb" fontSize="15" fontWeight="590">{cut(label,large?25:17)}</text>
   <text y={r+44} fill={selected?c:'#9baec4'} fontSize="13" fontWeight="460">{cut(sub,25)}</text>
 </g>
}
function Wire({path,kind='sky',label,x,y,dashed=false}) {
 const c=tones[kind]||tones.sky
 return <g><path d={path} stroke={c} opacity=".15" fill="none" strokeWidth="5"/>
 <path d={path} stroke={c} fill="none" strokeWidth="1.6" strokeDasharray={dashed?'4 5':''} opacity=".84" markerEnd={'url(#at-'+kind+')'}/>
 {!dashed&&<circle r="2.6" fill={c} className="at-signal"><animateMotion path={path} dur="3.6s" repeatCount="indefinite"/></circle>}
 {label&&<text x={x} y={y} fill={c} fontSize="13" stroke="#0c1521" strokeWidth="6" paintOrder="stroke">{label}</text>}</g>
}
// The route compares successive sends for the same file. A gap is never drawn as a proven delivery.
export function Atlas({rows,focus,choose,inspect}){
 const [view,set]=useState({x:0,y:0,k:1}),[play,playing]=useState(false),[pos,seek]=useState(1)
 const [drag,start]=useState(null)
 const [frame,{width:w,height:h}]=useSize()
 const slim=(h-74)*846<w*320
 const mid=slim?109:163
 const list=useMemo(()=>rows.filter(r=>focus.document!=null&&r.document===focus.document||r===focus).sort((a,b)=>Date.parse(a.sent_at)-Date.parse(b.sent_at)),[rows,focus])
 const compare=list.find(r=>r!==focus&&r.run_id===focus.run_id&&r.program===focus.program&&r.actor===focus.actor)
 const branches=compare?[compare,focus].sort((a,b)=>Date.parse(a.sent_at)-Date.parse(b.sent_at)):[focus]
 const box=branches.length===1?'0 '+(mid-85)+' 846 190':slim?'0 -4 846 266':'0 0 846 354'
 const events=useMemo(()=>[...new Set(rows.flatMap(r=>[r.sent_at,r.accepted_at,r.valid_until].filter(v=>v&&Number.isFinite(Date.parse(v))&&Date.parse(v)<=Math.max(...rows.map(x=>Date.parse(x.accepted_at||x.sent_at)||0)))))].sort((a,b)=>Date.parse(a)-Date.parse(b)),[rows])
 const tick=events[Math.round(pos*(events.length-1))]
 const seen=t=>!t||!tick||pos===1||Date.parse(t)<=Date.parse(tick)
 useEffect(()=>{if(!play)return;const t=setInterval(()=>seek(v=>Math.min(1,v+1/Math.max(1,events.length-1))),1050);return()=>clearInterval(t)},[play,events])
 useEffect(()=>{if(pos>=1)playing(false)},[pos])
 useEffect(()=>{seek(1);playing(false)},[rows])
 const target=(key,row=focus)=>()=>inspect(row,key)
 const chosen=focus
 const zoom=k=>set(v=>({...v,k:Math.max(.65,Math.min(2.4,v.k*k))}))
 return <div className="at-canvas" ref={frame}>
   <div className="at-map-head"><span>{chosen.document||'Документ не установлен'}</span><b>{chosen.filename||'Нет имени'}</b><small>{branches.length>1?'Две отправки одного запуска':'Выбранная передача'}</small></div>
   <div className="at-zoom"><button title="Увеличить" onClick={()=>zoom(1.18)}><Plus/></button><button title="Уменьшить" onClick={()=>zoom(.85)}><Minus/></button><button title="По центру" onClick={()=>set({x:0,y:0,k:1})}><Scan/></button></div>
   <svg className="at-drawing" viewBox={box} textAnchor="middle" onPointerDown={e=>{if(!e.target.closest('.at-point')){e.currentTarget.setPointerCapture(e.pointerId);start({x:e.clientX,y:e.clientY,v:view})}}} onPointerMove={e=>{if(drag){const s=846/e.currentTarget.clientWidth;set({...view,x:drag.v.x+(e.clientX-drag.x)*s,y:drag.v.y+(e.clientY-drag.y)*s})}}} onPointerUp={()=>start(null)} onPointerCancel={()=>start(null)}>
   <defs>{Object.entries(tones).map(([key,c])=><marker key={key} id={'at-'+key} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill={c}/></marker>)}</defs>
   <g transform={'translate('+(423+view.x)+' '+(mid+view.y)+') scale('+view.k+') translate(-423 -'+mid+')'}>
   <Wire path={"M104 "+mid+" H190"} label="запуск" x={147} y={mid-12}/>
   <Wire path={"M246 "+mid+" H362"} label="документ" x={303} y={mid-12} kind="violet"/>
   {branches.map((row,i)=>{
     const y=branches.length===1?mid:i===0?(slim?42:67):(slim?186:252)
     const sent=seen(row.sent_at),got=row.attribution==='linked'&&seen(row.accepted_at)
     const tone=got?color(row.finding)||'wait':'wait'
     return <g key={i} opacity={sent?1:.13}>
       <Wire path={'M433 '+mid+' C487 '+mid+' 470 '+y+' 537 '+y} kind={tone} dashed={!sent}/>
       <Wire path={'M593 '+y+' H724'} label={got?clock(row.accepted_at):'нет данных'} x={658} y={y-12} kind={tone} dashed={!got}/>
       <Point x={565} y={y} Icon={Send} label={row.tx} sub={clock(row.sent_at)} kind={tone} selected={focus===row} onClick={()=>{choose(row);inspect(row,'transfers')}}/>
       <Point x={752} y={y} Icon={got?Server:CircleHelp} label={row.recipient} sub={got?display('finding',row.finding):'Нет подтверждения'} kind={tone} tag selected={focus===row} onClick={()=>{choose(row);inspect(row,'receipts')}}/>
     </g>
   })}
   <Point x={77} y={mid} Icon={UserRound} label={chosen.actor} sub={chosen.node} onClick={target('processes')}/>
   <Point x={218} y={mid} Icon={Cpu} label={chosen.program} sub={chosen.pid?'PID '+chosen.pid:'Запуск неизвестен'} onClick={target('processes')}/>
   <Point x={398} y={mid} Icon={FileText} large kind="violet" label={chosen.document} sub={chosen.ticket?'Заявка '+chosen.ticket:'Нет заявки'} onClick={target('documents')}/>
   </g></svg>
   <div className="at-time">
    <button disabled={events.length<2} aria-label={play?'Пауза':'Воспроизвести события'} onClick={()=>{if(!play&&pos===1)seek(0);playing(!play)}}>{play?<Pause size={15}/>:<Play size={15} fill="currentColor"/>}</button>
    <time>{clock(tick)}</time>
    <div className="at-track"><div style={{width:pos*100+'%'}}/>{events.map((e,i)=><span key={e} title={clock(e)} className={rows.some(r=>r.valid_until===e)?'until':rows.some(r=>r.finding==='late_delivery'&&r.sent_at===e)?'late':''} style={{left:(i/Math.max(1,events.length-1))*100+'%'}}/>)}<input aria-label="Срез событий" type="range" min="0" max="1000" value={Math.round(pos*1000)} onChange={e=>{playing(false);seek(Number(e.target.value)/1000)}}/></div>
    <button className="at-now" onClick={()=>{playing(false);seek(1)}}>Все события</button>
   </div>
 </div>
}

export function Grid({result,focus,choose,inspect,compact=false}){
 const [term,search]=useState(''),[order,sort]=useState([]),[filter,where]=useState(false)
 const {table,columns,rows}=result
 const columnsShown=compact?['tx','filename','recipient','sent_at','finding']:columns.filter(k=>rows.length===0||rows.some(r=>r[k]!=null))
 const keys=columnsShown.filter(c=>c!=='scope_id').concat(columnsShown.includes('scope_id')?['scope_id']:[])
 const visible=rows.filter(r=>(!filter||r.finding!=='allowed')&&(!term||Object.values(r).some(v=>String(v??'').toLowerCase().includes(term.toLowerCase()))))
 if(order.length)visible.sort((a,b)=>order[1]*String(a[order[0]]??'').localeCompare(String(b[order[0]]??''),'ru',{numeric:true}))
 return <div className={'st-grid '+(compact?'compact':'full')}>
 <div className="st-grid-tools"><b>{compact?'Передачи':title(table)}</b><small>{visible.length}{result.truncated?'+':''}</small>
 {columns.includes('finding')&&<button className={filter?'on':''} onClick={()=>where(!filter)}>Отклонения</button>}
 <label><Search size={14}/><input aria-label="Поиск в строках" value={term} placeholder="В результатах" onChange={e=>search(e.target.value)}/></label>
 <button aria-label="Скачать строки JSON" title="Скачать видимые строки" onClick={()=>download(visible,table+'.json')}><Download size={15}/></button></div>
 <div className="st-scroll"><table><thead><tr>{keys.map(k=><th key={k} title={k}><button onClick={()=>sort([k,order[0]===k?-order[1]:1])}>{field(k)} {order[0]===k?order[1]===1?'↑':'↓':''}</button></th>)}<th/></tr></thead>
 <tbody>{visible.map((r,i)=><tr key={i} onClick={()=>choose(r)} onDoubleClick={()=>inspect(r)} className={r===focus?'picked':''} tabIndex="0" onKeyDown={e=>e.key==='Enter'&&inspect(r)}>{keys.map(k=><td key={k} title={String(r[k]??'Нет данных')}><span className={['finding','permission','attribution','verdict'].includes(k)?'st-value '+color(r[k]):''}>{display(k,r[k])}</span></td>)}<td><button aria-label={'Открыть запись '+(i+1)} onClick={()=>inspect(r)}><ChevronRight size={14}/></button></td></tr>)}</tbody></table>
 {!visible.length&&<p className="st-muted">По этим условиям нет строк.</p>}</div>
 </div>
}

export function SchemaProfile({profile,run,show}){
 if(!profile)return <div className="st-muted">Сверяю ключи таблиц…</div>
 return <div className="st-profile">
   <h2>Возможные связи</h2><p>Связи предложены по совпадению значений. Проверьте строки и назначение полей.</p>
   <Relations profile={profile} run={run} show={show}/>
   {profile.links.length===0&&<p>Не нашлось общих ключей с совпадающими значениями.</p>}
   {profile.links.map((l,i)=><div key={i} className="st-link"><button onClick={()=>run(l.query)}><span><Database size={15}/>{title(l.left)}<ArrowRight size={14}/>{title(l.right)}</span>
   <small title={l.reason}>{l.field}{l.right_field?' → '+l.right_field:''} · {l.kind}{l.strength==='tentative'?' · требует проверки':''}</small></button><span>{l.matched} совпало</span>{l.unmatched>0&&<button className="st-missing" onClick={()=>run(l.orphan_query)}>{l.unmatched} без пары</button>}</div>)}
   <h2>Полнота полей</h2>
   {profile.tables.map(t=><details key={t.name}><summary>{title(t.name)} · {t.rows} строк</summary>{t.fields.map(f=><p key={f.name}>{field(f.name)} · уникальных значений {f.distinct} · пустых {f.missing}</p>)}<button onClick={()=>show(t.name)}>Смотреть таблицу</button></details>)}
 </div>
}
