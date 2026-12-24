# Lumen Desk — 会交接、会互相学习的客服台

**ContextCon: Remember Everything 参赛作品**｜主题 02 Agentic Support（另附 07 可审计性、08 Token 效率的工程证据）

## 0. 三十秒看懂（先看这个）

**它是什么**：一个能点开的**客服工作台**。左边是今天进线的 48 张工单，点开一张：中间是客户原话和已经写好的回复，右边是这张单用到的经验——**由哪位专家在哪张单上写过、批没批、被复用过几次**。

**它在演什么**：一线 agent 处理重复进线时，不再是"重新猜一遍"，而是直接命中专家三天前写下的修复：**4.9 步 / 1,189 token 出结果**，而不是 7.9 步 / 7,788 token。切到「专家」视角，同一张单会多出**批准 / 驳回**——没批准的经验不进集体记忆，这就是 human-in-the-loop 那道闸。

**为什么这是产品而不是工具**：审计在这里只是每张单右上角的**一个「来源」小按钮**（谁写的、依据什么、错了会波及多少条下游决策）。首屏讲的是"今天要把这些单处理完"，不是"我们的指标多好"。

**怎么打开**：直接点 **https://guyuezheng33-ai.github.io/lumen-desk/** —— 那就是工作台本身（`appendix.html` 是同一站点的工程附录）。也可以本地跑 `python -m src.desk` 生成 `web/desk.html`（单文件、无外部依赖、双击即用）。
**4 分 42 秒演示片**：<https://guyuezheng33-ai.github.io/lumen-desk/demo.mp4>（九个场景，画面与数字全部取自本仓库产物；旁白是合成语音，不出真人，跑批性质在片中自己说出来）。
页面里每个数字都从 `outputs/runs.csv` 与 `outputs/ledger_gate.json` 现算，没有手写值。
仓库 push 到 `main` 后 `.github/workflows/pages.yml` 重建 Pages（`desk.html` 同时落成 `index.html`，所以站点首页就是工作台）；本地想验同一套构建，跑 `python scripts/check_pages.py`。

**给谁用**：客服主管（一线解决率、升级率）、一线坐席（复用已验证路径）、专家（审核经验是否入库）。

---

## 1. 它解决的是哪一步卡住

多智能体共享记忆的真实故障不是「记不住」，而是记错了还一直在用。我们把三种失败模式做成三项产品能力：

| 失败模式 | 现场长什么样 | 本项目的应对 |
|---|---|---|
| **过期** | 产品升级后，半年前的修复步骤还在被复用 | 每张记忆卡带 `product_version` 与 `invalid_if`，检索时按版本过滤 |
| **污染** | 一条错修复被采纳，之后所有同类工单都按错的办 | 冲销 `revoke` + 计算**污染半径**（这条错记忆影响过几个决策、几张工单） |
| **无主** | 记忆没有来源，出问题查不到是谁、依据什么写进去的 | 四字段强制填写：来源 / 证据 / 保质期 / 使用记录，缺一不可入库 |

两个自造指标：

- **记忆负债率** = 未经审批或待复核的记忆 ÷ 总记忆
- **污染半径** = 引用某条被冲销记忆的下游决策数

---

## 2. 六个 agent 与「持久化当控制流」

```
        ┌──────────────── 每个工单都走同一条确定性路径 ────────────────┐
工单 →  Triage ──context_search──→ Resolver ──┬─→ 写记忆卡（memory_add）
        （判类别 / 判是否已知）   （给方案 / 写卡草稿）  │
                                        │              ├─→ 审批闸门（双模型一致才 approved）
                                  置信度 <0.6          │        └─→ 不一致 → proposed（计入负债率）
                                        ↓              └─→ 写 conversation trace（可回放）
                                   Specialist（升级重解）
                                        ↓
                              Librarian（缺口聚类 → 要求补文档）
                                        ↓
                              Auditor（算指标 / 出审计报告 / 执行冲销）
```

**关键工程决策：不把「写不写记忆」交给模型判断。**
标准 MCP 接法下，模型自己决定何时调 `memory_add`，演示时经常漏写——现场就露馅。本项目的代码自己当 MCP 客户端，模型调用**前后**固定发工具调用：

```
conversation_create → observe(工单入库) → 调模型 → decide(记录决策) → memory_add(写卡)
```

模型看不到这些函数，所以它无法「忘了存」。这是本项目与「接个 MCP 就完事」的根本区别。

**审批闸门不是"再问一次同一个模型"。** `src/llm.py` 强制 family_a / family_b 走不同厂商（例如 Claude + GPT）或至少不同 prompt 与温度，两边判断不一致的记忆只能停在 `proposed`，永远不进生产。同一个模型说两遍不叫复核。

**写入权与冲销权是两个权限。** 现实里"谁能改知识库"和"谁能删知识库"必须是两拨人，`src/ledger.py` 把它写成硬约束：`resolver/librarian` 可写，`auditor` 才能冲销，越权直接抛异常（F5 测的就是这个）。

---

## 3. 60 秒上手（不需要任何账号）

```bash
python -m pip install -r requirements.txt   # 若提示 pip 不存在，用 python -m pip 这条写法
python -m playwright install chromium  # 仅页面自检需要；不装也能跑，run_all 会打 SKIP
python -m src.config                   # 环境自检：看 .env 有没有被读到、单价是多少
python -m scripts.build_tickets_v2     # 生成 48 张合成工单 + 16 个根因
python -m scripts.validate_dataset     # 12 条硬断言（不通过直接中止）
python -m src.coverage                 # 覆盖词表自检：标准答案 1.00 / 串根因 ≤0.34
python -m src.stats                    # 统计层 4 用例自检（抓池化、抓过窄区间）
python scripts/run_experiment.py --mode mock --runs 3    # 三臂实验 + 四份报告
python scripts/rescore_coverage.py                       # 用词表重判 runs.csv，必须 0 不一致
python scripts/run_faults.py                             # 七类事故注入
python scripts/run_benchmark.py --runs 5                 # 排行榜 + web/appendix.html
python -m src.desk                                       # 客服工作台 web/desk.html
python scripts/check_desk.py                             # 页面行为自检（18 项）
python scripts/check_pages.py                            # 按 pages.yml 本地预演 Pages 构建（12 项）
```

