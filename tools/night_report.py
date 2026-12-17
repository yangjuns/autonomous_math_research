"""Read local receipts once and replace the private night-watch report atomically."""
import http.client
import json
import os
import sqlite3
import tempfile
import time
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import agent_monitor
import backup
import cloud_office
import funding
from lab import shift
from monitor import ledger, proof_snapshot
from research_updates import resident_activity
from tools import literature_watch, reference_desk
from tools.research_pipeline import CASES, task_id
from tools.research_successors import DEPTH, WRITERS, proposal_check

BASE = Path(__file__).resolve().parents[1]
BACKUPS = Path.home() / ".local/share/math-research"
START = 1797414204.459519
SPENT, HELD = 80_020_376_600, 46_516_960_000
LIMIT = 900_000_000_000
EXTENDED_LIMIT = 916_000_000_000
SHIFT_END = 1797502256
LA = ZoneInfo("America/Los_Angeles")
BAD_DATA = (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError)


def stamp(t):
    return datetime.fromtimestamp(t, LA).strftime("%m-%d %H:%M:%S")


def local_api(path):
    # Do not follow redirects or use environment proxies.
    conn = http.client.HTTPConnection("127.0.0.1", 8765, timeout=5)
    try:
        conn.request("GET", "/api/" + path)
        response = conn.getresponse()
        if response.status == 200:
            data = json.load(response)
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return {}


def proof_lines(proof, pace):
    f = proof["forecast"]
    at = datetime.fromisoformat(proof["at"])
    basis = "全程复核实测" if f["points"] else "泊松模型与 Jeffreys 先验粗估，高度不确定"
    lines = [f"最终证明复核进度 **{f['points']:g}%**。每推进 1 个百分点预计需要 "
             f"{f['days_per_point']:,.2f} 天、{f['usd_per_point']:,.2f} 美元 API 费用。"
             f"预计剩余 {f['remaining_days']:,.2f} 天、{f['remaining_usd']:,.2f} 美元 API 费用。",
             f"{stamp(at.timestamp())} 复核，以上四项采用{basis}。实测每天 "
             f"{proof['daily_points']:.5g} 个百分点，速度 {proof['speed_score']:.5g} 分。"]
    if pace and (pace.get("reviewed_at") != proof["at"] or pace.get("forecast") != f):
        lines.append("两处进度读数不同，暂以证明复核快照为准。")
    return lines


def shift_limit(data):
    """Validate the signed base for existing grants, independently of the aggregate."""
    cap = data.get("cap_nusd")
    if type(cap) is not int or data.get("start") != int(START):
        return None
    if "aggregate_policy" in data:
        try:
            shift.total_limit(data)
        except BAD_DATA:
            return None
    if cap == LIMIT and "extension" not in data:
        return cap
    if (cap == EXTENDED_LIMIT and data.get("extension") == "pro-review-20261216"
            and data.get("end") == SHIFT_END):
        return cap
    return None


def retirement(path, now, start, end, **identity):
    """Require an explicit matching stop receipt. Unreadable markers fail closed."""
    if not os.path.lexists(path):
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError("invalid retirement record")
    data = json.loads(path.read_bytes())
    if (not all(v and data[k] == v for k, v in identity.items())
            or type(data["active"]) is not int or data["active"] != 0
            or type(data["at"]) not in (int, float) or not start <= data["at"] <= min(end, now+5)):
        raise ValueError("unmatched retirement record")
    return data["at"]


def qwen_retired(folder, job, now):
    return retirement(folder / "retired-qwen.json", now, job["started"], job["expires"],
                      instance=job["instance_id"], model="Qwen3-4B")


def carbon_retired(lab, now):
    path = lab / "night-watch/retired-carbon.json"
    if not os.path.lexists(path):
        return None
    key = json.loads((lab / "strong-office.json").read_bytes())
    if not isinstance(key, str) or not shift.INVOICE.fullmatch("funding/" + key):
        raise ValueError("invalid carbon batch")
    return retirement(path, now, int(START), SHIFT_END, key=key)


