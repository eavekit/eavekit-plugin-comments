// 现成的审核页，在后台安装时由插件管理加载。站点也可以不用它，照 index.js 自己写
import { h, reactive } from 'vue'
import { commentsPlugin, createComments } from './index.js'
import { ago, inZone, page, t } from './parts.js'
import { words } from './text.js'

const TABS = ['pending', 'public', 'spam', 'deleted']

export const createPage = host => {
  inZone(host)
  const store = createComments(host, { reactive }), { s: c } = store, chosen = reactive(new Set())
  let timer
  const move = (k, x, to) => async () => { const got = await store.move(x.id, to); if (got) k.say(t(`did.${to}`, { nick: x.nick }), async () => { await got.undo(); await store.load() }) }
  const all = (k, to) => async () => { const got = await store.moveMany([...chosen], to); chosen.clear(); k.say(t(`many.${to}`, { n: got.count }), async () => { await got.undo(); await store.load() }) }
  const person = (k, x, state, text) => async () => { await store.person(x.who.id, state); await store.load(); k.say(text) }
  const seek = k => e => { c.words = e.target.value; clearTimeout(timer); timer = setTimeout(() => k.soon(() => store.load()), 300) }

  const from = x => x.owner ? t('owner') : x.who ? [x.who.way === 'github' ? t('github', { name: x.who.github }) : t('mail'), x.who.mail, x.who.trusted && t('trusted'), x.who.blocked && t('blocked')].filter(Boolean).join(t('sep')) : x.mail ? t('mail.un', { mail: x.mail }) : t('guest')
  const said = x => [
    h('div', { class: 'who' }, [h('b', x.nick), h('small', [ago(x.time), from(x), x.edited && t('edited'), x.pinned && t('pinned')].filter(Boolean).join(t('sep')))]),
    h('div', { class: 'words', innerHTML: x.html }) // 后端转义过，只含粗体、代码、链接、引用
  ]
  // 审阅的结论。没审成的只在还要人看时显示；已经在垃圾里的，理由那一行说过了
  const review = x => {
    const r = x.review
    if (!r || ((r.state === 'wait' || r.failed) && x.state !== 'pending') || (r.verdict === 'spam' && x.state === 'spam')) return null
    if (r.state === 'wait') return h('small', t('review.wait'))
    const by = t(`by.${r.by}`), verdict = t(`verdict.${r.auto ? 'auto' : r.verdict}`)
    return h('small', { class: r.failed ? '' : { pass: 'good', spam: 'bad' }[r.verdict] }, r.failed ? t('review.failed', { by, why: r.why }) : t(r.why ? 'review.why' : 'review.said', { by, verdict, why: r.why }))
  }
  const answer = (k, x) => h('div', { class: 'answer' }, [
    h('textarea', { rows: 3, maxlength: 2000, 'aria-label': t('reply.to', { nick: x.nick }), placeholder: t('reply.to', { nick: x.nick }), value: c.drafts[x.id] ?? '', onInput: e => { c.drafts[x.id] = e.target.value }, onVnodeMounted: v => v.el.focus() }),
    h('div', { class: 'acts' }, [k.main(x.state === 'pending' ? t('reply.both') : t('reply'), async () => { const got = await store.reply(x.id); if (got) k.say(t('replied', { nick: x.nick }), async () => { await got.undo(); await store.load() }) }, { disabled: !c.drafts[x.id]?.trim() }), k.button(t('cancel'), () => { c.replying = null })])
  ])
  const acts = (k, x) => {
    const to = (text, state) => k.act(text, move(k, x, state)), reply = k.button(t('reply'), () => { c.replying = x.id })
    const ours = x.who && host.can('visitor:manage'), open = k.s.more === x.id
    const less = [
      ...{ pending: [to(t('to.spam'), 'spam')], public: [to(t('to.pending'), 'pending')] }[x.state] || [],
      x.state === 'public' && !x.parent && k.act(x.pinned ? t('unpin') : t('pin'), async () => { await store.pin(x.id, !x.pinned) }),
      ours && !x.who.blocked && k.act(x.who.trusted ? t('untrust') : t('trust'), person(k, x, { trusted: !x.who.trusted }, x.who.trusted ? t('untrust.said', { name: x.nick }) : t('trust.said', { name: x.nick }))),
      ours && (x.who.blocked ? k.act(t('enable'), person(k, x, { blocked: false }, t('enable.said', { name: x.nick }))) : k.sure(`block ${x.id}`, t('disable'), t('disable.why'), t('disable.yes'), person(k, x, { blocked: true }, t('disable.said', { name: x.nick })))),
      !x.owner && x.state !== 'deleted' && k.sure(`ban ${x.id}`, t('ban'), t('ban.why'), t('ban.yes'), async () => { if (await store.ban(x.id)) k.say(t('ban.said', { nick: x.nick })) })
    ].filter(Boolean)
    return [
      ...{ pending: [k.main(t('approve'), move(k, x, 'public')), reply], public: [reply], spam: [to(t('not.spam'), 'public')], deleted: [to(t('restore'), 'restore')] }[x.state],
      x.state !== 'deleted' && to(t('delete'), 'deleted'),
      less.length > 0 && k.button(open ? t('less') : t('more'), () => { k.s.more = open ? 0 : x.id }, { 'aria-expanded': open, 'aria-label': open ? t('less.of', { nick: x.nick }) : t('more.of', { nick: x.nick }) }),
      ...open ? less : []
    ]
  }
  const card = (k, x) => h('li', { key: x.id }, [
    h('div', { class: 'top' }, [h('input', { type: 'checkbox', 'aria-label': t('select', { nick: x.nick }), checked: chosen.has(x.id), onChange: e => e.target.checked ? chosen.add(x.id) : chosen.delete(x.id) }), h('small', x.path)]),
    x.to && h('div', { class: 'to' }, t('quote', { nick: x.to.nick, text: x.to.text.slice(0, 80) })),
    said(x),
    x.state === 'spam' && h('small', { class: 'bad' }, x.reasons.join(t('sep')) || t('by.hand')),
    review(x),
    x.replies.map(r => h('div', { class: 'sub', key: r.id }, [said(r), h('div', { class: 'acts' }, k.act(t('delete'), move(k, r, 'deleted')))])),
    c.replying === x.id ? answer(k, x) : h('div', { class: 'acts' }, acts(k, x))
  ])
  return page('comments', () => t('page.title'), {
    state: { more: 0 }, load: () => store.load(), fresh: true, leave: () => clearTimeout(timer),
    view: k => {
      const items = store.items()
      return [
        k.tabs(c.tab, TABS.map(key => [key, `${t(`tab.${key}`)} ${store.total(key)}`]), tab => { store.pick(tab); chosen.clear(); k.soon(() => store.load()) }),
        h('input', { type: 'search', maxlength: 100, placeholder: t('search.hint'), 'aria-label': t('search'), value: c.words, onInput: seek(k) }),
        chosen.size > 0 && h('div', { class: 'acts many' }, [h('span', t('chosen', { n: chosen.size })), c.tab !== 'public' && k.act(t('approve'), all(k, 'public')), c.tab !== 'spam' && k.act(t('to.spam'), all(k, 'spam')), c.tab !== 'deleted' && k.act(t('delete'), all(k, 'deleted')), k.button(t('unselect'), () => chosen.clear())]),
        items && (items.length ? h('ul', items.map(x => card(k, x))) : k.none(c.words ? t('no.match') : t(`none.${c.tab}`))),
        items && c.box.next && k.act(t('load'), () => store.load(true))
      ]
    }
  })
}