Windows 一键：

```powershell
pwsh -File run_all.ps1
```

> 上手用 `--runs 3` 只为跑通；**下文第 5 节的所有数字都取自 `--runs 5`**（`run_all.ps1` 默认也是 5）。
> 重复次数不同，每任务 token 会差一点点，这属于采样差异，不是回归。

跑完在 `outputs/` 得到四份报告：`metrics.md`（成本五列表 + 误差棒）、`audit_report.md`（治理审计）、`explain_card.md`（2 分钟解释卡）、`contamination_demo.md`（冲销与污染半径）。产品页是 `web/desk.html`，工程横评页是 `web/appendix.html`。

> **Mock 模式说明**：`src/meko.py` 里的 `MockMeko` 与真实 Meko 暴露**同一套方法签名、同一套参数名**（10 个工具：`conversation_create` / `conversation_add_message` / `memory_add` / `memory_update` / `memory_promote` / `memory_search` / `knowledgebase_search` / `context_search` / `artifact_put` / `artifact_get`，外加知识库两步上传 `knowledgebase_upload_document` + 状态查询），检索用「词面相似度 + 根因关键词覆盖」近似，延迟是固定常数。**这些数字只能用来验证流水线是否自洽，不能当成绩。** 正式数字必须 `--mode live` 在真实 Meko 上跑出来。

---

## 4. 接真实 Meko（Live 模式）

```bash
cp .env.example .env      # 填 MEKO_API_KEY / MEKO_DATAPACK_ID（.env 会被自动加载）
# Windows PowerShell 没有 export，等价写法：$env:MEKO_API_KEY="..."
# bash/zsh 可以直接 export MEKO_API_KEY=...；已 export 的变量优先于 .env
python -m src.config            # 先确认这两个键被读到了
python scripts/smoke_meko.py    # 连通性自检：用跑批时同一个 LiveMeko，只跑一次，别烧额度
python scripts/run_experiment.py --mode live --runs 1
```

`.env` 由 `src/config.py` 解析（20 行、零依赖），**不需要 python-dotenv**；没有 `.env` 也不报错，mock 模式照跑。

两个必须知道的坑：

1. 鉴权要**同时**带 `Authorization` 和 `User-Agent`，缺后者会被拒。
2. 免费额度是**终身一次性、不重置、删数据不返还**。某项撞到 `free_tier_limit_reached` 会永久锁住，升级才能解。所以 `smoke_meko.py` 只跑一遍。

`src/meko.py` 的 `LiveMeko` 按 MCP 协议实现：JSON-RPC 2.0 over `POST https://mcp.mekodata.ai/mcp`，
请求头带 `Authorization: Bearer <key>` + `User-Agent` + `Content-Type: application/json` +
`Accept: application/json, text/event-stream`（兼容 SSE 响应），每个工具调用都带 `datapack_id`。
每个工具的**参数名**都以官方 schema 为准，并由 `tests/test_meko_live_args.py` 逐字钉住（`agent_id` / `session_id` /
`conversation_id` / `input`+`output` / `text` / `memory_id` / `memory_ids` / `limit` / `force_source` /
`filename`+`content_base64` / `content_hash`），任何一处退回自定义键名都会在 CI 里红。
首次真跑前先 `python scripts/smoke_meko.py` 只打一次连通性；工具名集中在 `TOOL_MAP`，业务层不用动。
`mode=live` 缺凭据会**直接抛错**，不会静默退回 mock。

---

## 5. 结果（Mock 流水线自检数据，非正式成绩）

**先讲清楚用哪 36 张**：数据集 48 张，其中 **12 张作为 holdout 锁死**（`src/holdout.py`，按"来源单+重复单"成对锁），
主实验只在剩下 **36 张开发集**（26 首次 + 10 重复）上学与测；那 12 张只在 T3 冷/热对照里出现（见 5.8）。
理由很直白：**在同一批单上学完再拿它测"改进"，测到的是记忆力，不是泛化**。

36 张 × 5 次 × 3 臂 = 540 次决策。**全部数字来自 `live=false`（桩模型 + 本地模拟记忆层）**，只证明管线与对照结构成立，不是模型成绩；页面顶部有橙色 MOCK 横幅标明这一点。

| 指标 | 基线（无 Meko） | Meko + 审批闸门 | Meko + 自动通过 |
|---|---|---|---|
| 每任务 token | 7,788 | **1,189** | 1,189 |
| 总 token | 1,401,900 | **214,031** | 214,031 |
| 延迟中位数（仅真实调用） | 150 ms | 220 ms | 220 ms |
| 质量分（0–2） | 1.444 | **1.889** | 1.889 |
| 根因准确率 | 72.2% | **94.4%** | 94.4% |
| 平均步数 | 7.89 | **4.91** | 4.91 |
| 首次解决平均步数 | 7.85 | **5.03** | 5.03 |
| 重复解决平均步数 | 8.00 | **4.60** | 4.60 |
| 记忆复用率（重复单） | — | **96.0%** | 96.0% |
| 误复用率 | — | **3.3%** | 3.3% |
| 审批来源事件（人工/auto/无） | 0/0/180 | **21**/0/159 | 0/**21**/159 |
| 账本终态：approved / proposed | — | 20 / 1 | 21 / 0 |

