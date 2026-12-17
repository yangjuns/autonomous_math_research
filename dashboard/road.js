(() => {
  const get = id => document.getElementById(id)
  const tree = get('branch-tree')
  const branchButtons = [...tree.querySelectorAll('button')]
  const branches = Object.fromEntries(branchButtons.map(btn=>[btn.id,JSON.parse(btn.dataset.branch)]))
  function choose(key,focus){
    const {path,question,result,next,stop,missing,note,reading}=branches[key]
    for(const btn of branchButtons){
      btn.setAttribute('aria-pressed',String(btn.id===key))
      btn.setAttribute('aria-controls','branch-detail')
    }
    for(const [id,value] of Object.entries({path,question,result,next,stop,missing})) get('branch-'+id).textContent=value
    get('branch-note').href='/notes/'+note
    get('branch-reading').href='/atlas#'+reading
    if(!focus) return
    const detail=get('branch-detail')
    if(matchMedia('(max-width:800px)').matches) return detail.scrollIntoView({block:'nearest'})
    // On first load, let the browser finish anchoring to the left-hand button.
    function revealQuestion(){
      if(location.hash!=='#'+key) return
      const heading=get('branch-question').getBoundingClientRect()
      if(heading.top<document.querySelector('header').getBoundingClientRect().bottom || heading.bottom>innerHeight)
        detail.scrollIntoView({block:'start'})
    }
    if(document.readyState==='complete') revealQuestion()
    else window.addEventListener('load',()=>requestAnimationFrame(revealQuestion),{once:true})
  }
  for(const btn of branchButtons) btn.onclick=()=>{
    history.replaceState(null,'','#'+btn.id)
    choose(btn.id,true)
  }
  function selectBranch(){
    const key=location.hash.slice(1)
    if(Object.hasOwn(branches,key)) choose(key,true)
  }
  choose(branchButtons[0].id,false)
  selectBranch()
  window.addEventListener('hashchange',selectBranch)
  document.addEventListener('lab-status',({detail:{data}})=>{
    const display=data.proof?.display
    if(display) get('reviewed').textContent='最终证明复核 '+display['proof-progress']+' ↗'
  })
  const clay = ['克雷数学研究所 · 公开问题','https://www.claymath.org/millennium/p-vs-np/']
  const cook = ['Stephen Cook · 问题原文','https://www.claymath.org/wp-content/uploads/2022/06/pvsnp.pdf']
  const steps = [
    {
      key:'start', name:'起点 · P ⊆ NP', link:'基本定义', point:[8,45], mobile:[17,8],
      q:'会解的题，一定也会验证吗？',
      a:'想象要从全校选出 100 名学生，名单里不能出现任何一对不相容的同学。给你一份名单，核对很快。只给你限制条件，怎样判断合格名单是否存在？',
      why:'P 是能高效判断的问题，NP 是答“有”时能用短证据高效验证的问题。能直接算出答案，就无需借助证据。这里的高效指耗时至多按输入长度的某个固定次方增长。',
      refs:[clay,cook]
    },
    {
      key:'sat', name:'SAT 归约', link:'等价问题', point:[27,45], mobile:[50,8],
      q:'能否只攻克一道题，就解决整个问题？',
      a:'能。SAT 问能否给一组开关设置真假，让所有逻辑规则同时满足。Cook–Levin 定理说明，每个 NP 问题都能在多项式时间内翻译成这样的题，并保留答案。',
      why:'这一步让目标变得具体。证明 SAT 有多项式时间算法，就有 P = NP。证明这样的算法不可能存在，就有 P ≠ NP。',
      refs:[cook]
    },
    {
      key:'two',name:'2-SAT 可快解',link:'已解特例',point:[44,12],mobile:[17,39],
      q:'每条规则最多两项时，能否快速求解？',
      a:'能。例如“选甲或选乙”也可以读成“不选甲就得选乙”。把这些推论连成有向图，检查是否有变量与它的否定互相推出，就能在线性时间内判断有没有解。',
      why:'我们可以直接使用这个算法。真正的难点在于，怎样把更长的规则变成两项，又不让需要分别检查的情况太多。',
      refs:[['Aspvall、Plass、Tarjan · 线性时间算法','https://mathweb.ucsd.edu/~sbuss/CourseWeb/Math268_2007WS/2SAT.pdf']]
    },
    {
      key:'lab',name:'化简代价',link:'2-SAT 化简',point:[68,12],mobile:[50,39],
      q:'先问几个问题，再交给 2-SAT 算法，能省多少？',
      a:'我们比较“预先列好问题”和“根据回答再问”。一组例子中，前者要 79 问，后者最多 19 问。这里比较的是把规则缩短到两项的提问数。',
      why:'即使只问 h 次，也可能分出 2ʰ 种情况。下方小实验说明，有些简单题也会迫使这种方法问很多次。还缺能高效处理所有输入的办法。',
      refs:[['本地结果与验证','#results'],['下界推导','/notes/consistency'],['上界推导','/notes/rounding3']]
    },
    {
      key:'three',name:'3-SAT 完备',link:'等价问题',point:[51,45],mobile:[83,8],
      q:'把规则从两项放宽到三项，能表达所有 NP 问题吗？',
      a:'能。即便每条规则最多只有三项，仍然可以把所有 NP 问题翻译过来。这叫 NP 完备。它说明这类题有足够强的表达能力，尚未证明它必须耗费很长时间。',
      why:'通向 P = NP 的一条直接路线，就是找到一种算法，对每一道 3-SAT 题都能正确作答，并证明最坏耗时是多项式。',
      refs:[['本地 3-SAT 实验','#direct-sat'],cook,['马里兰大学 · 从 SAT 到 3-SAT','https://www.cs.umd.edu/class/spring2025/cmsc451-0101/Lects/lect17-np-3sat-is.pdf']]
    },
    {
      key:'limits',name:'证明方法的局限',link:'已知障碍',point:[16,79],mobile:[17,64],
      q:'能否排除一些看似有希望的证明方法？',
      a:'能。给两类算法同样的“万能问答机”，换一个问答机，有时 P 与 NP 相等，有时不等。所以一种对任何问答机都照样成立的论证，单独使用时无法解决原题。这叫相对化障碍。',
      why:'代数化也有局限。另一个“自然证明”障碍依赖强伪随机性假设，只限制一类电路证明。这些结果帮助筛选方法，不能替我们选定答案。',
      refs:[['Baker、Gill、Solovay · 相对化','https://cse.ucdenver.edu/~cscialtman/complexity/Relativizations%20of%20the%20P%3DNP%20Question%20%28Original%29.pdf'],['Razborov、Rudich · 自然证明','https://eccc.weizmann.ac.il/eccc-reports/1994/TR94-010/'],['Aaronson、Wigderson · 代数化','https://www.scottaaronson.com/papers/alg.pdf']]
    },
    {
      key:'acc',name:'受限电路下界',link:'已解特例',point:[43,79],mobile:[31,86],
      q:'能否证明某些计算装置一定不够用？',
      a:'能。把逻辑门接成电路，限制它的层数和能用的门。Williams 证明了某些允许指数时间验证的问题，无法用多项式规模的 ACC 电路解决。',
      why:'这里有两处差距。要把难题定位到 NP 之内，还要去掉对电路种类的限制。只解决其中一处，仍不足以用这条路线推出 P ≠ NP。',
      refs:[['本地电路实验','#direct-circuit'],['Ryan Williams · ACC 电路下界','https://people.csail.mit.edu/rrw/acc-lbs-journal-final.pdf']]
    },
    {
      key:'general',name:'一般电路下界',link:'充分条件 · 未解',point:[69,79],mobile:[66,86],open:true,
      q:'能否找到一个 NP 问题，连一般的小电路也做不到？',
      a:'尚未解决。这里允许每种输入长度各用一张电路，只要求电路大小受某个多项式限制。这些电路能模拟所有多项式时间算法。',
      why:'如果证明某个 NP 问题连这样的电路都无法解决，就能推出 P ≠ NP。这是比直接排除高效算法更强的目标，也可以绕过它寻找别的证明。',
      refs:[['放宽门限制的实验','#direct-circuit'],cook,['伊利诺伊大学芝加哥分校 · 电路复杂度','https://www.cs.uic.edu/~block/courses/cs505-spring2025/lecture-18.html']]
    },
    {
      key:'target',name:'终点 · P = NP？',link:'核心问题 · 未解',point:[90,45],mobile:[83,56],open:true,
      q:'每道能快速验证的问题，都能快速判断吗？',
      a:'目前还不知道。我们已知道该集中研究哪些逻辑题，能高效处理哪些特例，也知道几种证明方法为什么不够。最关键的“对所有题”或“对所有算法”的论证仍然缺失。',
      why:'证明相等，可以给出对所有 SAT 输入都有多项式耗时保证的正确算法。证明不等，可以排除所有这样的算法。任一方向成功就到终点，无需两边都走完。',
      refs:[clay,cook]
    }
  ]
  const illustrations = {
    start:['能高效判断','就能高效验证','反过来也成立吗？'],
    sat:['任意 NP 问题','高效翻译','一道 SAT 题'],
    two:['甲或乙','不选甲就得选乙','沿着箭头检查矛盾'],
    lab:['先提问','每种回答得到一道 2-SAT','分支可能太多'],
    three:['如果 3-SAT 能快解','所有 NP 问题都能快解','P = NP'],
    limits:['给两边同一个外援','换外援会改变结论','方法有局限'],
    acc:['电路的种类受限','已找到它解决不了的题','难题未必在 NP 内'],
    general:['若某个 NP 问题没有小电路','它就没有高效算法','P ≠ NP'],
    target:['SAT 有高效算法 ⇔ P = NP','SAT 没有高效算法 ⇔ P ≠ NP']
  }
  const selected = steps.filter(s=>s.key!=='lab')
  const known = selected.filter(s=>!s.open).length
  get('knowledge').textContent = known+' / '+selected.length
  get('fraction').textContent = '入门问题已有答案'
  get('mathMetric').querySelector('summary').textContent = '这 '+selected.length+' 个问题，哪些已经有答案？'
  const svg = get('tracks')
  const chart = get('chart')
  const narrow = matchMedia('(max-width:650px)')
  const reduced = matchMedia('(prefers-reduced-motion: reduce)')
  let index = 0, playing = false, start = 0, frame, paused = 0, motion
  function shape(tag,attrs) {
    const node = document.createElementNS('http://www.w3.org/2000/svg',tag)
    for(const [k,v] of Object.entries(attrs)) node.setAttribute(k,v)
    svg.append(node)
    return node
  }
  const buttons = steps.map((s,i)=>{
    const local = s.key==='lab'
    const button = document.createElement('button')
    button.className = 'station '+(local?'local':s.open?'unknown':'')
    const marker = document.createElement('b')
    marker.textContent = local?'◇':s.open?'?':'✓'
    const title = document.createElement('span')
    const investigated = ['three','acc'].includes(s.key)
    button.classList.toggle('investigation',investigated)
    title.textContent = (investigated?'◇ ':'')+s.name
    button.append(marker,title)
    button.setAttribute('aria-label',s.name+'，'+s.link)
    button.onclick = ()=>jump(i)
    chart.append(button)
    if(!local){
      const item = document.createElement('button')
      item.textContent = (s.open?'？ 未解　':'✓ 已答　') + s.q
      item.onclick = ()=>{jump(i); get('journey').scrollIntoView({block:'start'})}
      get('checklist').append(item)
    }
    return button
  })
  const lines = [
    [0,1,'','M8 45H27','M17 8H50'],
    [1,2,'','M27 45C34 45 32 12 44 12','M50 8C35 8 36 39 17 39'],
    [2,3,'branch','M44 12H68','M17 39H50'],
    [1,4,'','M27 45H51','M50 8H83'],
    [4,8,'gap','M51 45H90','M83 8V56'],
    [0,5,'side','M8 45C8 67 6 79 16 79','M17 8C-2 8 -2 64 17 64'],
    [5,6,'side','M16 79H43','M17 64C17 76 19 86 31 86'],
    [6,7,'gap','M43 79H69','M31 86H66'],
    [7,8,'gap','M69 79C83 79 83 45 90 45','M66 86C91 86 96 56 83 56']
  ]
  function draw(){
    svg.replaceChildren()
    const w=chart.clientWidth,h=chart.clientHeight
    if(!w || !h) return
    buttons.forEach((b,i)=>{
      const [x,y]=narrow.matches?steps[i].mobile:steps[i].point
      b.style.left=x+'%'
      b.style.top=y+'%'
    })
    lines.forEach(([from,to,cls,desktop,phone])=>{
      let n=0
      const d=(narrow.matches?phone:desktop).replace(/[MCHV]|-?\d+/g,token=>{
        if(/[MCHV]/.test(token)){n=token==='V'?1:0;return token}
        return String((n++%2?h:w)*Number(token)/100)
      })
      shape('path',{d,class:cls,'data-from':from,'data-to':to})
    })
    if(!narrow.matches){
      for(const [x,y,text] of [[70,40,'找到或排除高效算法'],[56,74,'去掉限制？'],[86,76,'足以推出不等']]){
        const label=shape('text',{x:x+'%',y:y+'%','text-anchor':'middle'})
        label.textContent=text
      }
    }
    mark(-1)
  }
  function mark(previous){
    for(const [i,b] of buttons.entries()) b.setAttribute('aria-current',i===index?'step':'false')
    if (motion) motion.cancel()
    svg.querySelector('.signal')?.remove()
    for (const path of svg.querySelectorAll('path')){
      const a=Number(path.dataset.from),b=Number(path.dataset.to)
      path.classList.toggle('emphasis',b===index)
      if(b!==index || previous===-1 || reduced.matches) continue
      if (index===8 && a!==previous) continue
      const dot = shape('circle',{r:5,class:'signal',cx:0,cy:0})
      dot.style.offsetPath='path("'+path.getAttribute('d')+'")'
      motion=dot.animate([{offsetDistance:'0%',opacity:0},{offset:.15,opacity:1},{offset:.9,opacity:1},{offsetDistance:'100%',opacity:0}],{duration:1300,fill:'forwards'})
    }
  }
  let currentBounds=''
  function updateLocal(){
    if(steps[index].key==='lab'){
      get('answer').textContent=steps[index].a+currentBounds
    }
  }
  document.addEventListener('lab-update', event=>{
    const next=event.detail ? ' 每条规则最多五项时，最新书面推导把最坏比值限定在 '+event.detail.join(' 到 ')+' 之间。' : ''
    if(next!==currentBounds){currentBounds=next;updateLocal()}
  })
  function show(i){
    const old=index
    index=i
    paused=0
    get('elapsed').style.width='0%'
    const s=steps[i]
    get('position').textContent=(i+1)+' / '+steps.length
    get('relation').textContent=s.link
    get('question').textContent=s.q
    get('answer').textContent=s.a
    get('sequence').replaceChildren()
    illustrations[s.key].forEach((text,j)=>{
      const cell=document.createElement('span')
      cell.textContent=text
      cell.style.animationDelay=(j*480)+'ms'
      get('sequence').append(cell)
    })
    get('sequence').classList.toggle('either',s.key==='target')
    get('gap').textContent=s.why
    updateLocal()
    get('sources').replaceChildren()
    for(const [title,href] of s.refs){
      const a=document.createElement('a')
      a.href=href
      if(!href.startsWith('#')){a.target='_blank';a.rel='noreferrer'}
      a.textContent=title+' ↗'
      get('sources').append(a)
    }
    get('prev').disabled=i===0
    get('next').disabled=i===steps.length-1
    mark(old)
    syncPlay()
  }
  function syncPlay(){
    get('play').textContent=playing?'Ⅱ 暂停':index===steps.length-1 && !paused?'↻ 重新播放':paused?'▶ 继续播放':'▶ 播放讲解'
    get('play').setAttribute('aria-pressed',String(playing))
  }
  function stop(){
    playing=false
    cancelAnimationFrame(frame)
    syncPlay()
  }
  function jump(i){stop(); show(i)}
  function tick(now){
    if(!playing) return
    paused=Math.max(0,(now-start)/Number(get('speed').value))
    get('elapsed').style.width=Math.min(100,paused*100)+'%'
    if(paused>=1){
      if(index===steps.length-1){paused=0; stop();return}
      show(index+1)
      start=now
    }
    frame=requestAnimationFrame(tick)
  }
  function play(){
    if(playing){stop();return}
    if(index===steps.length-1 && !paused) show(0)
    if(get('journey').getBoundingClientRect().top>55) get('journey').scrollIntoView({block:'start'})
    playing=true
    start=performance.now()-paused*Number(get('speed').value)
    syncPlay()
    frame=requestAnimationFrame(tick)
  }
  get('prev').onclick=()=>jump(index-1)
  get('next').onclick=()=>jump(index+1)
  get('play').onclick=play
  get('locate').onclick=()=>{stop();get('directions').scrollIntoView({block:'start'})}
  get('speed').onchange=()=>{start=performance.now()-paused*Number(get('speed').value)}
  get('how').onclick=()=>{
    stop()
    get('mathMetric').open=true
    get('mathMetric').scrollIntoView({block:'center'})
  }
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()})
  const slider=get('clauses')
  function demo(){
    const n=Number(slider.value)
    get('howMany').textContent=n
    get('blocks').replaceChildren()
    for(let i=0;i<n;i++){
      const block=document.createElement('span')
      block.style.animationDelay=i*45+'ms'
      block.textContent='● • •'
      get('blocks').append(block)
    }
    get('cost').textContent='最少问 '+n+' 次。若展开全部回答，就有 '+(2**n).toLocaleString('zh-CN')+' 条路径。'
  }
  slider.oninput=demo
  demo()
  new ResizeObserver(draw).observe(chart)
  draw()
  show(0)
  function visit(){
    if(location.hash==='#cloud-report') get('cloud-report').open=true
    if(location.hash==='#tour'){
      jump(0)
      get('journey').scrollIntoView({block:'start'})
      play()
    } else if(location.hash==='#lab'){
      stop()
      get('directions').scrollIntoView({block:'start'})
    } else stop()
  }
  window.addEventListener('hashchange',visit)
  visit()
})()