/** 有几条评论待审核，放在侧边栏、首页这些地方。放在顶栏是一个按钮，都审完了就不出现 */
export const createPending = host => inZone(host) || page('comments', () => t('pending.title'), {
  small: true, state: { n: 0 }, fresh: true, every: 60e3, again: () => host.changed?.('/admin/comments'),
  load: async ({ s }) => { s.n = (await host.api.get('/admin/comments', { state: 'pending' })).totals.pending },
  view: k => {
    const { n } = k.s, go = () => { k.shut(); host.go('/comments') }
    if (k.strip) return n > 0 && (host.go ? k.button(t('wait', { n }), go) : t('wait', { n }))
    return n ? [h('p', t('wait.many', { n })), host.go && h('div', { class: 'acts' }, k.button(t('all'), go))] : k.none(t('none.pending'))
  }
})

export default host => commentsPlugin({
  blocks: [
    { id: 'all', path: '/comments', title: '评论', label: () => words(host)('page.title'), perm: 'comments:manage', component: createPage(host), fits: ['page'] }, // i18n: 旧版框架只认 title
    { id: 'pending', title: '待审核评论', label: () => words(host)('pending.title'), component: createPending(host), fits: ['side', 'home', 'top', 'dialog'], at: ['side'], perm: 'comments:manage', order: 40 } // i18n: 旧版框架只认 title
  ]
})
