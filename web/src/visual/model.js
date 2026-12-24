const array = value => Array.isArray(value) ? value.filter(Boolean) : []
const tone = o => o?.state === 'ok' ? 'ok' : o?.state === 'risk' ? 'risk' : 'unknown'
const valid = o => o && o.state !== 'unknown' ? o.raw ?? {} : {}
const bytes = value => Number.isFinite(value) ? value.toLocaleString('ru-RU') + ' Б' : ''
const text = (...parts) => parts.filter(Boolean).join(' · ')

// Date.parse drops fractional digits after milliseconds. A send and a receipt
// often share one millisecond; retain the ordering given by the evidence.
export function stampMs(stamp) {
  if (typeof stamp === 'number') return stamp
  if (typeof stamp !== 'string') return NaN
  const fraction = stamp.match(/\.\d{3}(\d+)/)?.[1]
  return Date.parse(stamp) + (fraction ? Number('0.' + fraction) : 0)
}

export function evidence(data) {
  const facts = Object.fromEntries(array(data.observations).map(o => [o.probe, o]))
  const raw = Object.fromEntries(Object.entries(facts).map(([key, o]) => [key, valid(o)]))
  const links = array(raw.network?.links)
  const receipts = array(raw.receipt?.receipts)
  const deliveries = array(data.deliveries)
  const routes = []
  const seen = new Set()
  // Only the validated join can attribute a receipt to a process. Two records
  // for the same service are never merged solely on the basis of its name.
  for (const receipt of receipts) {
    const matches = deliveries.filter(row => row.receipt && row.receipt === receipt.receipt)
    const row = matches.length === 1 ? matches[0] : null
    const candidates = links.filter(link => link.tx && link.tx === receipt.tx && link.service === receipt.service)
    const link = candidates.length === 1 ? candidates[0] : null
    const unique = receipts.filter(item => item.tx === receipt.tx || item.receipt === receipt.receipt).length === 1
    const linked = Boolean(unique && row?.attribution === 'linked' && link && row.tx === link.tx &&
      row.pid === raw.process?.pid && row.recipient === receipt.service)
    if (linked) seen.add(link)
    const status = linked ? row.permission : 'unknown'
    const tone = status === 'allowed' ? 'ok' : status === 'denied' ? 'risk' : 'unknown'
    const description = {
      conflict: 'Записи расходятся',
      time_conflict: 'Время расходится'
    }[row?.attribution] || 'Источник не доказан'
    const label = !linked ? description : status === 'allowed' ? 'Разрешено' :
      status === 'denied' ? 'Запрещено' : 'Права неясны'
    routes.push({
      name: receipt.service, receipt, link: linked ? link : null, linked, tone, label,
      edge: linked ? 'принято' : 'источник?',
      facts: linked ? [facts.receipt, facts.network, facts.permit] : [facts.receipt],
      detail: text('Приём', receipt.service, bytes(receipt.bytes), label,
        linked ? 'PID ' + row.pid : null)
    })
  }
  for (const link of links) {
    if (seen.has(link)) continue
    const linked = Boolean(link.pid && raw.process?.pid === link.pid)
    const flagged = links.length === 1 && facts.network?.state === 'risk'
    routes.push({
      name: link.service || link.remote, link, linked, tone: linked && flagged ? 'risk' : 'unknown',
      label: !linked ? 'Источник неясен' : 'Приём не доказан',
      edge: link.sent_at ? 'отправка' : 'TCP',
      facts: [facts.network],
      detail: text(link.sent_at ? 'Отправка' : 'Соединение', link.service, link.remote,
        linked ? 'Нет связанной квитанции' : 'Связь с процессом не доказана')
    })
  }
  return { facts, raw, routes }
}

