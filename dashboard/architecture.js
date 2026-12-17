(() => {
  const $ = id => document.getElementById(id)
  const main = document.querySelector('main')
  const formatter = new Intl.DateTimeFormat('zh-CN', {timeZone:'America/Los_Angeles',month:'2-digit',day:'2-digit',hourCycle:'h23',hour:'2-digit',minute:'2-digit',second:'2-digit'})
  const clock = v => Number.isFinite(v) && v > 0 ? formatter.format(v * 1000) : '—'
  const recent = (stamp, seconds) => {
    const age = Date.now() / 1000 - stamp
    return Number.isFinite(stamp) && age >= -5 && age <= seconds
  }
  const text = (node, value) => {
    if (node.textContent !== value) node.textContent = value
  }
  const show = (id, value, warning = false) => {
    text($(id), value)
    $(id).classList.toggle('warning', warning)
  }
  let pending = false
  // Counters arrive asynchronously. Open the requested details once, without
  // overriding a subsequent scroll or a reader closing it between refreshes.
  let target, autoScroll
  function revealTarget() {
    if (!target || target.closest('[hidden]')) return
    for (let panel = target.closest('details'); panel; panel = panel.parentElement.closest('details')) {
      panel.open = true
    }
    if (autoScroll) target.scrollIntoView({block:'start'})
    target = null
  }
  function followFragment() {
    target = $(location.hash.slice(1))
    if (!target || !main.contains(target)) { target = null; return }
    autoScroll = true
    revealTarget()
  }
  window.addEventListener('scroll', () => { autoScroll = false }, {passive:true})
  window.addEventListener('hashchange', followFragment)
  followFragment()

  const wording = value => typeof value === 'string' ? value.trim() : ''
  const counted = n => Number.isSafeInteger(n) && n >= 0
  const queueCount = (n, unit = '') => counted(n) ? n + unit : '未知'
  const queueTime = t => Number.isFinite(t) && t > 0 ? clock(t) : '未知'

  const poolStates = {running:'运行中',paused:'已暂停',stopped:'已停止',stale:'调度回报已过期',offline:'调度器离线',unknown:'调度状态未知'}
  function schedulerState(report) {
    let state = Object.hasOwn(poolStates,report?.state) ? report.state : 'unknown'
    if (isCurrent(state) && !recent(report.updated,60)) state = 'stale'
    return state
  }
  const isCurrent = state => state === 'running' || state === 'paused'
  function renderScheduler(report) {
    const state = schedulerState(report)
    const current = isCurrent(state)
    const stopping = state === 'running' && report.dispatch_paused === true
    show('pools-state',stopping ? '正在停止派发' : poolStates[state],stopping || state !== 'running')
    show('pools-updated',report?.updated ? '调度更新 '+clock(report.updated) : '')
    const reason = wording(report?.reason)
    $('pools-reason').hidden = !reason
    show('pools-reason',reason)
    $('pools-data').hidden = !current
    return current
  }
  function capacityLabel(pool) {
    const {active,limit} = pool || {}
    return counted(active) && counted(limit) && active <= limit ? active+' / '+limit : '未知'
  }
  const screenCapacity = $('screen-capacity')
  function renderCapacity(pools,current) {
    // A legacy snapshot reports one shared reviewer count. Never duplicate
    // that number across two rows, or infer capacity from stage activity.
    if (pools?.reviewer) {
      const split = Object.hasOwn(pools,'screener')
      if (split && !screenCapacity.isConnected) $('pool-researcher').parentElement.before(screenCapacity)
      if (!split) screenCapacity.remove()
      show('review-capacity-label',split ? 'Reviewer 终审' : 'Reviewer 筛题与终审')
      show('flow-screen-label',split ? '03　Screener' : '03　Reviewer')
      const seats = pool => counted(pool?.limit) ? pool.limit+' 席' : '席位未知'
      show('flow-roles',split ?
        '筛题与终审独立调度 · Screener '+seats(pools.screener)+' · Reviewer '+seats(pools.reviewer) :
        '旧版调度 · 筛题与终审共用 Reviewer 池（'+seats(pools.reviewer)+'）')
    } else {
      show('flow-roles','筛题与终审席位待核实')
    }
    for (const role of ['thinker','screener','researcher','reviewer']) {
      if (role === 'screener' && !screenCapacity.isConnected) continue
      show('pool-'+role,current ? capacityLabel(pools?.[role]) : '未知')
    }
  }
  const stages = {
    thinker:'提题', candidates:'候选队列', screen:'筛题', ready:'就绪队列', research:'推导',
    review:'终审', formalize:'形式化', cloud:'云端编译', audit:'语义审计', knowledge:'知识库'
  }
  const outcomes = {done:'完成',verified:'验证入库',failed:'失败',rejected:'退回',held:'挂起'}
  const leanSteps = new Set(['formalize','cloud','audit','knowledge'])
  // Intake is a read of existing knowledge. It can occur long after verification.
  let verifiedSnapshot, intakeAt
  function updatePaperLink() {
    $('paper-branch').toggleAttribute('data-transfer',recent(verifiedSnapshot,60) && recent(intakeAt,15))
  }
  function renderFlow(report, researchCurrent, leanCurrent) {
    const {flow,lean} = report || {}
    const fresh = recent(flow?.at,60) && !!flow?.stages
    const research = fresh && researchCurrent
    const verifying = fresh && leanCurrent
    const researchingNow = research && report.state === 'running' && !report.dispatch_paused
    const verifyingNow = verifying && lean.state === 'running' && !lean.dispatch_paused
    const stage = flow?.stages || {}
    const notes = []
    if (!fresh) notes.push(flow ? '工作阶段回报已过期' : '暂无分阶段数据')
    if (fresh && !research) notes.push('研究池状态待核实')
    if (fresh && !verifying) notes.push('Lean 池状态待核实')
    if (verifying && !verifyingNow) notes.push('Lean 池已暂停')
    const cloudAll = lean?.queue?.cloud
    const cloudKnown = counted(cloudAll) && counted(stage.cloud) && stage.cloud <= cloudAll
    if (verifying && !cloudKnown) notes.push('云端编译状态待核实')
    show('flow-note',notes.join(' · '))
    $('flow-note').hidden = !notes.length
    $('pools-queue').hidden = research

    const queues = {candidates: report?.queue?.screen,ready: report?.queue?.ready,knowledge:lean?.totals?.verified}
    verifiedSnapshot = verifying && counted(queues.knowledge) && queues.knowledge > 0 ?
      Math.min(flow.at,lean.updated) : null
    updatePaperLink()
    const waiting = {
      review:report?.queue?.review,formalize:lean?.queue?.formalize,
      cloud:cloudKnown ? cloudAll - stage.cloud : null,audit:lean?.queue?.audit
    }
    // Counts drive an illustration of current activity. Completion receipts
    // are reported separately and never keep an idle edge animated.
    const active = new Set()
    const order = Object.keys(stages)
    const events = fresh && Array.isArray(flow.events) ? flow.events.filter(e =>
      recent(e?.at,300) && Object.hasOwn(stages,e.stage) && Object.hasOwn(outcomes,e.outcome) &&
      (leanSteps.has(e.stage) ? verifying : research)
    ).sort((a,b) => b.at-a.at) : []
    const successful = e => e.outcome === 'done' || e.outcome === 'verified'
    for (const name of order) {
      const node = $('flow-'+name)
      const current = leanSteps.has(name) ? verifying : research
      const running = leanSteps.has(name) ? verifyingNow : researchingNow
      const buffer = Object.hasOwn(queues,name)
      const count = buffer ? queues[name] : stage[name]
      const known = current && counted(count) && (name !== 'cloud' || cloudKnown)
      const units = name === 'knowledge' ? ' 项入库' : buffer ? ' 题' : name === 'cloud' ? ' 项编译中' : ' 项执行中'
      const mode = !known ? 'unknown' : !running ? 'paused' : !count ? 'idle' : buffer ? 'stock' : 'working'
      node.dataset.mode = mode
      text(node.querySelector('strong'),known ? count+units : '未知')
      if (Object.hasOwn(waiting,name)) {
        const label = name === 'cloud' ? '待云端确认 ' : name === 'formalize' ? '待形式化 ' : '待审 '
        text(node.querySelector('small'),label+queueCount(current ? waiting[name] : null,' 项'))
      }
      const event = events.find(e => e.stage === name && recent(e.at,15))
      // The knowledge count is cumulative. Only a recent, verified admission
      // makes that endpoint active, even when the index has many entries.
      if (known && running && count > 0 &&
          (name !== 'knowledge' || event?.outcome === 'verified')) active.add(name)
      if (event && !successful(event)) node.dataset.error = outcomes[event.outcome]
      else delete node.dataset.error
    }
    // Evaluate every edge after both endpoints have been updated for this poll.
    order.forEach((name,i) => {
      const next = order[(i+1) % order.length]
      $('flow-'+name).toggleAttribute('data-transfer',active.has(name) && active.has(next))
    })
    const describe = e => {
      if (!e) return ''
      const transfers = {candidates:'候选题送筛', ready:'Researcher 取题'}
      const description = e.outcome === 'done' && transfers[e.stage] ? transfers[e.stage] :
        e.outcome === 'verified' ? '验证通过，已入库' : stages[e.stage]+outcomes[e.outcome]
      return clock(e.at)+' '+description
    }
    show('flow-latest',describe(events.find(successful)))
    show('flow-exceptions',describe(events.find(e => !successful(e))))
    show('flow-retained',research && counted(flow.retained) && flow.retained ? '已退役未结算 '+flow.retained+' 项' : '')
  }
  // Keep the selected records stable while the scheduler continues to refresh.
  const samplesDialog = $('flow-samples')
  const samplesList = $('samples-list')
  let sampleRead
  const sourceNames = {
    lab:['本所','Lab'],web:['公开网页','Web'],github:['GitHub','GitHub'],
    opengoat:['OpenGoat','OpenGoat'],unknown:['未知','Unknown']
  }
  function entrySource(entry) {
    const origin = Object.hasOwn(sourceNames,entry.origin) ? entry.origin : 'unknown'
    const channel = Object.hasOwn(sourceNames,entry.channel) ? entry.channel : 'unknown'
    const badge = document.createElement('span')
    badge.className = 'entry-source'
    badge.dataset.origin = origin
    for (const [index,lang] of ['zh-CN','en'].entries()) {
      const label = document.createElement('span')
      label.lang = lang
      label.textContent = (index ? 'Origin · ' : '来源 · ')+sourceNames[origin][index]
      if (channel !== 'unknown' && channel !== origin) {
        label.textContent += (index ? ' via ' : '，收录自 ')+sourceNames[channel][index]
      }
      badge.append(label)
    }
    return badge
  }
  function sampleRow(sample,index,stage) {
    const row = document.createElement('details')
    row.open = index === 0
    const summary = document.createElement('summary')
    const id = document.createElement('code')
    id.textContent = sample.id
    const time = document.createElement('time')
    time.textContent = queueTime(sample.at)
    const title = sample.fields.find(field => field.label === '题目')
    if (title) {
      const heading = document.createElement('span')
      heading.textContent = title.text
      summary.append(heading)
    }
    summary.append(id,time)
    const fields = document.createElement('dl')
    for (const field of sample.fields) {
      if (field === title) continue
      const label = document.createElement('dt')
      label.textContent = field.label
      const value = document.createElement('dd')
      value.textContent = field.text
      fields.append(label,value)
    }
    row.append(summary)
    if (stage === 'knowledge') row.append(entrySource(sample))
    row.append(fields)
    return row
  }
  async function openSamples(stage,node) {
    show('samples-stage',node.querySelector('span').textContent)
    show('samples-title',node.dataset.heading+' · 实际样本')
    show('samples-status','正在读取…')
    samplesList.replaceChildren()
    samplesDialog.showModal()
    const signal = sampleRead = AbortSignal.timeout(8000)
    try {
      const response = await fetch('/api/research-pools/samples?stage='+stage,{cache:'no-store',signal})
      if (!response.ok) throw Error()
      const data = await response.json()
      if (sampleRead !== signal || !samplesDialog.open) return
      if (data.stage !== stage || !Array.isArray(data.samples)) throw Error()
      samplesList.replaceChildren(...data.samples.map((sample,i) => sampleRow(sample,i,stage)))
      show('samples-status',data.samples.length ?
        data.samples.length+' 条记录 · 洛杉矶时间 · 模型回复不计入证明进度' : '本阶段暂无样本。')
    } catch {
      if (sampleRead === signal && samplesDialog.open) show('samples-status','读取失败，请稍后重试。',true)
    }
  }
  for (const stage of Object.keys(stages)) {
    const node = $('flow-'+stage)
    node.dataset.heading = node.querySelector('b').textContent
    node.querySelector('button').addEventListener('click',() => openSamples(stage,node))
  }
  $('samples-close').addEventListener('click',() => samplesDialog.close())

  const toggle = $('pools-toggle')
  let poolToken, poolRead, changingPools = false
  function renderControl(report, current, token) {
    const paused = report?.dispatch_paused
    const available = typeof paused === 'boolean' && !!token
    poolToken = token
    toggle.disabled = !available || (paused && !current)
    toggle.dataset.action = !available ? '' : paused ? 'start' : 'stop'
    text(toggle,!available ? '开关不可用' : paused ? '启动自动研究' : '停止自动研究')
    let note
    if (!available) note = '暂时无法控制自动研究，请刷新后重试。'
    else if (paused && !current) note = '新派发已关闭。调度器恢复连接后才能启动。'
    else if (paused) note = '启动后按现有授权派发新任务，可能产生 API 费用。'
    else if (current && report.state === 'paused') {
      note = '自动研究开关已开启。调度器仍暂停派发，请查看下方原因。'
    } else note = '停止后，提题、筛题、研究和终审暂停派发，继续接收在途回执。Lean 验证池独立运行。'
    show('pools-control-note',note)
  }
  function renderPublication(papers) {
    const freshPapers = recent(papers?.at,300)
    show('paper-state',freshPapers ? '已连接' : '状态未知',!freshPapers)
    show('paper-patrol',freshPapers ? '论文巡查 '+clock(papers.at)+' · 按候选条目统计，相关结果可合并为同一篇稿件' : '暂无近期论文巡查数据')
    const freshIntake = freshPapers && counted(papers.pool_total)
    intakeAt = freshIntake && papers.pool_total > 0 ? papers.last_intake : null
    updatePaperLink()
    show('branch-total',freshIntake ? String(papers.pool_total) : '—')
    const poolCounts = freshIntake ? {assess:papers.pool_assess,...papers.pool_counts} : {}
    for (const key of ['assess','hold','deepen','merge','formalize','verify','release','closed']) {
      show('branch-'+key,counted(poolCounts[key]) ? String(poolCounts[key]) : '—')
    }
    for (const node of $('flow-publication').children) {
      node.toggleAttribute('data-pending',[...node.querySelectorAll('strong')].some(n => Number(n.textContent)>0))
      const stamp = papers?.transfers?.[node.dataset.stage]
      node.toggleAttribute('data-transfer',freshIntake && papers.pool_total > 0 &&
        node.nextElementSibling !== null && recent(stamp,15))
    }
    $('paper-assessment').toggleAttribute('data-held',counted(poolCounts.hold) && poolCounts.hold>0)
  }

  let publicationRead = false
  async function refreshPublication() {
    if (publicationRead || document.hidden) return
    publicationRead = true
    try {
      const response = await fetch('/api/publication',{cache:'no-store',signal:AbortSignal.timeout(3500)})
      if (!response.ok) throw Error()
      renderPublication(await response.json())
    } catch {
      renderPublication(null)
    } finally { publicationRead = false }
  }

  function renderPools(report, token) {
    const leanCurrent = isCurrent(schedulerState(report?.lean))
    show('lean-active',leanCurrent ? capacityLabel(report.lean) : '未知')
    const current = renderScheduler(report)
    renderFlow(report,current,leanCurrent)
    renderControl(report,current,token)
    renderCapacity(report?.pools,current)
    if (!current) return
    for (const field of ['screen','ready','review']) show('pools-'+field,queueCount(report.queue?.[field],' 题'))
    for (const field of ['accepted','rejected','held','failed']) show('pools-'+field,queueCount(report.totals?.[field],' 题'))
    const {low,high} = report
    show('pools-levels',counted(low) && counted(high) && low < high ?
      '待领少于 '+low+' 题时开始补题，达到 '+high+' 题时暂停补题。' : '补题阈值未知。')
    const rows = Array.isArray(report.recent) ? report.recent.slice(0,8) : []
    $('pools-recent').replaceChildren(...rows.map(row => {
      const li = document.createElement('li')
      const stamp = document.createElement('time')
      stamp.textContent = queueTime(row?.at)
      const id = document.createElement('code')
      id.textContent = wording(row?.id) || '未知'
      const label = document.createElement('span')
      label.textContent = wording(row?.state) || '状态未知'
      li.append(stamp,id,label)
      return li
    }))
  }

  // The scheduler heartbeat and historical ledger have independent freshness windows.
  async function refreshPools() {
    if (poolRead || changingPools || document.hidden) return
    const signal = poolRead = AbortSignal.timeout(3500)
    try {
      const response = await fetch('/api/research-pools',{cache:'no-store',signal})
      if (!response.ok) throw Error()
      const report = await response.json()
      if (poolRead === signal) renderPools(report,response.headers.get('X-Lab-Token'))
    } catch {
      if (poolRead === signal) renderPools(null)
    } finally {
      if (poolRead === signal) poolRead = null
    }
  }
  toggle.addEventListener('click',async event => {
    if (toggle.disabled || changingPools || event.detail > 1) return
    const action = toggle.dataset.action
    changingPools = toggle.disabled = true
    poolRead = null // Ignore any poll that started before this change.
    text(toggle,action === 'start' ? '正在启动…' : '正在停止…')
    show('pools-control-error','')
    try {
      const response = await fetch('/api/research-pools',{
        method:'POST',headers:{'Content-Type':'application/json','X-Lab-Token':poolToken},
        body:JSON.stringify({action}),signal:AbortSignal.timeout(5000)
      })
      if (response.status !== 204) throw Error()
    } catch {
      show('pools-control-error','未能确认操作结果，请核对最新开关状态。')
    } finally {
      changingPools = false
      refreshPools()
    }
  })

  const knowledgeHosts = new Set(['arxiv.org','eccc.weizmann.ac.il','github.com','doi.org','link.springer.com'])
  const knowledgeStamp = t => Number.isFinite(t) && t > 0 && t <= Date.now()/1000+5
  function originalEntry(item) {
    const title = wording(item?.title)
    const raw = item?.url
    if (!title || !knowledgeStamp(item.at) || typeof raw !== 'string' ||
        !/^https:\/\/[a-z0-9.-]+\//i.test(raw) || /[\s\\\x00-\x1f\x7f]/.test(raw)) return null
    let url
    try { url = new URL(raw) } catch { return null }
    if (url.protocol !== 'https:' || url.username || url.password || url.port ||
        !knowledgeHosts.has(url.hostname) || url.pathname === '/') return null
    const scope = item.reviewed === true ? wording(item.scope) : ''
    const version = url.hostname === 'arxiv.org' && counted(item.version) && item.version > 0 ? ' v'+item.version : ''
    return {title,href:url.href,source:(wording(item.source) || url.hostname)+version,at:item.at,scope,
      origin:item.origin,channel:item.channel}
  }
  const feedPanel = $('knowledge-feed')
  let feedKey, originals = []
  function searchKnowledge() {
    if (!feedPanel.open) return
    const query = $('knowledge-search').value.trim().toLowerCase()
    const filter = $('knowledge-filter').value
    const results = document.createDocumentFragment()
    for (const item of originals) {
      if (filter !== 'all' && (filter === 'reviewed') !== !!item.scope) continue
      const names = Object.hasOwn(sourceNames,item.origin) ? sourceNames[item.origin] : sourceNames.unknown
      if (query && ![item.title,item.source,item.scope,...names].some(s => s.toLowerCase().includes(query))) continue
      const li = document.createElement('li')
      const a = document.createElement('a')
      a.textContent = item.title
      a.href = item.href
      a.target = '_blank'
      a.rel = 'noopener noreferrer'
      const state = document.createElement('b')
      state.textContent = item.scope ? '已核对范围' : '待核线索'
      state.classList.toggle('warning',!item.scope)
      li.append(a,entrySource(item),state,item.source+(item.scope ? ' · 核读 ' : ' · 首次入库 ')+clock(item.at))
      if (item.scope) {
        const note = document.createElement('p')
        note.textContent = '核读范围　'+item.scope
        li.append(note)
      }
      results.append(li)
    }
    show('knowledge-count',!originals.length ? '暂无可核对的近期原文。' : results.childElementCount ?
      '显示 '+results.childElementCount+' 条原文，按记录时间从新到旧排列。' : '没有匹配的原文。')
    $('knowledge-items').replaceChildren(results)
  }
  feedPanel.addEventListener('toggle',searchKnowledge)
  $('knowledge-search').addEventListener('input',searchKnowledge)
  $('knowledge-filter').addEventListener('change',searchKnowledge)

  function feedDelay(age) {
    if (age == null) return '未知'
    if (age < 60) return age+' 秒'
    if (age < 3600) return Math.floor(age/60)+' 分 '+age%60+' 秒'
    return Math.floor(age/3600)+' 小时 '+Math.floor(age%3600/60)+' 分'
  }
  function renderOpenGoat(record) {
    const link = $('opengoat-version')
    const {commit,files,at,url} = record || {}
    const repo = 'https://github.com/open-goat/pequalnp-proofs/'
    const valid = typeof commit === 'string' && /^[a-f0-9]{40}$/.test(commit) &&
      counted(files) && knowledgeStamp(at) && (url === repo+'commit/'+commit || url === repo+'tree/'+commit)
    link.hidden = !valid
    if (valid) {
      if (link.href !== url) link.href = url
      text(link,commit.slice(0,12))
    } else {
      link.removeAttribute('href')
      text(link,'')
    }
    show('opengoat-status',valid ? files+' 个文件 · 索引更新于 '+clock(at) : '版本信息暂不可用',!valid)
  }
  function renderKnowledge(feed, opengoat, online) {
    feedPanel.hidden = !online
    if (feedPanel.hidden) return
    renderOpenGoat(opengoat)
    const entries = Array.isArray(feed.items) ? feed.items : []
    const key = JSON.stringify(entries)
    if (key !== feedKey) {
      feedKey = key
      originals = entries.map(originalEntry).filter(Boolean).sort((a,b) => b.at-a.at)
      searchKnowledge()
    }
    const sources = Array.isArray(feed.sources) ? feed.sources : []
    const cards = $('knowledge-sources')
    while (cards.childElementCount > sources.length) cards.lastElementChild.remove()
    let healthy = 0
    for (const [index,source] of sources.entries()) {
      const success = knowledgeStamp(source?.success) ? source.success : null
      const checked = knowledgeStamp(source?.checked) ? source.checked : null
      const age = success ? Math.max(0,Math.floor(Date.now()/1000-success)) : null
      const stale = source?.stale === true || source?.state === 'stale' ||
        (age != null && counted(feed.stale_after) && feed.stale_after > 0 && age >= feed.stale_after)
      const ok = !stale && source?.state === 'ok' && !!success && !!checked
      if (ok) healthy++
      if (!cards.children[index]) cards.append($('knowledge-source').content.cloneNode(true))
      const [name,state,last,delay,check,count] = cards.children[index].querySelectorAll('b,strong,span')
      text(name,wording(source?.name) || '来源未知')
      state.classList.toggle('warning',!ok)
      text(state,ok ? '正常' : stale ? '已过期' : source?.state === 'failed' ? '检查失败' : '状态未知')
      text(last,'上次成功 '+queueTime(success))
      text(delay,'延迟 '+feedDelay(age))
      text(check,'上次检查 '+queueTime(checked))
      text(count,'缓存 '+queueCount(source?.count,' 条'))
    }
    const status = sources.length ? '正常来源 '+healthy+' / '+sources.length : '来源状态未知'
    const size = Array.isArray(feed.items) ? originals.length+' 条' : '未知'
    show('knowledge-health',status+' · 近期原文 '+size,!sources.length || healthy !== sources.length)
    const interval = counted(feed.interval) && feed.interval > 0 ?
      '每 '+(feed.interval%60 === 0 ? feed.interval/60+' 分钟' : feed.interval+' 秒')+'检查一次 · ' : ''
    show('knowledge-time',interval+'最近检查 '+queueTime(knowledgeStamp(feed.at) ? feed.at : null))
  }

  function render(data) {
    const online = !!data.at
    renderKnowledge(data.knowledge_feed || {},data.opengoat,online)
    show('snapshot', clock(data.at))
  }

  async function refresh() {
    refreshPools()
    refreshPublication()
    if (pending || document.hidden) return
    pending = true
    try {
      const response = await fetch('/api/architecture',{cache:'no-store',signal:AbortSignal.timeout(8000)})
      if (!response.ok) throw Error()
      const data = await response.json()
      if (data.offline || data.online === false) throw Error()
      if (!recent(data.at, 15)) {
        delete main.dataset.synced
        text($('connection'),'回报已过期')
        $('connection').classList.add('error')
        render({})
        return
      }
      render(data)
      main.dataset.synced = 'true'
      text($('connection'),'已连接')
      $('connection').classList.remove('error')
      revealTarget()
    } catch {
      delete main.dataset.synced
      text($('connection'),'连接中断 · 重试中')
      $('connection').classList.add('error')
      render({})
    } finally { pending = false }
  }
  $('refresh').addEventListener('click',refresh)
  document.addEventListener('visibilitychange',refresh)
  render({})
  refresh()
  setInterval(refresh,1000)
})()
