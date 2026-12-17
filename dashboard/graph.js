(() => {
  'use strict'
  const $ = id => document.getElementById(id)
  const svg = (name, attrs = {}, value = '') => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', name)
    for (const [key, v] of Object.entries(attrs)) el.setAttribute(key, v)
    el.textContent = value
    return el
  }
  function html(tag, text = '', css = '') {
    const el = document.createElement(tag)
    el.className = css
    el.textContent = text
    return el
  }
  const sourceNames = {
    lab:['本所','Lab'],web:['公开网页','Web'],github:['GitHub','GitHub'],
    opengoat:['OpenGoat','OpenGoat'],unknown:['未知','Unknown']
  }
  const sourceKey = key => Object.hasOwn(sourceNames,key) ? key : 'unknown'
  function entrySource(record,compact=false) {
    const origin = sourceKey(record.origin), channel = sourceKey(record.channel)
    const badge = html('span','','entry-source')
    badge.dataset.origin = origin
    for (const [index,lang] of ['zh-CN','en'].entries()) {
      const label = html('span',(index ? 'Origin · ' : '来源 · ')+sourceNames[origin][index])
      label.lang = lang
      if (!compact && channel !== 'unknown' && channel !== origin) {
        label.textContent += (index ? ' via ' : '，收录自 ')+sourceNames[channel][index]
      }
      badge.append(label)
    }
    return badge
  }
  const map = $('network'), viewport = $('viewport'), sheet = $('sheet')
  const mobile = matchMedia('(max-width:860px)')
  let data, geometry, chosen, zoom, loadId = 0, detailId = 0
  let background = false, lastQuestion, selectedArrow
  const goals = new Set(['eq','neq'])
  const workspace = document.querySelector('.workspace')
  const remembered = new Map()
  async function get(params) {
    const response = await fetch('/api/theorem-graph?' + new URLSearchParams(params))
    if (!response.ok) throw new Error('读取失败')
    return response.json()
  }
  function warn(message) {
    $('notice').hidden = !message
    $('notice').textContent = message
  }

  // The overview mirrors the two mutually exclusive hypotheses. A phone
  // stacks the branches. There is deliberately no arrow between the roots.
  function overview(edges, narrow) {
    const coords = new Map(), guides = []
    function branch(x, y, left, title, ids) {
      guides.push([x, y, 348, title])
      ids.forEach((id, i) => coords.set(id, {id, x:x + 73 + (i % 2 === (left ? 0 : 1) ? 0 : 202),
        y:y + 52 + Math.floor(i / 2) * 102}))
    }
    branch(19, 27, true, '相等假设', ['3sat','co-eq','sat','eq','clique','nonuniform'])
    branch(narrow ? 19 : 413, narrow ? 365 : 27, narrow, '分离假设',
      ['hard-3sat','co-neq','hard-sat','neq','hard-clique','nonuniform-lower'])
    const row = narrow ? 703 : 369
    guides.push([19, row, narrow ? 348 : 742, 'NP 完全性'])
    ;['npc-sat','npc-3sat','npc-clique','npc-vc'].forEach((id,i) => {
      const x = narrow ? [92,294,294,92][i] : [92,294,486,688][i]
      coords.set(id, {id,x,y:row + 55 + (narrow && i > 1 ? 102 : 0)})
    })
    const links = []
    for (const {source,target,kind} of edges) {
      const reverse = links.find(e => e.source === target && e.target === source && e.kind === kind)
      if (reverse) { reverse.both = true; continue }
      const a = coords.get(source), b = coords.get(target)
      const dx = Math.sign(b.x - a.x) * 76, dy = Math.sign(b.y - a.y) * 30
      links.push({source,target,kind,d:'M' + (a.x+dx) + ' ' + (a.y+dy) + 'L' + (b.x-dx) + ' ' + (b.y-dy)})
    }
    return {nodes:[...coords.values()],links,guides,width:narrow ? 386 : 780,height:narrow ? 919 : 481}
  }

  function activate(el, callback) {
    el.addEventListener('click', callback)
    el.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); callback() }
    })
  }
  function visibleGraph() {
    if (!data.context) return data
    const nodes = data.nodes.filter(n => n.id.startsWith('pool:') ||
      (background ? n.id.startsWith('lean:') : !n.id.startsWith('lean:')))
    const ids = new Set(nodes.map(n => n.id))
    return {nodes,edges:data.edges.filter(e => ids.has(e.source) && ids.has(e.target))}
  }

  function draw() {
    const {group,context} = data
    const {nodes,edges} = visibleGraph()
    const byId = new Map(nodes.map(n => [n.id,n]))
    const narrow = viewport.clientWidth < 580
    const inPool = context && !background
    const inline = nodes.some(n => n.kind === 'hypothesis')
    workspace.classList.toggle('inlineDetails',inline)
    workspace.classList.toggle('routes',!!inPool)
    if (inline && sheet.open) sheet.close()
    geometry = inPool ? poolLayout(nodes,edges,narrow) :
      group === 'core' ? overview(edges,narrow) : graphLayout(nodes,edges,group)
    const {width,height,links,half=73,high=27} = geometry
    map.setAttribute('viewBox', '0 0 ' + width + ' ' + height)
    const defs = svg('defs')
    for (const [name,color] of Object.entries({arrow:'#526f6a',focused:'#00715e',cited:'#553995',missing:'#ba6313',pending:'#c3915e'})) {
      const size = ['focused','missing'].includes(name) ? 13 : 10
      const m = svg('marker',{id:name,viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:size,
        markerHeight:size,orient:'auto-start-reverse',markerUnits:'userSpaceOnUse'})
      m.append(svg('path',{d:'M0 0 L10 5 L0 10 L2.5 5 Z',fill:color}))
      defs.append(m)
    }
    map.replaceChildren(defs)
    if (geometry.divider) {
      const y = geometry.divider
      map.append(svg('line',{x1:15,x2:width-15,y1:y,y2:y,'class':'guideLine'}))
    }
    for (const [x,y,w,text] of geometry.guides || []) {
      map.append(svg('text',{x,y,'class':'caption'},text),
        svg('line',{x1:x + (text === 'NP 完全性' ? 86 : 70),x2:x+w,y1:y-5,y2:y-5,'class':'guideLine'}))
    }
    for (const edge of links) {
      const {source,target,kind,d,both} = edge
      const label = byId.get(source).label + (both ? ' ↔ ' : kind === 'gap' ? ' ⇢ ' : ' → ') +
        byId.get(target).label + ' · ' + (both ? '等价' : edgeTypes[kind])
      const g = svg('g',{'class':'edge '+kind,role:'button',tabindex:0,'aria-label':label,
        'data-from':source,'data-to':target})
      // On the overview, unproved converses run alongside the solid edge.
      if (group === 'core' && links.some(e => e.source === target && e.target === source)) {
        g.setAttribute('transform','translate('+(kind === 'gap' ? 13 : -13)+',0)')
      }
      const wire = svg('path',{'class':'wire',d,'marker-end':'url(#arrow)'})
      if (both) wire.setAttribute('marker-start','url(#arrow)')
      g.append(svg('title',{},label),wire,svg('path',{d,'class':'target'}))
      activate(g,() => inspectArrow(edge))
      map.append(g)
    }
    for (const {id,x,y} of geometry.nodes) {
      const {label,kind,origin} = byId.get(id)
      const tag = id.startsWith('verified:') ? 'Verified result' : kind === 'theorem' ? '定理' : id.startsWith('pool:') ? '研究问题' : '假设'
      const g = svg('g',{'class':kind + (['eq','neq'].includes(id) ? ' goal' : ''),
        transform:'translate('+x+' '+y+')',tabindex:0,role:'button','data-node':id,
        'aria-label':tag+' · '+label, 'aria-pressed':'false','data-origin':sourceKey(origin)})
      g.append(svg('title',{},label+' · Origin · '+sourceNames[sourceKey(origin)][1]))
      g.append(svg('rect',{'class':'halo',x:-half-4,y:-high-4,width:2*half+8,height:2*high+8,rx:15}),
        svg('rect',{'class':'frame',x:-half,y:-high,width:2*half,height:2*high,rx:11}))
      const t = svg('text',{'text-anchor':'middle',dy:'.34em'},label)
      g.append(t)
      map.append(g)
      const textWidth = t.getComputedTextLength()
      if (textWidth>2*half-12)
        t.style.fontSize = parseFloat(getComputedStyle(t).fontSize)*(2*half-12)/textWidth+'px'
      activate(g,() => select(id,true))
    }
    $('showReferences').hidden = !context
    $('showReferences').textContent = background ? '返回路径图' : '背景引用'
    $('showReferences').setAttribute('aria-pressed',background)
    const key = $('arrowKey'), kinds = new Set(edges.map(e => e.kind))
    key.replaceChildren()
    if (!links.length) key.textContent = '本图无直接连线'
    if (kinds.has('implies')) key.append(html('i','','sample proved'),'已证推导')
    if (kinds.has('gap')) key.append(html('i','','sample missing'),'待证明')
    if (kinds.has('reference')) key.append(html('i','','sample dotted'),'背景引用')
    if (kinds.has('uses')) key.append(html('i','','sample dotted'),'证明引用')
    $('hypothesisKey').textContent = context ? (background ? '研究问题' : '假设与研究问题') : '假设'
    $('guide').textContent = inPool ? '点击假设，高亮通往最终结论的路径。点虚线看还缺哪一步，点实线看推导依据。实线只证明推导成立，两种结论仍未解决。' :
      background ? '点线从被引用的定理指向使用它的证明或问题。点击研究问题返回路径图。' :
      group === 'conditions' ? '实线表示逻辑蕴含。点线只表示研究背景，仍缺一个满足全部条件的统一验证器。' :
      nodes.some(n => n.id.startsWith('lean:')) ? '点线从被引用的定理指向使用它的证明。点击节点可查看完整 Lean 声明和源码。' :
      group === 'criteria' ? '点击条件定理，可查看它给出的蕴含关系和每个前提。' :
      '点击假设高亮路径，点击箭头查看依据。双向实线表示等价，虚线表示尚缺的推导。'
    highlight(selectedArrow)
    resize('initial')
  }

  function resize(mode, factor) {
    if (!geometry) return
    const {width,height} = geometry, w = viewport.clientWidth, h = viewport.clientHeight
    const fit = Math.min(w/width,h/height)
    const cx = (viewport.scrollLeft+w/2) / map.clientWidth
    const cy = (viewport.scrollTop+h/2) / map.clientHeight
    const prev = zoom
    zoom = mode === 'initial' ? (data.context && !background ? fit :
      Math.max(fit,Math.min(.82,w/width < .6 ? .82 : w/width))) :
      mode === 'fit' ? fit : Math.min(3, Math.max(fit,zoom*factor))
    map.style.width = Math.max(w,Math.floor(width*zoom))+'px'
    map.style.height = Math.max(h,Math.floor(height*zoom))+'px'
    viewport.scrollLeft = prev && mode === 'zoom' ? cx*map.clientWidth-w/2 : 0
    viewport.scrollTop = prev && mode === 'zoom' ? cy*map.clientHeight-h/2 : 0
    $('minus').disabled = zoom <= fit+.001
    $('plus').disabled = zoom >= 3
  }
  $('plus').onclick = () => resize('zoom',1.24)
  $('minus').onclick = () => resize('zoom',1/1.24)
  $('fit').onclick = () => resize('fit')
  let drag
  viewport.addEventListener('pointerdown', e => {
    if (e.pointerType !== 'mouse' || e.button || e.target.closest('[role=button]')) return
    drag = [e.clientX+viewport.scrollLeft,e.clientY+viewport.scrollTop]
    viewport.setPointerCapture(e.pointerId)
    viewport.classList.add('panning')
  })
  viewport.addEventListener('pointermove',e => {
    if (drag) viewport.scrollTo(drag[0]-e.clientX,drag[1]-e.clientY)
  })
  viewport.addEventListener('lostpointercapture',() => { drag = null; viewport.classList.remove('panning') })
  // A known implication chain always wins over a shorter research proposal.
  // The walk stops at either final claim and never uses citations.
  function pathFrom(id) {
    if (!id || background || goals.has(id)) return []
    const outward = new Map()
    for (const e of data.edges) {
      if (e.kind !== 'implies' && e.kind !== 'gap') continue
      if (!outward.has(e.source)) outward.set(e.source,[])
      outward.get(e.source).push(e)
    }
    for (const gaps of [false,true]) {
      const visited = new Set([id]), queue = [[id,[]]]
      for (const [source,steps] of queue) {
        for (const e of outward.get(source) || []) {
          if ((!gaps && e.kind === 'gap') || visited.has(e.target)) continue
          const next = [...steps,e]
          if (goals.has(e.target)) return next
          visited.add(e.target)
          queue.push([e.target,next])
        }
      }
    }
    return []
  }

  function showRoute(steps) {
    const bar = $('routeBar'), strip = $('pathStrip')
    const citation = steps.some(e => e.kind === 'reference' || e.kind === 'uses')
    bar.hidden = !data.context && (!steps.length || citation)
    strip.replaceChildren()
    if (bar.hidden) return
    if (background) {
      strip.textContent = '背景引用 · 点选研究问题查看完整路径'
      return
    }
    if (!steps.length) {
      strip.textContent = chosen === 'eq' ? 'SAT ∈ P 与 P = NP 等价。本组没有给出 SAT 算法。' :
        '虚线通往待证条件，实线通往 P ≠ NP。分离仍未解决。'
      return
    }
    const label = id => data.nodes.find(n => n.id === id).label
    strip.append(html('b',label(steps[0].source)))
    for (const step of steps) {
      const gap = step.kind === 'gap'
      const arrow = html('button',gap ? '待证' : '已证',gap ? 'missing' : 'proved')
      if (step.both) arrow.prepend(html('i','','reverse'))
      arrow.setAttribute('aria-label',label(step.source)+' → '+label(step.target)+' · '+arrow.textContent)
      arrow.title = step.reason || edgeTypes[step.kind]
      arrow.onclick = () => inspectArrow(geometry.links.find(e => sameEdge(e,step)))
      strip.append(arrow,html('b',label(step.target)))
    }
  }

  function sameEdge(drawn,step) {
    return drawn.kind === step.kind && ((drawn.source === step.source && drawn.target === step.target) ||
      (drawn.both && drawn.source === step.target && drawn.target === step.source))
  }
  function highlight(edge) {
    const steps = edge ? [edge] : pathFrom(chosen)
    showRoute(steps)
    if (data.context && goals.has(chosen)) {
      // Selecting a final claim shows all the approaches to it in this topic.
      for (const key of Object.keys(data.context.questions).concat('sat','tally','hard-sat')) {
        const route = pathFrom(key)
        if (route.at(-1)?.target === chosen) steps.push(...route)
      }
    }
    const pathNodes = new Set(steps.flatMap(e => [e.source,e.target]))
    map.classList.toggle('tracing',!!steps.length)
    for (const el of map.querySelectorAll('[data-node]')) {
      el.setAttribute('aria-pressed',el.dataset.node === chosen)
      el.classList.toggle('lit',pathNodes.has(el.dataset.node))
    }
    for (const [i,g] of map.querySelectorAll('.edge').entries()) {
      const link = geometry.links[i]
      const lit = steps.length ? steps.some(e => sameEdge(link,e)) :
        link.source === chosen || link.target === chosen
      g.classList.toggle('lit',lit)
      const marker = link.kind === 'gap' ? (lit ? 'missing' : 'pending') :
        lit ? (link.kind === 'implies' ? 'focused' : 'cited') : 'arrow'
      const path = g.querySelector('.wire')
      path.setAttribute('marker-end','url(#'+marker+')')
      if (path.hasAttribute('marker-start')) path.setAttribute('marker-start','url(#'+marker+')')
    }
  }

  function revealSelection() {
    const frames = [...map.querySelectorAll('[data-node].lit .frame,[data-node][aria-pressed=true] .frame')]
    if (!frames.length) return
    const bounds = () => {
      const rects = frames.map(n => n.getBoundingClientRect())
      const left = Math.min(...rects.map(r => r.left)), top = Math.min(...rects.map(r => r.top))
      return {left,top, width:Math.max(...rects.map(r => r.right))-left,
        height:Math.max(...rects.map(r => r.bottom))-top}
    }
    const v = viewport.getBoundingClientRect()
    let r = bounds()
    const factor = Math.min((v.width-20)/r.width,(v.height-20)/r.height)
    if (factor < 1) {
      resize('zoom',factor)
      r = bounds()
    }
    if (r.left<v.left || r.left+r.width>v.right || r.top<v.top || r.top+r.height>v.bottom)
      viewport.scrollBy(r.left-v.left+(r.width-v.width)/2,r.top-v.top+(r.height-v.height)/2)
  }

  function showPanel(title,kind,badge,open) {
    $('kind').className = kind
    $('kind').textContent = badge
    if (kind !== 'relation') $('kind').prepend(html('i','','box '+kind))
    $('detail').replaceChildren(html('h2',title))
    if (mobile.matches && open && !workspace.classList.contains('inlineDetails') && !sheet.open) {
      sheet.append($('inspector'))
      sheet.showModal()
    }
    $('inspector').scrollTop = 0
  }
  $('close').onclick = () => sheet.close()
  sheet.addEventListener('close', () => $('dock').append($('inspector')))
  sheet.addEventListener('click', e => { if (e.target === sheet) sheet.close() })
  const edgeTypes = {implies:'逻辑蕴含',gap:'待证明',uses:'证明引用',reference:'背景引用'}
  $('showReferences').onclick = () => {
    background = !background
    chosen = lastQuestion || Object.keys(data.context.questions)[0]
    selectedArrow = null
    draw()
    select(chosen,false,true)
  }
  function returnToQuestion() {
    if (!lastQuestion) return
    const node = data.nodes.find(n => n.id === lastQuestion)
    const back = html('button','‹ 返回问题 · '+node.label,'jump back')
    back.onclick = () => select(node.id,true)
    $('detail').prepend(back)
  }
  function jump(id,label,group,prefix='') {
    const btn = html('button',label,'jump')
    if (prefix) btn.prepend(html('i',prefix))
    btn.onclick = () => navigate(data.nodes.some(n => n.id === id) ? data.group : group,id,true)
    return btn
  }
  function reason(link) {
    $('detail').append(html('p',link.reason,'evidence'))
    if (link.via) {
      const btn = jump(link.via,'依据 · '+link.evidence,link.via_group)
      btn.className = 'via'
      $('detail').append(btn)
    }
  }
  function inspectArrow(edge) {
    ++detailId
    const part = pathFrom(chosen).find(step => sameEdge(edge,step))
    if (part) {
      // Keep the full path and its chosen direction when opening one step.
      edge = {...edge,...part}
    } else {
      chosen = null
      selectedArrow = edge
      highlight(edge)
    }
    const graph = data
    const find = id => graph.nodes.find(n => n.id === id)
    const {source,target,kind,both} = edge
    showPanel(find(source).label + (both ? ' ↔ ' : kind === 'gap' ? ' ⇢ ' : ' → ') + find(target).label,'relation',
      both ? '双向蕴含' : edgeTypes[kind],true)
    if (data.context) returnToQuestion()
    if (kind === 'gap') $('detail').append(html('p','虚线标记尚缺的论证，不能据此推出终点。','scope'))
    const links = graph.edges.filter(e => e.kind === kind && ((e.source === source && e.target === target) ||
      (both && e.source === target && e.target === source)))
    for (const e of links) {
      $('detail').append(html('h3',find(e.source).label+(kind === 'gap' ? ' ⇢ ' : ' → ')+find(e.target).label))
      reason(e)
    }
    $('detail').append(html('h3','查看命题'))
    for (const id of [source,target]) $('detail').append(jump(id,find(id).label,data.group))
  }
  async function select(id,open,keepView=false) {
    const request = ++detailId
    chosen = id
    selectedArrow = null
    if (id.startsWith('pool:')) lastQuestion = id
    if (data.context && !keepView && background !== id.startsWith('lean:')) {
      background = !background
      draw()
    } else highlight()
    if (open || location.hash) history.replaceState(null,'','#'+data.group+'/'+encodeURIComponent(id))
    if (open || data.context) revealSelection()
    try {
      const node = await get({node:id})
      if (request !== detailId) return
      const {label,statement,scope,kind,url,source,links,paths=[]} = node
      const lean = id.startsWith('lean:') || id.startsWith('verified:'), pool = id.startsWith('pool:')
      showPanel(label,kind,id.startsWith('verified:') ? 'Verified Lean result' : lean ? 'Lean 定理' : pool ? '假设池 · 研究问题' :
        kind === 'hypothesis' ? '假设 · 未解决' : '文献定理',open)
      const body = $('detail')
      if (data.context && !pool) returnToQuestion()
      const a = html('a',source+' ↗')
      a.href = url
      a.target = '_blank'
      a.rel = 'noreferrer'
      body.append(entrySource(node),html(lean ? 'pre':'p',statement),html('p',scope,'scope'),a)
      if (node.research) {
        const {criterion,route,purpose,explanation,gap} = node.research
        const box = html('div','','researchGap')
        box.append(html('h3',criterion ? '与 P ≠ NP 的关系' : '与 P vs NP 的关系'),
          html('b',route),html('p',purpose),html('p',explanation),html('h4','还缺什么'),html('p',gap))
        if (criterion) {
          box.append(jump(criterion,'查看充分条件 · 一元语言分离','conditions'),
            html('p','如果 P = NP，这样的语言就不存在。但这条路线失败也不能推出 P = NP。','scope'))
        }
        body.append(box)
      }
      const gap = data.edges.find(e => e.kind === 'gap' && e.source === id)
      if (gap && !background) {
        const end = data.nodes.find(n => n.id === gap.target)
        const button = html('button','待证 · '+label+' ⇢ '+end.label,'jump gapLink')
        button.onclick = () => inspectArrow(gap)
        body.append(button)
      }
      if (node.topics?.length) {
        const more = html('details','','paths')
        more.append(html('summary','假设池中探索一元分离的问题'),
          html('p','这些问题研究构造的局部环节，尚不能推出分离。'))
        for (const t of node.topics) more.append(jump(t.id,t.label+' · '+t.questions+' 题',t.group))
        body.append(more)
      }
      const sections = [
        ['可推出',e => e.kind === 'implies' && e.source === id],
        ['可由以下命题推出',e => e.kind === 'implies' && e.target === id],
        ['该定理支持的推理',e => e.via === id],
        ['证明引用了',e => e.kind === 'uses' && e.target === id],
        ['用于以下证明',e => e.kind === 'uses' && e.source === id],
        ['题目引用的定理',e => e.kind === 'reference' && e.target === id],
        ['引用它的研究问题',e => e.kind === 'reference' && e.source === id],
      ]
      for (const [title,filter] of sections) {
        const subset = links.filter(filter)
        if (!subset.length) continue
        const h = html('h3',title)
        h.append(html('span',subset.length))
        body.append(h)
        for (const e of subset) {
          if (e.via === id) {
            body.append(jump(e.source,e.from_label+' → '+e.to_label,e.from_group),html('p',e.reason,'evidence'))
          } else {
            body.append(e.source === id ? jump(e.target,e.to_label,e.to_group,'→') :
              jump(e.source,e.from_label,e.from_group,'←'))
            reason(e)
          }
        }
      }
      if (paths.length) {
        const more = html('details','','paths')
        more.append(html('summary','间接推论 · '+paths.length))
        for (const steps of paths) {
          const end = steps.at(-1)
          more.append(jump(end.id,[label,...steps.map(n => n.label)].join(' → '),end.group))
        }
        body.append(more)
      }
      if (!links.length) body.append(html('p','尚未收录与这条命题直接相连的关系。','scope'))
    } catch {
      if (request === detailId) showPanel('暂时无法读取这条命题','relation','读取失败',open)
    }
  }

  function controls() {
    const {group,counts,groups,release,questions} = data
    $('totals').textContent = counts.theorem+' 条定理 · '+(counts.hypothesis-questions)+' 条假设 · '+questions+' 道研究问题 · '+
      counts.implies+' 条蕴含 · '+((counts.uses||0)+(counts.reference||0))+' 条引用'
    if (Number.isSafeInteger(data.verified_count) && data.verified_count >= 0) {
      const verified = html('span','','entry-source')
      const zh = html('span',' · 另列已验证本所成果 '+data.verified_count+' 项')
      zh.lang = 'zh-CN'
      const en = html('span',' · Additional verified lab results '+data.verified_count)
      en.lang = 'en'
      verified.append(zh,en)
      $('totals').append(verified)
    }
    warn(release ? '' : '本所 Lean 合集暂时无法核验，已隐藏对应定理与引用。')
    const active = groups.find(g => g.id === group).category
    remembered.set(active,group)
    const categories = $('categories')
    categories.replaceChildren()
    for (const name of new Set(groups.map(g => g.category))) {
      const button = html('button',name)
      button.setAttribute('aria-pressed',name === active)
      button.onclick = () => navigate(remembered.get(name) || groups.find(g => g.category === name).id)
      categories.append(button)
    }
    const options = groups.filter(g => g.category === active)
    $('topic').replaceChildren(...options.map(g => new Option(g.label,g.id)))
    $('topic').value = group
  }
  async function navigate(group,id,open=false) {
    const request = ++loadId
    ++detailId
    if (group !== data?.group) {
      try {
        const next = await get({group})
        if (request !== loadId) return
        data = next
        background = !!data.context && !!id?.startsWith('lean:')
        lastQuestion = chosen = selectedArrow = null
        controls()
        draw()
      } catch {
        if (request !== loadId) return
        if (!data && group !== 'core') return navigate('core')
        warn('图谱暂时无法读取，请刷新重试。')
        return
      }
    }
    const defaultNode = data.nodes.find(n => n.group === group)
    select(data.nodes.some(n => n.id === id) ? id : defaultNode.id,open)
    if (group !== 'core' && !open) history.replaceState(null,'','#'+group+'/'+encodeURIComponent(chosen))
  }
  $('topic').onchange = () => navigate($('topic').value)

  const input = $('search'), matches = $('matches')
  let timer, searchId = 0
  function hideSearch() {
    clearTimeout(timer)
    ++searchId
    matches.hidden = true
  }
  function search() {
    hideSearch()
    const request = searchId, q = input.value.trim()
    if (!q) return
    timer = setTimeout(async () => {
      try {
        // Match the English labels shown on the diagram as well as indexed names.
        const alias = Object.entries(window.dashboardTranslations || {}).find(
          ([original,label]) => original.length <= 40 && label.toLowerCase() === q.toLowerCase())
        const {results} = await get({q})
        if (alias && request === searchId) {
          const translated = await get({q:alias[0]})
          const seen = new Set(results.map(n => n.id))
          results.unshift(...translated.results.filter(n => !seen.has(n.id)))
          results.splice(30)
        }
        if (request !== searchId) return
        matches.replaceChildren()
        for (const n of results) {
          const b = html('button',n.label)
          b.prepend(html('i','','box '+n.kind))
          const metadata = html('span',n.topic)
          metadata.append(entrySource(n,true))
          b.append(metadata)
          b.onclick = () => { hideSearch(); input.value=''; navigate(n.group,n.id,true) }
          matches.append(b)
        }
        if (!results.length) matches.append(html('p','未找到匹配命题'))
        if (results.length === 30) matches.append(html('p','显示前 30 项，可再输入关键词'))
      } catch {
        if (request !== searchId) return
        matches.replaceChildren(html('p','暂时无法搜索，请稍后重试'))
      }
      matches.hidden = false
    },150)
  }
  input.addEventListener('input',search)
  input.addEventListener('focus',search)
  document.addEventListener('pointerdown',e => { if (!e.target.closest('.searchbox')) hideSearch() })
  document.querySelector('.searchbox').addEventListener('keydown',e => {
    if (e.key === 'Escape') { input.focus(); hideSearch() }
    if (matches.hidden) return
    if (e.key === 'Enter' && e.target === input) matches.querySelector('button')?.click()
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      const buttons = [input,...matches.querySelectorAll('button')]
      buttons[(buttons.indexOf(e.target)+(e.key === 'ArrowDown' ? 1 : -1)+buttons.length)%buttons.length].focus()
    }
  })
  let lastWidth
  new ResizeObserver(() => {
    if (!data) return
    if (lastWidth !== viewport.clientWidth) {
      lastWidth = viewport.clientWidth
      draw()
      if (chosen) revealSelection()
    }
  }).observe(viewport)
  mobile.addEventListener('change',() => { if (!mobile.matches && sheet.open) sheet.close() })
  const [group,id] = location.hash.slice(1).split('/')
  navigate(group || 'core', id ? new URLSearchParams('id='+id).get('id') : undefined)
})()
