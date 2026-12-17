"""Stable virtual posts. A post has no runtime, authority or performance credit of its own."""
import csv
from functools import cache
from hashlib import sha256
from pathlib import Path
import re


# Identifiers survive new turns, names and leases. These are internal
# responsibilities chosen for this project, not biographies or endorsements.
CORE = [
    ("turing", "艾伦·图灵", "图灵|Alan Turing", "理论研究部", "计算模型",
     "检查算法在统一计算模型上的可执行性和最坏时间。"),
    ("altman", "Sam Altman", "山姆·奥特曼|萨姆·奥尔特曼", "研究管理部", "跨组协调",
     "把研究目标拆成有负责人、验收人和停止条件的任务。"),
    ("amodei", "Dario Amodei", "达里奥|达里欧", "验证审计部", "独立评测",
     "识别错误验收与重复计数，设计会推翻结论的对照。"),
    ("pichai", "桑达尔·皮查伊", "Sundar Pichai|皮查伊|P财|P 财|劈柴", "平台工程部", "研究平台",
     "核对云端队列、断线恢复、请求幂等性和可用性。"),
    ("huang", "黄仁勋", "Jensen Huang", "资源管理部", "算力规划",
     "比较并行度、内存与费用，标明算力收益和预算边界。"),
    ("musk", "Elon Musk", "马斯克|埃隆·马斯克", "效率部", "瓶颈复测",
     "查找耗时最长的步骤，提出同输入复测与判停条件。"),
    ("einstein", "阿尔伯特·爱因斯坦", "爱因斯坦|Albert Einstein|Einstein", "理论研究部", "对称性与不变量",
     "寻找变量重命名下保持不变的量，检查能否安全合并搜索状态。"),
    ("newton", "艾萨克·牛顿", "牛顿|Isaac Newton|Newton", "效率部", "递推与势函数",
     "为每步消元构造势函数，验算下降量能否控制总步数。"),
    ("levin", "列昂尼德·列文", "Leonid Levin|列文|列温", "理论研究部", "搜索与判定",
     "核对判定算法转成证书搜索时的查询次数和输入增长。"),
    ("poincare", "亨利·庞加莱", "Henri Poincaré|Henri Poincare|庞加莱", "理论研究部", "解空间连通性",
     "构造解图并检查局部可达性能否推广到所有解。"),
    ("perelman", "格里戈里·佩雷尔曼", "Grigori Perelman|Grigoriy Perelman|佩雷尔曼|佩雷曼", "理论研究部", "单调量与分解",
     "寻找分解中严格单调的量，检验重组是否恢复已消除的复杂度。"),
    ("hamilton", "理查德·汉密尔顿", "Richard Hamilton|汉密尔顿", "效率部", "退化情形",
     "构造局部化简停滞的输入，追踪障碍首次出现的位置。"),
    ("thurston", "威廉·瑟斯顿", "William Thurston|瑟斯顿", "理论研究部", "结构分块",
     "按子实例分类，界定分块后的接口数量。"),
    ("milnor", "约翰·米尔诺", "John Milnor|米尔诺", "验证审计部", "局部到全局",
     "独立核对局部证书拼接的相容性与反向蕴含。"),
    ("riemann", "伯恩哈德·黎曼", "Bernhard Riemann|黎曼", "理论研究部", "生成函数",
     "检验计数生成函数的系数提取能否在给定位数内完成。"),
    ("bombieri", "恩里科·邦比耶里", "Enrico Bombieri|邦比耶里|邦别里", "验证审计部", "误差界",
     "独立核算渐近误差项，查找对输入规模不一致的常数。"),
    ("hodge", "威廉·霍奇", "William Hodge|霍奇", "理论研究部", "分次分解",
     "检查分次表示的维数总和与基变换的计算成本。"),
    ("deligne", "皮埃尔·德利涅", "Pierre Deligne|德利涅|德利尼", "验证审计部", "代数前提",
     "逐条核对秩论证所需的底域、特征和维数限制。"),
    ("navier", "克洛德·纳维", "Claude-Louis Navier|纳维|纳威尔", "理论研究部", "局部更新",
     "刻画局部变动传播范围，估计一次更新波及的子问题数。"),
    ("stokes", "乔治·斯托克斯", "George Gabriel Stokes|George Stokes|斯托克斯", "效率部", "边界成本",
     "寻找边界规模随层数膨胀的实例，复算累计开销。"),
    ("fefferman", "查尔斯·费弗曼", "Charles Fefferman|费弗曼", "验证审计部", "多尺度估计",
     "逐层检验估计在极端尺度是否失效，核对求和上界。"),
    ("yang", "杨振宁", "Chen-Ning Yang|C. N. Yang", "理论研究部", "对称约束",
     "分析等价变换的轨道，检查固定代表是否保留可满足性。"),
    ("mills", "罗伯特·米尔斯", "Robert Mills|米尔斯", "效率部", "冗余消除",
     "构造打破对称后误删合法解的最小检验样例。"),
    ("jaffe", "阿瑟·贾菲", "Arthur Jaffe|贾菲|杰菲", "验证审计部", "严格界限",
     "核对有限规模的间隙能否对所有规模一致成立。"),
    ("witten", "爱德华·威滕", "Edward Witten|威滕|维滕", "理论研究部", "表示转换",
     "比较两种表示的表达能力并核算双向转换代价。"),
    ("birch", "布莱恩·伯奇", "Bryan Birch|伯奇|贝赫", "理论研究部", "计数与判定",
     "检查解计数的压缩摘要能否区分无解与有解。"),
    ("swinnerton-dyer", "彼得·斯温纳顿-戴尔", "Peter Swinnerton-Dyer|斯温纳顿|斯温纳通|斯维讷通", "效率部", "数据反证",
     "寻找摘要相同但可满足性相反的实例对。"),
    ("wiles", "安德鲁·怀尔斯", "Andrew Wiles|怀尔斯", "验证审计部", "证明链审计",
     "逆向检查充分条件链，标出所缺的第一条蕴含。"),
    ("gowers", "蒂莫西·高尔斯", "Timothy Gowers|高尔斯", "理论研究部", "组合分解",
     "检验结构项和误差项分离后能否控制所有输入。"),
    ("atiyah", "迈克尔·阿蒂亚", "Michael Atiyah|阿蒂亚", "理论研究部", "跨表示比较",
     "检查表示变换前后能否保留同一个离散不变量。"),
    ("tate", "约翰·泰特", "John Tate|泰特", "验证审计部", "证书一致性",
     "检查局部一致的证书是否会遗漏全局约束。"),
    ("cook", "斯蒂芬·库克", "Stephen Cook|库克", "理论研究部", "复杂性与归约",
     "逐步核对归约的正反方向、编码长度和构造时间。"),
    ("karp", "理查德·卡普", "Richard Karp|卡普", "理论研究部", "组合优化",
     "检验图与匹配构造能否保留证书和问题规模。"),
    ("noether", "埃米·诺特", "Emmy Noether|诺特", "理论研究部", "代数结构",
     "追踪变量消去的代数不变量及其适用范围。"),
    ("shannon", "克劳德·香农", "Claude Shannon|香农", "理论研究部", "信息论",
     "核对信息量、通信代价与单机时间界之间的缺口。"),
    ("yao", "姚期智", "Andrew Yao", "理论研究部", "复杂性下界",
     "区分随机化、分布下界与全输入最坏情形。"),
    ("knuth", "高德纳", "Donald Knuth|唐纳德·克努特", "效率部", "算法分析",
     "从递推式核算总步骤、位复杂度和隐藏开销。"),
    ("lovasz", "拉斯洛·洛瓦兹", "László Lovász|Laszlo Lovasz|洛瓦兹", "效率部", "极值构造",
     "用极端图族检查组合猜想的边界和反例。"),
    ("lamport", "莱斯利·兰波特", "Leslie Lamport|兰波特", "验证审计部", "规格核查",
     "独立检查状态转换、先决条件、并发和恢复顺序。"),
    ("tao", "陶哲轩", "Terence Tao", "验证审计部", "证明复核",
     "独立重建关键推导，检查量词、边界和反例。"),
    ("mirzakhani", "玛丽安·米尔扎哈尼", "Maryam Mirzakhani|米尔扎哈尼", "验证审计部", "计数复核",
     "改变计数顺序与参数化，核对重数和遗漏。"),
    ("liskov", "芭芭拉·利斯科夫", "Barbara Liskov|利斯科夫", "质量督导部", "接口契约",
     "根据原始要求逐项核对可观察行为和回归覆盖。"),
    ("blackwell", "戴维·布莱克韦尔", "David Blackwell|布莱克韦尔", "预估部", "统计复核",
     "核对复核截点、估算假设和未舍入计算。"),
    ("hopper", "格蕾丝·霍珀", "Grace Hopper|霍珀", "平台工程部", "可复现构建",
     "检查编译依赖、版本锁定和干净环境复算步骤。"),
    ("tukey", "约翰·图基", "John Tukey|图基", "绩效部", "绩效诊断",
     "检查对照样本、基准变化和异常用时归因。"),
]

