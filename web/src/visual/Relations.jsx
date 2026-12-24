import React, {useMemo, useState} from 'react'
import { ArrowLeft, ArrowRight, ArrowUpRight, Check, ChevronDown, ChevronLeft,
  ChevronRight, Database, GitMerge, KeyRound, Table2 } from 'lucide-react'
import { field, title } from '../atlas'
import './relations.css'

const pageSize = 6
const count = n => Number(n).toLocaleString('ru-RU')
const plural = (n, one, few, many) => n%100 >= 11 && n%100 <= 14 ? many :
  n%10 === 1 ? one : n%10 >= 2 && n%10 <= 4 ? few : many
const rows = n => count(n) + ' ' + plural(n,'строка','строки','строк')
const tableLabel = name => title(name) === name ? name : title(name) + ' · ' + name
const hasGap = link => link.unmatched > 0 || link.right_unmatched > 0

// Group parallel keys under one neighbouring table. Preserve the service's
// ordering within a group and its original LEFT JOIN orientation in both actions.
function neighbours(links, active) {
  const groups = new Map()
  for (const link of links) {
    if (link.left !== active && link.right !== active) continue
    const other = active === link.left ? link.right : link.left
    if (!groups.has(other)) groups.set(other, [])
    groups.get(other).push({link, other, forward:active === link.left})
  }
  return Array.from(groups.values()).flat()
}

function Wire({index, total}) {
  const end = index + .5
  const path = 'M0 ' + total/2 + ' C12 ' + total/2 + ' 6 ' + end + ' 23 ' + end + ' H100'
  return <svg className="rl-trace" viewBox={'0 0 100 ' + total} preserveAspectRatio="none"
      style={{height:(total*100)+'%', top:(-index*100)+'%'}} aria-hidden="true">
    <path d={path} vectorEffect="non-scaling-stroke" className="rl-halo"/>
    <path d={path} vectorEffect="non-scaling-stroke" className="rl-cable"/>
  </svg>
}

function Route({item, index, total, run}) {
  const {link,forward} = item
  const Arrow = forward ? ArrowRight : ArrowLeft
  const pair = title(link.left) + ' → ' + title(link.right)
  const caption = link.right_field ? link.field+' → '+link.right_field : field(link.field)
  const keyName = link.right_field || caption === link.field ? caption : caption + ' (' + link.field + ')'
  const missing = link.unmatched
  const missingText = title(link.left) + ' · ' + rows(missing) + ' без пары по полю «' + caption + '»'
  const detail = [
    'Объединить ' + pair + ' по полю «' + keyName + '»',
    'LEFT JOIN · ' + link.kind,
    title(link.left) + ' · совпало ' + count(link.matched) + ', без пары ' + count(missing),
    link.right_unmatched ? title(link.right) + ' · без пары ' + count(link.right_unmatched) : null
  ].filter(Boolean).join('\n')
  return <div className="rl-route" style={{gridRow:index+1}} data-gap={hasGap(link)}>
    <Wire index={index} total={total}/>
    <button type="button" className="rl-key" onClick={() => run(link.query)}
      title={detail} aria-label={'Объединить ' + pair + ' по полю «' + keyName + '»'}>
      {!forward && <Arrow size={13}/>}
      <span>{caption}</span>
      {forward && <Arrow size={13}/>}
    </button>
    {missing > 0 ? <button type="button" className="rl-orphans"
      title={missingText + (link.missing ? '\nПустых значений — ' + count(link.missing) : '')}
      aria-label={'Открыть ' + missingText} onClick={() => run(link.orphan_query)}>
      <span>{count(missing)} без пары</span>
    </button> : <span className="rl-total" title={detail}>
      <Check size={13} strokeWidth={2.2}/>{count(link.matched)} из {count(link.matched + missing)}
    </span>}
  </div>
}

