# P vs NP 选题前的本地资料查询

以下为 2026 年 12 月 16 日洛杉矶 16:23 的本机快照。在项目根目录运行下列只读查询。

```bash
python3 -B -m tools.research_outcomes --direction proof-front --kind refutation
python3 -B -m tools.opengoat --search HilbertFunction
python3 -B -m tools.thinker_evidence Frege HilbertFunction LocalOmission Clique --limit 2 --json
```

**先查判停。** [研究结论索引](../tools/research_outcomes.py)每次读取方向、方向复审和已核对的假设处置。多词取交集。本次收录探索失败 23 项、缺失条件 22 项、限定反驳 21 项。另有 4 项列入 `incomplete`，须回查 `fr-overlap`、`rk-and`、`tr-glue`、`tr-small` 的原审计。失败或改派本身不能反驳命题。

**再查六库。** [thinker_evidence](../tools/thinker_evidence.py) 对每个词独立作字面子串匹配，`sources.*.hits` 在每库每词限量前统计。按 `citations` 核对出处、证据等级和范围。遇到 `partial` 查缺件，`unavailable` 表示无法计数。下表的零命中仅限已检索字段。

| 本地库 | Frege | HilbertFunction | 实际覆盖 |
| --- | ---: | ---: | --- |
| 研究结论 | 21 | 0 | 上述 66 项，状态为 `partial` |
| 本所 Lean | 0 | 0 | [当前镜像](../tools/theorem_library.py) v1.11.0，14 项作品，200 个审计目标按规范名去重为 188 个 |
| 定理图谱 | 0 | 0 | 既有节点、陈述、适用范围及相应缺口 |
| [人工核读](knowledge-sources.json) | 6 | 0 | 29 条已核读范围记录 |
| [arXiv 题录](../dashboard/arxiv.json) | 17 | 0 | 12 月 15 日快照，14,725 条元数据 |
| OpenGoat | 0 | 0 | 同次查询 `Clique` 命中 39 个文件 |

**OpenGoat。** `~/.cache/math_research/opengoat/sources.sqlite3` 中 `snapshot(revision,toolchain)` 1 行，与裸仓库引用一致，固定提交 `4db4bf951404b36631eab8311508cfb712268273`，Lean 4.36.0。`source(path,blob,preview)` 共 148,623 行，限 `lean/PEqualNP/` 下的 Lean 文件，148,482 行有预览。仅查路径及最多 4,096 字符的声明行预览，`Outside/` 仅取指定命名空间定理。单库最多返回 30 条。每日 04:23 自动检查上游。采纳前核读固定版本原文、依赖和署名，独立复编。

**[图谱](THEOREM_GRAPH.md)。** `.lab/theorem-graph.sqlite3` 的 `node` 存 265 个节点，来自经典资料 29 个、本所 Lean 188 个和五个历史窗口 48 题。按 `source,url` 回查。`edge` 共 304 条，只有 37 条 `implies` 可串联，另有 192 条 `uses` 和 75 条 `reference`。`gap` 单列 50 项。另有 `topic/member`、`research/route`、`totals` 和全文索引 `lookup`。查询读取现有快照，不触发重建。

**选题边界。** [自动采集](FINDINGS_WATCH.md)约每五分钟检查 arXiv、ECCC 和四个 GitHub 路径，16:23 共 27 条线索。六库查询不直接搜索这批实时线索。零命中不能证明新颖。由思考岗和主审对照前提、缺口、判停和独立性，按[共享池流程](HYPOTHESIS_POOL.md)排序。查询不自动选题、派单或加分。