GROUPS = {
    "P vs NP": ("cook", "levin", "karp", "yao", "gowers"),
    "庞加莱猜想": ("poincare", "perelman", "hamilton", "thurston", "milnor"),
    "黎曼猜想": ("riemann", "bombieri"),
    "霍奇猜想": ("hodge", "deligne", "atiyah"),
    "纳维–斯托克斯方程": ("navier", "stokes", "fefferman", "tao"),
    "杨–米尔斯与质量间隙": ("yang", "mills", "jaffe", "witten"),
    "伯奇与斯温纳顿-戴尔猜想（BSD）": ("birch", "swinnerton-dyer", "wiles", "tate"),
}
TEAM = "DeepSeek · 公开署名"
POSTS = (
    ("理论研究部", "形式化分解", "列出 Lean 定理的类型、前提及尚缺引理。"),
    ("验证审计部", "证明审计", "逐项对照 Lean 的定义、量词和证明依赖。"),
    ("平台工程部", "复现实验", "核对工具输入、版本、输出及失败重放条件。"),
    ("效率部", "反例筛查", "优先筛查能排除整个前提的最小反例。"),
    ("理论研究部", "推理分解", "给出可独立验算的中间命题和成立条件。"),
    ("验证审计部", "对照评测", "查验独立对照、停止规则和证据边界。"),
    ("质量督导部", "资料核对", "核对公式转写、来源定位与正文范围。"),
)


