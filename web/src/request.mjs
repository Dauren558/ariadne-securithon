const temporary = new Set([502, 503, 504])
const pause = ms => new Promise(resolve => setTimeout(resolve, ms))

async function send(path, body, timeout) {
  const controller = new AbortController()
  const timer = timeout && setTimeout(() => controller.abort(), timeout)
  const init = body === undefined ? {} : {
    method: 'POST', headers: {'Content-Type':'application/json','X-Episteme':'local'},
    body: JSON.stringify(body)
  }
  try {
    const response = await fetch('/api/' + path, {...init, signal:controller.signal})
    if (response.status === 401 && !path.startsWith('operator/') && !path.startsWith('mobile/'))
      window.dispatchEvent(new Event('operator-expired'))
    if (!response.ok) {
      const data = await response.json().catch(() => null)
      const message = typeof data?.detail === 'string' ? data.detail : 'Ошибка запроса · ' + response.status
      throw Object.assign(Error(message), {transient:temporary.has(response.status)})
    }
    return await response.json()
  } catch (error) {
    if (error instanceof TypeError || error instanceof SyntaxError || controller.signal.aborted) {
      const message = controller.signal.aborted ? 'Сервер долго не отвечает.' :
        'Ответ не получен. Проверьте подключение к интернету.'
      throw Object.assign(Error(message), {transient:true, cause:error})
    }
    throw error
  } finally {
    if (timer) clearTimeout(timer)
  }
}

export async function api(path, body) {
  const read = body === undefined && (path.startsWith('studio/') || path === 'operator/status')
  const preview = path === 'studio/ask' && body?.preview === true
  const timeout = read || preview ? 12000 : path === 'studio/ask' ? 52000 : 0
  try {
    return await send(path, body, timeout)
  } catch (error) {
    if (!error.transient || !(read || preview)) throw error
    await pause(400)
    return send(path, body, timeout)
  }
}

// A lost response may already have reached the notebook. Never replay the
// write. A preview uses the same snapshot and skips both storage and the LLM.
export async function askStudio(payload, current) {
  try {
    return await api('studio/ask', payload)
  } catch (error) {
    if (!error.transient || payload.preview || !current()) throw error
    await pause(500)
    if (!current()) throw error
    const result = await send('studio/ask', {...payload, preview:true}, 12000)
    return {...result, recovered:true}
  }
}