def pro_lines(lab, budget):
    path = lab / "pro-review.json"
    if not path.exists():
        return ["新批次尚无审批回执，无法确认是否在途。"]
    try:
        key = funding.read(path)
        folder, plan = funding.load(lab / "funding", key)
        approval = funding.read(folder / "decision.json")
        if (approval["key"] != key or approval["state"] != "approved"
                or plan["provider"]["model"] != "gpt-6.3-astra"
                or not approval["cap"] == plan["cap"] == EXTENDED_LIMIT - LIMIT
                or plan["cap"] != budget["claims"].get("funding/" + key)):
            raise ValueError
        spent, held, calls = ledger(folder / "trial")
        if min(spent, held) < 0 or spent + held > plan["cap"] or calls > plan["max_calls"]:
            raise ValueError
        return [f"GPT-6.3 Astra 运营审查账本有 {calls} 笔调用，登记 {spent/1e9:,.6f} 美元，"
                f"预留 {held/1e9:,.6f} 美元。已计入 API 总账，调用数不代表完成数。"]
    except BAD_DATA + (sqlite3.Error,):
        return ["告警，GPT-6.3 Astra 新批次的审批、额度或账本无法匹配。"]


def allocation(lab, now, fin, data=None):
    if data is None:
        data = json.loads((lab / "shift-budget.json").read_bytes())
    claims = data["claims"]
    base_cap = shift_limit(data)
    if (base_cap is None or not isinstance(claims, dict)
            or not all(shift.INVOICE.fullmatch(k) and type(v) is int and v > 0 for k, v in claims.items())):
        return ["告警，预算限制与值守安排不符。"]
    used = sum(claims.values())
    limit = shift.total_limit(data)
    if limit is None:
        lines = [f"本班次逐笔审批，不设合并上限。各笔占用额度合计 {used/1e9:,.2f} 美元，班次截至 {stamp(data['end'])}。"]
    else:
        lines = [f"本班次合并上限 {limit/1e9:,.2f} 美元。预算记录已占用 {used/1e9:,.2f} 美元，限制截至 {stamp(data['end'])}。"]
    if base_cap == EXTENDED_LIMIT:
        lines.append("含 GPT-6.3 Astra 新批次扩容 16.00 美元，历史批次上限不变。")
        lines += pro_lines(lab, data)
        if data.get("cloud_verification"):
            lines.append("64 核未获全局配额，原申请保留。独立核验机费用按云账单另计。")
    if not data["start"] <= now < data["end"] or (limit is not None and used > limit):
        lines.append("告警，当前不在限额有效期内或已超额。")
    if fin:
        caps = [b.get("cap") for b in fin["batches"] if b["at"] >= START]
        if not all(type(v) is int for v in caps) or sorted(caps) != sorted(claims.values()):
            lines.append("批准记录与预算占用未对齐，需核查未完成的审批或漏记。")
    completed, total = set(), set()
    ledger_batches = ledger_calls = pending = 0
    for key in claims:
        if key.startswith("funding/"):
            folder = lab / key
            try:
                answers = json.loads((folder / "summary.json").read_bytes())["answers"]
                operations = {a["operation"] for a in answers}
                returned = {a["operation"] for a in answers if a["state"] == "unverified" and a.get("result")}
            except BAD_DATA:
                # The strong office records calls directly, without a batch summary.
                # Never infer completed answers from settlement or add costs to finances.
                try:
                    _, _, calls = ledger(folder / "trial")
                except (sqlite3.Error, OSError, ValueError):
                    pending += 1
                else:
                    ledger_batches += 1
                    ledger_calls += calls
            else:
                total.update(operations)
                completed.update(returned)
    if total:
        lines.append(f"有汇总的外部 API 批次按调用去重，已返回 {len(completed)}/{len(total)} 份，回复需独立核验。")
    if ledger_batches:
        lines.append(f"另有 {ledger_batches} 批按 API 账本统计，共 {ledger_calls} 次调用记录，含未结算项。"
                     "调用记录不计作已返回的答复。")
    if pending:
        lines.append(f"另有 {pending} 个外部 API 批次缺完整汇总，调用账本也无法读取，请核查收件。")
    return lines


