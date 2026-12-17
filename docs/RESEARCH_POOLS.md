# 五池后台研究

从 2026 年 12 月 16 日起，新题由本机 WSL 用户服务 `math-research-pools.service` 负责。服务由 systemd 启动，Python 调度器和 SQLite 队列在本机，新签批的阶段 3 筛题使用远端 GPT-5.4 mini high。提题、研究、整稿复审和 Lean 池两次模型请求继续使用 GPT-6.3 Astra max。每次只发脱敏后的数学输入，没有工具权限。WSL 和用户服务需要保持运行。关闭 Codex 会话不影响已运行的服务。WSL 停止期间没有本地调度和收件。

[实时流程图](http://127.0.0.1:8765/architecture#research-flow)每秒读取调度快照。流动圆点表示相邻组件同时活跃，队列有待领项时算活跃，知识库只在近期有核实的入库记录时点亮反馈。暂停、失联、空队列或没有执行中任务会停止相应连线的动画。实际交接与失败时刻单独显示，圆点数量不代表请求数或传输速度。

点击任一节点即可读取该阶段最多三条实际问题及已有结论。队列优先展示正在排队的题目，已出队的题目标明为历史记录。弹窗保留打开时的内容，重新打开可读取最新样本。形式化、编译和语义审计只展示送验的问题与研究结论，时间取形式化回执时间。模型回复可能被后续核验否决，知识库只展示当前可核实的入库记录。查看样本不会派发任务。

## From a proposal to the next question

New research messages use English. Stage 3 can reject a valid proposal only with at least 90% self-reported confidence, a specific defect, an exact quotation and an unambiguous explanation. A weak objection sends the question to the queue at priority 1. Input validation, duplicate and safety checks still apply. Stage 6 and Lean verification retain their independent acceptance criteria.

1. [选题程序](../tools/pool_topics.py)使用六库索引与本所已公开的限定结论，首轮有六个方向、各四种不同前提。后继可以从已复审的研究稿或明确的退回证据改变实质前提。筛选程序检查格式、数学范围、危险输入、重复题面及历史登记。资料暂缺或者没有新依据时等待。独立的模型审查负责判断题面是否自足、有增量、可判停。
2. [调度器](../tools/research_dispatch.py)在一个进程内使用四个独立线程池。Thinker 最多 3 个提题任务。阶段 3 的 Screener 用 3 个席位筛题、判重和定优先级。Researcher 最多同时研究 10 题。阶段 6 的 Reviewer 用另外 3 个席位复审论证。筛题和终审分别按各自的到队时间取件，不借用对方席位。另有独立的 Lean 验证服务。所有席位都是并发上限。
   [原执行程序](../tools/research_pools.py)保留已冻结的工单格式、收件和恢复逻辑。新服务使用同一份私有队列和排他锁，切换时先收完在途回执。分池不增加每题调用次数，不重发历史操作。并行处理更多题目时，单位时间的费用可能增加。
3. 筛选通过的题目按 1 到 10 分由高到低领取，同分先到先领。已开始的研究优先顺序追问。单题默认四问，支持八问。完整证明或反例会提前送审，否则到最后一问送审一次。研究线程交稿后即可换题。队列少于 20 题时补题，达到 50 题时暂停。计算新提题余量时也计入提题和筛选中的任务。水位是控制目标，不能保证每时每刻有 20 个合格题。
4. 复审用独立请求核对原始命题和最后的完整论证。模型仍然相同，可能产生相关错误。未决稿不晋级，退回原因可用于构造下一问。任何模型结论都不能直接更新证明进度。只有正式独立复核后才可能改变最终证明进度。

## Lean 验证池与已验证知识库

[Lean 验证池](http://127.0.0.1:8765/architecture#flow-formalize)由单独的 [WSL 用户服务](../deploy/math-research-lean-pool.service)运行。它每十秒扫描 Reviewer 通过的结果，按题号去重，回查题面、研究稿、复审及其原始账本。它不等待论文评估、主 Agent 或桌面会话。任务和证据保存在私有目录 `.lab/lean-pool/`。初始配置为两个 API 席位，优先处理已编译的语义审核。

1. 研究池交出整稿后，Reviewer 用一次模型请求复审文字论证。通过后，Lean 验证池发起一次独立的 GPT-6.3 Astra max 请求，把确切命题或反例写成完整的 Lean 4.19.0 文件。只接收默认 Init 下的受限语法和单一目标 `Pool.result`。不支持的语法、过大文件、未完成的证明均不晋级。
2. [按需云机](CLOUD_OFFICE.md)只接收原始回执中通过静态检查的同一份源码。云机在干净目录运行 Lean 并检查实际公理依赖。此项占用云机，不占用模型席位。禁止本机运行生成代码。每单最多 30 项，按十分钟估价 0.35 美元，上限 1 美元。回读终态后释放云机。编译失败或证据不完整时不送语义审核。
3. 云端回执核实后，另一次独立模型请求逐项对照定义、量词、假设、结论和适用范围。审核模型与生成模型同型号，可能有共同误判。Lean 能验证形式化声明的推导，无法保证声明与自然语言完全等价。
4. 只有同一版本通过以上检查才进入本地已验证知识库。每次查询回查原始请求、签批、源码、云机回执和审核摘要。缺件或不匹配的条目排除。研究记录中的未证线索仍可用于出题。自动入库不改变最终证明进度，不触发论文发布，不代签正式验收。

旧版语义检查会把肯定句末尾的“，无未证明依赖。”误判为否定。知识库只对明确通过且具有该结尾的回执重新核查原始签批、同版编译及完整语义证据，其他异议仍阻止入库。重核项标有 `rechecked`。原始队列保留当时的失败记录，面板显示重核后的可检索数量。

从最终文字复审算起，成功路径共三次模型请求。含提题、筛选和研究时为研究问数加五次。Lean 验证池自身每题最多两次模型请求，合计上限 1.6384 美元，云费按独立工单登记。只读查看状态和定理可用以下命令。

```bash
python3 -B -m tools.lean_pool
python3 -B -m tools.lean_queue_refill
python3 -B -m tools.lean_knowledge --json
python3 -B -m tools.lean_knowledge --show 题号前缀
python3 -B -m tools.research_outcomes --trust lean_verified
```

`touch .lab/lean-pool/PAUSE` 仅暂停 Lean 验证池新增派发，收件继续。核清后移除该标记恢复。完整工单有截止时间，暂停不延长授权。服务重启先读取原账本，已发送且结算不明的请求保留预留，不重发。研究四池、Lean 验证池与按需云机分别有自己的队列和停止条件。

## Publication from verified knowledge

The [research pool](http://127.0.0.1:8765/architecture#research-flow) and the [publication workflow](http://127.0.0.1:8765/architecture#paper-cycle) run independently and share the verified knowledge base. The publication panel reads its own patrol snapshot from `/api/publication` even when research dispatch is offline. Each record carries its origin, collection channel and authorship. For example, an OpenGoat result fetched from GitHub retains OpenGoat as its origin and GitHub as its channel. Web, GitHub, OpenGoat and unknown sources remain reference material. Only a verified lab result can enter this branch.

1. **Collect** — Every two minutes, check verified lab entries for paper candidates.
2. **Verify** — Independently check the claim, proof and scope.
3. **Compare** — Check prior work and decide whether to draft or merge.
4. **Audit** — Verify all proofs in Lean and independently audit their meaning.
5. **Publish** — The lead agent publishes the verified version and checks the public copy.
6. **Index** — Record verified results for the next round.

The two-minute `math-research-organization.timer` runs [paper assessment](../tools/paper_impact.py) independently of the desktop. It matches the statement, scope, source and evidence to the current entry. Missing or changed evidence invalidates earlier clearance. Previous versions and old Stage 6 reviews stay in private history. `python3 -B -m tools.publication_queue` shows the local queue, including older projects. The six cards count only Stage 10 lab entries. A moving dot between cards indicates a newly observed handoff for the same version. Pending totals and held entries cannot trigger the animation.

The [publication procedure](PAPER_IMPACT.md) requires the lead agent to check independent acceptance, inspect a clean build and publish the reviewed version to the existing collection. `math-research-release.timer` reads public releases. It has no upload role. While the lead agent is offline, research and intake continue and manuscripts awaiting review or release stay queued. Revisions keep the original result ID.

## 真实费用与恢复

首次上线的六份提题请求均触及输出上限，未产生合格题面。待六份回执结清后，对尚未派发的新前提缩小提题范围，只要求给出一个极小例子和两种检验方法，求解交给研究池。原单不重发。详见[研究记录](research-log.json)。

- [签批与收件](../tools/pool_billing.py)以一条假设的完整生命周期为一笔，含提题、筛选、四或八问和末审。[新签批](../tools/screen_billing.py)将阶段 3 固定为 [GPT-5.4 mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) 的 2026-03-17 版本，推理档 high。每百万词元输入、缓存读取、输出分别为 0.75、0.075、4.50 美元。筛题预留上限 0.079872 美元，其余每次上限 0.73728 美元。普通单最多 7 次共 4.503552 美元，深究单最多 11 次共 7.452672 美元。切换前已签批的题目按原签批完成。各阶段无模型回退。逐笔核对研究关联、当前复核时点、控制器、时限、余额和严格低于 1000 美元的自动审批授权。持续运行会不断产生新单，单笔上限不代表总费用上限。
- 每单最长四小时，有日期的班次另按其截止时间取早。临近截止时不足一个请求时限就不再发送。现有逐笔授权班次结束后，只有已验证的长期逐笔授权适用于新题，旧单不续。没有授权证据、已完成最终计划或遇停止标记时暂停新增请求。
- 私有队列为 `.lab/research-pools/lab.db`，记录原始提题依据、阶段、优先级、请求及回执。`.lab/pool-approvals/` 按题目摘要定位 `.lab/funding/<key>/` 中的真实签批、计费库和传输证据。数据库持久化后才允许发起调用。重启先核对账本，已结算按原结果接续，明确从未发出的任务才可按原签批派发。存在未知费用时保留预留、停止新派发，不能通过删除队列或重发解决。
- 服务持有排他进程锁。首次启动在旧工单登记锁内生成 `.lab/research-pools/primary.json`。停止服务不会重开旧派发入口。运行中的控制器已绑定签批摘要，更新版本先停止新增派发并核清在途。

When settlement is uncertain, stop new dispatch and collect outstanding receipts. The [owner review](../tools/pool_retire.py) can permanently retire a first research request with a terminal rejection, unverified usage at the output limit, or a stream that ended after the provider acknowledged creation and processing. An interrupted stream leaves remote completion unknown. The owner must verify the exact signed request, response trace, stopped controller, absence of leases and unchanged ledger. Preserve the full reservation, breach marker and original evidence. Never retry. A review is eligible only for a terminal provider refusal after a decisive first answer. A request whose delivery is uncertain remains on hold.

## 查看和控制

在[研究流程页](http://127.0.0.1:8765/architecture#research-pools)点击“停止自动研究”，研究四池调度器下次检查时停止派发新任务，继续收取在途回执。点击“启动自动研究”会解除研究四池暂停标记，调度器仍按原授权、预算和账本状态决定能否派发，恢复后可能产生 API 费用。开关状态在刷新页面和服务重启后保留。调度器离线或心跳过期时需等它恢复后才能启动。此开关不影响独立运行的 Lean 验证池或全所 STOP 标记。

[研究四池面板](http://127.0.0.1:8765/architecture#research-pools)的执行数按本地任务计，实际 API 由组织巡查根据传输和未结算记录另算。心跳超过 60 秒视为过期。以下只读操作没有付费调用。

```bash
python3 -B -m tools.research_dispatch
systemctl --user status math-research-pools.service
journalctl --user -u math-research-pools.service -n 30
```

仅暂停研究四池新派发可以在项目根目录执行 `touch .lab/research-pools/PAUSE`。暂停期间继续收件。确认恢复时移除这一标记。全所 STOP 标记仍然生效。停用自启动并等待在途结束可执行 `systemctl --user disable --now math-research-pools.service`。重新启用会产生真实研究费用。安装文件见 [systemd 服务](../deploy/math-research-pools.service)。