function Diagram({active, items, tables, choose, run, show}) {
  const groups = []
  for (const [i,{other,link}] of items.entries()) {
    const prev = groups.at(-1)
    if (prev?.name === other) {
      prev.span++
      prev.gaps ||= hasGap(link)
    } else groups.push({name:other, start:i+1, span:1, gaps:hasGap(link)})
  }
  const caption = title(active.name)
  return <div className="rl-scroll"><div className="rl-grid" style={{'--rl-size':Math.max(items.length, 1)}}>
    <button type="button" className="rl-origin" onClick={() => show(active.name)}
      aria-label={'Открыть таблицу «' + caption + '»'} title={'Открыть ' + tableLabel(active.name)}>
      <span className="rl-database"><Database size={23} strokeWidth={1.6}/><ArrowUpRight size={13}/></span>
      <strong>{caption}</strong>
      <span>{rows(active.rows)}</span>
    </button>
    {items.map((item,i) => <Route key={i} index={i} total={items.length} item={item} run={run}/>)}
    {groups.map(({name,start,span,gaps}) => <button type="button" key={name} className="rl-target"
      data-gap={gaps} style={{gridRow:start + ' / span ' + span}} onClick={() => choose(name)}
      title={'Показать связи · ' + tableLabel(name)} aria-label={'Показать связи таблицы «' + title(name) + '»'}>
      <Table2 size={16}/>
      <span><strong>{title(name)}</strong>
        <span>{tables.has(name) ? rows(tables.get(name).rows) : name}</span>
      </span>
      <ChevronRight size={14}/>
    </button>)}
    {!items.length && <div className="rl-isolated">
      <KeyRound size={20}/>С другими таблицами общих ключей не найдено.
    </div>}
  </div></div>
}

export default function Relations({profile,run,show}) {
  const [focus, setFocus] = useState(null)
  const [gaps, setGaps] = useState(false)
  const [page, setPage] = useState(0)
  const tables = useMemo(() => new Map((profile?.tables || []).map(table => [table.name,table])), [profile])
  const links = profile?.links || []
  const active = tables.get(focus) || tables.get(links.find(hasGap)?.left) ||
    tables.get(links[0]?.left) || profile?.tables?.[0]
  if (!active) return null
  const all = neighbours(links,active.name)
  const incomplete = all.filter(r => hasGap(r.link))
  const filtered = gaps && incomplete.length > 0
  const selected = filtered ? incomplete : all
  const pages = Math.ceil(selected.length / pageSize)
  const start = Math.max(0,Math.min(page,pages-1)) * pageSize
  const visible = selected.slice(start,start+pageSize)
  const choose = name => {setFocus(name); setGaps(false); setPage(0)}
  return <section className="rl-panel" aria-label="Прямые связи таблиц">
    <div className="rl-head">
      <label className="rl-picker">
        <Table2 size={15}/>
        <select value={active.name} aria-label="Выбрать таблицу для просмотра связей"
          onChange={e => choose(e.target.value)}>
          {Array.from(tables.keys(),name => <option key={name} value={name}>{tableLabel(name)}</option>)}
        </select>
        <ChevronDown size={14}/>
      </label>
      <span className="rl-count" aria-live="polite">{filtered ? incomplete.length + ' из ' + all.length :
        all.length + ' ' + plural(all.length,'связь','связи','связей')}</span>
      {incomplete.length > 0 && <button type="button" className="rl-filter" aria-pressed={filtered}
        title={filtered ? 'Показать все связи' : 'Показать только связи, где есть строки без пары'}
        onClick={() => { setGaps(!filtered); setPage(0) }}>
        <span aria-hidden="true"/>С пропусками<b>{incomplete.length}</b>
      </button>}
    </div>
    <Diagram active={active} tables={tables} items={visible} choose={choose} run={run} show={show}/>
    <div className="rl-foot">
      {all.length > 0 ? <span><GitMerge size={14}/>Нажмите на поле, чтобы объединить таблицы</span> :
        <span>Нажмите на таблицу, чтобы открыть её строки</span>}
      {pages > 1 && <div className="rl-pages">
        <button type="button" aria-label="Предыдущие связи" disabled={!start}
          onClick={() => setPage(start/pageSize-1)}><ChevronLeft size={15}/></button>
        <span>{start+1}–{start+visible.length} из {selected.length}</span>
        <button type="button" aria-label="Следующие связи" disabled={start+pageSize >= selected.length}
          onClick={() => setPage(start/pageSize+1)}><ChevronRight size={15}/></button>
      </div>}
    </div>
    {profile.truncated && <div className="rl-truncated">Показаны наиболее вероятные связи из снимка.</div>}
  </section>
}