def money(fin, limit=LIMIT):
    new = [b for b in fin["batches"] if b["at"] >= START]
    lines = [f"API 累计登记 {fin['spent']/1e9:,.6f} 美元，较交接时变化 {(fin['spent']-SPENT)/1e9:+,.6f} 美元。"
             f"未结算预留 {fin['held']/1e9:,.6f} 美元，变化 {(fin['held']-HELD)/1e9:+,.6f} 美元。"]
    if any(type(b.get("cap")) is not int or b["cap"] <= 0 for b in new):
        lines.append("告警，新增批次上限缺失或异常，无法核对额度。")
    else:
        cap = sum(b["cap"] for b in new)
        lines.append(f"新批准 API 和云机共 {len(new)} 批，批准上限合计 {cap/1e9:,.2f} 美元。"
                     + ("**告警，超出合并上限。**" if limit is not None and cap > limit else ""))
    for b in new:
        if b["kind"] == "API":
            cap_text = f"上限 {b['cap']/1e9:.2f} 美元，" if type(b.get("cap")) is int else ""
            lines.append(f"- {stamp(b['at'])} 外部 API {cap_text}登记 {b['spent']/1e9:.6f} 美元，"
                         f"预留 {b['held']/1e9:.6f} 美元。"
                         + ("**告警，登记与预留之和超出批准额度。**"
                            if type(b.get("cap")) is int and b["spent"]+b["held"] > b["cap"] else ""))
    totals = fin["institute"]
    for key, label in (("vm", "云机"), ("backup", "备份")):
        if totals.get(key) is not None:
            lines.append(f"{label}累计估价 {totals[key]/1e9:,.4f} 美元，另计。")
    lines.append("批准额度、预留和实付不能相加。云服务估价以最终账单为准。")
    return lines


def strong_status():
    """Read historical ledger totals without consulting the old scheduler or its opinions."""
    from tools import strong_budget, strong_office
    key, folder, plan = strong_office.grant()
    decision = funding.read(folder / "decision.json")
    count, spent, held, breach = strong_office.ledger(folder)
    if (decision["state"] != "approved" or decision["key"] != key or decision["cap"] != plan["cap"]
            or plan["cap"] != strong_budget.CAP or count > plan["max_calls"]
            or breach or min(spent, held) < 0 or spent + held > plan["cap"]):
        raise ValueError("unverified historical ledger")
    return dict(spent=spent / 1e9, reserved=held / 1e9, cap=plan["cap"] / 1e9)


def screened(value):
    if not isinstance(value, str) or not agent_monitor.label(value, ""):
        return ""
    # Preserve the end of recommendations without rendering embedded markup.
    return escape(" ".join(value.split())).replace("[", "&#91;").replace("]", "&#93;")


def reference_lines(data):
    if not data.get("discovery_at"):
        return []
    sources = {r["name"]: r for r in data["sources"]}
    counts = []
    for name in literature_watch.SOURCES:
        row = sources.get(name, {})
        counts.append(f"{name} {row['count']} 条" if row.get("ok") else f"{name} 无近期有效回报")
    ok = sum(bool(sources.get(name, {}).get("ok")) for name in literature_watch.SOURCES)
    lines = ["## 文献与代码线索",
             f"{data['discovery_at']} 检索，{ok}/{len(counts)} 个来源有近期有效回报。"
             f"已缓存线索按规范链接和题名去重后共 {data['total']} 条，本地文献库未收录 {data['fresh']} 条，"
             f"题名匹配研究方向 {data['matches']} 条。线索仍需核对适用条件，不计入证明进度。",
             "本次各来源回报为 " + "、".join(counts) + "。"]
    if ok and type(data.get("added")) is int:
        lines.append(f"本轮新采集且馆藏未收录 {data['added']} 条。仅统计本轮有回报的来源。")
    for row in data["items"][:5]:
        url, source = row["url"], row["source"]
        title = screened(row["title"])
        if (not title or reference_desk.REJECT.search(title) or source not in literature_watch.SOURCES
                or not reference_desk.valid_url(url) or not url.isprintable()):
            continue
        known = "已收录" if row["known"] else "未收录"
        lines.append(f"- [{title}]({url}) · {source} · {known} · {screened(row['topic'])}")
    return lines


