(() => {
  const by = id => document.getElementById(id)
  const pageSize = 20
  const zone = { timeZone: 'America/Los_Angeles', hourCycle: 'h23', hour: '2-digit', minute: '2-digit' }
  const minutes = new Intl.DateTimeFormat('en-GB', zone)
  const seconds = new Intl.DateTimeFormat('en-GB', {...zone, second: '2-digit'})
  const day = new Intl.DateTimeFormat('en-US', {timeZone: zone.timeZone, month: '2-digit', day: '2-digit'})
  const clock = t => seconds.format(t * 1000)
  const pad = n => String(n).padStart(2, '0')
  const names = new Map([['gpt-6.3-astra', 'GPT-6.3 Astra'], ['gpt-5.4-mini-2026-03-17', 'GPT-5.4 mini'], ['gemini-4-carbon', 'Gemini 4 Carbon']])
  const label = model => names.get(model) || model || '全部模型'
  const active = c => c.state === 'inflight'
  const numeric = n => n.toLocaleString('en-US')
  const el = (tag, text, name) => {
    const node = document.createElement(tag)
    if (name) node.className = name
    if (text != null) node.textContent = text
    return node
  }
  let report, asOf, request, page = 0, hours = 1, model = '', state = 'all'
  let selected = [], live = [], history = [], stale = false
  const available = () => report && (report.models.length > 0 || (report.sources > 0 && !report.unavailable))
  const currentCount = n => !available() || (!n && report.unavailable) ? '—' : numeric(n)
  const elapsed = () => report.time + (stale ? 0 : (performance.now() - asOf) / 1000)

  function duration(value) {
    const s = Math.max(0, Math.floor(value))
    return (s >= 3600 ? pad(Math.floor(s / 3600)) + ':' : '') + pad(Math.floor(s / 60) % 60) + ':' + pad(s % 60)
  }

  // Reconstruct half-open intervals, combining starts and ends at equal
  // timestamps before measuring the peak. No sampling or smoothed estimates.
  function intervals() {
    const left = report.time - hours * 3600
    const changes = new Map([[left, 0]])
    function add(t, n) { changes.set(t, (changes.get(t) || 0) + n) }
    for (const c of selected) {
      if (!active(c) && c.end == null) continue
      add(Math.max(c.start, left), 1)
      if (c.end != null) add(c.end, -1)
    }
    let count = 0
    return Array.from(changes).sort(([a], [b]) => a - b)
      .map(([t, delta]) => [t, count += delta])
  }

  const plot = by('plot')
  let coords, cursor = null
  function draw() {
    const width = plot.clientWidth, height = plot.clientHeight
    if (!width || !height) return
    const peak = history.reduce((n, [,v]) => Math.max(n, v), 0)
    const step = [1, 2, 3, 4, 5, 8, 10, 15, 20, 25, 30, 40, 50, 75, 100]
      .find(n => n * 4 >= peak) || Math.ceil(peak / 4)
    const left = step >= 25 ? 36 : 28, right = width - 8, top = 13, bottom = height - 27
    const end = report.time, span = hours * 3600
    const x = t => left + (right - left) * (1 - (end - t) / span)
    const y = v => bottom - (bottom - top) * v / (step * 4)
    coords = {left, right, top, bottom, y, end, span}
    const grid = by('grid')
    grid.replaceChildren()
    function tick(tag, attrs, text) {
      const node = document.createElementNS('http://www.w3.org/2000/svg', tag)
      for (const [k,v] of Object.entries(attrs)) node.setAttribute(k, v)
      if (text != null) node.textContent = text
      grid.append(node)
    }
    for (let i = 0; i <= 4; ++i) {
      const yPos = y(i * step)
      tick('line', {x1:left, x2:right, y1:yPos, y2:yPos})
      tick('text', {x:left - 10, y:yPos + 4, 'text-anchor':'end'}, i * step)
    }
    const divisions = width < 470 ? 4 : 6
    for (let i = 0; i <= divisions; ++i) {
      const t = end - span + span * i / divisions
      tick('text', {x:x(t), y:height - 3, 'text-anchor':i === divisions ? 'end' : i === 0 ? 'start' : 'middle'},
        i === divisions ? '现在' : minutes.format(t * 1000))
    }
    let d = ''
    if (available()) {
      d = 'M' + left + ' ' + y(history[0][1])
      for (const [t, value] of history.slice(1)) d += 'H' + x(t).toFixed(2) + 'V' + y(value).toFixed(2)
      d += 'H' + right
    }
    by('line').setAttribute('d', d)
    by('area').setAttribute('d', d ? d + 'V' + bottom + 'H' + left + 'Z' : '')
    by('point').setAttribute('visibility', d ? 'visible' : 'hidden')
    by('point').setAttribute('cx', right)
    by('point').setAttribute('cy', y(live.length))
    by('peak').textContent = d ? numeric(peak) : '—'
    plot.setAttribute('aria-label', d ? label(model) + '近 ' + hours + ' 小时并发峰值 ' + peak +
      '，当前在途 ' + live.length + '。使用左右方向键查看具体时刻。' : '暂无趋势数据')
    inspect(cursor)
  }

  function inspect(position) {
    cursor = position
    const marker = by('marker'), tip = by('tip')
    tip.hidden = position == null || !available()
    marker.setAttribute('visibility', tip.hidden ? 'hidden' : 'visible')
    if (tip.hidden) return
    const {left, right, top, bottom, y, end, span} = coords
    const pixel = Math.min(right, Math.max(left, position))
    const t = end - span * ((right - pixel) / (right - left))
    const count = history.findLast(([at]) => at <= t)?.[1] || 0
    marker.setAttribute('transform', 'translate(' + pixel + ',0)')
    marker.firstChild.setAttribute('y1', top)
    marker.firstChild.setAttribute('y2', bottom)
    marker.lastChild.setAttribute('cy', y(count))
    tip.textContent = clock(t) + ' · 在途 ' + count
    tip.style.left = Math.min(right - tip.offsetWidth, Math.max(0, pixel - tip.offsetWidth / 2)) + 'px'
  }
  plot.onpointermove = plot.onpointerdown = e => inspect(e.clientX - plot.getBoundingClientRect().left)
  plot.onpointerleave = plot.onblur = () => inspect(null)
  plot.onkeydown = e => {
    if (!coords) return
    if (e.key === 'Escape') return inspect(null)
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return
    e.preventDefault()
    const {left, right} = coords
    const next = (cursor ?? right) + (e.key === 'ArrowLeft' ? -1 : 1) * (right - left) / 60
    inspect(Math.min(right, Math.max(left, next)))
  }
  new ResizeObserver(() => { if (report) draw() }).observe(plot)

  function drawModels() {
    const list = by('models')
    const counts = new Map()
    for (const c of report.calls.filter(active)) counts.set(c.model, (counts.get(c.model) || 0) + 1)
    const total = Array.from(counts.values()).reduce((a, b) => a + b, 0)
    const names = ['', ...report.models.slice().sort((a, b) => (counts.get(b) || 0) - (counts.get(a) || 0))]
    // Keep buttons in place during polling so focus and pointer targets survive.
    for (const button of [...list.children]) {
      if (!names.includes(button.dataset.model)) button.remove()
    }
    for (const name of names) {
      let button = Array.from(list.children).find(b => b.dataset.model === name)
      if (!button) {
        button = el('button')
        button.dataset.model = name
        button.title = name || '全部模型'
        button.append(el('span', null, 'radio'), el('span', label(name), 'model-name'), el('strong'))
        if (name) {
          const track = el('span', null, 'track')
          track.append(el('i'))
          button.append(track)
        }
        button.onclick = () => { model = name; page = 0; render() }
        list.append(button)
      }
      const n = name ? (counts.get(name) || 0) : total
      button.setAttribute('aria-pressed', name === model)
      button.querySelector('strong').textContent = currentCount(n)
      if (name) button.querySelector('i').style.width = (total ? n / total * 100 : 0) + '%'
    }
  }

  function badge(c) {
    if (!active(c)) {
      const text = {held:'待结算', failed:'失败', success:'成功', rejected:'拒绝 · 已隔离'}[c.state]
      return el('span', text, 'badge ' + c.state)
    }
    if (c.last && report.time - c.last >= 45) return el('span', '45 秒无新事件', 'badge quiet')
    const text = {streaming:'接收中', headers:'已响应', sent:'已发送', ledger:'账本在途'}[c.transport]
    return el('span', text || '在途', 'badge inflight')
  }

  function table() {
    if (!report) return
    const query = by('search').value.trim().toLowerCase()
    const matches = selected.filter(c => (state === 'all' || c.state === state) &&
      (!query || [c.id, c.model, label(c.model)].some(s => s.toLowerCase().includes(query))))
    page = Math.max(0, Math.min(page, Math.ceil(matches.length / pageSize) - 1))
    const start = page * pageSize, end = Math.min(start + pageSize, matches.length)
    const today = day.format(report.time * 1000)
    function stamp(t) {
      if (t == null) return '—'
      const date = day.format(t * 1000)
      return (date === today ? '' : date + ' ') + clock(t)
    }
    const rows = document.createDocumentFragment()
    const visible = matches.slice(start, end)
    by('rejection-note').hidden = state !== 'rejected' && !visible.some(c => c.state === 'rejected')
    for (const c of visible) {
      const row = el('tr')
      const status = el('td')
      status.append(badge(c))
      const name = el('td', label(c.model))
      name.title = c.model
      const age = el('td', c.end != null ? duration(c.end - c.start) : '—', 'elapsed')
      if (active(c)) age.dataset.start = c.start
      row.append(el('td', c.id), name, el('td', c.stage), status, el('td', stamp(c.start)), el('td', stamp(c.end)), age)
      rows.append(row)
    }
    by('requests').replaceChildren(rows)
    by('empty').hidden = !!matches.length
    by('empty').textContent = !available() ? '暂无可用的调用数据' : query ? '没有匹配的请求' :
      state === 'inflight' ? '当前没有在途请求' : '所选时段没有符合条件的请求'
    by('range').textContent = (start + 1) + '–' + end + ' / ' + numeric(matches.length) + ' 条'
    by('prev').disabled = !page
    by('next').disabled = end >= matches.length
    by('pager').hidden = matches.length <= pageSize
    tick()
  }

  // The signed research batches have a fixed hour window, separate from the chart.
  function throughput() {
    const q = report?.throughput
    const now = Date.now() / 1000
    const invalid = n => !Number.isFinite(n) || n < 0
    const mean = n => n > 0 && n < .01 ? '<0.01' : n.toFixed(2)
    let warning = ''
    if (stale) warning = '同步中断，研究吞吐未知。'
    else if (q?.unavailable > 0) warning = '部分研究记录缺失，无法核对完整吞吐。'
    else if (!available() || !q || q.unavailable !== 0 || !Number.isFinite(q.at) ||
      [q.pairs, q.ready, q.failed].some(n => !Number.isSafeInteger(n) || n < 0) || invalid(q.average))
      warning = '研究吞吐数据暂不可用。'
    else if ([q.at, report.time].some(t => now - t > 15 || t > now + 5))
      warning = '采样时间异常或已过期，研究吞吐未知。'

    by('throughput-other').hidden = !model || model === 'gpt-6.3-astra'
    by('throughput-values').hidden = !!warning
    const status = by('throughput-state')
    status.hidden = !warning
    if (status.textContent !== warning) status.textContent = warning
    if (warning) return
    by('throughput-pairs').textContent = numeric(q.pairs)
    by('throughput-average').textContent = mean(q.average)
    by('throughput-ready').textContent = numeric(q.ready)
    by('throughput-failed').textContent = numeric(q.failed)
    let coverage = ''
    if (!invalid(q.busy_s) && q.busy_s <= 3600) {
      const busy = Math.floor(q.busy_s)
      const span = busy < 1 ? '不足 1 秒' : (busy >= 60 ? Math.floor(busy / 60) + ' 分 ' : '') + busy % 60 + ' 秒'
      coverage = q.busy_s ? '有请求在途 ' + span : '近 1 小时没有研究请求在途'
      if (q.busy_s && !invalid(q.busy_average)) coverage += ' · 期间平均并发 ' + mean(q.busy_average) + ' 路'
    }
    by('throughput-coverage').textContent = coverage
  }

  function tick() {
    throughput()
    if (!report) return
    const t = elapsed()
    by('longest').textContent = live.length ? duration(t - live[0].start) : '—'
    for (const cell of by('requests').querySelectorAll('[data-start]')) {
      cell.textContent = duration(t - Number(cell.dataset.start))
    }
  }

  function render() {
    if (!report) return
    selected = report.calls.filter(c => !model || c.model === model)
    selected.sort((a,b) => Number(active(b)) - Number(active(a)) ||
      (active(a) ? a.start - b.start : (b.end ?? b.start) - (a.end ?? a.start)))
    live = selected.filter(active)
    history = intervals()
    by('scope').textContent = label(model)
    by('inflight-count').textContent = currentCount(live.length)
    by('ended').textContent = available() ? numeric(selected.filter(c => c.end != null).length) : '—'
    for (const btn of by('states').children) {
      const key = btn.dataset.state
      btn.setAttribute('aria-pressed', state === key)
      const count = key === 'all' ? selected.length : selected.filter(c => c.state === key).length
      btn.querySelector('span').textContent = available() ? numeric(count) : '—'
    }
    drawModels()
    draw()
    table()
  }

  async function refresh(period = hours) {
    request?.abort()
    const pending = request = new AbortController()
    const timeout = setTimeout(() => pending.abort(), 8000)
    try {
      const res = await fetch('/api/calls?hours=' + period, {signal: pending.signal, cache:'no-store'})
      if (!res.ok) throw Error()
      const data = await res.json()
      if (pending !== request) return
      if (!Array.isArray(data.models) || !Array.isArray(data.calls) || !Number.isFinite(data.time)) throw Error()
      if (period !== hours) page = 0
      if (!data.models.includes(model)) model = ''
      hours = period
      report = data
      asOf = performance.now()
      stale = false
      by('snapshot').textContent = clock(data.time)
      by('connection').textContent = !available() ? '无数据' : data.unavailable ? '部分同步' : '已同步'
      by('connection').classList.toggle('error', !!data.unavailable || !available())
      by('warning').hidden = !data.unavailable && available()
      by('warning').textContent = available() ? data.unavailable + ' 份账本存在不可读记录，仅展示可核对的请求。' :
        '未读取到调用账本，当前在途数未知。'
      for (const button of by('period').children) button.setAttribute('aria-pressed', +button.dataset.hours === hours)
      render()
      document.querySelector('main').dataset.synced = 'true'
    } catch {
      if (pending !== request) return
      stale = true
      by('connection').textContent = '同步中断'
      by('connection').classList.add('error')
      by('warning').hidden = false
      by('warning').textContent = report ? '同步中断，以下为 ' + clock(report.time) + ' 的记录，计时已暂停。' :
        '无法读取调用记录，正在重试。'
      tick()
      if (!report) by('empty').textContent = '暂无可用的调用数据'
    } finally {
      clearTimeout(timeout)
      if (pending === request) request = null
    }
  }
  by('search').oninput = () => { page = 0; table() }
  by('prev').onclick = () => { page--; table() }
  by('next').onclick = () => { page++; table() }
  for (const b of by('period').children) b.onclick = () => refresh(Number(b.dataset.hours))
  for (const b of by('states').children) b.onclick = () => { state = b.dataset.state; page = 0; render() }
  by('refresh').onclick = () => refresh()
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh() })
  refresh()
  setInterval(() => { if (!document.hidden && !request) refresh() }, 3000)
  setInterval(() => { if (!document.hidden && !stale) tick() }, 1000)
})()
