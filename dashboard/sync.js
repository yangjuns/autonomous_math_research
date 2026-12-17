(() => {
  const $ = id => document.getElementById(id)
  const proofStatus = $('proof-sync')
  const ring = $('sync-ring')
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)')
  const clock = time => new Date(time*1000).toLocaleTimeString('zh-CN',{hour12:false})
  let busy = false, synced = false, checking = false

  async function refreshProof(){
    if (!proofStatus || checking || document.hidden) return
    checking = true
    try {
      const res = await fetch('/api/proof',{cache:'no-store',signal:AbortSignal.timeout(3000)})
      if (!res.ok) throw Error()
      const data = await res.json()
      if (!data.proof?.display || !Number.isFinite(data.time)) throw Error()
      document.dispatchEvent(new CustomEvent('lab-status',{detail:{data}}))
      proofStatus.textContent = clock(data.time)+' 已检查'
      proofStatus.className = ''
      if (ring?.animate && !reducedMotion.matches) {
        ring.animate([{opacity:0.75, transform:'scale(1)'}, {opacity:0, transform:'scale(1.65)'}], 740)
      }
    } catch {
      proofStatus.textContent = '连接中断，保留上次读数'
      proofStatus.className = 'error'
    } finally { checking = false }
  }

  async function refreshLedger(){
    if(busy) return
    busy=true
    try {
      const res = await fetch('/api/status',{cache:'no-store',signal:AbortSignal.timeout(4500)})
      if(!res.ok) throw Error()
      const data = await res.json()
      // The full ledger may arrive after a newer, independent proof reading.
      if (proofStatus) delete data.proof
      document.dispatchEvent(new CustomEvent('lab-status', {detail:{data,token:res.headers.get('X-Lab-Token')}}))
      synced = true
      $('connection').textContent=(proofStatus?'费用已同步 ':'已同步 ')+clock(data.time)
      $('connection').className=''
    } catch {
      $('connection').textContent=(proofStatus?'费用':'')+(synced?'同步失败 · 显示上次数据':'数据暂不可用')
      $('connection').className='error'
    } finally { busy=false }
  }
  function refresh(){
    refreshProof()
    refreshLedger()
  }
  $('refresh').onclick=refresh
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()})
  refresh()
  if (proofStatus) setInterval(refreshProof,1000)
  setInterval(refreshLedger,5000)
})()
