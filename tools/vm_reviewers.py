"""Second opinions for a frozen set of mathematical drafts. No chat or raw logs.

Two separate turns per reviewer. A delivery is never a mathematical acceptance.
"""
import hashlib
import json
from pathlib import Path
import sys
import time

# Direction, label, precise issue in the submitted argument, independent check.
CARDS = (
    ("projection", "变量消去", "称仿射行空间不覆盖时长子句与揭示计数失配就有反例，未给公式。要求证明所有消元顺序下界。", "先核对量词。固定一个顺序的特例不能说明每个顺序都遇到困难。"),
    ("strategy", "奇偶计数", "称 m=1 时固定一位仍有偶数解，故切分时不能用对数位通信。", "目标允许线性多条异或式且要排除所有切分。没有给出消息长度的下界。"),
    ("matching", "三维匹配", "每部4m个点，最大匹配恰为3m。交付声称这严格小于每部的四分之三，m为正整数。", "必须严格小于。把不等式两边都乘4并取m=1检查。"),
    ("algebra", "代数证书", "声称高围长四染色的三正则图能排除所有三次代数证书，未给边集或线性系统。", "顶点度数与代数证书次数是不同参数。核对是否存在所称图及系数证据。"),
    ("communication", "通信复杂性", "只用超立方体 n=4 设想反驳渐近 O(log n) 位的独立集判定协议。", "固定四个点能把所有输入发给对方。要对无界规模说明查询后的所有合法切分。"),
    ("direct-sat", "直接解 3-SAT", "从一个缓存后仍需8192次分支的样本推断无法共享任何矛盾。", "相同剩余公式只是共享的一种条件。总分支数没有记录两个分支的冲突原因。"),
    ("branch-replay", "分支策略的稳健性", "固定规则单独跑有12068次分支，另一规则808次，称其反驳并行切换只需常数倍开销。", "单独跑两规则与交错模拟是不同算法。一个有限比值不能证明无界。"),
    ("direct-width", "化简到 2-SAT", "称即使共享变量若仍有线性深度就有指数代价，未给树或证明。", "一条路径可以很长而每一步仅一边继续。目标是总节点数或共享后的状态数。"),
    ("coloring", "图三染色", "称图中存在共享三元环而局部检查未冲突即可作为无解反例，未给全图。", "单个三角形可以三染。须同时给出整图不可染及局部规则全部通过的证据。"),
    ("cycle", "哈密顿回路", "重述删至多五边后断开计数相同且回路不同即构成反例，没提交图。", "需两份边表，所有删边统计和回路存在性的两种证据。"),
    ("clique", "图团", "称 k=4 的两图谱多重集相同，所以逐点删除树同构，并猜测可达任意 k。", "逐层直方图会遗失父子对应。题目还要求无界 k 且顶点数为 O(k)。"),
    ("subset", "整数平分", "13项实例通过多个模数，由此声称不可能用多项式空间维护共用见证。", "各模数单独通过与同一子集同时通过是不同量词，样例不排除其他编码。"),
    ("direct-circuit", "电路下界", "三位奇偶性换门后从6门降至2门，声称扩大门类击破渐近下界。", "三位样例只说明一个精确常数。要定义无界函数族和新的门基。"),
    ("resolution", "消解证明", "称固定部分变量后局部仍可满足，但没有给对任意自适应策略幸存的分支。", "目标还要求无新的小支撑仿射等式。局部一致性未处理这一条件。"),
    ("tail-cost", "均值与最坏情况", "用4096等概率输入中一个峰值说明均值不足，猜测非均匀时高阶矩仍不够。", "若最小概率为p且阶数k为正，单独保留峰值项就有 p max^k ≤ E[cost^k]。需明确k随规模的增长。"),
    ("growth-samples", "有限样本外推", "用非多项式序列反驳次数至多 d、有一次误测时 d+3 个互异点足以唯一确定多项式。", "两个候选至多合计错两处。检查剩余公共点数能否超过差多项式的次数。"),
    ("tensor-support", "稀疏张量消元", "以错误拒绝所有异或为0的输入的筛选器反驳存在任意短广播保解策略。", "指定坏筛选器不能排除所有好筛选器。检查目标为存在还是全称。"),
    ("boundary-rank", "多棵树的求和", "以四环上两棵树可以抵消和自由换坐标破坏下界为由反驳固定坐标的指数下界。", "目标既固定坐标又要求和精确等于给定张量。抵消成零不满足第二个条件。"),
    ("marginals", "局部边缘分布", "声称有些奇偶查询分支仍能通过检查，未给半正定矩阵或分支选择规则。", "目标是对任意允许的预查询策略给出至少一个分支，且证明矩阵半正定和约束相容。"),
    ("archived-cuts", "宽度与最小固定集", "把一个能缩小为合格单边的双边集被判为非极小称为误判。未给边号。", "按包含关系极小要求没有真子集仍合格。先检验说法与定义是否一致。"),
)
LABELS = tuple(card[1] for card in CARDS)
INPUT_IDS = tuple("audit:" + k + ":" + hashlib.sha256(claim.encode()).hexdigest()
                  for k, _, claim, _ in CARDS)