**缩减 6.55×，95% 置信区间 [5.80, 7.30]**（按工单聚类的 bootstrap，2000 次重采样，固定种子）。
同一张工单同一次重复的**配对差**中位数 4,268 token，95% CI [4,172, 9,330]。

基线这次的质量只有 1.444，是因为 **prompt 里不再带答案**：喂给模型的工单只保留可见字段，
`ground_truth_*` / `is_repeat` / `is_trap` / `repeat_of` 全部剔除（`pipeline.visible_ticket`），
旧版把整张工单 `json.dumps` 进上下文，等于把答案抄进 prompt。

**复用与误用，逐条复算**（`outputs/runs.csv` + 账本，不猜）：

- 闸门臂共 **151 次复用**：首次单跨单复用 69 次（错 **0**）、真重复单 43 次（错 **5**）、陷阱单 34 次（错 **0**）；
- 重复单复用率 48/50 = **96%**；误复用率 **3.3%（5/151）**；
- 5 次错用**全部落在真重复单上**，原因不是"被表面措辞骗了"，而是**源单本身被桩模型判错、那张错卡又被批进了账本**，重复单于是忠实地复用了它。这是"垃圾进、垃圾出"，也正是记忆账本要解决的问题；桩模型下只查形式的审批替身拦不住它。
- **8 张陷阱单 0 次错误复用**：它们全部落到"表面像 A、实际是 B"的真根因上，闸门没有把 A 的卡搬过来。

> **数据修订（2026-12-23，必须披露）**：上一版 8 张陷阱单的正文只有"指向 A"的表面线索，
> 没有"指向 B"的区分性证据——`ground_truth_root_cause` 是断言的，人和模型都无法从工单里读出来。
> 结果闸门在 7/8 张单上放行了错卡（当时 `outputs/sql_join.md` 的陷阱行是 34 次错复用）。
> 这不是"模型不够强"，是**数据集缺陷**：一张无法判定的"陷阱"是一道错题，不是一道难题。
> 现在每张陷阱单补了一句客户口吻的区分性细节（例如"手机端也被踢下线、当晚做过密钥轮换"），
> 表面线索全部保留、`trap_shared_cue` 全部仍在正文与来源单里；`trap_note` 里 3 条与 ground truth 相反的描述也一并改正。
> 修订后分类器 8/8 判对，闸门错误复用降到 0；差异见 `outputs/pairing_report.md`。

> 为什么区间这么窄：确定性 stub 模型让每张单的 token 几乎恒定，方差本来就小。
> 接真实模型（`--llm dual --mode live`）后方差会显著变大，那时的区间才是真正的检验。

**审批闸门到底值多少（如实说，不夸大）**：5 次重复上闸门臂与自动臂的 token、质量、误复用率**完全相同**，
唯一差别在账本终态——闸门把 1 张「证据不足」的卡停在 `proposed`（负债率 0.0476 / 排行榜含冲销演示后 0.048），
自动臂 21 张全批（负债 0）。为什么误复用没降？因为评审替身只做**形式检查**（双家族一致 + 步骤 ≥2 + 有证据引用），
不判断修复对不对，两臂放行的错卡集合一样。**能证明的是**：审批链真实存在、`auto` 必须显式命名、
模拟审批在账本里带 `simulated` 标记；**不能证明的是**「闸门降低了误复用」。

---

## 5.5 七类记忆事故：真的制造出来，再测代价

`python scripts/run_faults.py` 会逐项注入事故并给出判定（当前 7/7 通过）：

| 编号 | 事故 | 注入什么 | 实测 |
|---|---|---|---|
| F1 | 过期记忆 | 一张 **v1.6**（跨主版本）的正确记忆，工单是 v2.3 | 复用被拒，改走从零求解，根因正确，质量 2.0/2 |
| F2 | 污染记忆 | 把 TCK-113 的根因错写成 SHIP_WRONG_WAREHOUSE 并直接批准 | 被复用 1 次、0 次直接错答；冲销后污染半径 1、涉及 1 张工单 |
| F3 | 无主记忆 | 六个必填字段各去掉一个 | 6/6 全部拒绝入库；字段齐全才允许写 |
| F4 | 重复写入 | 同一声明连写 5 次 | Meko 层 5 条（官方不去重），账本层只认 1 张，省 4 次调用 |
| F5 | 越权访问 | specialist 写记忆 / resolver 冲销 | 两项均拒绝；resolver 写、auditor 冲销才放行 |
| F6 | 回滚失败 | 冲销一张被 1 个决策引用的错记忆 | 未重放时 0 条错误决定；重放 1 条后恢复率 1/1；半径 1 |
| F7 | 并发写入冲突 | 5 个 agent 同时写同一声明；2 个 agent 给出相反根因 | 无幂等 5 张 / 有幂等 1 张；冲突挂 `disputed`；下游 8 张单里，无争议机制复用错误记忆 1 次，有争议机制 0 次 |

F7 补的是串行实验看不到的失败模式：并发下"谁先写谁生效"，而先写的不一定对。
账本用 `add_idempotent`（同一 `(ticket, root_cause)` 只落一张卡）与 `claim_conflict`
（相反根因挂 `disputed`、争议卡不可被复用）两条硬约束处理它。

这一节是整份作品最硬的部分：它证明的不是「架构优雅」，而是**每种失败都被定价过**。

---

## 5.6 MemoryBench-CS：把评测本身变成交付物

我们固定 6 个指标，任何实现都能接进同一套工单跑出可比表：

| key | 指标 | 方向 |
|---|---|---|
| `reuse_hit_rate` | 重复工单命中率 | 越高越好 |
| `false_reuse_rate` | 误复用率 | 越低越好 |
| `contamination_radius` | 污染半径 | 越低越好 |
| `memory_debt_ratio` | 记忆负债率 | 越低越好 |
| `cost_ratio` | 成本比（相对全量上下文） | 越低越好 |
| `recovery_rate` | 冲销后重放恢复率 | 越高越好 |

