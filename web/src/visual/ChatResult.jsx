import React from 'react'
import './chat-result.css'

const LIMIT = 6
const labels = {
  id:'Номер',kind:'Событие',description:'Описание',amount:'Сумма',target_branch:'Город получателя',denial:'Причина отказа',from_account:'Списание',to_account:'Зачисление',
  event: 'Операция', at: 'Время', actor: 'Сотрудник', person: 'Имя', role: 'Должность',
  branch: 'Отделение', region: 'Филиал', decision: 'Разрешение', grant_id: 'Допуск',
  status: 'Статус', rights: 'Основание', action: 'Действие', recipient: 'Получатель',
  node: 'Станция', managed: 'Управление', platform: 'Система', session: 'Сеанс',
  document: 'Документ', receipt: 'Квитанция', received_at: 'Получено', accepted_at: 'Принято',
  client: 'Клиент', alias: 'Имя клиента', account: 'Счёт', balance: 'Остаток',
  currency: 'Валюта', segment: 'Сегмент', resource: 'Тип документа', mfa: 'Второй фактор',
  started_at: 'Начало', valid_from: 'Действует с', valid_until: 'Действует до',
  revoked_at: 'Отозвано', run_id: 'Запуск', pid: '№ процесса', program: 'Программа',
  day: 'День', hour: 'Час', has_receipt: 'Квитанция', has_problem: 'Отклонения',
}
const counts = {
  access_path: 'Операции', access_log: 'Операции', receipts: 'Квитанции', accounts: 'Счета',
  branches: 'Отделения', customers: 'Клиенты', processes: 'Запуски', sessions: 'Сеансы',
  employees: 'Сотрудники', documents: 'Документы', devices: 'Станции', entitlements: 'Допуски',
}
const order = {
  mobile_events:['id','kind','client','branch','amount'],
  access_path: ['event', 'branch', 'decision', 'receipt', 'actor'],
  access_log: ['event', 'branch', 'action', 'actor', 'recipient'],
  decisions: ['document', 'rights', 'status', 'received_at', 'receipt'],
  accounts: ['account', 'branch', 'balance', 'client', 'currency'],
  branches: ['branch', 'region'],
  customers: ['client', 'branch', 'segment', 'alias'],
  devices: ['node', 'branch', 'managed', 'platform'],
  documents: ['document', 'branch', 'resource', 'account', 'client'],
  employees: ['person', 'branch', 'role', 'actor'],
  entitlements: ['grant_id', 'actor', 'valid_until', 'revoked_at', 'resource'],
  processes: ['run_id', 'node', 'program', 'session', 'pid'],
  receipts: ['event', 'receipt', 'recipient', 'branch', 'document'],
  sessions: ['session', 'actor', 'mfa', 'node', 'started_at'],
}
const translated = {
  kind:{login:'Вход',logout:'Выход',denied:'Отказ',transfer:'Перевод'},
  decision: { allowed: 'Действовало', revoked: 'Отозвано', expired: 'Срок истёк',
    outside: 'Вне условий', no_grant: 'Нет ссылки' },
  status: { closed: 'Закрыто', review: 'Проверить' },
  managed: ['Вне управления', 'Под управлением'],
  has_receipt: ['Без квитанции', 'Есть квитанция'],
  has_problem: ['Без отклонений', 'Есть отклонения'],
}
const cities = {
  Алматы: 'Алматы', Астана: 'Астане', Караганда: 'Караганде', Атырау: 'Атырау',
  Павлодар: 'Павлодаре', Шымкент: 'Шымкенте', Актау: 'Актау', Тараз: 'Таразе',
  Семей: 'Семее', Костанай: 'Костанае', Актобе: 'Актобе', Уральск: 'Уральске',
}
const months = 'янв фев мар апр мая июн июл авг сен окт ноя дек'.split(' ')
const number = new Intl.NumberFormat('ru-RU', { useGrouping: 'always', maximumFractionDigits: 3 })
const percent = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1, style: 'percent' })
const fraction = n => n > 0 && n < .001 ? '<0,1 %' : n > .999 && n < 1 ? '>99,9 %' : percent.format(n)
const isRatio = s => s.metric === 'avg' && ['has_problem', 'has_receipt', 'managed'].includes(s.field)

