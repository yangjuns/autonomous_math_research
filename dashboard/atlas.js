(() => {
  const by = id => document.getElementById(id)
  const paths = [
    ['结构与后门','near','先问哪些变量能让题变简单？','我们把每条子句缩短到两项。读论文时要核对是否允许传播、分量拆分，以及代价指叶子数还是最长路径。'],
    ['命中集与覆盖','cover','怎样一次排除成千上万个候选？','每组三个变量必须至少选中一个。向日葵结构能找出必选项，覆盖数组可以同时检查多种回答。'],
    ['张量与算术几何','tensor','多维数据能压缩到什么程度？','把张量想成有多个下标的表。OpenAI 研究共享下标的代价。与当前实验有联系的是向日葵结构，通用算术比较定理还不能直接套用。'],
    ['求解算法','算法','有没有更快的通用 SAT 算法？','固定宽度 SAT 的次指数计数是近期重点。次指数与多项式之间仍有差距。'],
    ['查询与通信','queries','得到答案必须问几次？','确定性、随机性、通信量与证书大小是不同成本，转换需要证明。'],
    ['计数与精细复杂性','count','更快的计数怎样改变旧下界？','检查硬度假设、输入规模和隐藏常数。先定位可以单独复用的小步骤。'],
    ['问题与归约','归约','能否把许多难题转成一道？','多项式归约能把 NP 中的问题转成 SAT。仍需在所有输入上证明时间保证。'],
    ['电路与下界','电路','怎样证明一类计算做不到？','针对受限或算术电路的下界不能直接套到一般布尔电路。'],
    ['证明与验证','证明','短证明一定存在吗？','研究归结、证明长度和交互验证。一种证明系统的局限不能直接推广到所有系统。'],
    ['约束与近似','csp','能否找到足够好的近似答案？','先核对解的质量要求，近似最优与精确判定不同。'],
    ['随机性与去随机化','random','随机选择能否换成固定测试？','寻找少量可验证的测试，注意代数恒等测试与命中三元组的模型差异。'],
    ['学习与元复杂性','learning','能否判断一个问题有多难？','把学习、压缩与最小电路问题放在一起看，核对输入是真值表还是公式。'],
    ['量子复杂性','quantum','量子计算改变了哪些限制？','量子查询和浅层电路的下界有各自的计算模型。'],
    ['密码与平均难度','密码','难题在常见输入上也难吗？','最坏情形的困难不能直接推出平均情形的困难。'],
    ['方法的局限','局限','哪些证明思路会遇到障碍？','障碍排除的是满足特定条件的论证方式，不决定 P 与 NP 的关系。']
  ]
  const fmt = n => n.toLocaleString('zh-CN')
  function el(tag, text) {
    const node = document.createElement(tag)
    node.textContent = text
    return node
  }
  let entries = [], active, matches = [], limit
  const search = by('lookup'), category = by('category'), period = by('period')
  function appendPage() {
    for (const r of matches.slice(limit,limit+(limit === 0 ? 8 : 30))) {
      const d = el('details',''), head = el('summary','')
      head.append(el('time',r.year),el('span',r.name),el('small',r.status))
      const link = el('a',r.authors+' · 查看出处 ↗')
      link.href = r.url
      link.target = '_blank'
      link.rel = 'noreferrer'
      d.append(head)
      if (r.known) d.append(el('p',r.known),el('p',r.limit))
      else d.append(el('p','arXiv '+r.id+' · '+r.date+' 首次提交 · 仅收录题录，尚未核对结论'))
      if (r.original) d.append(el('p',r.original))
      d.append(link)
      d.open = r===matches[0]
      by('papers').append(d)
    }
    limit += limit === 0 ? 8 : 30
    by('morePapers').hidden = limit>=matches.length
  }
  function render() {
    const terms = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean)
    const type = category.value, year = period.value
    Array.from(by('routes').children).forEach((node,i)=>node.setAttribute('aria-pressed',String(paths[i]===active)))
    const github = location.hash === '#github'
    by('lane').textContent = github ? 'GitHub 论文与证明' : active ? active[0] : '全部研究方向'
    by('laneText').textContent = github ? '按原仓库列出论文、形式化声明和审查工具。展开查看作者的结论、适用范围和核验情况。收录不代表已通过本所复核。'
      : active ? active[3] : '优先展示有中文解读的资料，同类按年份从新到旧排列。可切到 arXiv 题录查找未读论文。'
    matches = entries.filter(r=>(!github||r.url.startsWith('https://github.com/')) &&
      (!active||r.groups.includes(active[0])) &&
      (!type || (type==='notes' ? r.known : r.status===type)) &&
      (!year || r.year===year) && terms.every(t=>r.index.includes(t)))
    const count = matches.reduce((n,r)=>n+Number(!!r.known),0)
    by('found').textContent = fmt(matches.length)+' 条匹配 · '+count+' 条解读'
    by('papers').replaceChildren()
    if (!matches.length) by('papers').append(el('p','没有匹配项。试试英文关键词，或点“查看全部”清除筛选。'))
    limit=0
    appendPage()
  }
  function visit(scroll) {
    const hash = location.hash.slice(1)
    active = paths.find(p=>encodeURIComponent(p[1])===hash)
    search.value = hash==='openai'?'OpenAI':''
    category.value = hash==='new'?'notes':hash==='index'?'题录':''
    period.value = hash==='new'?'2026':''
    render()
    if (scroll && hash!=='transfer') by('browse').scrollIntoView({block:'start'})
  }
  function go(key) {
    history.replaceState(null,'',key?'#'+encodeURIComponent(key):'/atlas')
    visit(true)
  }
  async function load(){
    const read = async path=>{
      const response=await fetch(path)
      if(!response.ok) throw Error(path)
      return response.json()
    }
    const [notes,archive] = await Promise.all([read('/api/literature'),read('/arxiv.json').catch(()=>null)])
    const raw = new Map((archive?.items||[]).map(r=>[r[0],r]))
    const annotated = notes.length
    const counts = new Map()
    for(const r of notes){
      const id = r.url.split('arxiv.org/abs/')[1]?.replace(/v\d+$/,'')
      const original = raw.get(id)
      r.groups = [...new Set([r.group,...(original?.[4]||[])])]
      if (r.known) {
        for (const group of r.groups) counts.set(group, (counts.get(group) || 0) + 1)
      }
      if(original) {
        r.original = original[2]
        r.creators = original[3]
        raw.delete(id)
      }
    }
    notes.sort((a,b)=>(parseInt(b.year)||0)-(parseInt(a.year)||0))
    for(const status of new Set(notes.map(r=>r.status))) category.add(new Option(status,status))
    entries = notes
    for(const [id,date,name,authors,groups] of raw.values()) {
      entries.push({id,date,year:date.slice(0,4),name,authors,groups,status:'题录',url:'https://arxiv.org/abs/'+id})
    }
    // Index translated labels alongside the originals without changing filter values.
    for (const r of entries) {
      const values = Object.values(r)
      const aliases = [...r.groups,r.name,r.authors,r.status,r.known,r.limit]
        .map(v => window.dashboardTranslations?.[v]).filter(Boolean)
      r.index = [...values,...aliases].join(' ').toLowerCase()
    }
    by('scope').textContent = paths.length+' 个方向 · '+annotated+' 条中文解读'
    by('indexCount').textContent = archive ? fmt(archive.items.length)+' 条 arXiv 题录' : '扩展题录暂不可用'
    by('indexNote').textContent = archive ? archive.date+' 更新。按 arXiv 编号合并版本。'+(archive.items.length-raw.size)+' 条与解读共用编号，不重复展示。'+fmt(archive.items.filter(r=>r[4].length).length)+' 条按英文标题自动匹配方向，可多选归类。其余可在全部方向中检索题名和作者。' : '目前只显示中文解读。'
    for(const path of paths){
      const n = counts.get(path[0]) || 0
      const button=el('button','')
      button.append(el('strong',path[0]),el('b',n+' 篇 ›'),el('span',path[2]))
      button.onclick=()=>go(path[1])
      by('routes').append(button)
    }
    for(const year of [...new Set(entries.map(r=>r.year))].sort().reverse()) period.add(new Option(year,year))
    for(const node of [search,period,category]) node.oninput=render
    by('allWork').onclick=()=>go('')
    by('morePapers').onclick=appendPage
    for(const button of document.querySelectorAll('[data-view]')) button.onclick=()=>go(button.dataset.view)
    window.addEventListener('hashchange',()=>visit(true))
    visit(!!location.hash)
  }
  load().catch(()=>{by('scope').textContent='文献读取失败，请刷新重试。'})
})()