当前排行榜（`python scripts/run_benchmark.py --runs 5`，五个系统，其中两个是对照组）：

| 系统 | 命中率 | 误复用 | 污染半径 | 负债率 | 成本比 [95% CI] | 恢复率 | 质量 | 平均步数 |
|---|---|---|---|---|---|---|---|---|
| Full context（全量塞入） | 0.0% | 0.0% | 0 | 0.0% | 1.00× [1.00, 1.00] | — | 1.444 | 7.89 |
| Naive RAG（只检索文档） | 0.0% | 0.0% | 0 | 0.0% | **0.13×** [0.12, 0.15] | — | 1.556 | 7.00 |
| Raw memory（只看相似度） | 96.0% | 17.9% | **4** | 5.6% | 0.15× [0.14, 0.17] | 0.0% | 1.667 | 4.62 |
| Memory Ledger（自动批准） | 96.0% | 3.3% | **5** | 4.8% | 0.15× [0.14, 0.17] | 100.0% | 1.889 | 4.91 |
| Memory Ledger（审批闸门） | 96.0% | 3.3% | **0** | 4.8% | 0.15× [0.14, 0.17] | — | 1.889 | 4.91 |

（此表由 `python scripts/run_benchmark.py --runs 5` 在**同一批 36 张开发集**上生成，与 `outputs/leaderboard.md` 逐字一致；
闸门臂负债率 4.8% 含冲销演示，指标表里的 4.76% 是实验结束那一刻，两个数取的时刻不同。）

**读法提醒：成本比低不等于好。** Naive RAG 最便宜，因为它从不积累任何可复用的修复路径——
它的重复单必须重新推理一遍。真正的比较维度是
「成本 × 误复用 × 污染半径 × 恢复率」四者同时成立。

**两张表要一起看**：Raw memory（无治理，只看相似度）与治理臂的命中率都是 96.0%，但误复用 17.9% vs 3.3%、
污染半径 4 vs 0、质量 1.667 vs 1.889。同样的命中率下，治理把「用错」的代价拿掉了——这才是账本存在的理由。
治理的定价写得很清楚：**同样的命中率下把误用压掉 14.6 个百分点，并把半径清零**。

---

`web/appendix.html` 是这份排行榜的静态呈现（自包含、双击可开、可直接托管）；产品页是 `web/desk.html`（三栏客服台，L1/L2 双视角 + 来源抽屉）。

---

## 5.7 记忆 × 工单：用 SQL join 把"Postgres inside the context"变成证据

评分里 30% 是 Meko 使用，官方原话点名 "Blending the use of data infrastructure, **Postgres inside the context**"。
只在文档里写"我们在 Postgres 上"没有说服力，所以这里真的起了一个 Postgres 16，把账本与工单导入**同一个库**，
用 `sql/schema.sql` + `sql/queries.sql` 做真正的 join；再用 SQLite 当第二引擎复算同一份 SQL，逐行比对。

```bash
docker run -d --name lumen-pg -e POSTGRES_PASSWORD=lumenbench \
  -e POSTGRES_DB=membench -p 127.0.0.1:5433:5432 postgres:16-alpine
pip install "psycopg[binary]"
python scripts/sql_join.py --engine both \
  --url postgresql://postgres:lumenbench@127.0.0.1:5433/membench
```

| 查询 | 回答的问题 | 当前结果（Postgres 16.16） |
|---|---|---|
| `radius` | 这条记忆一旦错了，污染多少下游决策？ | 最大半径 **19** |
| `category_coverage` | 哪些类别还没有任何一条已批准记忆？ | 8 个类别全部已覆盖 |
| `trap_reuse` | 陷阱单上的复用，对错各多少？ | 陷阱 8 张：正确 **34**、错误 **0**；非陷阱 40 张：正确 112、错误 5 |
| `version_drift` | 被复用的记忆与当单版本关系如何？ | 151 次复用：同版本 **116**、同主版本跨次版本 **35**、跨主版本 **0** |
| `cross_language_reuse` | 复用跨过语言边界了吗？ | 英卡→中单 **50 次跨单命中**；中卡→英单 0 次（见下，原因是样本方向） |

**两个引擎逐行一致**：同一份 DDL、同一条查询，Postgres 16.16 与 SQLite 3.53.1 返回完全相同的行
（5/5 查询、0 行差异），再由 Python 独立复算半径做第三路交叉验证（0 处不一致）。
三个独立实现给出同一个数，比"我们跑过 Postgres"这句自述硬。连接串写在 `.env` 的 `MEMBENCH_DB_URL`；
**设了就连，连不上直接报错**，绝不静默退回 SQLite（`src/db.py::connect` 抛 `EngineError`）。

两个值得注意的读法：

- **陷阱 0 次错用、真重复 5 次错用**：闸门拦的不是"看起来像"的单，而是"分类器不同意"的单。
  5 次错用来自源头错卡，不是来自表面相似——这两件事必须分开数，否则会把两个不同故障混成一个。
- **跨主版本 0 次**：账本的三态版本策略真的在生效（见下），不是装饰。

> **半径 19 怎么来的**：闸门臂 5 次重复 × 36 张开发集，一张卡会被同一批决策反复命中，
> 上限自然从 9 涨到 19。这是**数据规模变化**，不是治理变松或变严，别当成改进讲。

### 5.7.1 版本策略：不是"同版本才准用"，是"跨次版本要加严"

