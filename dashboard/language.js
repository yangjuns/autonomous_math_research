// Localize the view while preserving form values and original evidence.
(() => {
  const toggle = document.getElementById('language-toggle')
  const key = 'dashboard-language'
  const dictionary = {
    ...window.dashboardTranslations,
    '数学研究室': 'Math Lab', '站内导航': 'Main navigation',
    '预算待审批': 'Budget pending', '立即刷新': 'Refresh now',
    '正在连接': 'Connecting', '已连接': 'Connected', '连接中断': 'Disconnected',
    '洛杉矶': 'Los Angeles', '未知': 'Unknown', '关闭': 'Close',
    '暂无': 'None', '待核对': 'Pending', '全部': 'All'
  }
  const nav = {'进度':'Progress','流程':'Workflow','成果':'Results','图谱':'Graph','资料':'Research','文献':'Library'}
  const attributes = ['aria-label','aria-description','aria-valuetext','title','placeholder','alt','data-error']
  const skip = 'script,style,pre,code,textarea,[translate=no],#language-toggle,#samples-list dd,#samples-list summary span,#knowledge-items a'
  const originals = new WeakMap()
  const patterns = window.dashboardPatterns || []
  const translate = (s,parent) => {
    if (parent.closest('header nav a') && Object.hasOwn(nav,s)) return nav[s]
    if (Object.hasOwn(dictionary,s)) return dictionary[s]
    if (s.startsWith('【预算待审批】')) return '[Budget pending] ' + translate(s.slice(7),parent)
    for (const [pattern,replacement] of patterns) {
      if (s.search(pattern) >= 0) return s.replace(pattern,replacement)
    }
    return s
  }
  function localize(node,attr = '') {
    const el = attr ? node : node.parentElement
    if (!el || el.closest(skip)) return
    const value = attr ? el.getAttribute(attr) : node.data
    if (!value || originals.get(node)?.[attr]?.localized === value) return
    const source = value.trim()
    if (!source) return
    const translated = translate(source,el)
    if (translated === source) return
    const localized = value.replace(source,() => translated)
    const record = originals.get(node) || {}
    record[attr] = {value,localized}
    originals.set(node,record)
    if (attr) node.setAttribute(attr,localized)
    else node.data = localized
  }
  function visit(node) {
    if (node.nodeType === Node.TEXT_NODE) return localize(node)
    if (node.nodeType !== Node.ELEMENT_NODE || node.matches(skip)) return
    for (const attr of attributes) if (node.hasAttribute(attr)) localize(node,attr)
    for (const child of node.childNodes) visit(child)
  }
  function restore(node) {
    const record = originals.get(node)
    if (record) {
      for (const [attr,{value,localized}] of Object.entries(record)) {
        if (!attr) {
          if (node.data === localized) node.data = value
        } else if (node.getAttribute(attr) === localized) node.setAttribute(attr,value)
      }
      originals.delete(node)
    }
    for (const child of node.childNodes) restore(child)
  }
  const observer = new MutationObserver(changes => {
    for (const change of changes) {
      if (change.type === 'attributes') localize(change.target,change.attributeName)
      else if (change.type === 'characterData') localize(change.target)
      else for (const child of change.addedNodes) if (child.isConnected) visit(child)
    }
  })
  function apply(language) {
    observer.disconnect()
    const english = language === 'en'
    document.documentElement.lang = english ? 'en' : 'zh-CN'
    toggle.textContent = english ? '中文' : 'English'
    toggle.lang = english ? 'zh-CN' : 'en'
    toggle.title = english ? 'Switch to Chinese' : '切换到英文'
    if (english) {
      visit(document.documentElement)
      observer.observe(document.documentElement,{subtree:true,childList:true,characterData:true,attributeFilter:attributes})
    } else restore(document.documentElement)
  }
  let preferred
  try { preferred = localStorage.getItem(key) } catch {}
  apply(preferred)
  toggle.addEventListener('click',() => {
    apply(document.documentElement.lang === 'en' ? 'zh-CN' : 'en')
    try { localStorage.setItem(key,document.documentElement.lang) } catch {}
  })
  window.addEventListener('storage',e => { if (e.key === key) apply(e.newValue) })
})()
