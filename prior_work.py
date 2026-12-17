"""Shared offline bibliography and SAT campaign starting point. No dispatch."""

import argparse
import csv
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent


def catalog():
    rows = []
    for name in ("literature.tsv", "frontier.tsv"):
        with (BASE / "dashboard" / name).open(encoding="utf-8") as file:
            rows.extend(csv.DictReader(file, delimiter="\t"))
    return rows


def objective():
    reuse = [
        f"{row['authors']} ({row['year']}): {row['known']} {row['limit']} {row['url']}"
        for row in catalog()
        if (
            row["group"] == "结构与后门"
            and row["status"] in ("直接复用", "相近模型", "综述")
        )
        or row["status"] == "本机已试"
        or row["url"].endswith(("1112.2310", "2501.06452"))
    ]
    question = """研究宽度至多五的固定成本 b 和自适应高度 h。只探索比本地书面上界更强且与已知下界相容的界，或明确指出前人论证中的具体缺口。先对照模型，说明借用的结论和仍缺的一步。不得把重现已有结果当作发现。
本地尚未完整形式化的结果：最坏比值至少 276/53，至多 199/20（书面推导及有理数核验）。请优先测试尚未证实的猜想 5b ≤ 49h 或定位障碍。禁止组件拆分，按最坏查询次数计费。已知 b ≤ 4h 和 b ≤ 5h 均被反例排除。局部推导：只在四或五项子句中统计正反均出现的变量，在五项子句中共现就连边。可四色时 b ≤ 5h−4 (h>0)。用五行，四列的 1 分别位于第 1 和第 i 行 (2≤i≤5)，其他单符号变量取假文字值。每个三元组外的条件可在某行同时为假，所以相应路径命中它。候选反例应在不可四色部分搜寻。对任意合法五色着色，五项子句中两混用变量同时为假的颜色取值对在 40 种中必须至少出现 36 种，才可能超过五倍。此为本地推导，需独立核对。对五核心，五行最多覆盖 40 个二元条件中的 38 个。用 tools.guard_cover.certificate 筛选，恰需 36 种条件时，91,390 组集合中仅 60 组未排除。用 tools.flower_search.minimum 和可行固定集核验 b。上界方面从 WIDTH_ROUNDING3 的公共赋值和二点相关估计继续。不要将一次贪心着色失败当作不可着色的证明。
已有工作与边界：
"""
    return {"kind": "sat", "width": 5, "question": question + "\n".join(reuse)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--objective", action="store_true")
    parser.add_argument("terms", nargs="*")
    args = parser.parse_args()
    if args.objective:
        print(json.dumps(objective(), ensure_ascii=False, indent=2))
    else:
        for record in catalog():
            if all(
                term.casefold() in " ".join(record.values()).casefold()
                for term in args.terms
            ):
                print(" · ".join(record.values()))
