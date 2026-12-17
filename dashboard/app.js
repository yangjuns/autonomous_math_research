const $ = id => document.getElementById(id)
const labels = {pilot:'试跑',initial:'初轮对照',extended:'扩大对照',ablation:'更换规划者',long:'长轮次测试',early:'早期测试'}
const modes = {team:'多角色',solo:'单角色',author:'作者规划'}
const findings = [
 ['19 问和 79 问，可以解决同一道简化任务','反例已核验','一条规则最多涉及 5 个变量。我们构造了一个有 312 个变量、1,144 条规则的例子。边听边问，最坏需要 19 问。提前列好问题，至少要 79 问。因为 79 大于 19 的四倍，“最多差四倍”的猜想被推翻了。关键引理已通过 Lean，完整推导仍是书面证明。'],
 ['怎么知道差距可以超过 5 倍？','范围已缩小','我们把提前选定的问题数记作 b，把边听边问的最坏次数记作 h，两种方式都采用最省的策略。更大的例子中，h 至多 245，b 至少 1,235。后续构造使用 37 层正方形和 22 份共享事件，把下界提高到 537/103。用一组共同的回答处理部分变量，再估计重复查询，上界从约 9.99985 降到 199/20，即 9.95。准确值还不知道，下界用到了有限枚举，上下界都还缺完整的机器证明。'],
 ['只许问 4 到 7 次时，最坏要提前列多少个问题？','精确结果','每条规则最多涉及 5 个变量时，如果边听边问最多用 4 次，提前列清单最多需要 11 次。如果用 5 次，最多需要 15 次。两种最坏情况都有例子能达到。如果可以问 6 次或 7 次，分别最多要列 19 个或 23 个问题。这四个上限都有例子能达到。后两项使用了有限枚举，还需要完整的形式化验证。'],
 ['规则更短时，两种方法的差距也更小','基础结论','每条规则最多涉及 3 个变量时，两种方法一样好。放宽到 4 个时，边听边问用 2、3、4 次，提前列清单最多分别要 3、5、7 次。一般地，只要 h 至少为 1，最大值就是 2h − 1。上界来自合并全答“是”和全答“否”的两条路线。一般证明为书面推导，具体例子有程序复核。'],
 ['为什么有些例子始终突破不了 4 倍？','特定情形','如果每条五项规则中至少有三个变量只出现一次，固定成本等于规则数加上其余不同变量的数量，且至多是自适应成本的四倍。早期两组构造的固定成本分别为 4h − 6 和 4h − 5，都只能接近四倍。新反例允许更多变量在不同规则里重复出现。此处为书面推导。'],
 ['可以把下一步改成一道覆盖问题','等价改写','把每种回答组合画成一个点，把会问到同一个变量的点圈在一起。现在可以研究怎样选最少的圈，碰到每一种能联合盖住指定区域的圈组。研究笔记给出了双向转换，因此可以直接在这些图形上寻找更大的差距。该转换尚未完整形式化。'],
 ['怎样判断一张提问清单够不够？','基础结论','每条规则最多只能剩两个未知变量。所以从每条规则中任取三个变量，清单里必须至少有其中一个。否则，可以让清单中涉及这条规则的条件全为假，留下至少三个未知变量。反过来，只要每组三个都问到一个，就足够了。'],
 ['有些题只需要看两种极端回答','特殊情形','当每一条规则里的变量全是正向或全是反向时，只考虑一路全答“是”和一路全答“否”。每条规则都会在其中一路上被迫简化，合并两路问过的问题就够了。因此预先列好的清单最多是边听边问的两倍。'],
 ['有一条解决 P = NP 的思路走不通','局部限制','当前任务只要求把每条逻辑规则简化到最多剩两个变量。如果有很多互不相干的三项规则，每条至少要问一次。所以这种简化方法无法保证所有题都只问对数次。其他算法仍有可能成功，这个结果不能证明 P ≠ NP。']
]
function el(tag, text, cls) {
  const node = document.createElement(tag)
  if (text !== undefined) node.textContent = text
  if (cls) node.className = cls
  return node
}
function entry(parent, title, badge, body) {
  const details = el('details'), summary = el('summary')
  summary.append(el('span', title), el('small', badge))
  details.append(summary, el('p', body))
  parent.append(details)
  return details
}
findings.forEach(f => entry($('findings'), ...f))
$('expand').onclick = () => {
  const items = [...$('findings').children], open = items.some(item => !item.open)
  items.forEach(item => item.open = open)
}
$('findings').addEventListener('toggle', () => {
  $('expand').textContent = [...$('findings').children].every(item => item.open) ? '全部收起' : '全部展开'
},true)
const cash = v => '$'+(v/1e9).toFixed(4)
const clock = t => new Date(t*1000).toLocaleString('zh-CN',{hour12:false})
function line(parent,left,right){
  const r = el('div',undefined,'row line')
  r.append(el('span',left),el('b',right))
  parent.append(r)
}
$('formula-toggle').onclick = () => {
  const hidden = !$('formula').hidden
  $('formula').hidden = hidden
  $('formula-toggle').setAttribute('aria-expanded', String(!hidden))
  $('formula-toggle').textContent = hidden ? '怎么算的？' : '收起说明'
}
function showMetrics(data){
  const m = data.metrics
  if(!m) return
  const number = x => x == null ? '—' : x.toFixed(1)
  const dollars = x => '$'+x.toFixed(2)
  $('run-period').textContent = (data.state==='complete' ? '已结束' : '统计中') +
    (m.hours ? ' · '+number(m.hours)+' 小时' : '')
  $('goals-met').textContent = m.percent == null ? '—' : number(m.percent)+'%'
  $('goal-count').textContent = m.met+' / '+m.total+' 道题达标'
  $('daily-rate').textContent = number(m.daily_points)
  $('recent-rate').textContent = m.recent_points == null ? '' : '近 24 小时新增 '+number(m.recent_points)+' 个百分点'
  $('unit-cost').textContent = m.usd_per_point == null ? '—' : dollars(m.usd_per_point)
  $('unit-note').textContent = '已知费用合计 '+dollars(data.spent/1e9)
  $('rate-explanation').textContent = m.daily_points == null ? '暂无可用的时间记录。' :
    '日均速度按达标率除以本轮耗时计算，包含暂停时间，平均每小时推进 '+(m.daily_points/24).toFixed(2)+' 个百分点。近 24 小时只统计首次达标的题目，随时间滚动更新。'
  $('cost-explanation').textContent = '每个百分点的费用按本轮已知模型费用除以已达标的百分点数计算，含试跑、验证与失败请求的已知费用。另有 '+dollars(data.held/1e9)+' 预留款未计入。其他研究项目的费用单独核算。'
}
function progress(data){
  showMetrics(data)
  const [pilot,...stages] = data.stages
  const sum = key => stages.reduce((acc,s) => acc+s[key],0)
  const pct = +(100*sum('done')/sum('total')).toFixed(1)+'%'
  $('percent').textContent = pct
  $('count').textContent = sum('done')+' / '+sum('total')+' 已评分'
  $('filled').style.width = pct
  $('state').textContent = {halt:'已暂停',stop:'已叫停',deadline:'已截止',started:'有未结任务',idle:'等待中',complete:'已结束'}[data.state]
  $('state').className = ['started','complete'].includes(data.state) ? 'active' : ''
  const payment = data.state==='halt' ? data.rows.filter(r=>r.http===402).length : 0
  const decimal = f => {
    const [a,b=1] = f.split('/').map(Number)
    return +((a/b).toFixed(5))
  }
  $('bounds').textContent = data.bounds ? '每条规则最多涉及 5 个变量时，最坏差距约在 '+data.bounds.map(decimal).join(' 到 ')+' 倍之间。新上下界为书面推导，尚未完成整体验证。' : '最新范围请查看下方证明原文。'
  document.dispatchEvent(new CustomEvent('lab-update',{detail:data.bounds}))
  $('activity').replaceChildren()
  for (const [label,t] of [['寻找更大反例', data.activity.lower],['缩小上限',data.activity.upper],['五项规则笔记',data.notes.width],['小规模笔记',data.notes.depth7]]){
    if(t) line($('activity'),label,clock(t).slice(5))
  }
  const msg = {
    halt:payment ? '累计 '+payment+' 次请求出现付款问题（HTTP 402）。相关请求已暂停。':'检测到暂停标记，已停止派发新任务。',
    stop:'已收到停止请求。',deadline:'本轮已到派发截止时间。',
    started:sum('open')+' 项已开始但尚未完成评分。'
  }[data.state]
  $('reason').hidden = !msg
  $('reason').textContent = msg || ''
  $('stages').replaceChildren()
  $('pairs').replaceChildren(el('p','依次为多角色组的胜、平、负。只统计双方均有评分的题目。更换规划者阶段的对手是作者规划组。'))
  for(const s of stages){
    const r = el('div',undefined,'row stage')
    const bar = el('div',undefined,'bar')
    const fill = el('div')
    fill.style.width = (100*s.done/s.total)+'%'
    bar.append(fill)
    r.append(el('span',labels[s.name]),bar,el('b',s.done+' / '+s.total))
    $('stages').append(r)
    line($('pairs'), labels[s.name], s.scores.join(' / '))
  }
  line($('pairs'),'试跑已评分',pilot.done+' / '+pilot.total)
  $('money').replaceChildren()
  line($('money'),'已知费用',cash(data.spent))
  line($('money'),'未结算预留款',cash(data.held))
  line($('money'),'调用记录',data.calls.toLocaleString())
  $('updated').textContent = data.rows.length ? '最近实验记录 '+clock(data.rows[0].time) : ''
}
let rows = [], matched = [], limit = 8
$('stage').add(new Option('全部阶段','all'))
for (const [key,name] of Object.entries(labels)) $('stage').add(new Option(name,key))
function archive(){
  const query = $('search').value.trim().toLowerCase()
  const kind = $('kind').value, stage = $('stage').value
  matched = rows.filter(r => (kind==='all'||r.kind===kind)
    && (stage==='all'||r.stage===stage)
    && (!query || JSON.stringify(r).toLowerCase().includes(query)))
  $('size').textContent = matched.length+' 条'
  const open = new Set([...$('records').querySelectorAll('details[open]')].map(d=>d.title))
  $('records').replaceChildren()
  if (!matched.length) $('records').append(el('p','没有符合条件的记录。'))
  appendRecords(0, open)
}
function appendRecords(offset, open){
  for (const r of matched.slice(offset,limit)){
    const badge = r.lean?'机器证明':r.witness?'反例或下界':r.http?'HTTP '+r.http:r.level===0?'无核验进展':'尚未评分'
    const title = r.title || labels[r.stage]+' · 第 '+r.pair+' 组 · '+modes[r.mode]
    const body = r.time ? clock(r.time)+'  ·  '+r.calls+' 次调用  ·  '+cash(r.cost)+(r.held?'  ·  预留 '+cash(r.held):'') : '早期校准题'
    const item = entry($('records'),title,badge,body)
    item.title = title
    if (open?.has(title)) item.open = true
    if (r.lean) item.append(el('pre',r.lean+'\n\n'+r.term))
    if (r.witness) item.append(el('pre','已核验的比值下界 ≥ '+r.score+'\n每行是一条规则，负号表示取反。\n'+r.witness.map(c=>c.join('  ')).join('\n')))
  }
  $('more').hidden = matched.length<=limit
}
for (const id of ['kind','stage','search']) $(id).oninput=()=>{limit=8;archive()}
$('more').onclick=()=>{
  const offset = limit
  limit += 25
  appendRecords(offset)
}
let last = ''
document.addEventListener('lab-status', ({detail:{data}}) => {
  progress(data)
  const sig = JSON.stringify([data.rows,data.earlier])
  if (last!==sig){
    rows = [...data.rows,...data.earlier.map(r=>({...r,stage:'early'}))]
    let proofs = 0, witnesses = 0
    for (const r of rows) {
      r.kind = r.lean?'lean':r.witness?'sat':'other'
      if (r.lean) proofs++
      if (r.witness) witnesses++
    }
    $('totals').textContent = '共 '+proofs+' 份机器核验的证明、'+witnesses+' 条已核验的例子。'
    archive()
    last=sig
  }
})