function measureLabel(check) {
  const { metric, field } = check.spec || {}
  if (metric === 'count') return counts[check.table] || 'Количество'
  if (metric === 'distinct') {
    const names = { actor: 'сотрудников', event: 'операций', client: 'клиентов', account: 'счетов',
      document: 'документов', recipient: 'получателей', branch: 'отделений', node: 'станций',
      session: 'сеансов', grant_id: 'допусков', receipt: 'квитанций', day: 'дней' }
    return 'Разных ' + (names[field] || 'значений')
  }
  if (field === 'balance') return { sum: 'Общий остаток', avg: 'Средний остаток',
    min: 'Минимальный остаток', max: 'Максимальный остаток' }[metric] || 'Остаток'
  if (field === 'has_problem' && ['sum', 'avg'].includes(metric)) return metric === 'sum' ? 'С отклонениями' : 'Доля с отклонениями'
  if (field === 'has_receipt' && ['sum', 'avg'].includes(metric)) return metric === 'sum' ? 'С квитанцией' : 'Доля с квитанцией'
  if (isRatio(check.spec || {})) return 'Доля под управлением'
  const prefix = { avg: 'Среднее', sum: 'Сумма', min: 'Минимум', max: 'Максимум' }[metric]
  return prefix && labels[field] ? prefix + ' · ' + labels[field].toLowerCase() : 'Значение'
}

function text(key, value) {
  if (value == null || value === '') return key === 'receipt' ? 'Нет' : '—'
  if (Object.hasOwn(translated[key] || {}, value)) return translated[key][value]
  if (key === 'hour') return String(value).padStart(2, '0') + ':00'
  if (typeof value === 'number' && key !== 'pid') return number.format(value)
  if (Array.isArray(value)) return value.join(' + ') || '—'
  if(typeof value==='string' && /^\d{4}-\d\d-\d\dT.*(?:Z|\+00:00)$/.test(value)&&Number.isFinite(Date.parse(value)))
    return new Date(value).toLocaleString('ru-RU',{timeZone:'Asia/Almaty',day:'numeric',month:'short',hour:'2-digit',minute:'2-digit',second:'2-digit'})
  const stamp = String(value).match(/^\d{4}-(\d{2})-(\d{2})(?:T(\d{2}:\d{2}(?::\d{2})?))?/)
  // Show the source's local wall time even when the analyst is in another zone.
  if (stamp) return Number(stamp[2]) + ' ' + months[Number(stamp[1])-1] + (stamp[3] ? ' ' + stamp[3] : '')
  return String(value)
}

function tone(key, v) {
  if (key === 'decision') return v === 'allowed' ? 'positive' : 'attention'
  if (key === 'status') return v === 'closed' ? 'positive' : 'attention'
  if (key === 'has_problem') return v ? 'attention' : 'positive'
  if (key === 'has_receipt' || key === 'managed') return v ? 'positive' : 'attention'
  if (key === 'receipt' && !v) return 'attention'
}

function Datum({ field, value, onAsk }) {
  let question
  if (field === 'id' && /^M-\d+$/.test(value)) question = 'Проверь событие ' + value
  if (field === 'event' && /^E-\d+$/.test(value)) question = 'Разбери ' + value
  if (field === 'branch' && Object.hasOwn(cities, value)) question = 'А в ' + cities[value] + '?'
  if (question && onAsk) return <button type="button" className="cf-ask" title={question}
    onClick={() => onAsk(question)}>{text(field, value)}</button>
  return <span data-tone={tone(field, value)} title={value == null ? undefined : String(value)}>{text(field, value)}</span>
}

