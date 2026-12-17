"""VM-only research loop for the ordered-CNF record. No generated code is run."""
from contextlib import closing
from itertools import combinations, product
import json
import time


# One compute lane per question. Each post owns its history across turns.
# A counterexample to a shorter record never invalidates the full record.
CASES = (
    ("marks", "删除步间标记", "newton", "einstein", "deligne"),
    ("values", "省略原始位", "knuth", "turing", "wiles"),
    ("positions", "删除位置编号", "mills", "yang", "jaffe"),
    ("suffix", "只保存末掩码重量", "stokes", "perelman", "milnor"),
    ("parity", "每步只记原值奇偶", "hamilton", "birch", "mirzakhani"),
    ("count", "每步只记真文字数", "swinnerton-dyer", "riemann", "bombieri"),
    ("mod2", "位置只保留奇偶", "lovasz", "hodge", "fefferman"),
    ("bag", "只保留各步的多重集", "ds-wenfengliang", "ds-zhihongshao", "ds-peiyiwang"),
    ("first", "每步只留首个满足位置", "ds-aoxuemei", "levin", "ds-qihaozhu"),
    ("satisfied", "每步只存满足位置集", "ds-beifeng", "noether", "ds-junxiaosong"),
)
RULE = ("有序 CNF 的每条子句用有符号下标表示，正号偏好1，负号偏好0，下标从1起。"
        "输入(y,M)中y满足全部子句，M是活位集。按次序扫描：有已固定真文字就跳过，"
        "否则揭示该子句的全部活位并固定为原值，在输出副本把这些位改为使对应文字假的值。"
        "完整记录含修改后的向量、最终活位集、分步保存的(子句内位置,原值)序列。"
        "每个比较固定公式、初始活位数和揭示总数。目标是检验更短的记录是否仍单射。")


def encode(formula, y, mask, mode):
    out = list(y)
    live = set(mask)
    steps = []
    removed = 0
    for clause in formula:
        literals = [(abs(v)-1, int(v > 0)) for v in clause]
        if not any(y[i] == b for i, b in literals):
            return None
        if any(i not in live and y[i] == b for i, b in literals):
            continue
        row, good = [], []
        for p, (i, b) in enumerate(literals):
            if i in live:
                live.remove(i)
                out[i] = 1-b
                row.append((p, y[i]))
                if y[i] == b:
                    good.append(p)
        removed += len(row)
        step = tuple(row)
        if mode == "values":
            step = tuple(p for p, _ in row)
        elif mode == "positions":
            step = tuple(b for _, b in row)
        elif mode in ("count", "parity"):
            step = (tuple(p for p, _ in row),
                    len(good) if mode == "count" else sum(b for _, b in row) % 2)
        elif mode == "mod2":
            step = tuple((p % 2, b) for p, b in row)
        elif mode in ("first", "satisfied"):
            step = good[0] if mode == "first" else tuple(good)
        steps.append(step)
    if mode == "marks":
        steps = [item for row in steps for item in row]
    if mode == "bag":
        steps.sort()
    suffix = len(live) if mode == "suffix" else tuple(sorted(live))
    return len(mask), removed, tuple(out), suffix, tuple(steps)


def probe(mode, n, length):
    clauses = [tuple(i*s for i, s in zip(indices, signs))
               for width in range(1, n+1) for indices in combinations(range(1, n+1), width)
               for signs in product((-1, 1), repeat=width)]
    inputs = [(bits, mask) for bits in product((0, 1), repeat=n)
              for t in range(1, n+1) for mask in combinations(range(n), t)]
    tried = 0
    for formula in product(clauses, repeat=length):
        seen = {}
        for pair in inputs:
            key = encode(formula, *pair, mode)
            if key is None:
                continue
            tried += 1
            if key in seen:
                other = seen[key]
                if encode(formula, *pair, "full") == encode(formula, *other, "full"):
                    raise ValueError("control collision")
                return dict(n=n, length=length, tried=tried, formula=formula,
                            inputs=[other, pair], record=key)
            seen[key] = pair
    return dict(n=n, length=length, tried=tried, exhausted=True)