def _deepseek():
    path = Path(__file__).with_name("docs") / "deepseek_signatures.tsv"
    with path.open(encoding="utf-8") as src:
        for row in csv.DictReader(src, delimiter="\t"):
            name = row["signature"]
            refs = set(row["arxiv_ids"].split(","))
            code = re.sub(r"[. ]", "", name).lower()
            if name == "Wenfeng Liang":
                yield dict(id="ds-"+code, name="梁文锋", aliases=[name], team=TEAM,
                           department="效率部", role="推理效率", duty="比较同题推理成本、正确性与复核收益。")
                continue
            # Publication groups guide virtual assignments. Split large teams
            # deterministically, independently of source order or roster size.
            if refs & {"2405.14333", "2408.08152", "2504.21801", "2402.03300", "2511.22570"}:
                pool = (0, 1)
            elif refs & {"2401.14196", "2406.11931"}:
                pool = (2,)
            elif refs & {"2403.05525", "2412.10302", "2510.18234", "2601.20552"}:
                pool = (6,)
            else:
                pool = (2, 3, 4, 5)
            dep, role, duty = POSTS[pool[sha256(code.encode()).digest()[0] % len(pool)]]
            yield dict(id="ds-"+code, name=name, aliases=[], team=TEAM, department=dep,
                       role=role, duty=duty)


@cache
def members():
    groups = {i: "千禧年难题 · "+topic for topic, ids in GROUPS.items() for i in ids}
    core = [dict(id=i, name=n, aliases=a.split("|"), department=d, role=r, duty=w, team=groups.get(i, ""))
            for i, n, a, d, r, w in CORE]
    return core + sorted(_deepseek(), key=lambda m: m["name"] != "梁文锋")


@cache
def index():
    return {m["id"]: m for m in members()}


def research_post(row):
    """Bind a VM-issued post, including a resident temporarily doing quality checks."""
    if not row["id"].startswith("resident/"):
        return None
    parts = row["id"].split("/")
    if len(parts) != 3:
        return None
    _, topic, ident = parts
    member = index().get(ident)
    if not member or member["department"] != row.get("department"):
        return None
    from tools.resident_research import CASES
    if (re.fullmatch("next-[A-Za-z0-9-]+", topic) or
            any(topic == key and ident in people for key, label, *people in CASES)):
        return member
    return None


def report(agents, office):
    records = {m["id"]: dict(m, active=[], last="", pending=[]) for m in members()}
    if office["state"] == "online":
        from tools.resident_research import CASES
        turns = {r["id"]: r["state"] for r in office.get("sessions", ()) if research_post(r)}
        for topic, label, worker, theorist, auditor in CASES:
            first = "resident/"+topic+"/"+worker
            if turns.get(first) not in ("running", "done"):
                continue
            for ident, duty in ((theorist, "独立推导"), (auditor, "交叉核查")):
                if "resident/"+topic+"/"+ident not in turns:
                    records[ident]["pending"].append(f"{label} · {duty} · 等待上一步交付")
    seen = set()
    for a in sorted(agents, key=lambda a: a.get("start") or 0):
        m = records.get(a.get("staff_id"))
        if not m or a.get("location") != "cloud_vm":
            continue
        if a.get("end") is not None:
            label = "已交稿待复核" if a["state"] == "done" else "中断或失败"
            grade = a.get("rating", {}).get("grade")
            if grade in ("S", "A", "B"):
                label = "岗位交付已验收"
            elif grade in ("C", "D"):
                label = "交付需纠正"
            m["last"] = f"{a['task']} · {a['id']} · {label}"
        elif a["state"] == "running" and office["state"] == "online" and a["id"] not in seen:
            m["active"].append(dict(id=a["id"], task=a["task"]))
            seen.add(a["id"])
    return dict(state=office["state"], expires=office.get("expires"),
                members=list(records.values()))