function Comparison({ check, rows, group, metric, onAsk }) {
  const spec = check.spec || {}
  const share = spec.metric === 'count' && check.total > 0
  const values = rows.map(r => r[metric])
  const min = Math.min(0, ...values), scale = Math.max(0, ...values) - min || 1
  const baseline = -min / scale * 100
  return <div className={'cf-plot' + (share ? ' cf-shares' : '')} role="table" aria-label={check.title || 'Сравнение'}
    style={{ '--cf-base': baseline + '%' }}>
    <div className="cf-line cf-labels" role="row">
      <span role="columnheader">{group.map(k => labels[k] || k).join(' / ')}</span>
      <span className="cf-spacer" aria-hidden="true" />
      <span role="columnheader">{measureLabel(check)}</span>
      {share && <span className="cf-share" role="columnheader" title="Доля от всей выборки">Доля</span>}
    </div>
    {rows.map((row, i) => {
      const v = row[metric]
      const tones = group.map(k => tone(k, row[k]))
      const color = tones.includes('attention') ? 'attention' : tones.find(Boolean)
      return <div className="cf-line" role="row" key={i}>
        <div className="cf-caption" role="rowheader">
          {group.map(key => <Datum field={key} value={row[key]} onAsk={onAsk} key={key}/>)}
        </div>
        <span className="cf-track" aria-hidden="true">
          <span className="cf-ink" data-tone={color} style={{
            left: (Math.min(0, v) - min) / scale * 100 + '%',
            width: Math.abs(v) / scale * 100 + '%',
          }}/>
        </span>
        <span className="cf-number" role="cell" title={String(v)}>{isRatio(spec) ? fraction(v) : number.format(v)}</span>
        {share && <span className="cf-share" role="cell" title={number.format(v) + ' из ' + number.format(check.total)}>
          {fraction(v / check.total)}
        </span>}
      </div>
    })}
  </div>
}

function Preview({ check, rows, fields, metric, onAsk }) {
  return <table className="cf-preview" aria-label={check.title || 'Результат проверки'}>
    <thead><tr>{fields.map(k => <th scope="col" key={k}>
      {k === metric ? measureLabel(check) : labels[k] || k}
    </th>)}</tr></thead>
    <tbody>{rows.map((row, i) => <tr key={i}>{fields.map(key => {
      const extra = key === 'event' ? row.at : key === 'actor' && !fields.includes('person') ? row.person :
        key === 'person' && !fields.includes('actor') ? row.actor : null
      return <td key={key}>
        <Datum field={key} value={row[key]} onAsk={onAsk}/>
        {key === 'balance' && row.currency && ' ' + row.currency}
        {extra && <span className="cf-sub" title={extra}>{text('', extra)}</span>}
        {key === 'decision' && row.receipt === null && fields[3] === 'receipt' &&
          <span className="cf-no-receipt">Нет квитанции</span>}
      </td>
    })}</tr>)}</tbody>
  </table>
}

export default function ChatResult({ check, onAsk, onDetails }) {
  const all = check?.rows
  if (!Array.isArray(all) || !all.length) return null
  const rows = all.slice(0, LIMIT)
  const columns = (check.columns?.length ? check.columns : Object.keys(rows[0])).filter(k => k !== 'scope_id')
  if (!columns.length || (all.length === 1 && columns.length === 1 && typeof rows[0][columns[0]] === 'number')) return null
  const metric = ['value', 'count'].find(k => columns.includes(k))
  const group = metric ? columns.filter(k => k !== metric) : []
  // Comparing balances across currencies on a single scale would imply a conversion.
  const mixed = check.spec?.field === 'balance' && new Set(all.map(r => r.currency)).size > 1
  const plot = group.length > 0 && group.length <= 2 && !mixed && rows.every(r => Number.isFinite(r[metric]))
  const preferred = [check.spec?.order,...(order[check.table] || [])]
  const fields = [...new Set([...preferred, ...columns])].filter(k =>
    columns.includes(k) && !(k === 'at' && columns.includes('event')) &&
    !(k === 'actor' && check.table === 'employees' && columns.includes('person')) &&
    !(k === 'currency' && columns.includes('balance'))).slice(0, 5)
  const more = all.length > LIMIT || check.truncated
  const cut = !plot && fields.length < columns.length
  return <div className="chat-fact">
    {plot ? <Comparison {...{ check, rows, group, metric, onAsk }}/>
      : <Preview {...{ check, rows, fields, metric, onAsk }}/>}
    {onDetails && (more || cut || (!plot && fields.length > 3)) &&
      <button type="button" className="cf-open" data-when={more || cut ? 'always' : fields.length}
        onClick={() => onDetails(check)}>{check.truncated ? 'Строки ответа · '+all.length : more ? 'Все строки' : 'Все поля'}</button>}
  </div>
}