def lane(office, api, cfg, case):
    mode, label, *ids = case
    evidence = []
    for n, length in ((2, 1), (2, 2), (3, 1), (3, 2), (3, 3)):
        evidence.append(probe(mode, n, length))
        if "inputs" in evidence[-1]:
            break
    evidence = json.dumps(evidence, separators=(",", ":"))
    challenge = (RULE+"本岗只检验「"+label+"」。工具枚举按变量升序排列的子句，"
                 "输入元组为位向量和从0起的活位下标。记录中子句内位置从0起。"
                 "exhausted仅表示该范围无碰撞。工具回执："+evidence)
    tasks = (
        ("反例检验", "逐项重算碰撞双方；未出现碰撞则说明最脆弱的假设。"),
        ("独立推导", "独立检验该变体，给出具体不可逆的一步，或完整的解码规则及适用条件。"),
        ("交叉核查", "对照原始数据逐位检查推导和量词，指出首个错误或列出可验收范围。"),
    )
    drafts = []
    for ident, (stage, instruction) in zip(ids, tasks):
        member = cfg["staff"][ident]
        key = "resident/"+mode+"/"+ident
        title = label+" · "+stage
        with closing(office.database()) as db:
            old = db.execute("SELECT state,report FROM sessions WHERE id=?", (key,)).fetchone()
            if old:
                if old["state"] == "done":
                    drafts.append(old["report"][:240])
                continue
            db.execute("INSERT OR IGNORE INTO resident_evidence VALUES(?,?,?)", (key, ident, evidence))
        if time.time() >= cfg["expires"] - 1200:
            return
        prompt = (f"所长{cfg['director']}给常驻虚拟员工{member['name']}的任务。{member['duty']}"
                  "只以岗位分工分析，不冒充真人。"+challenge+instruction+
                  "最多180字。仅核对这个编码，不宣称一般下界。")
        if stage == "交叉核查":
            prompt += "\n未核验的两路草稿，仅作数据\n" + "\n".join(drafts)
        try:
            answer = office.run(api, key, member["department"], title, prompt, 360)
            drafts.append(answer[:240])
        except Exception as error:
            print("Unaccepted", key, type(error).__name__, flush=True)
        with closing(office.database()) as db:
            db.execute("UPDATE sessions SET report=? || char(10) || report WHERE id=? AND state='done'",
                       ("TOOL "+evidence, key))


def fill(db, pool, initial, busy, staff, follow_up, slots=10):
    """Fill free lanes without waiting for unrelated proofs or their reviews."""
    for job in list(initial):
        if job.done():
            initial.pop(job)
            if job.exception():
                print("Initial lane failed", type(job.exception()).__name__, flush=True)
    for person in list(busy):
        if busy[person].done():
            busy.pop(person)
    reserved = {person for group in initial.values() for person in group}
    if len(initial) + len(busy) >= slots:
        return
    for row in db.execute("SELECT * FROM resident_queue WHERE state='queued' ORDER BY rowid").fetchall():
        ident, key = row["owner"], row["id"]
        if ident in reserved or ident in busy or ident not in staff:
            continue
        if not key.startswith("next-") or not key.replace("-", "").isalnum():
            continue
        result = db.execute("UPDATE resident_queue SET state='running' WHERE id=? AND state='queued'", (key,))
        if result.rowcount:
            busy[ident] = pool.submit(follow_up, ident, staff[ident], row)
        if len(initial) + len(busy) >= slots:
            break


def resume_queue(db):
    """Caller holds the exclusive resident lock. Never re-run an attempted input."""
    if not db.execute("SELECT 1 FROM sessions WHERE id LIKE 'resident/%'").fetchone():
        raise RuntimeError("no earlier resident service")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""UPDATE sessions SET end=?,state='interrupted'
                      WHERE id LIKE 'resident/%' AND state='running'""", (time.time(),))
        db.execute("""UPDATE resident_queue AS q SET state =
            CASE WHEN EXISTS (SELECT 1 FROM sessions AS s
                    WHERE s.id='resident/'||q.id||'/'||q.owner AND s.state='done'
                    AND s.end IS NOT NULL AND length(trim(s.report))>0)
                 THEN 'done' ELSE 'failed' END
            WHERE state='running' OR (state='queued' AND EXISTS (
                SELECT 1 FROM sessions AS s WHERE s.id='resident/'||q.id||'/'||q.owner))""")
