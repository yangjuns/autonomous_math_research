(() => {
  const by = id => document.getElementById(id)
  document.addEventListener('lab-status', ({detail:{data:{proof:p}}}) => {
    if (!p?.display) return
    const {'speed-angle': angle, ...labels} = p.display
    // A tab opened before a deployment may lack the newer fields.
    const needle = by('speed-needle')
    if (needle && angle != null && angle !== '' && Number.isFinite(Number(angle))) {
      needle.style.transform = 'rotate('+angle+'deg)'
    }
    for (const [id,value] of Object.entries(labels)) {
      const field = by(id)
      if (field && field.textContent !== value) field.textContent = value ?? '—'
    }
  })
  function visit() {
    if (['#journey','#tour','#lab','#experiments','#results','#archive','#mathMetric'].includes(location.hash)) {
      location.replace('/research'+location.hash)
      return
    }
    if (location.hash==='#transfer') {
      location.replace('/atlas#transfer')
      return
    }
    by('ledger').open=location.hash==='#ledger'
  }
  window.addEventListener('hashchange',visit)
  visit()
})()
