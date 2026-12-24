import test from 'node:test'
import assert from 'node:assert/strict'
import { api, askStudio } from '../web/src/request.mjs'

const question = {source:'office', text:'Какие передачи без квитанции?', mode:'investigate', preview:false}
const disconnected = () => { throw TypeError('Failed to fetch') }

test('a transient graph load failure retries the same snapshot', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', () => Response.json({links:[]}))
  fetch.mock.mockImplementationOnce(disconnected)
  assert.deepEqual(await api('studio/relations/office'), {links:[]})
  assert.equal(fetch.mock.callCount(), 2)
  assert.ok(fetch.mock.calls.every(c => c.arguments[0] === '/api/studio/relations/office'))
})

test('a lost answer only retries as a non-writing preview', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', () => Response.json({rows:[{tx:'T-43'}]}))
  fetch.mock.mockImplementationOnce(disconnected)
  const result = await askStudio(question, () => true)
  assert.equal(result.recovered, true)
  assert.deepEqual(fetch.mock.calls.map(c => JSON.parse(c.arguments[1].body)),
    [question, {...question, preview:true}])
})

test('persistent loss ends in a readable error after two attempts', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', disconnected)
  await assert.rejects(api('studio/relations/bundle:test'), /Проверьте подключение/)
  assert.equal(fetch.mock.callCount(), 2)
})

test('do not retry uploads, scenario changes, or abandoned questions', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', disconnected)
  await assert.rejects(api('studio/sources', {}))
  await assert.rejects(api('cases', {}))
  await assert.rejects(askStudio(question, () => false))
  assert.equal(fetch.mock.callCount(), 3)
})

test('a validation error never starts a fallback', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', () => Response.json({detail:'Нет таблицы'}, {status:400}))
  await assert.rejects(askStudio(question, () => true), /Нет таблицы/)
  assert.equal(fetch.mock.callCount(), 1)
})