def patrol_lines(data, history):
    state = "在线" if data["online"] else "回报过期或缺失"
    lines = ["## 实际并行与巡检",
             f"巡检{state}，已检查 {data['checks']} 次。"
             + (f"最近检查 {data['checked']}。" if data.get("checked") else "")]
    if "average" in data:
        lines.append(f"最近 {data['seconds']} 秒，Gemini 调用账本实测平均并发 {data['average']:.2f} 路，"
                     f"峰值 {data['peak']} 路，12 席利用率 {data['utilization']:.1f}%。"
                     f"历史调度与专家审稿或独立复核同时进行 {data['overlap']:.1f} 秒。")
    if change := data.get("since_change"):
        lines.append(f"分流后 {change['seconds']} 秒，平均在途 {change['average']:.2f} 路，"
                     f"峰值 {change['peak']} 路。包括空闲时间，任务不同，不能推断证明提速。")
    if flow := data.get("flow"):
        lines.append(f"未派 {flow['available']} 份，缺审 {flow['missing']} 份。双审齐备 {flow['paired']} 份，"
                     f"其中双方退回 {flow['returned']} 份，双方建议复验 {flow['agreed']} 份。"
                     f"按原回执找回 {flow['restored']} 份审查意见。{flow['note']}")
    if vm := data.get("vm"):
        qc = f"，运营质控在途 {vm['qc']} 路" if 'qc' in vm else ''
        lines.append(f"云机研究在途 {vm['research']} 路{qc}。")
    if note := screened(data.get('intake')):
        lines.append(note)
    if org := data.get('organization'):
        if not org.get("online"):
            lines.append("每 2 分钟组织巡查回报已过期或缺失。以下为历史复盘记录。")
        elif patrol := org.get("patrol"):
            def count(field, unit):
                n = patrol.get(field)
                return f"{n} {unit}" if type(n) is int and n >= 0 else "未知"
            lines.append(f"每 2 分钟组织巡查，今日已查 {count('today_checks', '次')}，跳过重复深审 {count('saved', '次')}。"
                         f"最近采样中云机研究 {count('research', '路')}，运营质控 {count('qc', '路')}，"
                         f"外部 API {count('api', '路')}。")
            lines.append(f"今天常驻研究交付 {count('completed', '个会话')}，最近一小时 {count('recent', '个')}。"
                         f"今日双审 {count('paired', '份')}，双方退回 {count('returned', '份')}，"
                         f"已核验独立论文 {count('papers', '篇')}。")
            level = "已升级跟踪" if patrol.get("escalated") is True else "继续跟踪"
            lines.append(f"{screened(patrol['status'])}，连续 {count('streak', '次')}，{level}。"
                         f"由 {screened(patrol['owner'])} 负责。{screened(patrol['action'])}"
                         f"复验时核对以下条件。{screened(patrol['verify'])}")
        checks=org['integrity']
        if checks['total'] is None:
            lines.append("历史复核回执暂时无法核对。")
        else:
            lines.append(f"组织复盘第 {org['rounds']} 次，最近检查 {org['at']}。双退 {checks['total']} 份，"
                         f"核对同稿双回执 {checks['verified']} 份，可追溯云机原审 {checks['original']} 份。"
                         "回执一致不证明评语正确。")
        lines.extend('- '+screened(t) for t in org['priorities'] if screened(t))
    for key, label in (("alerts", "告警"), ("actions", "处置")):
        for detail in data[key]:
            text = screened(detail)
            if text and not text.startswith("Astra 独立 API"):
                lines.append(f"- {label} · {text}")
    if isinstance(history, list) and history:
        lines.append("**最近巡检变动**")
        for change in reversed(history[-5:]):
            try:
                if text := screened(change.get("text")):
                    lines.append(f"- {stamp(change['at'])} · {text}")
            except BAD_DATA:
                lines.append("- 该条巡检记录无效。")
    return lines


def watch_lines(base):
    # watch_status is bound to the live ledger and has no alternate-root parameter.
    if base.resolve() != BASE:
        return []
    folder = base / ".lab/night-watch"
    lines = []
    if any((folder / name).is_file() for name in ("guard.json", "references.json", "organization.json")):
        try:
            from tools import watch_status
            from tools.institute_review import read as organization
            data = watch_status.report()
            org = organization()
            if not data and org:
                data = dict(online=False, checks=0, alerts=[], actions=[])
            if data:
                data['organization']=org
                history = watch_status.load("guard.json").get("history", [])
                lines += patrol_lines(data, history)
                lines += reference_lines(data)
            else:
                lines.append("巡检与文献回报不可用，请核对最近一次收件。")
        except BAD_DATA + (ImportError, sqlite3.Error):
            lines.append("巡检或文献记录异常，请核对最近一次收件。")
    return lines


def astra_lines(base):
    lines = ["## ChatGPT Astra", "ChatGPT Astra 用于本轮 Codex 工程复核，不计入常驻人员或云机在岗数。"]
    astra = base / ".lab/night-watch/astra-status.json"
    if astra.is_file():
        try:
            snapshot = json.loads(astra.read_bytes())
            state, active = screened(snapshot["state"]), snapshot["active"]
            if (not state or type(active) is not int or active < 0 or
                    type(snapshot["at"]) not in (int, float) or snapshot["at"] <= 0):
                raise ValueError
            lines.append(f"**Astra 独立 API**　{stamp(snapshot['at'])} 回报，{state}，"
                         f"回报时在途 {active} 路。单独统计，不计入 Gemini 并发或云机在岗数。")
        except BAD_DATA:
            lines.append("Astra 独立 API 回报异常，无法确认在途数。")
    else:
        lines.append("Astra 独立 API 暂无状态回报，无法确认在途数。")
    return lines