export function graphModel(data) {
  const { facts, raw, routes } = evidence(data)
  const node = (key, name, label, edge, options = {}) => ({
    key, name: name || 'Нет данных', label, edge, icon: key,
    tone: tone(facts[key]), linked: Boolean(name), facts: [facts[key]],
    detail: facts[key]?.summary || 'Сведения недоступны', ...options
  })
  const left = [
    node('node', data.alert.node, 'Узел', 'на узле', {
      facts: ['node'], detail: text('Затронутый узел', data.alert.node), tone: 'info'
    }),
    node('logins', raw.logins?.actor, 'Учётная запись', 'сеанс')
  ]
  if (facts.permit) left.push(node('permit', raw.permit.ticket, 'Заявка', 'права', {
    linked: Boolean(raw.permit.ticket && raw.permit.actor && raw.permit.actor === raw.logins?.actor)
  }))
  if (facts.mfa) left.push(node('mfa', raw.mfa.issued === true ? 'Выдан' :
    raw.mfa.issued === false ? 'Не выдан' : null, 'Второй фактор', 'проверка', {
    linked: Boolean(raw.mfa.actor && raw.mfa.actor === raw.logins?.actor)
  }))
  const center = node('process', raw.process?.program || raw.process?.name,
    text('Процесс', raw.process?.pid && 'PID ' + raw.process.pid), '')
  const right = routes.map((r, index) => node('route-' + index, r.name, r.label, r.edge,
    { ...r, icon: r.receipt ? 'receipt' : 'network' }))
  if (!right.length || (facts.network?.state === 'unknown' && !routes.some(r => r.link))) {
    right.push(node('network', raw.network?.service, 'Соединение', 'сеть'))
  }
  right.push(node('files', raw.files?.file, 'Файл', 'файл'))
  if (facts.release) right.push(node('release', raw.release.observed_sha256?.slice(0, 10),
    'Хеш сборки', 'сверка', {
      linked: Boolean(raw.files?.after && raw.files.after === raw.release.observed_sha256)
    }))
  for (const point of [...left, ...right]) {
    if (!center.linked) point.linked = false
    if (!point.linked) point.tone = 'unknown'
  }
  return { left, center, right }
}

// Positions group related observations on the horizontal plane. Elevation
// encodes the order of the timestamps, never elapsed seconds or causality.
export function historyModel(data) {
  const { facts, raw, routes } = evidence(data)
  const events = []
  function add(probe, title, stamp, x, z, detail, color) {
    if (stamp == null || stamp === '') return
    const ms = stampMs(stamp)
    if (!Number.isFinite(new Date(ms).getTime())) return
    const fact = facts[probe]
    events.push({ fact, title, ms, x, z, detail: detail || fact.summary, tone: color || tone(fact) })
  }
  if (raw.permit) add('permit', 'Заявка', raw.permit.at, -1.63, -.38)
  if (raw.logins) add('logins', 'Вход', raw.logins.at, -1.29, .39)
  if (raw.mfa) add('mfa', 'Второй фактор', raw.mfa.at, -1.16, -.37)
  if (raw.process?.created) add('process', 'Запуск', raw.process.created * 1000, -.7, -.48,
    text(raw.process.program, 'PID ' + raw.process.pid, facts.process.summary))
  if (raw.files?.modified_ns) add('files', 'Изменение', raw.files.modified_ns / 1e6, -.34, .44,
    text(raw.files.file, facts.files.summary))
  if (raw.release) add('release', 'Эталон', raw.release.at, -.14, -.39)
  const transfers = routes.filter(r => r.link)
  for (const [index, r] of transfers.entries()) {
    const { link } = r
    const lane = transfers.length === 1 ? 0 : index / (transfers.length - 1) * 2 - 1
    const color = link.pid && link.pid === raw.process?.pid ? 'info' : 'unknown'
    add('network', 'Чтение', link.read_at, .28, .46 * lane,
      text('Чтение', link.tx, link.pid && 'PID ' + link.pid), color)
    add('network', 'Отправка', link.sent_at, 1, .55 * lane,
      text('Отправка', link.service, link.remote, link.tx), color)
  }
  const accepted = routes.filter(r => r.receipt)
  for (const [index, r] of accepted.entries()) {
    const lane = accepted.length === 1 ? -.24 : index / (accepted.length - 1) * 2 - 1
    add('receipt', text('Приём', r.name), r.receipt.accepted_at, 1.67, .45 * lane, r.detail, r.tone)
  }
  return events.sort((a,b) => a.ms - b.ms)
}

export function clock(t) {
  const date = new Date(t)
  if (t == null || !Number.isFinite(date.getTime())) return '—'
  return date.toLocaleTimeString('ru-RU', {hour12:false}) + '.' +
    String(date.getMilliseconds()).padStart(3,'0')
}