OPTIONS = ("推理不成立", "缺少证据", "只支持局部结论", "送精确复算")


def review(index, ask):
    _, label, claim, check = CARDS[index]
    critique = ask(f"数学审稿，{label}。检查这份交付的逻辑或量词。给出一个具体推导或缺口，40字以内。交付：{claim}")
    decision = ask(f"补充独立检查：{check} 结合上述意见，只选最合适的结论：" + "、".join(OPTIONS))
    if decision not in OPTIONS or not critique.strip():
        raise ValueError("missing review")
    return dict(index=index, problem_id=INPUT_IDS[index], critique=critique, decision=decision)


def valid_review(i, r):
    return (type(i) is int and 0 <= i < len(CARDS)
            and type(r) is dict and set(r) == {"index", "problem_id", "critique", "decision"}
            and type(r["index"]) is int and r["index"] == i and r["problem_id"] == INPUT_IDS[i]
            and type(r["critique"]) is str and 0 < len(r["critique"].strip()) <= 512
            and r["decision"] in OPTIONS)


def verify(result):
    rows = result.get("reports")
    return (result.get("status") == "found" and type(rows) is list and len(rows) == len(CARDS)
            and all(valid_review(i, row) for i, row in enumerate(rows)))


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import cloud_agents as worker
    def session(index, api, rows, lock):
        history = []
        with lock:
            rows[index] = [index, time.time(), 0, None, None]

        def ask(prompt):
            history.append(dict(role="user", content=prompt))
            body = dict(model=worker.MODEL, messages=history, seed=1000*index+len(history),
                        max_tokens=88, temperature=.2)
            if len(history) > 1:
                body["grammar"] = "root ::= " + " | ".join(json.dumps(v, ensure_ascii=False) for v in OPTIONS)
            answer = worker.request(*api, body, timeout=600)
            text = answer["choices"][0]["message"]["content"].strip()
            history.append(dict(role="assistant", content=text))
            with lock:
                rows[index][2] += 1
            return text

        try:
            report = review(index, ask)
        except (ValueError, LookupError, TypeError, OSError, RuntimeError, worker.http.client.HTTPException):
            report = None
        with lock:
            rows[index][3:] = [time.time(), report is not None]
            if report:
                worker.emit("LAB_REVIEW", report)
        return report

    t = time.monotonic()
    with worker.server(Path(".tools/reviewer").resolve(), slots=len(CARDS), threads=12, context=1536) as api:
        result = worker.batch(api, session)
    worker.emit("LAB_RESULT", dict(result, seconds=round(time.monotonic()-t, 3)))


if __name__ == "__main__":
    main()
