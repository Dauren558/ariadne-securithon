import React, {useEffect, useRef} from 'react'
import {ArrowRightLeft, FilePenLine, Fingerprint, Cable, Server, MonitorCog,
  FileCheck2, Files, Shield, Database, KeyRound, X} from 'lucide-react'

export const verdict = {attack:"Атака", false_positive:"Ложное", review:"На проверку"}
export const severity = {low:'Низкая', medium:'Средняя', high:'Высокая', critical:'Критическая'}
export const rules = {transfer:'Массовая выгрузка данных', change:'Изменение конфигурации', access:'Вход после серии отказов'}
export const icon = {transfer:ArrowRightLeft, change:FilePenLine, access:Fingerprint,
  network:Cable, process:MonitorCog, logins:Fingerprint, files:Files, permit:FileCheck2,
  receipt:Database, release:Shield, mfa:KeyRound, node:Server}
export const probes = {network:'Соединение',process:'Процесс',logins:'Входы',files:'Изменения файлов',
  permit:'Заявка на работы',receipt:'Журнал приёмника',release:'Эталон сборки',mfa:'Второй фактор'}
export const code = n => '#' + String(n).padStart(4, '0')
export const time = t => new Date(t).toLocaleTimeString('ru-RU',{hour12:false})
export const duration = ms => (ms/1000).toFixed(2).replace('.',',') + ' с'
export const rows = c => [...c.trace,...[...(c.worklog||[]),...(c.response?[c.response]:[])]
  .sort((a,b)=>a.at.localeCompare(b.at))].map((step,i)=>({...step,seq:i+1}))
export async function api(path, body) {
  const response = await fetch('/api/'+path, body===undefined ? {} :
    {method:'POST', headers:{'Content-Type':'application/json','X-Episteme':'local'},body:JSON.stringify(body)})
  if(response.status===401&&!path.startsWith('operator/')&&!path.startsWith('mobile/'))window.dispatchEvent(new Event('operator-expired'))
  if(!response.ok){
    const data=await response.json().catch(()=>null)
    throw Error(typeof data?.detail==='string' ? data.detail : 'Ошибка запроса · '+response.status)
  }
  return response.json()
}
export function Modal({title, close, children, wide=false}) {
  const ref=useRef(null)
  useEffect(()=>{ref.current.showModal()},[])
  return <dialog className={wide?'wide':''} ref={ref} onCancel={close}
    onClick={e=>{if(e.target===ref.current)close()}} aria-label={title}>
    <div className="modal-body">
      <div className="flex spread modal-head"><h2>{title}</h2>
        <button className="square" aria-label="Закрыть" onClick={close}><X size={18}/></button></div>
      {children}
    </div>
  </dialog>
}
