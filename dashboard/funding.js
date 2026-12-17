(() => {
  const by = id => document.getElementById(id)
  const money = n => '$' + (n/1e9).toFixed(2)
  const precise = n => '$' + (n/1e9).toFixed(4)
  let token, request, cloud
  const decided = new Set()
  function pending(plan){
    return plan?.state==='pending' && !decided.has(plan.key) ? plan : null
  }
  function updateBudget(){
    const count=Number(!by('proposal').hidden)+Number(!by('cloud-proposal').hidden)
    by('budget').hidden=!count
    fill('approval-count',count ? count+' 项费用申请待审批，通过即启动。' : '')
  }
  function fill(id,text){by(id).textContent=text}
  function item(tag,text){const e=document.createElement(tag); e.textContent=text; return e}
  function showCosts(f){
    const c=f.institute
    fill('instituteTotal',c ? money(c.total) : '—')
    fill('vmCost',c ? money(c.vm) : '—')
    fill('backupCost',c?.backup==null ? '待核对' : money(c.backup))
    fill('usageNote',c?.note || (c ? '' : '全所用量暂不可用。'))
    fill('instituteExposure',c ? money(c.total+f.held) : '—')
    const backup=c?.backup==null ? '备份待核对，未计入' : '云备份 '+precise(c.backup)
    fill('instituteBreakdown',c
      ? 'API 登记 '+precise(f.spent)+'，云机已用 '+precise(c.vm)+'，'+backup+'。合计约 '+money(c.total)+'。'
      : '全所用量暂不可用。')
    const items=c?.backup_items
    fill('backupBreakdown',c?.backup==null ? '用量待核对，未计入总额。' :
      (items ? '读写与列表请求 '+precise(items.operations)+'，出站流量 '+precise(items.transfer)+
       '，跨区复制 '+precise(items.replication)+'，存储 '+precise(items.storage)+'。' : '')+
       '合计约 '+money(c.backup)+'。'+(c.note||''))
  }
  function showCloud(plan){
    if(cloud?.key===plan?.key)return
    cloud=plan
    fill('cloud-receipt','')
    by('cloud-proposal').hidden=!plan
    if(!plan)return
    by('cloud-proposal').querySelector('details').open=false
    const agents=plan.agents===true
    fill('cloud-title',agents?'云端 Agent 运行费用':'云计算费用')
    fill('cloud-scope',agents
      ? '向 Google Cloud 发送本次程序和题面。云主机使用 Ubuntu 24.04 和 10 GB 标准盘，临时外部 IPv4 仅用于下载公开的 llama.cpp、Qwen3-4B 和运行库，校验通过后才运行。无服务账号，不上传凭证，不对外开放推理端口。'
      : '仅向 Google Cloud 发送本次搜索程序，使用 Debian 12 和 10 GB 标准磁盘，无外部 IP 或服务账号。')
    fill('cloud-cost','约 $'+plan.estimate_usd.toFixed(2))
    by('cloud-limit').hidden=plan.budget_usd==null
    fill('cloud-cap',plan.budget_usd==null?'':'$'+plan.budget_usd.toFixed(2))
    fill('cloud-pricing',plan.budget_usd==null?'':(agents
      ? '美中区 N2 定制机型每小时约 '+(plan.reviewers?'$0.53':'$1.14')+'，含启动盘和临时 IPv4 地址。'
      : '美中区 N2 定制机型每小时约 $1.13，含启动盘。')+'仅允许创建一次，不续租。申请上限用于审批，无法硬性封顶。')
    fill('cloud-time',plan.minutes+' 分钟')
    fill('cloud-summary',plan.summary||(agents?'在云主机上运行研究 Agent。':'一台 16 vCPU 主机，最多检查 2,048 张图，找到候选即停。'))
    fill('cloud-config',plan.project+' · '+plan.zone+' · '+plan.machine+' · 有效期至 '+new Date(plan.expires*1000).toLocaleString('zh-CN'))
    by('cloud-source').href='/api/cloud-source/'+plan.key
  }
  function render(data,csrf){
    if (!data.finances) return
    const f=data.finances
    token=csrf
    showCloud(pending(data.cloud))
    showRequest(pending(data.request))
    updateBudget()
    showCosts(f)
    fill('spentAll',money(f.spent))
    fill('heldAll', money(f.held))
    const latest=f.latest_approved
    fill('approvedCap',latest ? money(latest.cap) : '暂无')
    fill('batchSpent',latest?.spent==null ? '—' : money(latest.spent))
    const batches = f.batches || []
    const sources = ['自动审批','用户网页审批'].map(origin=>{
      const rows=batches.filter(b=>b.origin===origin)
      const spent=rows.reduce((total,b)=>total+(b.spent||0),0)
      const vm=rows.reduce((total,b)=>total+(b.accrued||0),0)
      const held=rows.reduce((total,b)=>total+(b.held||0),0)
      return {origin,spent,vm,held,count:rows.length}
    })
    fill('approvedHistory',f.approvals ? '共批准 '+f.approvals+' 批 API 任务，上限合计 '+money(f.approved_cap)+'。预留与审批额度均未计入支出。' : '')
    fill('cloudEstimate',f.cloud_count
      ? '已创建 '+f.cloud_count+' 台次云机。已用估算含主机、启动盘和临时公网地址，优先采用云平台启停记录，缺失时按本机记录和租期估算。整期预估 $'+f.cloud_estimate_usd.toFixed(2)+' 仅供对照。' : '')
    fill('originSummary',batches.length ? sources.map(s=>s.origin+' '+s.count+' 批，API 登记 '+precise(s.spent)+'，预留 '+precise(s.held)+'，云机已用约 '+precise(s.vm)).join('。')+'。' : '')
    by('batchTable').hidden=!batches.length
    by('batchRows').replaceChildren(...batches.map(b=>{
      const tr=item('tr','')
      const label=item('th',b.kind+' · '+b.title)
      const date=b.at ? new Date(b.at*1000).toLocaleString('zh-CN',{timeZone:'America/Los_Angeles',hour12:false}) : ''
      label.append(item('small',b.origin+(b.by?' · '+b.by:'')+' · '+date))
      const charge=item('td',b.kind==='API' ? precise(b.spent) :
        b.accrued==null ? '待核对' : '约 '+precise(b.accrued))
      if(b.estimate_usd!=null)charge.append(item('small','整期预估 $'+b.estimate_usd.toFixed(2)))
      if(b.held) charge.append(item('small','预留 '+precise(b.held)))
      tr.append(label,item('td',b.cap==null ? '未设' : money(b.cap)),charge)
      return tr
    }))
    fill('spentStep',money(data.spent))
    fill('capUsed',money(data.spent+data.held))
    fill('totalExposure',money(f.spent+f.held))
    by('resumedCost').hidden=f.resumed_nusd==null
    if(f.resumed_nusd!=null)fill('resumedCost','12 月 15 日充值后，Step 4 新增 '+money(f.resumed_nusd)+'，已包含在上表。结束时两次超时仍预留 '+money(f.timeout_reserve_nusd)+'，均未重发。')
    const [pilot,...stages]=data.stages
    const count = k=>stages.reduce((n,s)=>n+s[k],0)
    fill('stepDone',count('done')+' / '+count('total'))
    const rows = [...f.groups,{label:'合计',spent:f.spent,held:f.held}]
    by('costRows').replaceChildren(...rows.map(g=>{
      const tr=item('tr','')
      tr.append(item('th',g.label),item('td',precise(g.spent)),item('td',precise(g.held)))
      return tr
    }))
  }
  function showRequest(r){
    if(request?.key===r?.key)return
    request=r
    fill('decisionState','')
    by('proposal').hidden=!r
    if(!r)return
    by('proposal').querySelector('details').open=false
    const notes={SCALE_TRIAL:'百项任务核验规则',BRANCH_TRIAL:'四项构造规则',BRANCH_POLICY:'分支规则与验收条件',DIRECT_TRACKS:'3-SAT 和电路实验',WIDTH_CONSISTENCY:'化简代价下界'}
    by('proposal').querySelector('.links').replaceChildren(...r.files.map(file=>{
      const a=item('a',(notes[file.replace('.md','')]||file)+' ↗')
      a.href='/api/proposal/'+r.key+'/'+encodeURIComponent(file)
      a.target='_blank'
      a.rel='noopener'
      return a
    }))
    fill('planTitle',r.title)
    fill('estimate',r.estimate.map(money).join(' – '))
    fill('ceiling',money(r.cap))
    const subject=r.files.includes('BRANCH_POLICY.md')?'分支规则':'构造'
    fill('disclosure',r.model+' · '+r.questions.length+' 次请求，最多 '+(r.workers||1)+' 路并行。每次向 '+new URL(r.destination).host+' 发送一个问题和以下 '+r.files.length+' 份笔记。每次最多输出 '+(r.max_tokens||4096).toLocaleString('en-US')+' 个 token，系统自动核验返回的'+subject+'。')
    fill('estimateBasis',r.workers>1?'按每次约 500 至 2,000 个输入和 3,400 至 16,384 个输出及推理 token 估算。实际费用取决于用量。':'按原方案每次约 6,000 至 10,000 个输入和 300 至 3,000 个输出及推理 token 估算。')
    fill('reserveReason','每次请求需先预留 '+precise(r.reservation)+'，用量返回后释放差额。剩余额度不足以预留下一次时即停止。')
    by('questions').replaceChildren(...r.questions.map(q=>item('li',q)))
    fill('fingerprint','方案 '+r.key.slice(0,12)+' · 有效期至 '+new Date(r.expires*1000).toLocaleString('zh-CN'))
    const goal=r.goal || (r.workers===100?'每题一次，争取超过已复算的基线。实际并发取决于供应商限流。':'')
    fill('decisionNote',goal+'通过即启动付费研究，向 '+new URL(r.destination).host+' 发送所列笔记，最多 '+r.questions.length+' 次请求。')
  }
  document.addEventListener('lab-status', ({detail})=>render(detail.data,detail.token))
  function bindDecision(prefix,receipt,current,show){
    const yes=by(prefix+'yes'), no=by(prefix+'no')
    async function decide(choice){
      const plan=current()
      if(!plan || yes.disabled || !token)return
      yes.disabled=no.disabled=true
      fill(receipt,'正在提交…')
      try{
        const res=await fetch('/api/'+prefix+'decision',{method:'POST',headers:{'Content-Type':'application/json','X-Lab-Token':token},
          body:JSON.stringify({choice,key:plan.key}),signal:AbortSignal.timeout(8000)})
        if(!res.ok)throw Error()
        // A status poll started before this response can still contain the old request.
        decided.add(plan.key)
        if(current()?.key===plan.key)show(null)
        updateBudget()
        document.dispatchEvent(new Event('budget-decided'))
      }catch{
        if(current()?.key===plan.key)fill(receipt,'暂时无法确认提交结果，正在自动同步。')
      }finally{
        yes.disabled=no.disabled=false
        by('refresh').click()
      }
    }
    yes.onclick=()=>decide('approve_and_start')
    no.onclick=()=>decide('declined')
  }
  bindDecision('','decisionState',()=>request,showRequest)
  bindDecision('cloud-','cloud-receipt',()=>cloud,showCloud)
})()
