import React, {useId, useState} from 'react'
import {
  Check, CircleDashed, ClockAlert, FileOutput, Fingerprint,
  KeyRound, Monitor, Printer, ShieldCheck, ShieldOff, UserRound
} from 'lucide-react'
import './bankpath.css'

const labels = {
  employees:'Сотрудник', devices:'Рабочая станция', sessions:'Сеанс', entitlements:'Разрешение',
  access_log:'Операция', documents:'Документ', receipts:'Получатель'
}
const present = v => v != null && v !== ''
const line = (...values) => values.filter(present).join(' ')
export const clockAt = value => value?.match?.(/[T ](\d\d:\d\d:\d\d)/)?.[1]
export const shortStamp = (stamp, time) => {
  const at = clockAt(stamp)
  if (!at) return null
  return stamp.slice(0,10) === time?.slice(0,10) ? at :
    stamp.slice(8,10) + '.' + stamp.slice(5,7) + ' ' + at.slice(0,5)
}

export function deltaTime(end, start) {
  const seconds = Math.floor((Date.parse(end) - Date.parse(start))/1000)
  if (!Number.isFinite(seconds) || seconds < 0) return ''
  const d = Math.floor(seconds/86400), h = Math.floor(seconds/3600)%24
  const m = Math.floor(seconds/60)%60, s = seconds%60
  if (d) return line(d + ' дн.',h ? h + ' ч' : null)
  if (h) return line(h + ' ч',m ? m + ' мин' : null)
  if (m) return line(m + ' мин',s ? s + ' с' : null)
  return s + ' с'
}

function permission(item) {
  const until = shortStamp(item.valid_until,item.at)
  const revoked = shortStamp(item.revoked_at,item.at)
  const bound = until && 'до ' + until
  switch (item.decision) {
    case 'expired': return ['bad',ClockAlert,'Право истекло',bound,deltaTime(item.at,item.valid_until)]
    case 'revoked': return ['bad',ShieldOff,'Право отозвано',revoked]
    case 'outside': return ['bad',ShieldOff,'Вне условий права',null]
    case 'allowed': return ['good',ShieldCheck,'Право действует',bound]
    case 'no_grant': return ['unknown',KeyRound,'Право не найдено',null]
    default: return ['unknown',KeyRound,'Право не проверено',null]
  }
}

// The paper is an object, not a status icon. Its colour never signals whether
// the employee was entitled to access it, or whether it reached the recipient.
export function Paper() {
  const id = 'paper-' + useId().replace(/[^a-zA-Z0-9]/g,'')
  return <svg className="arp-paper" viewBox="0 0 64 76" fill="none" aria-hidden="true">
    <defs>
      <linearGradient id={id} x1=".1" y1="0" x2=".84" y2="1">
        <stop stopColor="#ffe0a5"/><stop offset=".49" stopColor="#f0bd76"/><stop offset="1" stopColor="#b47739"/>
      </linearGradient>
      <linearGradient id={id+'-fold'} x1="0" y1="0" x2="1" y2=".7">
        <stop stopColor="#fff1c8"/><stop offset="1" stopColor="#f2c580"/>
      </linearGradient>
    </defs>
    <path d="M12 4h25l19 19v43q0 6-6 6H12a5 5 0 0 1-5-5V9a5 5 0 0 1 5-5Z"
      fill={'url(#'+id+')'} stroke="#f9d8a2" strokeWidth="1.15"/>
    <path d="M37 4v17a5 5 0 0 0 5 5h14v-3Z" fill="#75471d" opacity=".5"/>
    <path d="M37 4v14a5 5 0 0 0 5 5h14L37 4Z" fill={'url(#'+id+'-fold)'}/>
    <path d="M16 19h10M16 33h31m-31 7h31m-31 7h22" stroke="#603a18" strokeWidth="2.6"
      strokeLinecap="round" opacity=".77"/>
    <path d="M16 60c4-8 3 9 8-1s2 7 7 3l4-2m4 0h8" stroke="#623811" strokeWidth="1.7" strokeLinecap="round"/>
  </svg>
}

function Cable({path,tone,quiet,gap,flow}) {
  return <g data-tone={tone} opacity={quiet ? .27 : 1}>
    <path d={path} className="arp-aura" vectorEffect="non-scaling-stroke"/>
    <path d={path} className="arp-trace" strokeDasharray={gap?'3 6':undefined} vectorEffect="non-scaling-stroke"/>
    {flow && !gap && !quiet && <path d={path} className="arp-travel" pathLength="100" vectorEffect="non-scaling-stroke"/>}
  </g>
}

