// 评论审核的逻辑：取、翻页、改状态、回复、封禁。页面由站点写
export const commentsPlugin = ({ menus = [] } = {}) => ({ name: 'comments', protocol: '0.1', requires: [], menus })

// host.api 见协议第 10 节。用 Vue 的站点把 reactive 传进来，s 变了页面就跟着变
// liftBan(封禁编号) 由站点给，撤销封禁时用
export const createComments = (host, { reactive = x => x, liftBan = async () => {} } = {}) => {
  const { api } = host
  const s = reactive({ tab: 'pending', box: null, at: -1, replying: null, drafts: {}, sending: false })
  const busy = new Set()
  const items = () => s.box?.state === s.tab ? s.box.items : null
  const find = id => s.box?.items.flatMap(c => [c, ...c.replies]).find(c => c.id === id)
  const set = (id, state) => api.post(`/admin/comments/${id}/state`, { state })

  const load = async more => {
    const state = s.tab, before = more && s.box?.next
    const got = await api.get('/admin/comments', before ? { state, before } : { state })
    if (state === s.tab) s.box = { ...got, state, items: before ? [...s.box.items, ...got.items] : got.items }
  }
  // 下面几个都返回“怎么撤销”；正在处理同一条时返回空
  const alone = async (id, job) => {
    if (busy.has(id) || !find(id)) return null
    busy.add(id)
    try { return await job({ ...find(id) }) } finally { busy.delete(id) }
  }
  return {
    s, items, find, load,
    total: k => s.box?.totals[k] ?? 0,
    pick: tab => { Object.assign(s, { tab, at: -1, replying: null }) },
    move: (id, state) => alone(id, async c => { await set(id, state); await load(); return { c, undo: () => set(id, c.state) } }),
    ban: id => alone(id, async c => {
      const ban = await api.post(`/admin/comments/${id}/ban`)
      await set(id, 'deleted')
      await load()
      return { c, ban, undo: () => Promise.all([liftBan(ban.id), set(id, 'restore')]) }
    }),
    reply: async id => {
      const text = (s.drafts[id] || '').trim()
      if (!text || s.sending) return null
      s.sending = true
      try {
        const c = { ...find(id) }, made = await api.post(`/admin/comments/${id}/reply`, { text })
        delete s.drafts[id]
        s.replying = null
        await load()
        return { c, undo: async () => { await set(made.id, 'deleted'); if (c.state !== 'public') await set(id, c.state) } }
      } finally { s.sending = false }
    }
  }
}
