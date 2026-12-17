(() => {
  const link = document.getElementById('progressLink')
  const badge = document.getElementById('budgetBadge')
  const title = document.title
  function showPending(pending) {
    if (pending === !badge.hidden) return
    badge.hidden = !pending
    link.setAttribute('href', pending ? '/#budget' : '/#roadmap')
    document.title = pending ? '【预算待审批】' + title : title
  }

  // The home and research pages already refresh the full status.
  if (document.querySelector('script[src="/sync.js"]')) {
    const proposal = document.getElementById('proposal')
    const pendingHere = () => !proposal.hidden || !document.getElementById('cloud-actions').hidden && !document.getElementById('cloud-proposal').hidden
    let firstSync = true
    document.addEventListener('lab-status', ({detail: {data}}) => {
      if (!('request' in data)) return
      // On home, funding.js also filters out polls older than a decision.
      const pending = proposal ? pendingHere() : [data.request,data.cloud].some(p=>p?.state==='pending')
      showPending(pending)
      // The browser may have followed the fragment before the proposal loaded.
      if (firstSync && pending && location.hash === '#budget') {
        document.getElementById('budget')?.scrollIntoView({block: 'nearest'})
      }
      firstSync = false
    })
    document.addEventListener('budget-decided', () => showPending(pendingHere()))
    return
  }

  // Other pages only need a flag, not the ledger or decision token.
  let busy = false
  async function refresh() {
    if (busy) return
    busy = true
    try {
      const response = await fetch('/api/budget-status', {signal: AbortSignal.timeout(4500)})
      if (response.ok) {
        showPending((await response.json()).pending)
      }
    } catch {
      // Keep the last known state until the next successful sync.
    } finally {
      busy = false
    }
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh() })
  refresh()
  setInterval(refresh, 5000)
})()

// Direct links still take the reader to the cited record, even inside a collapsed archive.
