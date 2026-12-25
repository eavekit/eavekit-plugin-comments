import assert from 'node:assert/strict'
import { register } from 'node:module'
import { test } from 'node:test'

// 检查时不装 eavekit-web，给最小的替身。认不认得由框架那边拿真的再查一遍
const stub = 'data:text/javascript,' + encodeURIComponent('export const definePlugin = x => x')
register('data:text/javascript,' + encodeURIComponent(`export const resolve = (name, at, next) => name === 'eavekit-web' ? { url: ${JSON.stringify(stub)}, shortCircuit: true } : next(name, at)`))
const { commentsPlugin, createComments } = await import('./index.js')

const make = () => {
  const sent = []
  const api = {
    get: async (_, { state, before }) => ({ items: [{ id: before ? 'b' : 'a', state, replies: [] }], next: before ? null : '1.a', totals: { pending: 2 } }),
    post: async (path, body) => { sent.push([path, body]); return path.endsWith('comments/state') ? { was: { a: 'pending', b: 'spam', c: 'pending' } } : { id: 'new' } }
  }
  const lifted = []
  return { sent, lifted, c: createComments({ api }, { liftBan: async id => lifted.push(id) }) }
}

test('报名字、版本和菜单', () => {
  assert.deepEqual(commentsPlugin(), { name: 'comments', protocol: '0.1', blocks: [] })
})
test('翻页接在后面，换了标签旧结果不算', async () => {
  const { c } = make()
  await c.load()
  await c.load(true)
  assert.deepEqual(c.items().map(x => x.id), ['a', 'b'])
  const late = c.load()
  c.pick('spam')
  await late
  assert.equal(c.items(), null)
})
test('通过和撤销；同一条不会重复处理', async () => {
  const { c, sent } = make()
  await c.load()
  const [done, again] = await Promise.all([c.move('a', 'public'), c.move('a', 'spam')])
  assert.equal(again, null)
  await done.undo()
  assert.deepEqual(sent, [['/admin/comments/a/state', { state: 'public' }], ['/admin/comments/a/state', { state: 'pending' }]])
})
test('封禁能撤销', async () => {
  const { c, sent, lifted } = make()
  await c.load()
  await (await c.ban('a')).undo()
  assert.deepEqual(lifted, ['new'])
  assert.deepEqual(sent.at(-1), ['/admin/comments/a/state', { state: 'restore' }])
})
test('回复以后草稿清掉，空的不发', async () => {
  const { c, sent } = make()
  await c.load()
  assert.equal(await c.reply('a'), null)
  c.s.drafts.a = ' 谢谢 '
  await (await c.reply('a')).undo()
  assert.deepEqual(sent, [['/admin/comments/a/reply', { text: '谢谢' }], ['/admin/comments/new/state', { state: 'deleted' }], ['/admin/comments/a/state', { state: 'pending' }]])
  assert.deepEqual(c.s.drafts, {})
})
test('一次改很多条，撤销时各回各的', async () => {
  const { c, sent } = make()
  const { count, undo } = await c.moveMany(['a', 'b', 'c'], 'deleted')
  await undo()
  assert.equal(count, 3)
  assert.deepEqual(sent.slice(1).map(x => x[1]), [{ ids: ['a', 'c'], state: 'pending' }, { ids: ['b'], state: 'spam' }])
})
test('搜的字变了，旧结果不算', async () => {
  const { c } = make()
  c.s.words = '一'
  const late = c.load()
  c.s.words = '二'
  await late
  assert.equal(c.items(), null)
  await c.load()
  assert.equal(c.items().length, 1)
})
