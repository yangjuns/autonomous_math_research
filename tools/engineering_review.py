"""Local engineering review. Read measured clocks, never trigger a study or grade."""
from statistics import median

from tools.institute_patrol import valid_time

# Keep historical stage indices stable. The new clocks measure intervals
# between records, never the personal effort spent on a review or preflight.
STAGES = ("draft_only_s", "overlap_s", "audit_only_s", "uncovered_s")
LABELS = ("上批结束至证明复核登记", "复核登记至获批", "获批前未分段", "获批至首发",
          "仅有初稿在途", "初稿和复审同时在途", "仅有复审在途", "批内无已确认调用",
          "上批末件至其后首条主审登记", "本段首条至末条主审登记", "末条主审登记至交接启动",
          "交接启动至预检登记", "预检登记至获批")
PROBES = (
    "检查选题和去重是否能在末题回执前完成。缺候选时说明未证前提和判停依据。",
    "检查慢题有无共同输入或依赖。先拆到一个可反驳的命题，再决定是否需要更多并发。",
    "抽查已回稿到独立验收的等待。比较按件领取与成批交接，争议稿交叉核对。",
    "核查正文、Lean、发布预检能否并行。分开记录干净编译、语义复核和公开回读的时间。",
    "对照可独立开工的题数、授权席位和积压。只有饱和与积压同时出现才评估增加算力的收益。",
    "查找重复读取、无效重算与缺失的时间戳。用同输入对照，核对输出与账本不变。",
)
# A longer measured stage is a reason to test a change, not a saving estimate.
TRIALS = (
    ("验证审计部", "第一份复审回执到达即按题分派独立核验，争议单列，主 Agent 同步备题。",
     "比较末件至复核登记的时间，核对漏验、退回和未结算数。"),
    ("研究管理部", "在上批仍在途时独立准备下一题，离线去重并预检费用和送审长度。发布准备另行并行。",
     "核对下一批预检是否早于上批末件，比较复核到获批时间与重复题数。"),
    ("平台工程部", "补齐批次引用的证明复核时间和预检回执，分开核对选题、验收和签批等待。",
     "核对下一次批准引用的复核记录能否在两个边界之间定位。"),
    ("平台工程部", "检查授权完成到首个实际发送之间的启动、限流和锁等待，保留原有门禁。",
     "同一控制器比较获批到首发的中位时间，复查重复发送和预留。"),
    ("理论研究部", "每题只核对一个决定性引理。先交反例或首个缺口，已完成的题单独交审。",
     "比较相似难度的初稿与末路独占时间、失败率及实际验收数。"),
    ("绩效部", "并行已在发生。核对最后一路是否反复卡在同一任务，优先拆掉后续串行依赖。",
     "复验整批用时与独占尾段，不把两个阶段的耗时相加。"),
    ("验证审计部", "把独立复核按题交接，复审等待期间并行核对引用、量词与发布文件。",
     "核对末稿后的复审时长、退回和漏验数，不能省略独立验收。"),
    ("平台工程部", "核对末个回执与下次发送间的调度记录，区分排队、异常和记录缺失。",
     "用同一批的发送和结算记录复查缺口，证据不全时暂停归因。"),
    ("验证审计部", "已具备登记条件的假设到件即核对，无需等待同批其余回执。",
     "核对各条实际收审到登记的时间，单列尚缺独立复核的条目。"),
    ("验证审计部", "按假设并行复核，保留各自原始回执和签署记录。",
     "比较可同时登记的条目数与各自等待，检查是否重复领取。"),
    ("研究管理部", "在上批主审期间并行准备独立候选、去重和离线预检，保留交接前的最终核对。",
     "比较主审登记与下一单交接启动的间隔。缺少选题或预检开始记录时，分别保留未知。"),
    ("平台工程部", "检查交接期间重复的前单核验和清单读取，保留签批、余额与同题检查。",
     "对照同一清单的交接启动和预检登记时刻，核对漏检及重复登记。"),
    ("平台工程部", "检查登记后重载控制器及申请签批的耗时，保留审批边界。",
     "对照同一清单登记和签批回执，检查授权范围是否一致。"),
)


def _duration(value):
    return valid_time(value) and value < 10**9


def _preapproval(row, before):
    """Partition rounded offsets once. Unknown or crossed boundaries stay unsplit."""
    ms = round(before * 1000)
    split = row.get("to_review_s")
    if _duration(split) and split <= before:
        reviewed = round(split * 1000)
        return [reviewed, ms - reviewed, 0], [0] * 5
    marks = row.get("approval_marks_ms")
    unknown = [0, 0, ms], [0] * 5
    if not isinstance(marks, dict):
        return unknown
    first, last, start, registered = (marks.get(k) for k in
                                     ("first_decision", "last_decision", "handoff", "registered"))
    def valid(a, b):
        return type(a) is type(b) is int and 0 <= a <= b <= ms

    reviews, service = valid(first, last), valid(start, registered)
    if reviews and service and last > start:
        return unknown
    known = [first if reviews else 0, last - first if reviews else 0,
             start - last if reviews and service else 0,
             registered - start if service else 0, ms - registered if service else 0]
    return [0, 0, ms - sum(known)], known