一开始我们把版本判断写成布尔：`product_version` 不相等就拒绝复用。这条规则看起来最安全，但它把真实业务
里最常见的一类重复直接判死——**客户在一次小版本升级之后又遇到同一个问题**。本项目 16 组重复对里有 **10 组**
跨 v2.3/v2.4，按布尔规则它们全部拿不到记忆，等于宣称"系统只在没升级过的时候有用"。

现在的规则是三态（`src/ledger.py::version_match`）：

| 关系 | 判定 | 复用策略 |
|---|---|---|
| 完全一致 | `exact` | 正常复用 |
| 同主版本、次版本不同 | `cross_minor` | 允许复用，但**证据门槛从 1 条判别信号提到 2 条**，且决策里多记一步"复核此修复在当前版本仍成立" |
| 跨主版本（或卡未批准） | `blocked` | 拒绝，走从零求解 |

效果是可测的：闸门臂 151 次复用里 **35 次是跨次版本**（`cross_major` 为 0），跨版本复用没有把质量拉下来
（质量 1.889/2、根因准确率 94.4%）。事故注入 F1 也因此改注入**跨主版本**的卡（v1.6），它仍被拦下——
检验的是同一条规则的另一半。

### 5.7.2 检索探针：把"跨语言能不能复用"和"这次有没有复用"分开测

`cross_language_reuse` 只能说明**发生过**什么，不能说明**能力有没有**。开发集里"中卡→英单"方向只有 1 张单，
它第 1 轮就写下了自己的卡（词面更近，排在源卡前面），于是统计出来是 0 次——这不是检索失效，是排序偏好加样本方向。
所以另有一个不看历史的探针（`scripts/retrieval_probe.py`）：把 16 组重复对的**源卡**放进记忆层，
用**配对单正文**当查询，看它能否排进 top-3 并过闸门 + 版本检查。

| 语言方向 | 组数 | 可检索 |
|---|---|---|
| en→en | 5 | 5 |
| en→zh | 6 | 5 |
| zh→en | 2 | 2 |
| zh→zh | 3 | 3 |
| **合计** | **16** | **15** |

修订前这份探针是 **5/16**——因为版本布尔把 10 组跨次版本的源卡全部判成不可用。探针是把版本策略
改对之后才涨到 15/16 的，这也是"改对一处、跨语言叙事同时成立"的证据。剩下那 1 组（en→zh）是分类器
在配对单上判到了别的根因，闸门按规则拒绝——宁可少复用一次，也不放一张根因不符的卡过去。

### 5.7.3 artifacts：审批卷宗不是装饰，它在业务路径上

官方 30% 点名 "artifacts"，但代码里有一个 `artifact_put` 函数和业务路径真的用了它是两回事。
本项目把 artifacts 接在**写记忆**这条路上：每写一张新卡，同时 `artifact_put` 一份**审批卷宗**
（`dossier_<card_id>.md`），内容是人做批准决定时真正要看的那一页——客户原话、主判根因与置信度、
复核家族的判断与是否一致、证据句、适用版本、失效条件、完整修复步骤。

- 本次跑批生成 **42 份卷宗**（闸门臂 21 + 自动臂 21），零失败；真 Meko 上失败会被记成
  `artifact_status=error: <类型>` 而不是静默吞掉。
- 换一个人或另一个 agent 接手时，拿到的是同一份卷宗，而不是"去问上一个处理人"。
- 测试 `tests/test_artifacts.py` 盯的是业务路径：写卡必须产生卷宗、卷宗必须包含工单号与根因；
  不写卡的决策不许凭空产出卷宗。

### 5.7.4 官方工具面：每个工具在业务路径上的真实调用次数

"用了 Meko"不算分，"用了 Meko 的哪些部分、各用了多少次"才算分。以下是闸门臂一次完整跑批的计数
（`outputs/run_meta.json` 的 `meko_usage` 随时可复算）：

| 官方工具 | 本项目的业务位置 | 本次调用 |
|---|---|---|
| `conversation_create` / `conversation_add_message` | 每张单一个会话（`session_id`=工单号，天然去重），问答按 `input`/`output` 落轮次 | 36 / 540 |
| `context_search` | 每次决策前的三桶检索（会话 / 记忆 / 知识库） | 180 |
| `memory_add` | 只在新解法、且过了置信度门槛时写 | 21 |
| `memory_update` | 同单同根因又出更好做法时**改写**原记忆，不追加副本 | 4 |
| `memory_promote` | 人工闸门批准后，把这条推进共享层 | 20 |
| `artifact_put` | 每写一张卡，同沉一份审批卷宗 | 21（+自动臂 21） |
| `artifact_get` | **每次复用**都把卷宗取回来核对 | 151 |
| `knowledgebase_upload_document` / `_document_status` | 10 份运营手册按 SHA-256 内容寻址上传；重复内容返回 `already_uploaded` | 10（清单见 `outputs/kb_upload.md`） |

三个设计判断值得单独说：

1. **`memory_update` 排在批准之前**：只改还没批准的卡。已生效的记忆要改，必须重走人工闸门——
   否则"更新"就成了绕过审批的后门。
2. **`memory_promote` 排在批准之后**：promote 是扩大可见范围的动作，没盖过章的卡不配进共享层。
3. **`artifact_get` 挂在复用上**：151 次复用 = 151 次回取。写 42 份卷宗、读 151 次，说明卷宗是被用的，
   不是摆着给评委看的。

官方的**全部**工具逐个对照（接了哪些、刻意不接哪些、每条的理由）在
[`outputs/meko_tool_coverage.md`](outputs/meko_tool_coverage.md)，并由
`tests/test_tool_coverage.py` 盯着不许与代码脱节：代码里登记的工具必须出现在表里，
“已接进业务路径”那批不许被挪进“不接”一节。

### 5.7.5 第四条权限边：读作用域（INV-SCOPE）

