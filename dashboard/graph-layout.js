(() => {
  const W = 780, H = 550, margin = 24, gap = 30
  const boxWidth = 146, boxHeight = 54
  const sum = list => list.reduce((a, b) => a + b, 0)
  const vertex = () => ({rank: 0, before: [], after: []})

  // Two fans leave the middle free for the actual conditions and goals.
  // The equality branch is separate: the failure of a separation attempt
  // does not give an algorithm for SAT.
  window.poolLayout = (nodes, edges, narrow) => {
    const width = narrow ? 472 : 822, mid = width / 2
    const half = narrow ? 59 : 73, high = narrow ? 23 : 27
    const inset = half + (narrow ? 9 : 26), pitch = narrow ? 61 : 70
    const divider = narrow ? 75 : 95
    const gaps = edges.filter(e => e.kind === 'gap')
    const sides = [[],[]]
    for (const goal of ['tally','hard-sat']) {
      for (const e of gaps.filter(e => e.target === goal)) {
        sides[sides[0].length <= sides[1].length ? 0 : 1].push(e)
      }
    }
    const rows = Math.max(...sides.map(s => s.length))
    const span = Math.max(rows * pitch, narrow ? 250 : 330)
    const centers = new Map()
    const add = (id,x,y) => centers.set(id,{id,x,y})
    const distance = narrow ? 94 : 128
    add('sat',mid-distance,divider/2)
    add('eq',mid+distance,divider/2)
    const affine = nodes.some(n => n.id === 'hard-sat')
    add('tally',mid,divider + span * (affine ? .29 : .36))
    add('neq',mid,divider + span * (affine ? .55 : .69))
    if (affine) add('hard-sat',mid,divider + span * .84)
    const links = []
    sides.forEach((side,i) => {
      const sign = i ? -1 : 1
      const x = i ? width-inset : inset
      side.forEach(({source,target,kind},j) => {
        const y = divider + span * (j+.5)/side.length
        add(source,x,y)
        const incoming = side.filter(e => e.target === target)
        const port = incoming.length === 1 ? 0 : (j/(incoming.length-1)-.5) * (2*high-9)
        const end = centers.get(target).y+port
        const a = x + sign*(half+3), b = mid - sign*(half+3), bend = (b-a)*.43
        links.push({source,target,kind,d:`M${a} ${y} C${a+bend} ${y} ${b-bend} ${end} ${b} ${end}`})
      })
    })
    for (const {source,target,kind} of edges.filter(e => e.kind === 'implies')) {
      const reverse = links.find(e => e.source === target && e.target === source)
      if (reverse) { reverse.both = true; continue }
      const a = centers.get(source), b = centers.get(target)
      const dx = Math.sign(b.x-a.x)*(half+3), dy = Math.sign(b.y-a.y)*(high+3)
      links.push({source,target,kind,d:`M${a.x+dx} ${a.y+dy} L${b.x-dx} ${b.y-dy}`})
    }
    return {width,height:divider+span+6, nodes:[...centers.values()],links,half,high,divider}
  }

  // 双向边按广度优先次序排。遇到环则先排剩余入度最小的点，仍按原方向画箭头。
  function layersOf(part) {
    const todo = new Set(part), order = []
    const incoming = n => n.edges.filter(e => !e.both && e.b === n && todo.has(e.a)).length
    while (todo.size) {
      const first = [...todo].reduce((a, b) => incoming(a) <= incoming(b) ? a : b)
      todo.delete(first)
      order.push(first)
      for (const next of first.near) {
        if (todo.has(next)) next.rank = Math.max(next.rank, first.rank + 1)
      }
    }
    // 只有出边的前提可放在首次引用的上一层，避免长距离连线。
    for (const n of order.slice().reverse()) {
      if (n.near.length && n.near.every(v => v.rank > n.rank)) {
        n.rank = Math.min(...n.near.map(v => v.rank)) - 1
      }
    }
    const layers = Array.from({length: 1 + Math.max(...order.map(n => n.rank))}, () => [])
    for (const n of order) layers[n.rank].push(n)
    // 长边在每个中间层占一个窄位置。曲线只在相邻两层的空白处转弯。
    for (const n of order) for (const edge of n.edges) {
      if (edge.a !== n || edge.a === edge.b) continue
      const [a, b] = n.rank < edge.b.rank ? [n, edge.b] : [edge.b, n]
      edge.path = [a]
      for (let i = a.rank + 1; i < b.rank; i++) {
        const via = vertex()
        layers[i].push(via)
        edge.path.push(via)
      }
      edge.path.push(b)
      edge.path.slice(1).forEach((v, i) => {
        v.before.push({node: edge.path[i], edge})
        edge.path[i].after.push({node: v, edge})
      })
    }
    // 交替按前驱和后继的平均位置排序，减少相邻层间的交叉。
    for (let pass = 0; pass < 6; pass++) {
      const down = pass % 2 === 0
      for (const row of down ? layers : layers.slice().reverse()) {
        for (const v of row) {
          const adj = down ? v.before : v.after
          v.key = adj.length ? sum(adj.map(a => a.node.index)) / adj.length : v.index ?? 0
        }
        row.sort((a, b) => a.key - b.key)
        row.forEach((v, i) => { v.index = i - (row.length - 1) / 2 })
      }
    }
    return layers
  }

  function arrange(layers, horizontal, single) {
    const [depth, breadth, maxDepth, maxBreadth] = horizontal
      ? [boxWidth, boxHeight, W, H] : [boxHeight, boxWidth, H, W]
    const steps = layers.length - 1
    const minGap = horizontal ? 46 : steps > 3 ? 35 : 52
    const pitch = depth + Math.max(minGap,
      single && steps ? Math.min(122, (maxDepth - 2 * margin - depth) / steps - depth) : 0)
    const span = depth + steps * pitch
    const cell = n => n.edges ? breadth + gap : 16
    const widths = layers.map(row => sum(row.map(cell)))
    const widest = Math.max(...widths)
    const stretch = single ? Math.max(1, Math.min(1.3, (maxBreadth - 2 * margin + gap) / widest)) : 1
    const across = (widest - breadth - gap) * stretch + breadth
    const width = horizontal ? span : across, height = horizontal ? across : span
    return {
      width, height, score: Math.max(width / W, height / H),
      place(x, y) {
        layers.forEach((row, i) => {
          let offset = -widths[i] / 2
          for (const n of row) {
            const u = depth / 2 + i * pitch
            const v = across / 2 + (offset + cell(n) / 2) * stretch
            n.x = x + (horizontal ? u : v)
            n.y = y + (horizontal ? v : u)
            n.horizontal = horizontal
            offset += cell(n)
          }
        })
      }
    }
  }

  function route(edge) {
    let {a, b, path} = edge
    if (a === b) {
      const x = a.x + boxWidth / 2 + 3
      return `M${x} ${a.y - 13}c26 -12 26 38 0 26`
    }
    const horizontal = a.horizontal, forward = path[0] === a
    const half = (horizontal ? boxWidth : boxHeight) / 2
    const point = (u, v) => horizontal ? `${u} ${v}` : `${v} ${u}`
    const cross = n => horizontal ? n.y : n.x
    function port(n, outgoing) {
      const adj = outgoing ? n.after : n.before
      if (adj.length < 2) return cross(n)
      adj.sort((v, w) => cross(v.node) - cross(w.node))
      const spacing = Math.min(28, ((horizontal ? boxHeight : boxWidth) - 24) / (adj.length - 1))
      return cross(n) + (adj.findIndex(a => a.edge === edge) - (adj.length - 1) / 2) * spacing
    }
    const step = (forward ? 1 : -1) * half
    let d = ''
    if (!forward) path = path.slice().reverse()
    for (let i = 1; i < path.length; i++) {
      const p = path[i - 1], q = path[i]
      const u = (horizontal ? p.x : p.y) + step + (p === a ? Math.sign(step) * 3 : 0)
      const v = (horizontal ? q.x : q.y) - step - (q === b ? Math.sign(step) * 3 : 0)
      const s = port(p, forward), t = port(q, !forward)
      const mid = (u + v) / 2
      d += (i === 1 ? 'M' : 'L') + point(u, s)
      d += `C${point(mid, s)} ${point(mid, t)} ${point(v, t)}`
    }
    return d
  }

  // 同时试排按行和按列装入各个独立分量，尽量让全图在视口内保持原字号。
  function pack(parts, byRow) {
    const [along, across, maxAlong, maxAcross] = byRow
      ? ['width', 'height', W, H] : ['height', 'width', H, W]
    const span = Math.max(maxAlong, ...parts.map(p => p[along] + 2 * margin))
    const rows = []
    for (const part of parts.slice().sort((a, b) => b[across] - a[across])) {
      let row = rows.find(r => r.used + gap + part[along] <= span - 2 * margin)
      if (!row) {
        row = {parts: [], used: -gap, size: part[across]}
        rows.push(row)
      }
      row.used += part[along] + gap
      row.parts.push(part)
    }
    const total = sum(rows.map(r => r.size + gap)) - gap
    const extent = Math.max(maxAcross, total + 2 * margin)
    return {
      [along]: span, [across]: extent, score: Math.max(span / maxAlong, extent / maxAcross),
      place() {
        let offset = (extent - total) / 2
        for (const row of rows) {
          let u = (span - row.used) / 2
          for (const part of row.parts) {
            const v = offset + (row.size - part[across]) / 2
            if (byRow) part.place(u, v)
            else part.place(v, u)
            u += part[along] + gap
          }
          offset += row.size + gap
        }
      }
    }
  }

  window.graphLayout = (nodes, edges, group) => {
    const byId = new Map(nodes.map(({id}) => [id, {...vertex(), id, edges: [], near: []}]))
    const links = []
    for (const {source, target, kind} of edges) {
      const a = byId.get(source), b = byId.get(target)
      if (!a || !b) continue
      const reverse = a.edges.find(e => e.a === b && e.b === a && e.kind === kind)
      if (reverse) { reverse.both = true; continue }
      const link = {source, target, kind, a, b, both: false}
      links.push(link)
      a.edges.push(link)
      if (a !== b) {
        b.edges.push(link)
        a.near.push(b)
        b.near.push(a)
      }
    }
    const unseen = new Set(byId.values()), parts = []
    for (const start of unseen) {
      const part = new Set([start])
      for (const n of part) {
        unseen.delete(n)
        n.near.forEach(v => part.add(v))
      }
      const layers = layersOf(part), single = part.size === nodes.length
      const right = arrange(layers, true, single), down = arrange(layers, false, single)
      // 多支箭头汇入同一节点时，优先沿较长的上下边缘分散箭头。
      const fanIn = Math.max(...[...part].map(n => n.edges.filter(e => e.b === n || e.both).length))
      parts.push(right.score * Math.max(1, fanIn / 4) <= down.score ? right : down)
    }
    const rows = pack(parts, true), cols = pack(parts, false)
    const {width, height, place} = rows.score <= cols.score ? rows : cols
    place()
    return {
      width, height,
      nodes: [...byId.values()].map(({id, x, y}) => ({id, x, y})),
      links: links.map(e => ({source: e.source, target: e.target, kind: e.kind, d: route(e), both: e.both}))
    }
  }
})()