def _cycle(row):
    if not isinstance(row, dict) or not isinstance(row.get("timing"), dict):
        return None
    before, start, gap, run = (row.get(k) for k in ("preapproval_s", "approval_to_start_s", "gap_s", "elapsed_s"))
    phases = [row["timing"].get(k) for k in STAGES]
    if (not all(_duration(x) for x in (before, start, gap, run, *phases)) or run <= 0
            or abs(before + start - gap) > .0011 or abs(sum(phases) - run) > .0011):
        return None
    pre, extra = _preapproval(row, before)
    return pre + [round(x * 1000) for x in (start, *phases)] + extra


def _delays(data):
    if not isinstance(data, dict):
        return ""
    n, mid, pending, oldest = (data.get(k) for k in ("n", "median_s", "pending", "oldest_s"))
    details = ""
    if type(n) is int and 0 < n < 10**6 and _duration(mid):
        details = f"近一小时本机子任务完成到验收登记共 {n} 项，中位 {mid:.1f} 秒。"
    if type(pending) is int and 0 < pending < 10**6 and _duration(oldest):
        details += f"{pending} 项尚无登记，最早已等 {oldest:.0f} 秒。"
    if details:
        details += "该等待可与研究重叠，单列。"
    return details


def _preparation(at, state):
    if not isinstance(state,dict) or state.get("at") != at:
        return ""
    files, ready, invalid = (state.get(k) for k in ("files","ready","invalid"))
    if not (all(type(n) is int and 0 <= n <= 10**6 for n in (files,ready,invalid))
            and ready+invalid == files):
        return ""
    if not files:
        return "候选目录暂无未登记的备题文件。"
    return f"候选文件 {files} 份，离线预检通过 {ready} 份，未通过 {invalid} 份。仍需核对数学独立性和授权。"


def assess(at, cadence, delays=None, preparation=None):
    """Replay only validated numeric evidence. Never reuse free-form patrol messages."""
    if not valid_time(at) or not isinstance(cadence, dict) or cadence.get("at") != at:
        return None
    recent = cadence.get("recent")
    if not isinstance(recent, list):
        return None
    rows, totals = [], [0] * len(LABELS)
    for row in recent[:4]:
        parts = _cycle(row)
        if parts is not None:
            rows.append(row)
            totals = [a + b for a, b in zip(totals, parts)]
    probe = int(at // 1800) % len(PROBES)
    total = sum(totals)
    data = dict(at=at, cycles=len(rows), seconds=total/1000, probe=probe,
                parts=[dict(label=LABELS[i], seconds=totals[i]/1000)
                       for i in (0, 1, 8, 9, 10, 11, 12, 2, 3, 4, 5, 6, 7) if totals[i]],
                blind_spot=_delays(delays) + "每半小时换一项检查。" + PROBES[probe])
    prepared = _preparation(at,preparation)
    if not total:
        return dict(data, focus="evidence", owner="平台工程部", finding="还没有时间边界齐全的相邻批次。",
                    action=prepared+"核对上一批终态、本批批准、实际首发及各稿审的收件时刻。",
                    check="只有分段和与完整周期吻合才计算占比。", comparison="缺少时间戳不能记作零等待。")
    largest = max(range(len(totals)), key=totals.__getitem__)
    owner, action, check = TRIALS[largest]
    finding = f"占时最多的是{LABELS[largest]}，占 {100*totals[largest]/total:.1f}%。"
    if largest < 3 or largest >= 8:
        finding += "这是两个时间点的间隔，可能包含多项工作。"
    last = rows[0]
    finish = last["timing"]
    solo = finish.get("solo_tail_s")
    trial = "stage_" + str(largest)
    if _duration(solo) and 0 < solo <= last["elapsed_s"] and type(finish.get("solo_failed")) is bool:
        failed = finish["solo_failed"]
        finding += f"最近完整周期最后一路独占 {solo:.2f} 秒" + ("后失败。" if failed else "。")
        if failed:
            action += "另将后续开放问题缩小到一个可核对的引理，保留失败回执，不重发。"
            check += "同时跟踪失败数与最后一路独占时长。"
            trial += "_failure"
    comparison = f"最近完整周期的批间间隔 {last['gap_s']:.3f} 秒，批内 {last['elapsed_s']:.3f} 秒。"
    busy = last.get("other_busy_s")
    if _duration(busy) and 0 < busy <= last["preapproval_s"]:
        comparison += f"获批前另有批次在途至少 {busy:.3f} 秒，重叠时间不重复累计。"
    if len(rows)>1:
        earlier = median(r["gap_s"] for r in rows[1:])
        comparison += f"此前 {len(rows)-1} 个完整周期间隔中位 {earlier:.3f} 秒。"
        previous = rows[1]
        old_solo = previous["timing"].get("solo_tail_s")
        if (_duration(old_solo) and old_solo <= previous["elapsed_s"]
                and previous["timing"].get("solo_failed") is True and _duration(solo)
                and solo <= last["elapsed_s"]):
            comparison += f"上一完整周期末路独占 {old_solo:.2f} 秒后失败，本次独占 {solo:.2f} 秒。"
    comparison += "题目和批量有差异，只有同输入复验且质量不降才认定工程提速。"
    return dict(data, focus=trial, owner=owner, finding=finding+prepared, action=action, check=check, comparison=comparison)