写记忆、冲销、审批是三条边，**读**是第四条，而它最容易被漏。2026 年的多 agent 记忆治理研究把
“一次检索返回的每条记忆，都必须是发起者有权查看的”写成不变量 INV-SCOPE，并指出真实系统的泄漏点
常常在“检索做了过滤、按 id 直取那条路没做过滤”。

本项目两条路都过同一道闸（`Ledger.can_read`）：检索候选池先过滤，`artifact_get` 取卷宗前再判一次。
作用域三档：`agent` 只有写它的 agent 与租户级身份可读；`fleet` 内部全可见；`tenant` 只有
auditor / human-reviewer / librarian 可读。

`python scripts/scope_guard.py` 跑三种读路径 × 四个身份，结果写在
[`outputs/scope_guard.md`](outputs/scope_guard.md)：**越权返回 0 例、按 id 路径拒绝 2 例**，
同一份数据用一个“不检查 scope”的对照实现跑，立刻泄漏 1 例——那一行就是最常见的错误写法。
这道闸也进了 `run_all.ps1` 的第 7 步：不成立就中止，不允许带着越权读取出报告。

### 5.7.6 被否掉的捷径：把记忆压成一页纸塞进 prompt

评委一定会问：“为什么不把 20 张卡总结成一页，直接放进 system prompt？”
这个做法我们做了、测了、否掉了。`src/consolidate.py` 把已批准卡按根因聚类，
每类只留最短的处置流程 + 一句真实工单症状，压到 **286 token**（预算 320），
然后拿 12 张 holdout 和“空手”对照（`scripts/consolidation_ablation.py`）：

| 腿 | 每单 token | 步数 | 质量 0–2 | 根因准确率 |
|---|---|---|---|---|
| 空手（cold） | 1,056.4 | 7.00 | 1.833 | 0.917 |
| 整页常驻 | 1,345.4 | 7.00 | 1.667 | **0.833** |
| 按单只取一条 | 1,112.3 | 7.00 | 1.667 | **0.833** |
| 有账本可检索（上限） | 1,172.5 | **4.92** | **2.000** | **1.000** |

结论很清楚：**摘要化会掉准确率**（一页纸把别的根因的词汇一起带进判断），
而精确检索的账本在同一批单上是 100% / 4.92 步。
所以这条捷径留在仓库里作反例，主线继续走“卡片 + 证据闸门 + 检索”，
不改成“塞一段总结”。产物：[`outputs/playbook.md`](outputs/playbook.md)、
[`outputs/consolidation_ablation/metrics.md`](outputs/consolidation_ablation/metrics.md)。


---

## 5.9 replay / resume：冲销之后，历史决策能被重放纠正

```powershell
python scripts/replay.py                        # 默认重放第一条复用成功的决策
python scripts/replay.py --decision dec_TCK-118_0   # 指定决策
python scripts/replay.py --revoke mem_xxx --decision dec_xxx   # 先冲销再重放
```

输出对照（真实运行，`outputs/replay_dec_TCK-106_0.json`）：

```
原始记录：复用=无　　　　　　　　　根因=AUTH_PASSWORD_RESET_LOOP（错误）　步数=6　token=3172
重放结果：复用=mem_xxxxxxxx（首次不同）根因=AUTH_PASSWORD_RESET_LOOP（仍错误）步数=4　token=803
对照：复用来源改变；token 降 74.7%；根因判定未改变
```

> 记忆 id（`mem_xxxxxxxx`）是跑批时随机生成的，换一台机器重跑会得到不同的 id；
> **应该核对的是这一行的结构，而不是照抄 id**：导入的那张卡换成了另一张、根因仍错、token 从 3,172 降到 803。
> 自己跑时以 `outputs/replay_*.json` 为准。

这段输出本身就是一个诚实的例子，它区分了两件事：

- **治理确实改变了什么**：重放后同一条决策的上下文来源变了、步数从 6 降到 4、token 从 3,172 降到 803（降 74.7%）。账本可以脱离进程恢复（`Ledger.load`），同一条决策逐字段可比。
- **治理改变不了什么**：这条单是陷阱单，根因判定错在**分类器**，不在账本。就算给了它正确的记忆，关键词分类器还是会判错。

把这个差异公开写出来，比声称"replay 能纠正一切"可信得多。`--revoke` 可以验证半径与结果如何联动变化。

---

## 5.8 T3 holdout：12 张没见过的单，冷启动 vs 热启动

前面 5 节的数字都是**同一批单上学、同一批单上测**——那是"记忆力"，不是"泛化"。
T3 专门测泛化：36 张开发集学，**12 张从未被写进记忆**的单拿来对照。

```powershell
python scripts/run_holdout.py                                   # 桩模型：只验机制，非成绩
python scripts/run_holdout.py --mode live --llm dual --runs 2    # 有 key 后的真数字
```

| 条件 | 每任务 token | 平均步数 | 质量分 | 根因正确率 | 记忆命中率 |
|---|---|---|---|---|---|
| 无记忆（cold） | 1,056.4 | 7.00 | 1.833 | 91.7% | 0.0% |
| 有记忆（warm） | 1,172.5 | **4.92** | 2.000 | 100.0% | 75.0% |

**这份表读两件事，不读第三件：**

1. **机制通了**：12 张里 9 张命中了开发集学到的卡（75.0%），步数 7.00 → 4.92（1.42×），质量 1.833 → 2.000。
2. **没有作弊**：评估期 `allow_writes=False`，卡片数 21 → 21、Meko 记忆 21 → 21、账本里 holdout 工单的卡 0 张。
   反过来也验过（变异测试）：故意把 holdout 也拿去学，账本立刻多出 6 张 holdout 卡，`tests/test_holdout.py` 会红。