function Diagram({item,onPick}) {
  const [mark,setMark] = useState(null)
  const [tone,GrantIcon,decision,bound,lag] = permission(item)
  const received = present(item.receipt)
  const noReceipt = Object.hasOwn(item, 'receipt') ? 'Нет квитанции' : 'Нет данных о приёме'
  const person = item.person || item.actor || 'Нет имени'
  const initials = item.person?.trim().split(/\s+/).slice(0,2).map(s => s[0]).join('')
  const mfa = item.mfa === 'Подтверждён'
  const Operation = item.action === 'Печать' ? Printer : FileOutput
  const identity = ['employees','devices','sessions']
  const isQuiet = group => mark && !group.includes(mark)
  const operation = ['sessions','access_log','documents']
  const destination = ['access_log','documents','receipts']
  const grant = ['entitlements','access_log']
  const instant = clockAt(item.at)
  const accepted = shortStamp(item.accepted_at,item.at)
  const grantInfo = line(item.grant_id,bound)
  const pick = (name,caption) => ({
    type:'button', 'aria-label':labels[name] + ' ' + caption, title:caption,
    onMouseEnter:() => setMark(name), onMouseLeave:() => setMark(null),
    onFocus:() => setMark(name), onBlur:() => setMark(null),
    onClick:() => onPick(name)
  })
  return <div className="arp-plot">
    <svg className="arp-wires" viewBox="0 0 1000 300" preserveAspectRatio="none" fill="none" aria-hidden="true">
      <Cable path="M210 72 C264 72 243 144 308 144" tone="sky" gap={!item.actor || !item.session}
        quiet={isQuiet(identity) || mark === 'devices'}/>
      <Cable path="M210 228 C264 228 243 144 308 144" tone="sky" gap={!item.node || !item.session}
        quiet={isQuiet(identity) || mark === 'employees'}/>
      <Cable path="M308 144 H499" tone="gold" gap={!item.session || !item.event}
        quiet={isQuiet([...identity,'access_log','documents'])} flow/>
      <Cable path="M499 144 H684" tone="gold" gap={!item.event || !item.document}
        quiet={isQuiet([...operation,'receipts'])} flow/>
      <Cable path="M499 58 V144" tone={tone} gap={tone !== 'good'} quiet={isQuiet(grant)}/>
      <Cable path="M684 144 H808" tone={received?'good':'unknown'} gap={!received}
        quiet={isQuiet(destination)} flow/>
    </svg>
    <button className="arp-employee arp-origin" {...pick('employees',line(person,item.actor,item.role,item.branch))}>
      <span className="arp-avatar">{initials || <UserRound size={19}/>}</span>
      <span className="arp-lines">
        <strong>{person}</strong><span>{item.role || item.branch}</span>
        {item.person && item.branch && <span className="arp-wide">{item.branch}</span>}
      </span>
    </button>
    <button className="arp-machine arp-origin" {...pick('devices',line(item.node,item.branch,
      item.managed === 1 ? 'Под управлением' : item.managed === 0 ? 'Вне управления' : null))}>
      <span className="arp-screen"><Monitor size={23} strokeWidth={1.6}/></span>
      <span className="arp-lines">
        <strong>{item.node || 'Узел неизвестен'}</strong>
        <span data-tone={item.managed === 0 ? 'unknown':undefined}>{item.managed === 0 ? 'Вне управления' : item.branch}</span>
      </span>
    </button>
    <button className="arp-session arp-post" {...pick('sessions',line(item.session,item.mfa,item.program,
      item.pid ? 'PID ' + item.pid : null))}>
      <span className="arp-stamp"><Fingerprint strokeWidth={1.55} size={27}/>
        {mfa && <Check size={13} strokeWidth={3}/>}
      </span>
      <strong>{item.session || 'Сеанс не найден'}</strong>
      <span data-tone={mfa ? 'good':'unknown'}>{mfa ? 'MFA пройдена' :
        item.mfa ? 'Нет отметки MFA' : 'MFA неизвестна'}</span>
      {item.program && <span className="arp-wide">{item.program}</span>}
    </button>
    <button className="arp-grant" data-tone={tone} {...pick('entitlements',line(decision,item.grant_id,
      item.revoked_at || item.valid_until))}>
      <GrantIcon size={19} strokeWidth={1.75}/>
      <span className="arp-lines"><strong>{decision}</strong>{grantInfo && <span>{grantInfo}</span>}</span>
    </button>
    <button className="arp-event arp-post" {...pick('access_log',line(item.event,item.action,item.at,item.program))}>
      <span className="arp-operation"><Operation size={20} strokeWidth={1.8}/></span>
      <strong>{item.action || 'Операция'}</strong><time>{instant || 'Время не указано'}</time>
      {lag ? <span className="arp-late">+{lag} после срока</span> :
        item.event && <span className="arp-wide">{item.event}</span>}
    </button>
    <button className="arp-document arp-post" {...pick('documents',line(item.resource,item.document,item.client))}>
      <Paper/>
      <strong>{item.resource || 'Документ'}</strong><span>{item.document || 'Номер не указан'}</span>
      {item.client && <span className="arp-wide">Клиент {item.client}</span>}
    </button>
    <button className="arp-receipt" data-tone={received ? 'good':'unknown'}
      {...pick('receipts',line(item.recipient,received ? item.receipt : noReceipt,received ? item.accepted_at : null))}>
      <span className="arp-result">
        {received ? <Check size={16} strokeWidth={2.4}/> : <CircleDashed size={16}/>}
        {received ? 'Принято':'Приём неясен'}
      </span>
      <strong>{item.recipient || 'Нет адресата'}</strong>
      <span>{received ? item.receipt:noReceipt}</span>
      {received && accepted && <time>{accepted}</time>}
    </button>
    <i className="arp-direction" style={{left:'40.5%'}} aria-hidden="true"/>
    <i className="arp-direction" style={{left:'59.4%'}} aria-hidden="true"/>
    {received && <i className="arp-direction" data-tone="good" style={{left:'76%'}} aria-hidden="true"/>}
  </div>
}

export default function BankPath({item,onPick}) {
  return <div className="arp-bank" role="group" aria-label="Путь доступа к документу">
    {item && <Diagram key={item.event} item={item} onPick={onPick}/>}
  </div>
}