def receipts(archive, started, intake=None):
    """Bind each result to its assigned post and prerequisites, ignoring retired attempts."""
    rows = {r["id"]: r for r in archive["sessions"] if r["id"].startswith("resident/next-pipe-")
            and "/attempt/" not in r["id"]}
    counts, details = Counter(), []
    for idx, (topic, label, author, reviewer, *_) in enumerate(CASES):
        writer = next(w for w in WRITERS[idx % len(WRITERS):] + WRITERS if w not in (author, reviewer))
        audited = {}
        for n in range(2 * (DEPTH + 1)):
            after = started if n < 2 else audited.get(n - 2)
            stages = [("solve", author, "推导"), ("audit", reviewer, "审稿")]
            if n >= 2:
                stages.insert(0, ("propose", writer, "提题"))
            ids = [f"resident/{task_id(topic, n, stage)}/{owner}" for stage, owner, _ in stages]
            items = [rows.pop(i, None) for i in ids]
            if not any(items):
                continue
            outcome = None
            for k, (r, (stage, _, action)) in enumerate(zip(items, stages)):
                if not r:
                    outcome = f"未见{action}" if not any(items[k+1:]) else "缺前件"
                    break
                if after is None or not after <= r["start"] <= archive["at"]:
                    outcome = "前件或时序异常"
                    break
                if r["state"] != "done":
                    outcome = action + ("中" if r["state"] == "running" else "失败或中断")
                    break
                report = r.get("report")
                if (not isinstance(report, str) or not report.strip() or type(r.get("end")) not in (float, int)
                        or not r["start"] <= r["end"] <= archive["at"]):
                    outcome = action + "缺有效回执"
                    break
                after = r["end"]
                if after >= START:
                    counts[action] += 1
                if stage == "propose":
                    reason,accepted=proposal_check(report.strip())
                    if intake is not None:
                        intake[reason]+=1
                    if not accepted:
                        outcome = "停止接力（" + {
                            "abstained": "主动判停", "lines": "行数不符", "fields": "字段或长度不符",
                            "claim": "未匹配命题关键词", "stop": "未匹配判停关键词",
                            "filtered": "内容或长度过滤", "empty": "无正文"
                        }[reason] + "）"
                        break
                if stage=="solve" and n>=2 and intake is not None:
                    intake['advanced']+=1
            if outcome is None:
                if items[-1]["report"].strip().rstrip("。！. ") not in ("停", "停止", "终止", "判停"):
                    audited[n] = after
                if after < START:
                    continue
                outcome = "两岗已交，待验收"
            elif all(not r or (r.get("end") and r["end"] < START) for r in items) and items[-1]:
                continue
            details.append(f"- {label} {n+1}（{author} → {reviewer}）{outcome}")
    lines = [f"交接后已收提题 {counts['提题']} 份、推导 {counts['推导']} 份、独立审稿 {counts['审稿']} 份。"
             "只核对岗位、时序与非空回执。交稿不代表数学结论通过验收，不计入证明进度。"]
    if rows:
        lines.append(f"另有 {len(rows)} 条未匹配指定岗位或题号，未计入。")
    return lines + details


def health(job, mirror, archive, now):
    end, at = job["expires"], mirror["at"]
    live = (job["state"] == "running" and job.get("instance_id") and job["started"] <= at
            and -5 <= now-at <= 35 and now < end)
    lines = [f"云机最近回报 {stamp(at)}，预计 {stamp(end)} 到期。"
             "桌面离线会中断收件，云机删除后无法回收尚未同步的结果。"]
    if not live:
        lines.append("云机回报失效或租期结束，当前在岗和排队人数未知。下列仅为最近收件记录。")
    else:
        running = [r for r in mirror["sessions"] if r["state"] == "running" and r["end"] is None]
        late = sum(now - r["start"] > 1235 for r in running)
        research, qc = resident_activity(running, job["started"], at, now)
        active = {key.rsplit("/", 1)[-1] for key in research}
        operators = {key.rsplit("/", 1)[-1] for key in qc}
        pool = mirror.get("pool") or {}
        queued = pool.get("queued")
        queue = f"共用队列排队 {queued} 项" if type(queued) is int and queued >= 0 else "共用队列回报缺失"
        lines.append(f"值守机研究在岗 {len(active)} 人，运营质控在岗 {len(operators)} 人，"
                     f"{queue}，超时未结 {late} 项。")
    if now >= end - 1200:
        lines.append("已进入停止接收研究任务的时段，请核对结果回收情况。")
    if {r["id"]: r["state"] for r in mirror["sessions"]} != {r["id"]: r["state"] for r in archive["sessions"]}:
        lines.append("镜像和归档状态不同，等待下一次同步。")
    return lines