3. **不能读的第三件**：桩模型上 token 反而涨了 0.90×（冷 ÷ 热 < 1）。因为桩模型把命中的卡片原文拼进 prompt，
   它省的是**步数**、不是 token。真实模型省 token 靠"不必重新推导整条修复路径"，这个桩模型模拟不了。
   **所以这一格留空等 live，不要拿 0.90× 或 1.42× 当成绩讲。**

---

## 5.10 工程规范：测试、CI、架构图

| 项 | 内容 |
|---|---|
| 测试 | `python -m pytest -q` → **80 passed, 1 skipped**（跳过的 1 条是 Postgres 双引擎比对，pytest 进程读不到 `.env` 时自动跳过而非假绿），覆盖账本不变量、闸门行为、七类事故、统计层、排行榜数学、.env 对齐、审计表去重、holdout 防泄漏、共享记忆证据自洽、双引擎连接层 |
| 变异测试 | 故意把 `usable_for` 改成恒真 → **6 个用例变红**；故意让 holdout 参与学习 → 防泄漏断言变红、账本多出 6 张 holdout 卡（证明测试不是摆设） |
| CI | `.github/workflows/ci.yml`：装依赖 → 跑测试 → 跑完整流水线（stub，无需 key）→ 断言产物齐全且 7/7 事故通过 → 上传产物 |
| 架构图 | `docs/architecture.svg`（实线 = 请求路径，虚线 = 审计与治理路径） |
| 许可证 | MIT（`LICENSE`） |

---

## 5.11 共享记忆（Best use of shared memory，独立赛道）

独立赛道只问一件事：多个 agent 是不是真的共用同一份记忆，而不是各查各的库。我们的证据不是叙述，是能回查到 `memory_id` / `decision_id` 的回执：

| 指标 | 值 | 出处 |
|---|---|---|
| 账本臂被复用的记忆 | 19 / 21 条，共 151 次命中 | `outputs/ledger_gate.json` + `outputs/runs.csv` |
| **跨工单命中**（写入工单 ≠ 复用工单） | **8 条记忆 / 75 次决策** | `outputs/shared_memory.md` |
| 身份对照 | 写入 = `resolver`，检索 = `triage`，跨工单即跨 agent | `src/pipeline.py` |
| trace 佐证 | `conv_37041fee` 同一会话里两个身份并存 | `outputs/audit_report.md` |
| 关系模型佐证 | 最大半径 19、151 次复用跨主版本 0、SQL 与 Python 复算 0 不一致 | `outputs/sql_join.md` |

举证链示例：`mem_2299c5fa`（`PAY_DUPLICATE_CHARGE`）由 `resolver` 在 TCK-107 写入，随后被 `dec_TCK-110_0` / `dec_TCK-112_0` / `dec_TCK-128_0` 以 `triage` 身份命中。

> `memory_id`、决策 id 由每次跑批重新生成（uuid4），示例值只保证与当次 `outputs/shared_memory.md` 一致；数量与结论（8 条卡 / 50 次跨工单命中）在固定数据集与固定 seed 下稳定，换数据集会变。

```powershell
python scripts/shared_memory.py       # 生成 outputs/shared_memory.md|json
python -m pytest -q tests/test_shared_memory.py   # 6 条断言：可复算、身份未变、trace 双身份
```

> 口径：同账号同 datapack 共享，**不声称跨账号隔离**（`acl_verified=false`）。这条赛道页（Deck P11）不出现 token 数字，避免和 Grand Prize 的 6.55× 混讲。

---

## 6. 数据集

`data/tickets.json`：48 张合成客服工单，可由脚本一键重建并自校验（12 条硬断言）。

- 32 张首次 + **16 张重复**（重复单与来源单**根因相同、语言相反**，跨语言复用 8 张、同语言 8 张）
- 8 张**陷阱单**：表面症状指向 A 根因，真实根因是 B（用 `trap_shared_cue` 字段记录那两条必须字面出现的表面线索）
- 3 个渠道（chat / email / phone）、8 个类别、**16 个根因**、中英各 24 张
- 难度分布 easy 16 / medium 22 / hard 10；版本 v2.3 31 张 / v2.4 17 张（其中 3 个根因带 `invalid_if=["v2.4"]`，v2.3 的记忆在 v2.4 上必须被 G2 拒绝）
- `data/knowledge/` **10 份运行手册**（登录会话、支付扣款、发票税务、导出配额、权限角色、升级矩阵 + 4 份策略文档，约 12KB），其中 `billing_ops.md` **故意留缺口**（试用转正与首个计费周期的扣款顺序），用于演示 Librarian 的缺口发现

校验规则（`scripts/validate_dataset.py`，12 条）：总数 48、8 类各 6 张、中英各 24、重复 16（跨语言 8）、陷阱 8、难度三段合计、每类根因齐全、重复单与来源单根因一致且语言相反、陷阱的表面线索必须字面出现在正文、版本断言 10–20、每个 `ground_truth_root_cause` 都在根因表内、每个根因至少有一张非陷阱单。

**划分（`src/holdout.py`，salt `lumen-holdout-v1`）**：48 → 开发集 36 / holdout 12。
规则是"按来源单+重复单成对锁、每对来自不同根因"，锁完以后每个被锁根因在开发集里仍留有工单（否则该根因的复用在 holdout 上永远测不到）、8 张陷阱全留开发集、开发集保留 10 组完整重复对。
划分结果落盘 `outputs/holdout_split.json`，`tests/test_holdout.py` 会核对"落盘的划分 == 代码算出的划分"，防止有人手改 json 让 holdout 变简单。

---

## 7. 目录

