import React, { useMemo, useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { Playback } from '../History'
import { Tool } from './Frame'
import { stampMs } from './model'

const pageSize = 6
const join = (...parts) => parts.filter(v => v != null && v !== '').join(' · ')

// Keep the offset of the primary source visible. A timezone-less value cannot
// be reliably sorted against another journal and is left in the source row.
function instant(value) {
  if (typeof value !== 'string') return null
  const match = value.match(/^(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d(?::\d\d)?)(?:\.\d+)?(Z|[+-]\d\d:?\d\d)$/)
  const ms = stampMs(value)
  if (!match || !Number.isFinite(ms)) return null
  const [, date, time, offset] = match
  return {ms, time, timestamp:date.split('-').reverse().join('.') + ' ' + time +
    ' UTC' + (offset === 'Z' ? '' : offset)}
}

function transactions(rows) {
  return rows.flatMap((row, index) => {
    if (!row) return []
    const sent = instant(row.sent_at), accepted = instant(row.accepted_at)
    if (!sent && !accepted) return []
    return [{row, index, sent, accepted, first:(sent || accepted).ms}]
  }).sort((a,b) => a.first-b.first)
}

export function journalEvents(transfers) {
  const events = []
  const deadlines = new Set()
  transfers.forEach(({row, sent, accepted, index}, i) => {
    const count = transfers.length
    const center = count === 1 ? .1 : (i / (count - 1) - .5) * 2.65
    const gap = count === 1 ? 1.14 : count === 2 ? .51 : .32
    const linked = row.attribution === 'linked' && Boolean(sent && accepted && row.receipt &&
      row.tx && accepted.ms >= sent.ms)
    const id = row.tx ?? row.receipt
    const file = row.filename || row.document
    const tone = row.permission === 'allowed' ? 'ok' :
      row.permission === 'expired' || row.permission === 'early' ? 'risk' : 'unknown'
    function add(at, stage, title, detail, x, z, color) {
      if (!at) return
      events.push({
        branch:index, stage, x, z, linked, title, detail, fact:row, tone:color,
        ms:at.ms, time:at.time,
        context:join(at.timestamp, row.actor, file, row.recipient)
      })
    }
    // Only add a deadline that actually precedes a relevant send. Unrelated
    // future deadlines must not look like events already seen by the analyst.
    if (row.permission === 'expired' && row.ticket && sent) {
      const expiry = instant(row.valid_until)
      const key = JSON.stringify([row.ticket,expiry?.ms])
      if (expiry && expiry.ms <= sent.ms && !deadlines.has(key)) {
        deadlines.add(key)
        add(expiry, 'expiry', join('Срок',row.ticket), 'Разрешение закончилось',
          center-gap-.18,.6,'unknown')
      }
    }
    const permission = ({expired:'После срока',early:'До начала срока',allowed:'В срок'})[row.permission]
    const gapText = !accepted && (row.attribution === 'missing' ? 'Приём не подтверждён' :
      'Нет точного времени приёма')
    add(sent, 'send', join('Отправка',row.tx),
      join(row.recipient, permission, row.ticket, gapText || null),
      center-gap,.37, linked ? tone : 'unknown')
    add(accepted, 'accept', join(linked ? 'Приём' : 'Квитанция',id),
      linked ? join(row.recipient, row.receipt, permission) :
        join(row.receipt, 'Связь с отправкой не доказана'),
      center+gap,-.49, linked ? tone : 'unknown')
  })
  if (events.length === 1) Object.assign(events[0], {x:0,z:0})
  return events.sort((a,b) => a.ms-b.ms)
}

export default function JournalSpace({rows = [], inspect}) {
  const transfers = useMemo(() => transactions(rows), [rows])
  const [page,setPage] = useState(0)
  const pageCount = Math.ceil(transfers.length / pageSize)
  const start = Math.max(0,Math.min(page,pageCount-1)) * pageSize
  const events = useMemo(() => journalEvents(transfers.slice(start, start+pageSize)), [transfers,start])
  if (!events.length) return <div className="evg-empty">
    Для истории нужны строки журнала со временем отправки или приёма и часовым поясом.
  </div>
  const omitted = rows.length - transfers.length
  return <div className="evg-journal">
    {(pageCount>1 || omitted>0) && <div className="evg-pages">
      {omitted>0 && <span>Без точного времени — {omitted}</span>}
      {pageCount>1 && <>
        <Tool title="Предыдущие передачи" Icon={ChevronLeft} disabled={!start}
          onClick={() => setPage(start/pageSize - 1)}/>
        <span>Передачи {start + 1}–{Math.min(transfers.length,start+pageSize)} из {transfers.length}</span>
        <Tool title="Следующие передачи" Icon={ChevronRight} disabled={start+pageSize >= transfers.length}
          onClick={() => setPage(start/pageSize + 1)}/>
      </>}
    </div>}
    <Playback key={[start,events.length,events[0].ms,events.at(-1).ms].join(':')}
      events={events} inspect={inspect} journal/>
  </div>
}