def backups(path, now):
    lines = []
    for name, label, error in (("local", "本地", "capture"), ("confirmed", "云端已确认", "sync")):
        errors = []
        if (path / (error + ".error")).exists():
            errors.append("采集" if name == "local" else "同步")
        if name == "confirmed" and (path / "drill.error").exists():
            errors.append("恢复演练")
        failure = "最近一次操作报错（" + "、".join(errors) + "）" if errors else ""
        try:
            data = json.loads((path / (name + ".json")).read_bytes())
            if name == "confirmed":
                data = backup.latest_confirmed(data)
            at = backup.covered_at(data)
            age = now - at
            state = "正常" if 0 <= age < 300 else "延迟" if 300 <= age < 600 else "异常"
            lines.append(f"{label}备份覆盖至 {stamp(at)}，{failure or state}。")
        except BAD_DATA:
            lines.append(f"{label}备份无有效记录" + (f"，{failure}。" if failure else "。"))
    return lines


def build(base=BASE, backup_dir=BACKUPS):
    status = local_api("status")
    now = time.time()
    lines = [f"# P vs NP 夜间巡检 · {stamp(now)} 洛杉矶时间"]
    try:
        lines += proof_lines(status["proof"], {})
    except BAD_DATA:
        lines += proof_lines(proof_snapshot(json.loads((base / "dashboard/proof.json").read_bytes())), {})
        lines.append("状态接口不可用，复核数据取自本地证明记录。")
    lines.append(f"## 费用与预算 · {stamp(START)} 交接")
    limit = None
    try:
        budget = json.loads((base / ".lab/shift-budget.json").read_bytes())
        if shift_limit(budget) is not None:
            limit = shift.total_limit(budget)
        lines += allocation(base / ".lab", now, status.get("finances"), budget)
    except BAD_DATA:
        lines.append("告警，无法核对本地预算限制和额度占用。")
    try:
        lines += money(status["finances"], limit)
    except BAD_DATA:
        lines.append("费用数据不可用，无法确认预算余量。")
    lines.append("## 历史 API 结算")
    try:
        retired = carbon_retired(base / ".lab", now)
        if retired:
            lines.append(f"Gemini 4 Carbon 已于 {stamp(retired)} 主动停用。原批次不再派单，保留历史结算和预留。")
        else:
            lines.append("Gemini 4 Carbon 停用回执缺失，不恢复旧批次。")
        office = strong_status()
        if office:
            lines.append(f"历史批次 API 登记 {office['spent']:,.6f} 美元，预留 {office['reserved']:,.6f} 美元，"
                         f"批准上限 {office['cap']:,.2f} 美元。以上为 API 总账分项，不重复加总。")
        else:
            lines.append("停用批次的费用明细暂时无法核对。")
    except BAD_DATA + (ImportError, sqlite3.Error):
        lines.append("历史 API 批次的停用记录或费用明细暂时无法核对。")
    lines += watch_lines(base)
    lines += astra_lines(base)
    lines.append("## 云机记录与备份")
    lines += backups(backup_dir, now)
    try:
        folder, _, job = cloud_office.lease(base / ".lab/cloud-trial")
        retired = qwen_retired(folder, job, now)
        archive = json.loads((folder / "archive.json").read_bytes())
        if retired:
            lines.append(f"Qwen3-4B 已于 {stamp(retired)} 主动停用，停用时在途 0 项。以下只列历史回执。")
        else:
            mirror = json.loads((folder / "mirror.json").read_bytes())
            lines += health(job, mirror, archive, now)
        lines.append("## 各题收件与待验收记录")
        lines += receipts(archive, job["started"])
    except BAD_DATA:
        lines.append("值守机租约、镜像或归档缺失或异常，请检查收件。")
    return "\n\n".join(lines).replace("\n\n- ", "\n- ") + "\n"


def publish(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as tmp:
        try:
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    publish(BASE / ".lab/night-watch/report.md", build())