```
src/meko.py        Meko 客户端（Mock / Live 同一套签名）+ token 估算 + 打分
src/llm.py         双家族模型层（anthropic / openai 兼容 / 本地 stub），带磁盘缓存
src/ledger.py      记忆账本：六字段校验、权限矩阵、幂等写入、争议态、审批、冲销、污染半径、负债率、加载恢复
src/model.py       模型替身（关键词分类器：signals 优先、keywords 回退）
src/pipeline.py    六 agent 主流程，五臂：baseline / rag / meko_raw / meko_auto / meko_gate；G1 证据闸门在此
src/stats.py       按工单聚类的 bootstrap 置信区间 + 配对差
src/report.py      指标表、误差棒、审计报告、解释卡、冲销演示的生成器
src/faults.py      七类记忆事故的注入与代价测量（含并发写入冲突）
src/benchmark.py   MemoryBench-CS：6 指标、五系统横评、排行榜（成本比带 95% CI）
src/site.py        把排行榜渲染成自包含静态页（web/appendix.html）
src/desk.py        三栏客服工作台生成器（web/desk.html，L1/L2 双视角 + 来源抽屉）
src/coverage.py     动作覆盖词表打分（16 根因 × 3 动作组，自带自检，python -m src.coverage）
src/review.py       审批替身 sim-gate-v1（只做形式检查，账本记 simulated=true）
src/config.py       .env 解析（零依赖）+ 单价口径，python -m src.config 可自检
src/holdout.py      T3 的 12 张 holdout 划分（成对锁、确定性、自带划分自检）
src/desk_model.py   工作台页面的数据层（KPI 按决策取平均，与 metrics 同口径）
scripts/           数据生成与校验、跑批、holdout 对照、故障注入、基准、SQL join、共享记忆证据、replay、覆盖率复算、页面自检
sql/               关系模型 DDL + 五条 join 查询（Postgres 16 + SQLite 双引擎执行同一份 SQL 并逐行比对）
tests/             80 个单元测试（账本不变量、三态版本策略、闸门与 actor 校验、七类事故、统计层、覆盖率词表、
                   LiveMeko 错误分支、P0 修复 14 条回归、.env 对齐与审计表去重、holdout 防泄漏、共享记忆证据）
docs/architecture.svg 架构图
data/              48 张工单、16 个根因表（含 signals）、10 份知识库运行手册
outputs/           跑批产物（csv + md + json + sqlite + 6 张页面截图）
web/desk.html      产品页：客服工作台（可直接打开或托管）
web/appendix.html  工程页：五系统横评 + 七类事故
web/index.html     落地页（Pages 部署时 index 直接由 desk.html 复制，见 .github/workflows/pages.yml）
```

---

## 8. 业务价值（为什么这件事不只对黑客松有意义）

客服知识库的维护成本主要在「错的知识一直留着」，而不是「没有知识」。一条错修复进入知识库后，会被反复引用，且引用次数越多越难被质疑——这是典型的**负向规模效应**。本项目的贡献是把「记忆的正确性」变成一个可审计、可计价、可冲销的账本问题：

- 对客服主管：能看到「多少条在用的知识没有经过复核」（负债率）
- 对合规：任何一次答复都能倒查到来源工单、证据原文、审批人
- 对工程：错误的代价从「不知道影响了多少」变成「半径 19 个决策、若干张工单，可重跑、可重放」

---

## 9. 诚实声明

- **Mock 数字不是成绩**：第 5、5.5、5.6、5.8 节的全部数字来自模型替身 + 本地检索近似，产物与页面都带 `live=false` 标记，`web/desk.html` 顶部有橙色 MOCK 横幅。正式提交的数字来自 `--llm dual --mode live`。
- **置信区间窄不代表结论强**：确定性 stub 使每张单的 token 几乎恒定，方差天然小；接真实模型后区间会变宽，那才是真实检验。
- **审批闸门没被证明能降误复用**：评审替身只做形式检查（一致 + 步骤 + 证据），两条 Meko 臂的误复用率因此相同（3.3%）。见 `outputs/metrics.md` 的「两条 Meko 臂为什么数字相同」。
- **T3 的"改进"没有数字**：holdout 机制已跑通并锁死边界，但桩模型给不出有意义的改进量（token 反而升 0.90×，见 5.8），真实数字要等 `--mode live --llm dual`。
- **SQL 在两个引擎上都跑过，但不是 Meko 托管的那个库**：`sql_join.py` 在本机起的 Postgres 16.16 容器与 SQLite 3.53.1 上各跑一遍同一份 DDL 与查询，5/5 条查询逐行一致，并与 Python 独立复算交叉验证（0 处不一致）。真 Meko datapack 的 Postgres 端点需要凭据，拿到后把 `MEMBENCH_DB_URL` 换成它即可，查询不用改写。
- **双家族的边界**：`src/llm.py` 已实现 Anthropic 与 OpenAI 兼容两套协议并带磁盘缓存。`--llm dual` 缺 key 时**直接抛 `RuntimeError` 并列出缺哪个环境变量**，不静默退回 stub；缓存命中不记 0 ms，而是单列 `cache_hits`，默认 `--cache off`。
- **跨 agent 复用不等于跨账号隔离**：账本演示的是同一 Meko 账号、同一 datapack 下的两个 agent 身份共享记忆，`acl_verified=false`；不声称跨账号鉴权、多租户隔离或企业 ACL 已验证。
- **延迟口径**：Mock 模式延迟是每条工具调用的固定常数，不代表真实网络延迟；Live 模式改为实测 wall-clock，且只统计真实调用（缓存命中单独计数）。
- **Prior work**：本仓库为本次黑客松期间新写（2026-12 起）。数据集为完全合成，不含任何真实客户数据；未复用其他项目代码。
- **模型**：默认用本地模型替身，不调用外部 LLM API；替换成真实模型只需实现 `src/model.py` 的 `solve()` / `classify()` 两个方法。

## 10. 许可证

MIT