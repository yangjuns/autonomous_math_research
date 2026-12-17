(() => {
  const status = document.getElementById('updates-status')
  const recent = document.getElementById('recent-updates')
  const older = document.getElementById('older-updates')
  const focus = document.getElementById('updates-focus')
  const localTime = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'America/Los_Angeles', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
  })
  // The archive also contains operational events. Keep this view about results.
  const operations = new Set(['复编记录', '云端调度', '云端实验', '独立验收'])
  let last, busy = false

  function element(tag, text) {
    const node = document.createElement(tag)
    node.textContent = text
    return node
  }

  function entry(item) {
    const li = document.createElement('li')
    const meta = document.createElement('div')
    const time = element('time', localTime.format(new Date(item.at)))
    time.dateTime = item.at
    meta.append(element('span', item.kind), time)
    const body = element('p', item.text)
    if (item.href && (/^\/(?![/\\])|^#/).test(item.href)) {
      const link = element('a', item.link || '查看记录')
      link.href = item.href
      if (link.origin === location.origin) body.append(' ', link)
    }
    li.append(meta, element('h3', item.title), body)
    return li
  }

  function render({items, focus: topic}) {
    const rows = items.map(entry)
    if (topic) {
      focus.querySelector('h3').textContent = '方向资料 · ' + topic.label
      focus.querySelector('p').textContent = topic.next
      focus.querySelector('h4 + p').textContent = topic.missing
    }
    focus.hidden = !topic
    recent.replaceChildren(...rows.slice(0, 1))
    older.querySelector('ol').replaceChildren(...rows.slice(1))
    older.hidden = rows.length <= 1
  }

  async function refresh() {
    if (busy || document.hidden) return
    busy = true
    try {
      const response = await fetch('/api/research-updates', {
        cache: 'no-store', signal: AbortSignal.timeout(8000)
      })
      if (!response.ok) throw Error()
      const {items, focus} = await response.json()
      const data = {items:items.filter(item => !operations.has(item.kind)), focus}
      const snapshot = JSON.stringify([data.items, data.focus])
      if (last !== snapshot) {
        render(data)
        last = snapshot
      }
      const message = data.items.length ? '洛杉矶时间 · 每 15 秒自动检查' : '暂无研究动态 · 每 15 秒自动检查'
      if (status.textContent !== message) status.textContent = message
      status.classList.remove('error')
    } catch {
      status.textContent = last ? '更新失败，保留上次记录，稍后自动重试' : '暂时无法读取动态，稍后自动重试'
      status.classList.add('error')
    } finally {
      busy = false
    }
  }

  refresh()
  setInterval(refresh, 15000)
  document.addEventListener('visibilitychange', refresh)
})()

// Only one paper fills the reading area. All permanent fragment links remain usable.
;(() => {
  const articles = Array.from(document.querySelectorAll('article.publication'))
  const links = Array.from(document.querySelectorAll('.publication-index .links a'))
  if (!articles.length || links.length !== articles.length) return
  function select() {
    const id = location.hash.slice(1)
    const target = articles.find(a => a.id === id) || articles[0]
    for (const a of articles) a.hidden = a !== target
    for (const link of links) {
      if (link.hash === '#'+target.id) link.setAttribute('aria-current','true')
      else link.removeAttribute('aria-current')
    }
    if (id === target.id) target.scrollIntoView({block:'start'})
  }
  window.addEventListener('hashchange',select)
  select()
})()
