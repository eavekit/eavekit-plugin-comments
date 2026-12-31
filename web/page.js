// 现成的审核页，在后台安装时由插件管理加载。站点也可以不用它，照 index.js 自己写
import { h, reactive } from 'vue'
import { commentsPlugin, createComments } from './index.js'
import { ago, inZone, page } from './parts.js'

const TABS = [['pending', '待审核'], ['public', '已公开'], ['spam', '垃圾评论'], ['deleted', '已删除']]
const DONE = { public: '已公开', spam: '已标为垃圾', pending: '已撤回审核', deleted: '已删除，几天内可恢复', restore: '已恢复' }
const NONE = { pending: '暂无待审核的评论', public: '暂无已公开的评论', spam: '暂无垃圾评论', deleted: '暂无已删除的评论' }

export const createPage = host => {
  inZone(host)
  const store = createComments(host, { reactive }), { s: c } = store, chosen = reactive(new Set())
  let timer
  const move = (k, x, to) => async () => { const got = await store.move(x.id, to); if (got) k.say(`${x.nick}的评论${DONE[to]}`, async () => { await got.undo(); await store.load() }) }
  const all = (k, to) => async () => { const got = await store.moveMany([...chosen], to); chosen.clear(); k.say(`${got.count} 条${DONE[to]}`, async () => { await got.undo(); await store.load() }) }
  const person = (k, x, state, text) => async () => { await store.person(x.who.id, state); await store.load(); k.say(text) }
  const seek = k => e => { c.words = e.target.value; clearTimeout(timer); timer = setTimeout(() => k.soon(() => store.load()), 300) }

  const from = x => x.owner ? '站长' : x.who ? [x.who.way === 'github' ? `GitHub 用户 ${x.who.github}` : '邮箱已验证', x.who.mail, x.who.trusted && '免审核', x.who.blocked && '已停用'].filter(Boolean).join('，') : x.mail ? `${x.mail}（未验证）` : '未登录'
  const said = x => [
    h('div', { class: 'who' }, [h('b', x.nick), h('small', [`${ago(x.time)}，${from(x)}`, x.edited && '，已编辑', x.pinned && '，置顶'])]),
    h('div', { class: 'words', innerHTML: x.html }) // 后端转义过，只含粗体、代码、链接、引用
  ]
  const answer = (k, x) => h('div', { class: 'answer' }, [
    h('textarea', { rows: 3, maxlength: 2000, 'aria-label': `回复 ${x.nick}`, placeholder: `回复 ${x.nick}`, value: c.drafts[x.id] ?? '', onInput: e => { c.drafts[x.id] = e.target.value }, onVnodeMounted: v => v.el.focus() }),
    h('div', { class: 'acts' }, [k.main(x.state === 'pending' ? '通过并回复' : '回复', async () => { const got = await store.reply(x.id); if (got) k.say(`已回复 ${x.nick}`, async () => { await got.undo(); await store.load() }) }, { disabled: !c.drafts[x.id]?.trim() }), k.button('取消', () => { c.replying = null })])
  ])
  const acts = (k, x) => {
    const to = (text, state) => k.act(text, move(k, x, state)), reply = k.button('回复', () => { c.replying = x.id })
    const ours = x.who && host.can('visitor:manage'), open = k.s.more === x.id
    const less = [
      ...{ pending: [to('标为垃圾', 'spam')], public: [to('撤回审核', 'pending')] }[x.state] || [],
      x.state === 'public' && !x.parent && k.act(x.pinned ? '取消置顶' : '置顶', async () => { await store.pin(x.id, !x.pinned) }),
      ours && !x.who.blocked && k.act(x.who.trusted ? '取消免审核' : '设为免审核', person(k, x, { trusted: !x.who.trusted }, x.who.trusted ? `已取消 ${x.nick} 的免审核` : `${x.nick} 的评论将直接公开`)),
      ours && (x.who.blocked ? k.act('启用账号', person(k, x, { blocked: false }, `已启用 ${x.nick} 的账号`)) : k.sure(`block ${x.id}`, '停用账号', '停用后，此账号无法评论', '停用', person(k, x, { blocked: true }, `已停用 ${x.nick} 的账号`))),
      !x.owner && x.state !== 'deleted' && k.sure(`ban ${x.id}`, '封禁来源', '同一网络的访客将无法评论，此评论也会删除', '封禁', async () => { if (await store.ban(x.id)) k.say(`已封禁 ${x.nick} 的来源`) })
    ].filter(Boolean)
    return [
      ...{ pending: [k.main('通过', move(k, x, 'public')), reply], public: [reply], spam: [to('不是垃圾', 'public')], deleted: [to('恢复', 'restore')] }[x.state],
      x.state !== 'deleted' && to('删除', 'deleted'),
      less.length > 0 && k.button(open ? '收起' : '更多', () => { k.s.more = open ? 0 : x.id }, { 'aria-expanded': open, 'aria-label': `${open ? '收起' : '更多'}，${x.nick}的评论` }),
      ...open ? less : []
    ]
  }
  const card = (k, x) => h('li', { key: x.id }, [
    h('div', { class: 'top' }, [h('input', { type: 'checkbox', 'aria-label': `选中${x.nick}的评论`, checked: chosen.has(x.id), onChange: e => e.target.checked ? chosen.add(x.id) : chosen.delete(x.id) }), h('small', x.path)]),
    x.to && h('div', { class: 'to' }, `回复 ${x.to.nick}：${x.to.text.slice(0, 80)}`),
    said(x),
    x.state === 'spam' && h('small', { class: 'bad' }, x.reasons.join('，') || '手动标记'),
    x.replies.map(r => h('div', { class: 'sub', key: r.id }, [said(r), h('div', { class: 'acts' }, k.act('删除', move(k, r, 'deleted')))])),
    c.replying === x.id ? answer(k, x) : h('div', { class: 'acts' }, acts(k, x))
  ])
  return page('comments', '评论', {
    state: { more: 0 }, load: () => store.load(), fresh: true, leave: () => clearTimeout(timer),
    view: k => {
      const items = store.items()
      return [
        k.tabs(c.tab, TABS.map(([key, name]) => [key, `${name} ${store.total(key)}`]), tab => { store.pick(tab); chosen.clear(); k.soon(() => store.load()) }),
        h('input', { type: 'search', maxlength: 100, placeholder: '搜索昵称、正文、文章或完整邮箱', 'aria-label': '搜索评论', value: c.words, onInput: seek(k) }),
        chosen.size > 0 && h('div', { class: 'acts many' }, [h('span', `已选 ${chosen.size} 条`), c.tab !== 'public' && k.act('通过', all(k, 'public')), c.tab !== 'spam' && k.act('标为垃圾', all(k, 'spam')), c.tab !== 'deleted' && k.act('删除', all(k, 'deleted')), k.button('取消选择', () => chosen.clear())]),
        items && (items.length ? h('ul', items.map(x => card(k, x))) : k.none(c.words ? '未找到匹配的评论' : NONE[c.tab])),
        items && c.box.next && k.act('加载更多', () => store.load(true))
      ]
    }
  })
}

/** 有几条评论待审核，放在侧边栏、首页这些地方。放在顶栏是一个按钮，都审完了就不出现 */
export const createPending = host => page('comments', '待审核评论', {
  small: true, state: { n: 0 }, fresh: true, every: 60e3, again: () => host.changed?.('/admin/comments'),
  load: async ({ s }) => { s.n = (await host.api.get('/admin/comments', { state: 'pending' })).totals.pending },
  view: k => {
    const { n } = k.s, go = () => { k.shut(); host.go('/comments') }
    if (k.strip) return n > 0 && (host.go ? k.button(`待审核 ${n}`, go) : `待审核 ${n}`)
    return n ? [h('p', `${n} 条评论待审核`), host.go && h('div', { class: 'acts' }, k.button('查看全部', go))] : k.none('暂无待审核的评论')
  }
})

export default host => commentsPlugin({
  blocks: [
    { id: 'all', path: '/comments', title: '评论', perm: 'comments:manage', component: createPage(host), fits: ['page'] },
    { id: 'pending', title: '待审核评论', component: createPending(host), fits: ['side', 'home', 'top', 'dialog'], at: ['side'], perm: 'comments:manage', order: 40 }
  ]
})
